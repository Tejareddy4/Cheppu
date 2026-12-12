"""Speech-to-text: Gemini (default) or Sarvam saaras. Audio stays in memory and is never written to disk."""
import base64
import json
import re


from app import config
from app.services import http
from app.services.i18n import LANGS

URL = "https://api.sarvam.ai/speech-to-text"


_PROMPT = (
    "{context}Transcribe this speech exactly, word for word, in the script of the language spoken (Telugu in Telugu script, Hindi in "
    "Devanagari, etc.; keep English words as spoken). Do not translate or summarise. If there is no clear speech, return an "
    "empty transcript. Also give the main language as one of: " + ", ".join(LANGS)
    + '. Also guess the speaker\'s age band from the voice: young (18-35), adult (36-59) or senior (60+).'
    + ' Reply JSON: {"transcript": "...", "language_code": "te-IN", "age_band": "adult"}'
)


def _context(question: str, lang: str | None) -> str:
    from app.services import i18n

    if not question:
        return ""
    words = i18n.pack(lang)["words"]
    return (
        f"The speaker probably speaks {i18n.pack(lang)['name_en']} and is answering this question: \"{question}\". "
        f"Short answers are common: yes ({', '.join(words['yes'][:6])}), no ({', '.join(words['no'][:6])}), a person's name, "
        "a village or district name, a number, or a sentence about a problem. Prefer these readings when the audio is ambiguous. "
    )


def _gemini(audio: bytes, mime: str, question: str = "", lang: str | None = None) -> tuple[str, str | None, str | None]:
    from app.services.llm import gemini_generate

    mime = mime.split(";")[0].strip() or "audio/webm"  # browsers send "audio/webm;codecs=opus"
    parts = gemini_generate(config.GEMINI_STT_MODELS, {
        "contents": [{"role": "user", "parts": [
            {"inlineData": {"mimeType": mime, "data": base64.b64encode(audio).decode()}},
            {"text": _PROMPT.replace("{context}", _context(question, lang))},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }, timeout=15)
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    m = re.search(r"\{.*\}", text, re.S)
    j = json.loads(m.group(0)) if m else {"transcript": text}
    code, age = j.get("language_code"), j.get("age_band")
    return (j.get("transcript") or "").strip(), code if code in LANGS else None, age if age in ("young", "adult", "senior") else None


def transcribe(audio: bytes, filename: str = "audio.webm", mime: str = "audio/webm", question: str = "", lang: str | None = None) -> tuple[str, str | None, str | None]:
    """Returns (transcript, detected language code, age band guess). question/lang bias recognition of short answers."""
    from app.services.llm import GeminiQuotaError

    err: Exception = RuntimeError("no speech provider")
    for provider in config.speech_order():  # Sarvam first, Gemini if Sarvam fails
        try:
            if provider == "sarvam":
                return _sarvam(audio, filename, mime)
            return _gemini(audio, mime, question, lang)
        except Exception as e:
            if isinstance(e, GeminiQuotaError):
                config.gemini_speech_exhausted()
            err = e
    raise err


def _sarvam(audio: bytes, filename: str, mime: str) -> tuple[str, str | None, str | None]:
    """language_code=unknown lets Sarvam detect any of its 11 languages."""
    err: Exception | None = None
    for _ in range(2):  # retry once
        try:
            r = http.post(
                URL,
                headers={"api-subscription-key": config.SARVAM_API_KEY},
                files={"file": (filename, audio, mime)},
                data={"model": config.SARVAM_STT_MODEL, "language_code": "unknown", "mode": "transcribe"},
                timeout=30,
            )
            if r.status_code in (401, 402, 403):
                config.sarvam_failed(r.status_code)
                raise RuntimeError(f"Sarvam STT {r.status_code}: {r.text[:200]}")
            r.raise_for_status()
            j = r.json()
            return (j.get("transcript") or "").strip(), j.get("language_code"), None
        except Exception as e:
            err = e
            if not config.sarvam_ok:
                break
    raise RuntimeError(f"STT failed: {err}")
