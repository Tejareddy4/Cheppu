"""Sarvam speech-to-text (saaras). Audio stays in memory and is never written to disk."""
import httpx

from app import config

URL = "https://api.sarvam.ai/speech-to-text"


def transcribe(audio: bytes, filename: str = "audio.webm", mime: str = "audio/webm") -> str:
    err: Exception | None = None
    for _ in range(2):  # retry once
        try:
            r = httpx.post(
                URL,
                headers={"api-subscription-key": config.SARVAM_API_KEY},
                files={"file": (filename, audio, mime)},
                data={"model": config.SARVAM_STT_MODEL, "language_code": "te-IN", "mode": "transcribe"},
                timeout=30,
            )
            r.raise_for_status()
            return (r.json().get("transcript") or "").strip()
        except Exception as e:
            err = e
    raise RuntimeError(f"STT failed: {err}")
