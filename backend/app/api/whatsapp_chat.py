"""WhatsApp chat channel through the self-hosted Evolution API: citizens text or send voice notes, the same engine answers."""
import logging
import re
import secrets
from collections import OrderedDict

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from pydantic import BaseModel

from app import config
from app.api.session import load_conv, turn
from app.graph.classifier import classify_rules
from app.graph.planner import detect_command
from app.graph.state import Conv
from app.services import auth, evolution, i18n, intents, stt, store, whatsapp, whatsapp_history
from app.services.privacy import redact

log = logging.getLogger("cheppu.whatsapp")
router = APIRouter(prefix="/api/whatsapp")
RESTART = {"restart", "new", "కొత్త"}
HELP = {"help", "menu", "సహాయం", "मदद"}
HELLO = {"hi", "hello", "hey", "start", "namaste", "namaskaram", "నమస్తే", "నమస్కారం", "హలో", "नमस्ते", "नमस्कार", "हेलो", "हैलो"}
DEFAULT_LANG = "en-IN"  # on WhatsApp; the kiosk and the website have their own default
LANGUAGE = {"language", "languages", "lang", "change language", "భాష", "భాష మార్చు", "భాష మార్చండి", "भाषा", "भाषा बदलो", "भाषा बदलें", "மொழி", "ಭಾಷೆ", "ഭാഷ", "ભાષા", "ভাষা", "ଭାଷା", "ਭਾਸ਼ਾ"}
LANGUAGE_HINT = "🌐 *language*: తెలుగు · हिन्दी · English"
_LANG_FILLER = set("in to into lo me mein language lang change speak talk reply write type please pls switch i want need can you the my use "
                   "లో భాష భాషలో మార్చు మార్చండి మాట్లాడండి మాట్లాడు చెప్పండి రాయండి కావాలి నాకు में भाषा बोलो बोलिए बात लिखो लिखें करो करें चाहिए मुझे बदलो बदलें".split())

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


def _asked_lang(text: str) -> str | None:
    """"Telugu", "change to Telugu please", "తెలుగులో చెప్పండి": the language they ask for. None when the message says anything more."""
    words = re.findall(r"[^\s,.!?।]+", text.lower())
    code = i18n.lang_from_answer(text) if 0 < len(words) <= 8 else None
    return code if code and all(w in _LANG_FILLER or i18n.lang_from_answer(w) == code for w in words) else None


def _lang_for(c: Conv | None, text: str) -> tuple[str, bool]:
    """The language to answer in, and whether the person chose it. English until they ask for another one or write in its script;
    in the middle of a form a name written in another script changes nothing."""
    script = i18n.detect(text, c.lang if c else None) if i18n.script_langs(text) else None
    if c and (c.step not in ("GREET", "DESCRIBE", "DONE") or not script):
        if c.lang_chosen or not re.search(r"[A-Za-z]", text):
            return c.lang, c.lang_chosen
    return (script, True) if script else (DEFAULT_LANG, False)


def _new_conv(sid: str, phone: str, lang: str, chosen: bool) -> dict:
    """A fresh chat. The greeting reminds a known number of the service it could not finish last time."""
    c = Conv(id=sid, lang=lang, lang_chosen=chosen, channel="whatsapp")
    digits = phone[-10:]
    if len(digits) == 10:
        c.candidates["mobile"] = c.own_mobile = digits
    out = turn(c, "", "start", speak=False)
    if (last := intents.last_open(c.own_mobile)) and last["request_type"] in config.offered():
        out["reply"] += "\n\n" + i18n.ui(lang, "wa_asked_before", title=i18n.rtype(lang, last["request_type"])["title"])
        if refused := intents.still_refused(last, lang):
            out["reply"] += " " + refused
    out["reply"] += "\n\n" + LANGUAGE_HINT
    return out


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
                lang = _lang_for(c, msg.text)[0]
                reply = i18n.ui(lang, "wa_recover")
                if c and c.last_reply:
                    reply += "\n\n" + c.last_reply
                evolution.send_text("+" + msg.phone, whatsapp.chat_message(reply, c.last_choices if c else [], lang))
            except Exception as delivery_error:
                log.warning("whatsapp recovery delivery failed for %s: %s", sid, type(delivery_error).__name__)


def _handle(msg: evolution.Inbound, sid: str, event_id: str | None = None) -> None:
    c = load_conv(sid) if store.load(sid) else None
    text = msg.text
    team = (store.whatsapp_contact(sid[3:]) or {}).get("mode") == "team"
    if msg.has_audio:
        try:
            audio, mime = evolution.audio_bytes(msg.key)
            text = stt.transcribe(audio, "voice.ogg", mime, lang=c.lang if c and c.lang_chosen else None)[0]
        except Exception as e:
            log.warning("whatsapp voice note failed for %s: %s", sid, type(e).__name__)
        if not text:
            whatsapp_history.update(event_id, "failed", "processing_failed")
            if not team:
                evolution.send_text("+" + msg.phone, whatsapp.chat_message(i18n.ui(c.lang if c else DEFAULT_LANG, "wa_voice_failed"), lang=c.lang if c else DEFAULT_LANG))
            return
        whatsapp_history.update(event_id, "received", text=text)
    asked = _asked_lang(text) if not (c and c.step == "LETTER_LANG") else None
    lang, chosen = (asked, True) if asked else _lang_for(c, text)
    if team and detect_command(text, lang) != "delete":
        return

    def send(reply: str, choices: list | None = None) -> None:
        evolution.send_text("+" + msg.phone, whatsapp.chat_message(reply, choices or [], lang))

    word = text.strip().lower().strip(" .!?*।")
    if c and (c.lang, c.lang_chosen) != (lang, chosen) and not asked:
        c.lang, c.lang_chosen = lang, chosen
    if msg.unsupported or word in HELP:
        reply = i18n.ui(lang, "wa_attachment" if msg.unsupported else "wa_help")
        if c and c.last_reply:
            reply += "\n\n" + c.last_reply
        send(reply, c.last_choices if c else [])
        return
    if word in LANGUAGE:
        send(i18n.ui(lang, "wa_language_ask") + "\n\n" + "\n".join(f"{i18n.name(x)} ({i18n.pack(x)['name_en']})" if x != "en-IN" else "English" for x in i18n.LANGS))
        return
    idle = c is None or c.step in ("GREET", "DESCRIBE", "DONE")
    if word in RESTART or (idle and (asked or word in HELLO)):  # a greeting, not "new" or "hello" as an answer
        out = _new_conv(sid, msg.phone, lang, chosen)
        send(out["reply"], out["choices"])
        return
    if asked:  # in the middle of a form: the same question again, in that language
        c.lang_chosen = True
        out = turn(c, "", "lang", lang=asked, speak=False)
        send(out["reply"], out["choices"])
        return
    if c and c.step == "DONE" and text not in [x["value"] for x in c.last_choices] and classify_rules(text).types:
        c = None  # the last letter is finished and this is a new need
    if c is None:
        _new_conv(sid, msg.phone, lang, chosen)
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
