"""Sarvam speech-to-text (saaras). Audio stays in memory and is never written to disk."""
import httpx

from app import config

URL = "https://api.sarvam.ai/speech-to-text"


def transcribe(audio: bytes, filename: str = "audio.webm", mime: str = "audio/webm") -> tuple[str, str | None]:
    """Returns (transcript, detected language code). language_code=unknown lets Sarvam detect any of its 11 languages."""
    err: Exception | None = None
    for _ in range(2):  # retry once
        try:
            r = httpx.post(
                URL,
                headers={"api-subscription-key": config.SARVAM_API_KEY},
                files={"file": (filename, audio, mime)},
                data={"model": config.SARVAM_STT_MODEL, "language_code": "unknown", "mode": "transcribe"},
                timeout=30,
            )
            r.raise_for_status()
            j = r.json()
            return (j.get("transcript") or "").strip(), j.get("language_code")
        except Exception as e:
            err = e
    raise RuntimeError(f"STT failed: {err}")
