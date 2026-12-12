"""WhatsApp through a self-hosted Evolution API (a linked WhatsApp Web session, no Meta templates or 24h window).

Unofficial: the linked number can be banned for bulk messaging, so this suits pilots. Raises httpx errors on failure.
"""
import base64
from dataclasses import dataclass
from pathlib import Path

import httpx

from app import config
from app.services import whatsapp_history

SECRET_HEADER = "x-cheppu-webhook-secret"
_WRAPPERS = ("ephemeralMessage", "viewOnceMessage", "viewOnceMessageV2", "documentWithCaptionMessage")


def enabled() -> bool:
    return bool(config.EVOLUTION_API_URL and config.EVOLUTION_API_KEY)


def _call(method: str, path: str, body: dict | None = None, timeout: int = 30) -> httpx.Response:
    return httpx.request(method, config.EVOLUTION_API_URL.rstrip("/") + path, headers={"apikey": config.EVOLUTION_API_KEY}, json=body, timeout=timeout)


def _ok(r: httpx.Response) -> dict:
    r.raise_for_status()
    return r.json() or {}


def state() -> str:
    """open | connecting | close | missing (instance not created yet)."""
    r = _call("GET", f"/instance/connectionState/{config.EVOLUTION_INSTANCE}")
    if r.status_code == 404:
        return "missing"
    return (_ok(r).get("instance") or {}).get("state") or "close"


def _webhook() -> dict:
    return {"enabled": True, "url": config.WHATSAPP_WEBHOOK_URL, "byEvents": False, "base64": False,
            "headers": {SECRET_HEADER: config.WHATSAPP_WEBHOOK_SECRET}, "events": ["MESSAGES_UPSERT", "CONNECTION_UPDATE"]}


def qr() -> dict:
    body = _ok(_call("GET", f"/instance/connect/{config.EVOLUTION_INSTANCE}"))
    return {"qr": body.get("base64"), "pairing_code": body.get("pairingCode")}


def link() -> dict:
    """Create the instance if needed, (re)register the webhook, and return the QR / pairing code while not linked."""
    name, st = config.EVOLUTION_INSTANCE, state()
    if st == "missing":
        _ok(_call("POST", "/instance/create", {"instanceName": name, "integration": "WHATSAPP-BAILEYS", "qrcode": True, "webhook": _webhook()}))
        st = state()
    else:
        _ok(_call("POST", f"/webhook/set/{name}", {"webhook": _webhook()}))
    if st == "open":
        return {"state": st, "qr": None, "pairing_code": None}
    code = qr()
    return {"state": state(), **code}


def logout() -> None:
    _ok(_call("DELETE", f"/instance/logout/{config.EVOLUTION_INSTANCE}"))


def _send(number: str, route: str, body: dict, summary: str, timeout: int = 30, log_history: bool = True) -> None:
    try:
        _ok(_call("POST", f"/message/{route}/{config.EVOLUTION_INSTANCE}", body, timeout=timeout))
    except Exception as exc:
        error = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else "timeout" if isinstance(exc, httpx.TimeoutException) else "delivery_failed"
        if log_history:
            whatsapp_history.record(number, "outbound", summary, "failed", error=error)
        raise
    if log_history:
        whatsapp_history.record(number, "outbound", summary, "sent")


def send_text(number: str, text: str, *, log_history: bool = True) -> None:
    _send(number, "sendText", {"number": whatsapp_history.normalize_phone(number), "text": text}, text, log_history=log_history)


def send_document(number: str, pdf: Path, filename: str, caption: str = "") -> None:
    _send(number, "sendMedia", {
        "number": whatsapp_history.normalize_phone(number), "mediatype": "document", "mimetype": "application/pdf",
        "media": base64.b64encode(pdf.read_bytes()).decode(), "fileName": filename, "caption": caption},
        f"[PDF document] {caption}", timeout=60)


def audio_bytes(key: dict) -> tuple[bytes, str]:
    """Download a voice note by message key (webhooks do not carry the media)."""
    body = _ok(_call("POST", f"/chat/getBase64FromMediaMessage/{config.EVOLUTION_INSTANCE}", {"message": {"key": key}, "convertToMp4": False}))
    return base64.b64decode(body.get("base64") or ""), str(body.get("mimetype") or "audio/ogg")


@dataclass
class Inbound:
    phone: str  # digits with country code
    text: str
    has_audio: bool
    key: dict
    message_id: str
    unsupported: bool = False
    name: str = ""


def parse_inbound(payload: dict) -> Inbound | None:
    """A citizen's 1:1 message from a webhook body; None for own sends, groups, other events and empty messages."""
    if str(payload.get("event")).lower().replace("_", ".") != "messages.upsert":
        return None
    if payload.get("instance") and payload["instance"] != config.EVOLUTION_INSTANCE:
        return None
    data = payload.get("data") or {}
    if not isinstance(data, dict):
        return None
    key = data.get("key") or {}
    if not isinstance(key, dict) or key.get("fromMe"):
        return None
    jid = str(key.get("remoteJid") or "")
    if jid.endswith("@lid"):  # WhatsApp's privacy id; the real number rides alongside
        jid = str(key.get("remoteJidAlt") or key.get("senderPn") or data.get("senderPn") or "")
    if not jid.endswith("@s.whatsapp.net"):  # groups, broadcasts, status
        return None
    phone = jid.split("@", 1)[0].split(":", 1)[0]
    if not phone.isdigit():
        return None
    msg = data.get("message") or {}
    if not isinstance(msg, dict):
        return None
    for _ in range(3):  # disappearing / view-once messages wrap the real one
        inner = next((msg[w].get("message") for w in _WRAPPERS if isinstance(msg.get(w), dict)), None)
        if not isinstance(inner, dict) or not inner:
            break
        msg = inner
    audio = "audioMessage" in msg
    extended = msg.get("extendedTextMessage")
    raw = msg.get("conversation") or (extended.get("text") if isinstance(extended, dict) else "")
    text = raw.strip() if isinstance(raw, str) and not audio else ""
    unsupported = any(kind in msg for kind in ("imageMessage", "videoMessage", "documentMessage", "stickerMessage", "locationMessage", "contactMessage", "contactsArrayMessage"))
    if not (audio or text or unsupported):
        return None
    name = data.get("pushName")
    return Inbound(phone, text, audio, key, str(key.get("id") or ""), unsupported, name[:120] if isinstance(name, str) else "")
