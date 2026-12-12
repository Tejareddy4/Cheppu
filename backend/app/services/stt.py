"""Speech-to-text: Sarvam, Gemini, then OpenAI. Audio stays in memory and is never written to disk."""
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
    }, timeout=config.SPEECH_TIMEOUT)
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    m = re.search(r"\{.*\}", text, re.S)
    j = json.loads(m.group(0)) if m else {"transcript": text}
    code, age = j.get("language_code"), j.get("age_band")
    return (j.get("transcript") or "").strip(), code if code in LANGS else None, age if age in ("young", "adult", "senior") else None


def transcribe(audio: bytes, filename: str = "audio.webm", mime: str = "audio/webm", question: str = "", lang: str | None = None) -> tuple[str, str | None, str | None]:
    """Returns (transcript, detected language code, age band guess). question/lang bias recognition of short answers."""
    err: Exception = RuntimeError("no speech provider")
    for provider in config.speech_order():
        if not config.provider_ready("stt", provider):
            continue
        try:
            if provider == "sarvam":
                return _sarvam(audio, filename, mime)
            if provider == "openai":
                return _openai(audio, filename, mime, lang)
            return _gemini(audio, mime, question, lang)
        except Exception as e:
            config.provider_failed("stt", provider, e)
            err = e
    raise err


def _sarvam(audio: bytes, filename: str, mime: str) -> tuple[str, str | None, str | None]:
    """language_code=unknown lets Sarvam detect any of its 11 languages."""
    r = http.post(
        URL,
        headers={"api-subscription-key": config.SARVAM_API_KEY},
        files={"file": (filename, audio, mime)},
        data={"model": config.SARVAM_STT_MODEL, "language_code": "unknown", "mode": "transcribe"},
        timeout=config.SPEECH_TIMEOUT,
    )
    r.raise_for_status()
    j = r.json()
    return j["transcript"].strip(), j.get("language_code"), None


def _openai(audio: bytes, filename: str, mime: str, lang: str | None) -> tuple[str, str | None, None]:
    r = http.post("https://api.openai.com/v1/audio/transcriptions",
                  headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                  files={"file": (filename, audio, mime)},
                  data={"model": config.OPENAI_STT_MODEL, **({"language": lang.split("-")[0]} if lang else {})},
                  timeout=config.SPEECH_TIMEOUT)
    r.raise_for_status()
    return r.json()["text"].strip(), lang, None
