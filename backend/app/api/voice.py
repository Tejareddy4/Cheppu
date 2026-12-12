import logging

from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from app import config
from app.api.session import load_conv, respond, turn
from app.services import i18n, stt
from app.services.privacy import redact
from app.services.llm import GeminiQuotaError

log = logging.getLogger("cheppu.voice")

router = APIRouter(prefix="/api/session")

MAX_AUDIO = 5 * 1024 * 1024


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
        if isinstance(e, GeminiQuotaError) and config.SPEECH_PROVIDER == "gemini":
            config.gemini_speech_exhausted()
        # Keep every confirmed answer; repeat the same question. If Sarvam is out of credits, mock=true makes the browser listen.
        return respond(c, i18n.ui(c.lang, "not_heard") + " " + c.last_reply, c.last_choices, None, error=None if not config.speech_available() else "stt_failed", speak=say)
    finally:
        del audio
    # Detected language is ignored: the user's choice wins. The age guess is kept from the first clear utterance.
    return turn(c, transcript, "text", transcript=transcript, age_band=None if c.age_band else age_band, speak=say)
