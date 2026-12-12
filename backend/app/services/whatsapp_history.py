"""Best-effort WhatsApp diagnostics: masked recipients, redacted text and safe error codes."""
import hashlib
import logging
import re
import threading
import uuid
from collections import defaultdict

from app.services import store
from app.services.privacy import redact

log = logging.getLogger("cheppu.whatsapp.history")
STATUSES = {"received", "pending", "sent", "failed"}
# shortcut: per-process locks suit the single web worker; use database advisory locks before adding workers.
locks = defaultdict(threading.RLock)
ERRORS = {"configuration", "unauthorized", "forbidden", "not_found", "rate_limited", "provider_unavailable", "timeout",
          "processing_failed", "delivery_failed", "unsupported", "operation_failed"}
_PHONE = re.compile(r"(?<!\d)(?:(?:\+|00)[1-9](?:[ \t().-]*\d){6,14}|(?:\+?91[\s-]*)?[6-9](?:[\s-]*\d){9})(?!\d)")
_SECRET = re.compile(
    r'''(?i)\b(?:bearer\s+\S+|(?:api[_ -]?key|token|secret|password)["']?\s*(?::|=|\bis\b)\s*'''
    r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;}]+))'''
)


def _error(value: str) -> str:
    return value if not value or value in ERRORS or re.fullmatch(r"HTTP [1-5]\d{2}", value) else "operation_failed"


def _body(text: str) -> str:
    body = _SECRET.sub("[credential removed]", text or "")
    body = re.sub(r"https?://\S+", "[link]", body)
    return redact(_PHONE.sub("[phone removed]", body))[:2000]


def normalize_phone(phone: str, international: bool = False) -> str:
    digits = re.sub(r"\D", "", phone or "")
    return "91" + digits if len(digits) == 10 and not international and not str(phone).startswith("+") else digits


def peer_key(phone: str, international: bool = False) -> str:
    digits = normalize_phone(phone, international)
    return hashlib.sha256(digits.encode()).hexdigest()[:24] if digits else ""


def record(phone: str, direction: str, text: str, status: str, error: str = "", message_id: str = "", name: str = "", international: bool = False) -> str | None:
    """Return the event id, or None if diagnostics are unavailable; never interrupt delivery."""
    try:
        if direction not in ("inbound", "outbound") or status not in STATUSES:
            return None
        digits = normalize_phone(phone, international)
        peer = peer_key(digits, international=True)
        if re.fullmatch(r"[1-9]\d{6,14}", digits):
            store.save_whatsapp_contact(peer, digits, _body(name)[:120])
        event_id = uuid.uuid4().hex
        message_key = hashlib.sha256(message_id.encode()).hexdigest() if message_id else ""
        store.add_whatsapp_activity(event_id, peer, digits[-4:], direction, _body(text), status, _error(error), message_key)
        return event_id
    except Exception as exc:
        log.warning("WhatsApp history unavailable: %s", type(exc).__name__)
        return None


def reply_id(peer: str, request_id: str) -> str:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"cheppu-whatsapp:{peer}:{request_id}").hex


def update(event_id: str | None, status: str, error: str = "", text: str | None = None) -> None:
    if not event_id or status not in STATUSES:
        return
    try:
        store.update_whatsapp_activity(event_id, status, _error(error), _body(text) if text is not None else None)
    except Exception as exc:
        log.warning("WhatsApp history update unavailable: %s", type(exc).__name__)
