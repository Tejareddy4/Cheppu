"""WhatsApp chat channel through the self-hosted Evolution API: citizens text or send voice notes, the same engine answers."""
import logging
import secrets
from collections import OrderedDict

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from pydantic import BaseModel

from app import config
from app.api.session import load_conv, turn
from app.graph.state import Conv
from app.graph.planner import detect_command
from app.services import auth, evolution, i18n, stt, store, whatsapp, whatsapp_history
from app.services.privacy import redact

log = logging.getLogger("cheppu.whatsapp")
router = APIRouter(prefix="/api/whatsapp")
RESTART = {"restart", "new", "కొత్త"}
HELP = {"help", "menu", "సహాయం", "मदद"}

# ponytail: in-memory per process (one container); a restart may replay one message. Persist ids if that ever matters.
_seen: OrderedDict[str, None] = OrderedDict()
_locks = whatsapp_history.locks


def _fresh(message_id: str) -> bool:
    if not message_id or message_id in _seen:
        return False
    _seen[message_id] = None
    if len(_seen) > 2000:
        _seen.popitem(last=False)
    return True


@router.post("/webhook")
async def webhook(request: Request, background: BackgroundTasks, x_cheppu_webhook_secret: str | None = Header(default=None)):
    """Evolution posts every event here. The shared secret is the auth; answer 200 at once, reply in the background."""
    if not config.WHATSAPP_WEBHOOK_SECRET:
        raise HTTPException(503, "WHATSAPP_WEBHOOK_SECRET is not configured")
    if not x_cheppu_webhook_secret or not secrets.compare_digest(x_cheppu_webhook_secret, config.WHATSAPP_WEBHOOK_SECRET):
        raise HTTPException(401, "bad webhook secret")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "expected a JSON body") from None
    if isinstance(payload, dict):
        batch = payload.get("data")
        for data in batch if isinstance(batch, list) else [batch]:
            msg = evolution.parse_inbound({**payload, "data": data})
            if msg and msg.message_id and _fresh(f"{msg.phone}:{msg.message_id}"):
                background.add_task(handle, msg)
    return {"ok": True}


def handle(msg: evolution.Inbound) -> None:
    sid = "wa_" + whatsapp_history.peer_key(msg.phone, international=True)
    with _locks[sid]:
        event_id = whatsapp_history.record(msg.phone, "inbound", msg.text or ("[Voice note]" if msg.has_audio else "[Attachment]"),
                                           "received", error="unsupported" if msg.unsupported else "", message_id=msg.message_id, name=msg.name, international=True)
        try:
            _handle(msg, sid, event_id)
        except Exception as e:  # never log the number or the text
            whatsapp_history.update(event_id, "failed", "processing_failed")
            log.warning("whatsapp turn failed for %s: %s", sid, type(e).__name__)
            try:
                if (store.whatsapp_contact(sid[3:]) or {}).get("mode") == "team":
                    return
                c = load_conv(sid) if store.load(sid) else None
                lang = c.lang if c else i18n.detect(msg.text) or i18n.DEFAULT
                reply = i18n.ui(lang, "wa_recover")
                if c and c.last_reply:
                    reply += "\n\n" + c.last_reply
                evolution.send_text("+" + msg.phone, whatsapp.chat_message(reply, c.last_choices if c else [], lang))
            except Exception as delivery_error:
                log.warning("whatsapp recovery delivery failed for %s: %s", sid, type(delivery_error).__name__)


def _handle(msg: evolution.Inbound, sid: str, event_id: str | None = None) -> None:
    c = load_conv(sid) if store.load(sid) else None
    text = msg.text
    lang = c.lang if c else i18n.detect(text) or i18n.DEFAULT
    team = (store.whatsapp_contact(sid[3:]) or {}).get("mode") == "team"
    if msg.has_audio:
        try:
            audio, mime = evolution.audio_bytes(msg.key)
            text = stt.transcribe(audio, "voice.ogg", mime, lang=c.lang if c else None)[0]
        except Exception as e:
            log.warning("whatsapp voice note failed for %s: %s", sid, type(e).__name__)
        if not text:
            whatsapp_history.update(event_id, "failed", "processing_failed")
            if not team:
                evolution.send_text("+" + msg.phone, whatsapp.chat_message(i18n.ui(lang, "not_heard") + "\n\n" + i18n.ui(lang, "wa_help"), lang=lang))
            return
        whatsapp_history.update(event_id, "received", text=text)
    if team and detect_command(text, lang) != "delete":
        return
    if msg.unsupported or text.strip().lower() in HELP:
        reply = i18n.ui(lang, "wa_attachment" if msg.unsupported else "wa_help")
        if c and c.last_reply:
            reply += "\n\n" + c.last_reply
        evolution.send_text("+" + msg.phone, whatsapp.chat_message(reply, c.last_choices if c else [], lang))
        return
    restart = text.strip().lower() in RESTART
    if restart:
        store.delete(sid)
        c = None
    if c is None:
        c = Conv(id=sid, lang=i18n.detect(text) or i18n.DEFAULT, channel="whatsapp")
        digits = msg.phone[-10:]
        if len(digits) == 10:
            c.candidates["mobile"] = c.own_mobile = digits
        out = turn(c, "", "start", speak=False)
        if restart:  # just the greeting, not "new" as an answer
            evolution.send_text("+" + msg.phone, whatsapp.chat_message(out["reply"], out["choices"], c.lang))
            return
        c = load_conv(sid)
    elif text.strip().isdigit() and 1 <= int(text) <= len(c.last_choices):  # "2" picks the 2nd listed choice
        text = c.last_choices[int(text) - 1]["value"]
    was_done = c.step == "DONE"
    out = turn(c, text, "text", transcript=redact(text, keep_mobile=c.current_field == "mobile"), speak=False)
    if out.get("deleted"):
        try:
            evolution.send_text("+" + msg.phone, whatsapp.chat_message(out["reply"], [], c.lang), log_history=False)
        except Exception as exc:  # A recovery message must not recreate the history just erased.
            log.warning("whatsapp deletion acknowledgement failed: %s", type(exc).__name__)
        return
    c = load_conv(sid)
    evolution.send_text("+" + msg.phone, whatsapp.chat_message(out["reply"], out["choices"], c.lang))
    pdf = config.PDF_DIR / f"{sid}.pdf"
    # submit() already sends the letter to the mobile typed in the form; only send here when that is another number.
    if out["letter_ready"] and not was_done and pdf.exists() and (c.fields.get("mobile") or "")[-10:] != msg.phone[-10:]:
        evolution.send_document("+" + msg.phone, pdf, "cheppu-letter.pdf", whatsapp.document_caption(i18n.rtype(c.lang, c.request_type)["title"], c.lang))


def _evo(fn, *a):
    if not evolution.enabled():
        raise HTTPException(503, "Enter the Evolution API address and key in /admin Settings first")
    try:
        return fn(*a)
    except httpx.HTTPStatusError as e:
        why = {401: "the API key is wrong", 403: "the API key is not allowed", 404: "the instance was not found"}.get(e.response.status_code, f"it answered {e.response.status_code}")
        raise HTTPException(502, f"Evolution API error: {why}") from e
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Evolution API error: {type(e).__name__}") from e


@router.get("/connection")
def connection(_: dict = Depends(auth.require_admin)):
    state = _evo(evolution.state)
    code = _evo(evolution.qr) if state == "connecting" else {"qr": None, "pairing_code": None}
    return {"state": state, "instance": config.EVOLUTION_INSTANCE, **code}


@router.post("/connection/link")
def link(_: dict = Depends(auth.require_admin)):
    """Create the instance if missing, register the webhook, return the QR (base64) or pairing code to link a phone."""
    if not (config.WHATSAPP_WEBHOOK_URL and config.WHATSAPP_WEBHOOK_SECRET):
        raise HTTPException(503, "Save the WhatsApp settings first: they set the webhook address")
    return _evo(evolution.link)


class TestIn(BaseModel):
    mobile: str


@router.post("/connection/test")
def test_message(body: TestIn, _: dict = Depends(auth.require_admin)):
    to = store.mobile10(body.mobile)
    if not to:
        raise HTTPException(400, "Enter a 10-digit mobile number")
    _evo(evolution.send_text, to, "Cheppu: WhatsApp is connected.")
    return {"sent": True}


@router.post("/connection/logout")
def logout(_: dict = Depends(auth.require_admin)):
    _evo(evolution.logout)
    return {"state": "close"}
