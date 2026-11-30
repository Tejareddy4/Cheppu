import logging

from fastapi import APIRouter, File, HTTPException, UploadFile

from app import config
from app.api.session import load_conv, respond, turn
from app.services import i18n, stt
from app.services.privacy import redact

log = logging.getLogger("cheppu.voice")

router = APIRouter(prefix="/api/session")

MAX_AUDIO = 5 * 1024 * 1024


@router.post("/{sid}/audio")
def post_audio(sid: str, file: UploadFile = File(...)):
    c = load_conv(sid)
    if not config.USE_SARVAM or not config.sarvam_ok:
        raise HTTPException(400, "Speech-to-text is off (MOCK_MODE or no SARVAM_API_KEY). Use /text.")
    audio = file.file.read(MAX_AUDIO + 1)  # kept in memory only, never saved
    if len(audio) > MAX_AUDIO:
        raise HTTPException(413, "audio too long")
    try:
        transcript, spoken_lang = stt.transcribe(audio, file.filename or "audio.webm", file.content_type or "audio/webm", question=c.last_reply, lang=c.lang)
        transcript = redact(transcript)
    except Exception as e:
        log.warning("STT failed: %s", e)
        # Keep every confirmed answer; repeat the same question. If Sarvam is out of credits, mock=true makes the browser listen.
        return respond(c, i18n.ui(c.lang, "network_error") + " " + c.last_reply, c.last_choices, None, error=None if not config.sarvam_ok else "stt_failed")
    finally:
        del audio
    return turn(c, transcript, "text", transcript=transcript)  # detected language is ignored: the user's choice wins
