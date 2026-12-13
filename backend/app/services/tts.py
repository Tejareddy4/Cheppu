"""Text-to-speech: Sarvam, Gemini, then OpenAI. Returns base64 MP3 (WAV from Gemini), or None so the browser speaks instead."""
import base64
import io
import logging
import re
import wave


from app import config
from app.services import http

log = logging.getLogger("cheppu.tts")
URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_PACE = {"senior": 0.95, "young": 0.95}  # the default 0.95 that was working; never switched by age
GEMINI_STYLE = {"senior": "Say warmly and clearly: ", "young": "Say warmly and clearly: "}
_MAX = 1500  # Sarvam allows 2500 chars; keep chunks short for latency
_PAR_MAX = 220  # with TTS_PARALLEL: sentence groups this long are spoken side by side
_PAR_CHUNKS = 3  # at most this many calls at once per reply (free-tier rate limits)


def _chunks(text: str, size: int = _MAX) -> list[str]:
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.?!।])\s+", text):
        if len(cur) + len(sent) + 1 > size and cur:
            parts.append(cur)
            cur = ""
        cur = f"{cur} {sent}".strip()
    return parts + ([cur] if cur else [])


def _plan(text: str) -> list[str]:
    """Speech time grows with text length, so a long reply split into a few sentence groups and spoken in parallel
    comes back in about the time of its longest group. Short replies stay one call."""
    if not config.TTS_PARALLEL or len(text) <= _PAR_MAX:
        return _chunks(text)
    size = _PAR_MAX
    parts = _chunks(text, size)
    while len(parts) > _PAR_CHUNKS:  # never more than _PAR_CHUNKS calls: grow the groups instead
        size += 120
        parts = _chunks(text, size)
    return parts


def _synth_all(one, chunks: list[str]) -> list[bytes]:
    if len(chunks) == 1:
        return [one(chunks[0])]
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=len(chunks)) as ex:
        return list(ex.map(one, chunks))  # keeps order; the first error is raised here


def _one(text: str, lang: str, age_band: str | None = None) -> bytes:
    r = http.post(
        URL,
        headers={"api-subscription-key": config.SARVAM_API_KEY},
        json={
            "text": text,
            "language_code": lang,
            "model": config.SARVAM_TTS_MODEL,
            "speaker": config.SARVAM_SPEAKER,
            "pace": SARVAM_PACE.get(age_band or "", 0.95),
            "speech_sample_rate": 22050,
            "output_audio_codec": "mp3",  # well under half the size of WAV, for weak rural connections
        },
        timeout=config.SPEECH_TIMEOUT,
    )
    r.raise_for_status()
    return base64.b64decode(r.json()["audios"][0], validate=True)


def _openai_one(text: str) -> bytes:
    r = http.post("https://api.openai.com/v1/audio/speech",
                  headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                  json={"model": config.OPENAI_TTS_MODEL, "voice": "coral", "input": text,
                        "response_format": "mp3", "speed": 0.95}, timeout=config.SPEECH_TIMEOUT)
    r.raise_for_status()
    return r.content


def mime(audio: str | None) -> str | None:
    """The type of base64 audio from speak(): an MP3 starts with an ID3 tag or a frame sync."""
    return None if not audio else "audio/mpeg" if audio.startswith(("SUQz", "//")) else "audio/wav"


def _join(parts: list[bytes]) -> bytes:
    if len(parts) == 1:
        return parts[0]
    return _join_wavs(parts) if parts[0].startswith(b"RIFF") else b"".join(parts)  # MP3 frames play one after another


def _join_wavs(wavs: list[bytes]) -> bytes:
    out = io.BytesIO()
    with wave.open(io.BytesIO(wavs[0])) as first:
        params = first.getparams()
    with wave.open(out, "wb") as w:
        w.setparams(params)
        for b in wavs:
            with wave.open(io.BytesIO(b)) as r:
                w.writeframes(r.readframes(r.getnframes()))
    return out.getvalue()


def _gemini_one(text: str, age_band: str | None = None) -> bytes:
    """Gemini TTS returns raw 16-bit mono PCM (24 kHz); wrap it as WAV."""
    from app.services.llm import gemini_generate

    parts = gemini_generate(config.GEMINI_TTS_MODELS, {
        "contents": [{"role": "user", "parts": [{"text": GEMINI_STYLE.get(age_band or "", "") + text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": config.GEMINI_VOICE}}},
        },
    }, timeout=config.SPEECH_TIMEOUT)
    inline = next(p["inlineData"] for p in parts if "inlineData" in p)
    m = re.search(r"rate=(\d+)", inline.get("mimeType", ""))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(m.group(1)) if m else 24000)
        w.writeframes(base64.b64decode(inline["data"]))
    return out.getvalue()


_cache: dict[tuple, str] = {}  # ponytail: in-memory per process; fine for one container


def speak(text: str, lang: str = "te-IN", age_band: str | None = None) -> str | None:
    if not config.speech_order() or not text.strip():
        return None
    key = (text, lang, age_band)
    if key in _cache:
        return _cache[key]

    def say(provider: str) -> str:
        one = {"sarvam": lambda chunk: _one(chunk, lang, age_band),
               "gemini": lambda chunk: _gemini_one(chunk, age_band), "openai": _openai_one}[provider]
        return base64.b64encode(_join(_synth_all(one, _plan(text)))).decode()

    try:
        audio = http.first_good("tts", [p for p in config.speech_order() if config.provider_ready("tts", p)], say, config.PATIENCE["tts"])
    except Exception:
        return None  # browser speaks instead
    if len(_cache) > 300:
        _cache.clear()
    _cache[key] = audio
    return audio
