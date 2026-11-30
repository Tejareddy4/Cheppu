from fastapi import APIRouter, File, HTTPException, UploadFile

from app import config
from app.api.session import load_conv, respond, turn
from app.services import i18n, stt
from app.services.privacy import redact

router = APIRouter(prefix="/api/session")

MAX_AUDIO = 5 * 1024 * 1024


@router.post("/{sid}/audio")
def post_audio(sid: str, file: UploadFile = File(...)):
    c = load_conv(sid)
    if not config.USE_SARVAM:
        raise HTTPException(400, "Speech-to-text is off (MOCK_MODE or no SARVAM_API_KEY). Use /text.")
    audio = file.file.read(MAX_AUDIO + 1)  # kept in memory only, never saved
    if len(audio) > MAX_AUDIO:
        raise HTTPException(413, "audio too long")
    try:
        transcript, spoken_lang = stt.transcribe(audio, file.filename or "audio.webm", file.content_type or "audio/webm")
        transcript = redact(transcript)
    except Exception:
        # Keep every confirmed answer; repeat the same question.
        return respond(c, i18n.ui(c.lang, "network_error") + " " + c.last_reply, c.last_choices, None, error="stt_failed")
    finally:
        del audio
    return turn(c, transcript, "text", transcript=transcript, lang=spoken_lang)
