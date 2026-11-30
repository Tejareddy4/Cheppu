import json
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent.parent


def _load_dotenv() -> None:
    # ponytail: tiny .env reader; values already in the environment win.
    for p in (ROOT_DIR / ".env", APP_DIR.parent / ".env"):
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "") or "claude-sonnet-5-5"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# Newest stable first; on overload (503/429) or timeout the next one is tried.
GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash"]  # fast first: each voice turn waits on this
GEMINI_TTS_MODELS = ["gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts", "gemini-2.5-flash-preview-tts"]
# Fastest accurate batch STT in Tourism_bot benchmarks (1.67 s); 3.8-flash as backup.
GEMINI_STT_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
GEMINI_VOICE = "Kore"
LIVE_MODEL = "gemini-3.8-live"
# Speech in/out: Gemini when its key is set (user choice), else Sarvam.
SPEECH_PROVIDER = "gemini" if GEMINI_API_KEY else ("sarvam" if SARVAM_API_KEY else "")
# Gemini when its key is set, else Claude.
LLM_PROVIDER = "gemini" if GEMINI_API_KEY else ("anthropic" if ANTHROPIC_API_KEY else "")
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
SARVAM_STT_MODEL = os.getenv("SARVAM_STT_MODEL", "saaras:v4")
SARVAM_TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
SARVAM_SPEAKER = os.getenv("SARVAM_SPEAKER", "kavitha")

_mock = os.getenv("MOCK_MODE", "").strip().lower()
# Empty MOCK_MODE: mock when keys are missing.
MOCK_MODE = _mock in ("1", "true", "yes") or (_mock == "" and not (LLM_PROVIDER and SPEECH_PROVIDER))
USE_LLM = bool(LLM_PROVIDER) and not MOCK_MODE
USE_SARVAM = bool(SPEECH_PROVIDER) and not MOCK_MODE  # server-side speech (Gemini or Sarvam) is on
# Turned off at runtime when Sarvam says the key is out of credits or invalid; the browser takes over speech.
sarvam_ok = True


def sarvam_failed(status: int) -> None:
    global sarvam_ok
    if status in (401, 402, 403):
        sarvam_ok = False

DB_PATH = Path(os.getenv("DB_PATH", str(APP_DIR.parent / "cheppu.db")))
PDF_DIR = Path(os.getenv("PDF_DIR", str(APP_DIR.parent / "letters")))

REQUEST_TYPES: dict = json.loads((APP_DIR / "data" / "request_types.json").read_text(encoding="utf-8"))
VILLAGES: list = json.loads((APP_DIR / "data" / "villages.json").read_text(encoding="utf-8"))


def field_def(rtype: str, key: str) -> dict:
    return next(f for f in REQUEST_TYPES[rtype]["fields"] if f["key"] == key)
