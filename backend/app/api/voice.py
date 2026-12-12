import logging

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app import config
from app.api.session import load_conv, respond, turn
from app.services import i18n, stt, tts
from app.services.privacy import redact

log = logging.getLogger("cheppu.voice")

router = APIRouter(prefix="/api/session")

MAX_AUDIO = 5 * 1024 * 1024

# The redesigned site's voice-on-forms page (voice.jsx) asks the server to speak its lines:
# POST /api/voice/speak {text, lang} -> {audio: base64 WAV}. When TTS is unavailable it
# gracefully falls back to the browser's own speech.
speak_router = APIRouter(prefix="/api/voice")


class SpeakIn(BaseModel):
    text: str
    lang: str = "en-IN"


@speak_router.post("/speak")
def speak_line(body: SpeakIn):
    if not body.text.strip():
        raise HTTPException(400, "text is empty")
    audio = tts.speak(body.text, body.lang if body.lang in i18n.LANGS else i18n.DEFAULT)
    return {"audio": audio}


@router.post("/{sid}/audio")
def post_audio(sid: str, file: UploadFile = File(...), speak: str = Query(default="yes")):
    say = "later" if speak == "later" else True
    c = load_conv(sid)
    if not config.speech_available():
        raise HTTPException(400, "Speech-to-text is off (MOCK_MODE or no SARVAM_API_KEY). Use /text.")
    audio = file.file.read(MAX_AUDIO + 1)  # kept in memory only, never saved
    if len(audio) > MAX_AUDIO:
        raise HTTPException(413, "audio too long")
    try:
        transcript, _lang, age_band = stt.transcribe(audio, file.filename or "audio.webm", file.content_type or "audio/webm", question=c.last_reply, lang=c.lang)
        transcript = redact(transcript, keep_mobile=c.current_field == "mobile")
    except Exception as e:
        log.warning("STT failed: %s", e)
        # Keep every confirmed answer; repeat the same question. If Sarvam is out of credits, mock=true makes the browser listen.
        return respond(c, i18n.ui(c.lang, "not_heard") + " " + c.last_reply, c.last_choices, None, error=None if not config.speech_available() else "stt_failed", speak=say)
    finally:
        del audio
    # Detected language is ignored: the user's choice wins. The age guess is kept from the first clear utterance.
    return turn(c, transcript, "text", transcript=transcript, age_band=None if c.age_band else age_band, speak=say)


# ---- voice for ordinary forms: speak into any field, hear any text ----------

form_voice = APIRouter(prefix="/api/voice")


@form_voice.post("/listen")
def listen(file: UploadFile = File(...), lang: str = Form(i18n.DEFAULT), question: str = Form("", max_length=300), mobile: bool = Form(False)):
    """One spoken answer as text. The audio is never saved. 503: the browser's own speech recognition takes over."""
    if not config.speech_available():
        raise HTTPException(503, "speech is off")
    audio = file.file.read(MAX_AUDIO + 1)
    if len(audio) > MAX_AUDIO:
        raise HTTPException(413, "audio too long")
    try:
        text, _lang, _age = stt.transcribe(audio, file.filename or "audio.webm", file.content_type or "audio/webm", question=question,
                                           lang=lang if lang in i18n.LANGS else i18n.DEFAULT)
    except Exception as e:
        log.warning("STT failed: %s", e)
        raise HTTPException(503, "could not hear that") from e
    return {"text": redact(text, keep_mobile=mobile)}


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=900)
    lang: str = i18n.DEFAULT


@form_voice.post("/speak")
def speak(body: SpeakIn):
    """The text as base64 WAV; audio null means the browser speaks."""
    return {"audio": tts.speak(body.text, body.lang if body.lang in i18n.LANGS else i18n.DEFAULT)}
