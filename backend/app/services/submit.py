"""Finished form -> backend copy (fields + filled PDF), household profile, then WhatsApp in the background."""
import hashlib
import hmac
import logging
import secrets
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import quote

from app import config
from app.config import PDF_DIR
from app.graph.state import Conv
from app.services import cases, eligibility, evolution, i18n, store, whatsapp

log = logging.getLogger("cheppu.submit")
PERSONAL = {"applicant_name", "village", "mandal", "district"}  # built-in forms; uploaded forms mark fields "personal"


LINK_DAYS = 7


def _sign(key: str, until: int) -> str:
    secret = store.get_setting("link_secret")
    if not secret:
        store.set_setting("link_secret", secret := secrets.token_hex(32))
    return hmac.new(secret.encode(), f"{key}|{until}".encode(), hashlib.sha256).hexdigest()[:32]


def letter_link(key: str) -> str:
    """A link that opens this one letter for LINK_DAYS, for a message to its owner. "" when the app's public address is not set."""
    until = int(time.time()) + LINK_DAYS * 86400
    return f"{config.APP_URL}/api/letters/{until}/{_sign(key, until)}/{quote(key, safe='')}" if config.APP_URL else ""


def link_ok(key: str, until: int, signature: str) -> bool:
    return time.time() < until and hmac.compare_digest(signature, _sign(key, until))


def _send_to_citizen(key: str, mobile: str, pdf: Path, title: str, lang: str) -> str | None:
    """The letter itself, or when the document does not go through, a text with the reference and a link. Returns what went wrong with the document."""
    caption = whatsapp.document_caption(title, lang)
    if row := store.get_submission(key):  # which office has it now, and whom to ask
        caption += f"\n\n{cases.contact_text({**row, 'lang': lang})}"
    try:
        evolution.send_document(mobile, pdf, "cheppu-letter.pdf", caption)
        return None
    except Exception as e:
        log.warning("WhatsApp document failed for %s, sending a text: %s", key, e)
        link = letter_link(key)
        evolution.send_text(mobile, i18n.ui(lang, "wa_letter_link" if link else "wa_letter_ref", title=title, link=link))
        return f"Document not delivered; {'a link' if link else 'the reference'} was sent as text: {e}"[:500]


def _send(key: str, mobile: str, pdf: Path, title: str, lang: str = i18n.DEFAULT) -> None:
    problem = None
    try:
        if evolution.enabled():  # preferred; the Meta Cloud API is the fallback when only it is configured
            problem = _send_to_citizen(key, mobile, pdf, title, lang)
            if config.WHATSAPP_OFFICE_TO:
                evolution.send_document(config.WHATSAPP_OFFICE_TO, pdf, "cheppu-letter.pdf", whatsapp.document_caption(title, lang))
        else:
            whatsapp.send_letter(mobile, pdf, title)
        store.set_whatsapp(key, "sent", problem)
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


def _claim(c: Conv, letter: dict) -> tuple[str, dict | None]:
    """The key for this letter, and the request already saved under it. A correction keeps its request. A new letter in the same
    session ("new letter", or the next chat from one phone) gets its own: it must never be dropped or overwrite the first."""
    own = c.case_keys.get(c.request_type)
    row = store.get_submission(own) if own else None
    if row and (row["letter"] == letter or row["status"] not in cases.DONE):
        return own, row
    base, n = f"{c.id}:{c.request_type}", 1
    while row := store.get_submission(key := base if n == 1 else f"{base}:{n}"):
        if row["letter"] == letter and row["fields"] == c.fields:  # saved before sessions remembered their request
            return key, row
        n += 1
    return key, None


def submit(c: Conv) -> str:
    """One request per letter: saved once, updated when the citizen corrects it. Returns the WhatsApp status: sending | skipped | already."""
    letter = c.letter.model_dump()
    key, saved = _claim(c, letter)
    rt = i18n.rtype(c.lang, c.request_type)
    mobile = c.fields.get("mobile")
    mobile = None if mobile in (None, "-") else mobile
    src = PDF_DIR / f"{c.id}.pdf"
    pdf_bytes = src.read_bytes() if src.exists() else None
    if saved:
        c.case_keys[c.request_type] = key
        if saved["letter"] == letter:
            return "already"
        store.update_submission(key, c.lang, mobile, c.fields, letter, rt["office"], pdf_bytes, eligibility.record(c))
        store.add_event(key, "corrected", "citizen", {})
    elif store.add_submission(key, c.lang, c.request_type, mobile, c.fields, letter, rt["office"], c.channel,
                              member_id=c.member_id, pdf=pdf_bytes, eligibility=eligibility.record(c)):
        c.case_keys[c.request_type] = key
        cases.open_case(key, c.request_type, c.fields, c.channel, urgent=bool(c.extras.get("danger")))
    else:  # the same reply sent twice at once: the other one saved it
        return "already"
    store.save(c.id, c.model_dump_json())
    if mobile:  # not on repeats, so "print" never adds the same person twice
        mid = _save_member(c, mobile)
        if mid and mid != c.member_id:
            c.member_id = mid
            store.set_submission_member(key, mid)
            store.save(c.id, c.model_dump_json())  # a second form in this session updates the same person
    if not (mobile and (evolution.enabled() or whatsapp.enabled())):
        store.set_whatsapp(key, "skipped")
        return "skipped"
    # Copy the PDF now: a second letter in the same session overwrites <sid>.pdf.
    pdf = PDF_DIR / f"{key.replace(':', '-')}.pdf"
    shutil.copyfile(src, pdf)
    threading.Thread(target=_send, args=(key, mobile, pdf, f"{rt['title']} · {store.ref(key)}", c.lang), daemon=True).start()
    return "sending"
