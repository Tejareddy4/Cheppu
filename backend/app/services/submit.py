"""Finished form -> backend copy (fields + filled PDF), household profile, then WhatsApp in the background."""
import logging
import shutil
import threading
from pathlib import Path

from app import config
from app.config import PDF_DIR
from app.graph.state import Conv
from app.services import cases, eligibility, evolution, i18n, store, whatsapp

log = logging.getLogger("cheppu.submit")
PERSONAL = {"applicant_name", "village", "mandal", "district"}  # built-in forms; uploaded forms mark fields "personal"


def _send(key: str, mobile: str, pdf: Path, title: str, lang: str = i18n.DEFAULT) -> None:
    try:
        if evolution.enabled():  # preferred; the Meta Cloud API is the fallback when only it is configured
            for to in filter(None, [mobile, config.WHATSAPP_OFFICE_TO]):
                evolution.send_document(to, pdf, "cheppu-letter.pdf", whatsapp.document_caption(title, lang))
        else:
            whatsapp.send_letter(mobile, pdf, title)
        store.set_whatsapp(key, "sent")
    except Exception as e:
        log.warning("WhatsApp send failed for %s: %s", key, e)
        store.set_whatsapp(key, "failed", str(e)[:500])


def _save_member(c: Conv, mobile: str) -> str | None:
    """Add this person to the household (max 4 per mobile) or update the one chosen; keeps details from other forms."""
    keys = {f["key"] for f in c.field_defs() if f.get("personal") or f["key"] in PERSONAL}
    new = {k: v for k, v in c.fields.items() if k in keys and v and v != "-"}
    name = c.fields.get("applicant_name") or next((c.fields[f["key"]] for f in c.field_defs() if f["kind"] == "name" and f["key"] in c.fields), "")
    if not name:
        return c.member_id
    old = next((m["details"] for m in c.members if m["id"] == c.member_id), {})
    try:
        return store.save_member(mobile, c.member_id, name, {**old, **new})
    except Exception as e:
        log.warning("could not save household member for %s: %s", c.id, e)
        return c.member_id


def submit(c: Conv) -> str:
    """Idempotent per (session, request type). Returns the WhatsApp status: sending | skipped | already."""
    key = f"{c.id}:{c.request_type}"
    rt = i18n.rtype(c.lang, c.request_type)
    mobile = c.fields.get("mobile")
    mobile = None if mobile in (None, "-") else mobile
    src = PDF_DIR / f"{c.id}.pdf"
    if not store.add_submission(key, c.lang, c.request_type, mobile, c.fields, c.letter.model_dump(), rt["office"], c.channel,
                                member_id=c.member_id, pdf=src.read_bytes() if src.exists() else None, eligibility=eligibility.record(c)):
        return "already"
    cases.open_case(key, c.request_type, c.fields, c.channel)
    if mobile:  # first time only, so repeats and "print" never add the same person twice
        mid = _save_member(c, mobile)
        if mid and mid != c.member_id:
            c.member_id = mid
            store.set_submission_member(key, mid)
            store.save(c.id, c.model_dump_json())  # a second form in this session updates the same person
    if not (mobile and (evolution.enabled() or whatsapp.enabled())):
        store.set_whatsapp(key, "skipped")
        return "skipped"
    # Copy the PDF now: a second letter in the same session overwrites <sid>.pdf.
    pdf = PDF_DIR / f"{c.id}-{c.request_type}.pdf"
    shutil.copyfile(src, pdf)
    threading.Thread(target=_send, args=(key, mobile, pdf, f"{rt['title']} · {store.ref(key)}", c.lang), daemon=True).start()
    return "sending"
