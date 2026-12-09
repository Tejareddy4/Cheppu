"""Finished letter -> one submission row in the backend, then WhatsApp in the background."""
import logging
import shutil
import threading
from pathlib import Path

from app.config import PDF_DIR
from app.graph.state import Conv
from app.services import i18n, store, whatsapp

log = logging.getLogger("cheppu.submit")


def _send(key: str, mobile: str, pdf: Path, title: str) -> None:
    try:
        whatsapp.send_letter(mobile, pdf, title)
        store.set_whatsapp(key, "sent")
    except Exception as e:
        log.warning("WhatsApp send failed for %s: %s", key, e)
        store.set_whatsapp(key, "failed", str(e)[:500])


def submit(c: Conv) -> str:
    """Idempotent per (session, request type). Returns the WhatsApp status: sending | skipped | already."""
    key = f"{c.id}:{c.request_type}"
    rt = i18n.rtype(c.lang, c.request_type)
    mobile = c.fields.get("mobile")
    mobile = None if mobile in (None, "-") else mobile
    if not store.add_submission(key, c.lang, c.request_type, mobile, c.fields, c.letter.model_dump(), rt["office"], c.channel):
        return "already"
    if not (mobile and whatsapp.enabled()):
        store.set_whatsapp(key, "skipped")
        return "skipped"
    # Copy the PDF now: a second letter in the same session overwrites <sid>.pdf.
    pdf = PDF_DIR / f"{c.id}-{c.request_type}.pdf"
    shutil.copyfile(PDF_DIR / f"{c.id}.pdf", pdf)
    threading.Thread(target=_send, args=(key, mobile, pdf, rt["title"]), daemon=True).start()
    return "sending"
