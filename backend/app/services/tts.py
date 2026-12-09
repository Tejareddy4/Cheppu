"""Text-to-speech: Gemini TTS (default) or Sarvam bulbul. Returns base64 WAV, or None so the browser speaks instead."""
import base64
import io
import logging
import re
import wave

import httpx

from app import config

log = logging.getLogger("cheppu.tts")
URL = "https://api.sarvam.ai/text-to-speech"
_MAX = 1500  # Sarvam allows 2500 chars; keep chunks short for latency


def _chunks(text: str) -> list[str]:
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.?!।])\s+", text):
        if len(cur) + len(sent) + 1 > _MAX and cur:
            parts.append(cur)
            cur = ""
        cur = f"{cur} {sent}".strip()
    return parts + ([cur] if cur else [])


def _one(text: str, lang: str) -> bytes:
    for attempt in range(2):  # retry once
        try:
            r = httpx.post(
                URL,
                headers={"api-subscription-key": config.SARVAM_API_KEY},
                json={
                    "text": text,
                    "language_code": lang,
                    "model": config.SARVAM_TTS_MODEL,
                    "speaker": config.SARVAM_SPEAKER,
                    "pace": 0.95,
                    "speech_sample_rate": 22050,
                    "output_audio_codec": "wav",
                },
                timeout=30,
            )
            if r.status_code in (401, 402, 403):
                config.sarvam_failed(r.status_code)
                raise RuntimeError(f"Sarvam TTS {r.status_code}: {r.text[:200]}")
            r.raise_for_status()
            return base64.b64decode(r.json()["audios"][0])
        except Exception:
            if attempt or not config.sarvam_ok:
                raise
    raise RuntimeError("unreachable")


def _join_wavs(wavs: list[bytes]) -> bytes:
    if len(wavs) == 1:
        return wavs[0]
    out = io.BytesIO()
    with wave.open(io.BytesIO(wavs[0])) as first:
        params = first.getparams()
    with wave.open(out, "wb") as w:
        w.setparams(params)
        for b in wavs:
            with wave.open(io.BytesIO(b)) as r:
                w.writeframes(r.readframes(r.getnframes()))
    return out.getvalue()


def _gemini_one(text: str) -> bytes:
    """Gemini TTS returns raw 16-bit mono PCM (24 kHz); wrap it as WAV."""
    from app.services.llm import gemini_generate

    parts = gemini_generate(config.GEMINI_TTS_MODELS, {
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": config.GEMINI_VOICE}}},
        },
    }, timeout=40)
    inline = next(p["inlineData"] for p in parts if "inlineData" in p)
    m = re.search(r"rate=(\d+)", inline.get("mimeType", ""))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(m.group(1)) if m else 24000)
        w.writeframes(base64.b64decode(inline["data"]))
    return out.getvalue()


_cache: dict[tuple[str, str], str] = {}  # ponytail: in-memory per process; fine for one container


def speak(text: str, lang: str = "te-IN") -> str | None:
    if not config.speech_available() or not text.strip():
        return None
    if (text, lang) in _cache:
        return _cache[(text, lang)]
    try:
        one = _gemini_one if config.SPEECH_PROVIDER == "gemini" else (lambda chunk: _one(chunk, lang))
        audio = base64.b64encode(_join_wavs([one(c) for c in _chunks(text)])).decode()
        if len(_cache) > 300:
            _cache.clear()
        _cache[(text, lang)] = audio
        return audio
    except Exception as e:
        from app.services.llm import GeminiQuotaError
        if isinstance(e, GeminiQuotaError) and config.SPEECH_PROVIDER == "gemini":
            config.gemini_speech_exhausted()
        log.warning("TTS failed, browser will speak: %s", e)
        return None
