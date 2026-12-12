"""Every conversation, redacted, for the office to read in /admin: the app, phone calls and campaign calls.

Phone numbers, Aadhaar, bank and OTP numbers and links are taken out before anything is saved. WhatsApp chats have their own history
(services/whatsapp_history.py). A citizen who says "delete my data" removes theirs (store.delete).
"""
import logging

from app.graph.state import Conv
from app.services import store
from app.services.whatsapp_history import _body

log = logging.getLogger("cheppu.conversations")


def save(cid: str, channel: str, lang: str | None, request_type: str | None, turns: list[tuple[str, str]]) -> None:
    """turns: [("citizen" | "cheppu", text)]. Nothing is kept until the citizen has said something. Never raises."""
    if not any(who == "citizen" and text.strip() for who, text in turns):
        return
    try:
        store.save_conversation(cid, channel, lang, request_type, [{"who": who, "text": _body(text)} for who, text in turns if text.strip()])
    except Exception as e:
        log.warning("conversation not saved: %s", type(e).__name__)


def keep(c: Conv) -> None:
    if not c.id.startswith("wa_"):
        save(c.id, c.channel, c.lang, c.request_type, [("citizen" if t["role"] == "user" else "cheppu", t["text"]) for t in c.transcript])


def keep_call(cid: str, channel: str, lang: str | None, request_type: str | None, transcript) -> None:
    """Sarvam's `interaction_transcript`: [{role: "user" | "agent", indic_text, en_text}]."""
    save(cid, channel, lang, request_type, [("citizen" if t.get("role") == "user" else "cheppu", str(t.get("indic_text") or t.get("en_text") or ""))
                                            for t in (transcript if isinstance(transcript, list) else []) if isinstance(t, dict)])
