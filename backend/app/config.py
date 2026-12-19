import json
import os
import time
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
                os.environ.setdefault(k.strip().upper(), v.strip().strip('"').strip("'"))


_load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "") or "claude-sonnet-5-5"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# A single small model per task keeps prototype usage predictable on a free-tier project.
# Override these from the environment if AI Studio shows different limits for the project.
GEMINI_MODELS = [os.getenv("GEMINI_TEXT_MODEL", "gemini-3.5-flash-lite")]
GEMINI_DRAFT_MODELS = [os.getenv("GEMINI_DRAFT_MODEL", "gemini-3.8-flash")]
GEMINI_TTS_MODELS = [os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts")]
GEMINI_STT_MODELS = [os.getenv("GEMINI_STT_MODEL", "gemini-3.5-flash-lite")]
GEMINI_DRAFT_THINKING = os.getenv("GEMINI_DRAFT_THINKING", "LOW")  # MINIMAL | LOW | MEDIUM | HIGH; empty = model default
LIVE_SILENCE_MS = int(os.getenv("LIVE_SILENCE_MS", "900"))  # pause that ends a turn in Gemini Live (was 1200)
TTS_PARALLEL = os.getenv("TTS_PARALLEL", "true").strip().lower() in ("1", "true", "yes")
GEMINI_VOICE = "Kore"
LIVE_MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live")
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
SARVAM_STT_MODEL = os.getenv("SARVAM_STT_MODEL", "saaras:v4")
SARVAM_TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
SARVAM_SPEAKER = os.getenv("SARVAM_SPEAKER", "kavitha")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_TEXT_MODEL = os.getenv("OPENAI_TEXT_MODEL", "gpt-4o-mini")
OPENAI_STT_MODEL = os.getenv("OPENAI_STT_MODEL", "gpt-4o-mini-transcribe")
OPENAI_TTS_MODEL = os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
SARVAM_TEXT_MODEL = os.getenv("SARVAM_TEXT_MODEL", "sarvam-105b")
SPEECH_TIMEOUT = 8  # move to another provider instead of repeating a slow request
# Seconds before a silent provider gets a backup started beside it (http.first_good). About three times its normal answer time.
PATIENCE = {"text": 1.5, "draft": 6, "stt": 1.5, "tts": 3}
# Live video officer (LemonSlice renders her, LiveKit carries the video). Any empty = keep the SVG avatar.
LEMONSLICE_API_KEY = os.getenv("LEMONSLICE_API_KEY", "")
LEMONSLICE_AGENT_ID = os.getenv("LEMONSLICE_AGENT_ID", "")
LEMONSLICE_IMAGE_URL = os.getenv("LEMONSLICE_IMAGE_URL", "")
LEMONSLICE_MODEL = os.getenv("LEMONSLICE_MODEL", "")
_mock = os.getenv("MOCK_MODE", "").strip().lower()


def refresh() -> None:
    """Recompute the provider switches from the keys; called again when the admin changes keys."""
    global SPEECH_PROVIDER, LLM_PROVIDER, MOCK_MODE, USE_LLM, USE_SARVAM
    # Missing keys are skipped; failures are cooled down independently per capability.
    SPEECH_PROVIDER = next((p for p, key in (("sarvam", SARVAM_API_KEY), ("gemini", GEMINI_API_KEY), ("openai", OPENAI_API_KEY)) if key), "")
    LLM_PROVIDER = next((p for p, key in (("gemini", GEMINI_API_KEY), ("openai", OPENAI_API_KEY), ("sarvam", SARVAM_API_KEY), ("anthropic", ANTHROPIC_API_KEY)) if key), "")
    # Empty MOCK_MODE: mock when keys are missing.
    MOCK_MODE = _mock in ("1", "true", "yes") or (_mock == "" and not (LLM_PROVIDER and SPEECH_PROVIDER))
    USE_LLM = bool(LLM_PROVIDER) and not MOCK_MODE
    USE_SARVAM = bool(SPEECH_PROVIDER) and not MOCK_MODE  # legacy name for server-side speech


refresh()


def speech_order() -> list[str]:
    """Configured speech providers; each caller skips providers cooling down for its capability."""
    if not USE_SARVAM:
        return []
    order = []
    if SARVAM_API_KEY:
        order.append("sarvam")
    if GEMINI_API_KEY:
        order.append("gemini")
    if OPENAI_API_KEY:
        order.append("openai")
    return order


# Per capability: a failed voice model must not disable understanding or transcription.
provider_cooldowns: dict[tuple[str, str], float] = {}


def provider_ready(task: str, provider: str) -> bool:
    return time.monotonic() >= provider_cooldowns.get((task, provider), 0)


def provider_failed(task: str, provider: str, error: Exception) -> None:
    status = getattr(getattr(error, "response", None), "status_code", 0)
    provider_cooldowns[task, provider] = time.monotonic() + (300 if status in (401, 402, 403, 429) else 60)


def text_order() -> list[str]:
    if not USE_LLM:
        return []
    # Sarvam answers fastest but mixed up "new pension" and "stopped pension" in app.tests.bot_score, so it is the last of the three.
    return [p for p, key in (("gemini", GEMINI_API_KEY), ("openai", OPENAI_API_KEY),
                             ("sarvam", SARVAM_API_KEY), ("anthropic", ANTHROPIC_API_KEY))
            if key and provider_ready("text", p)]


def speech_available() -> bool:
    return any(provider_ready("stt", p) for p in speech_order())


# Neon Postgres for sessions, submissions and RAG chunks; empty = local SQLite and no RAG.
DATABASE_URL = os.getenv("DATABASE_URL", "")
DATA_KEY = os.getenv("DATA_KEY", "").strip()  # Fernet key: encrypts citizens' answers, letters and conversations at rest (services/seal.py)
GEMINI_EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
# Meta WhatsApp Cloud API. The template needs a DOCUMENT header and one body variable (the request title).
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_ID = os.getenv("WHATSAPP_PHONE_ID", "")
WHATSAPP_TEMPLATE = os.getenv("WHATSAPP_TEMPLATE", "cheppu_letter")
WHATSAPP_TEMPLATE_LANG = os.getenv("WHATSAPP_TEMPLATE_LANG", "en")
WHATSAPP_OFFICE_TO = os.getenv("WHATSAPP_OFFICE_TO", "")  # optional office number that gets a copy
GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v23.0")
# Self-hosted Evolution API: WhatsApp chat channel and letter delivery. Empty URL or key = off.
EVOLUTION_API_URL = os.getenv("EVOLUTION_API_URL", "")
EVOLUTION_API_KEY = os.getenv("EVOLUTION_API_KEY", "")
EVOLUTION_INSTANCE = os.getenv("EVOLUTION_INSTANCE", "") or "cheppu"
WHATSAPP_WEBHOOK_URL = os.getenv("WHATSAPP_WEBHOOK_URL", "")  # public URL Evolution posts to: <backend>/api/whatsapp/webhook
WHATSAPP_WEBHOOK_SECRET = os.getenv("WHATSAPP_WEBHOOK_SECRET", "")  # Evolution sends it as x-cheppu-webhook-secret
# Neon Auth (Managed Better Auth) base URL; admin JWTs are verified against its JWKS.
NEON_AUTH_URL = os.getenv("NEON_AUTH_URL", "").rstrip("/")
# Comma-separated emails allowed into /admin (must also be verified in Neon Auth).
ADMIN_EMAILS = {e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}
# Super admin: created in Neon Auth at startup (recreated if deleted) and always an admin.
SUPER_ADMIN_EMAIL = os.getenv("SUPER_ADMIN_EMAIL", "").strip().lower()
SUPER_ADMIN_PASSWORD = os.getenv("SUPER_ADMIN_PASSWORD", "")
if SUPER_ADMIN_EMAIL:
    ADMIN_EMAILS.add(SUPER_ADMIN_EMAIL)
# Demo sign-in, printed on the /admin page for anyone to use, so the account is read-only (see auth.require_admin).
DEMO_ADMIN_EMAIL = os.getenv("DEMO_ADMIN_EMAIL", "").strip().lower()
DEMO_ADMIN_PASSWORD = os.getenv("DEMO_ADMIN_PASSWORD", "")
if DEMO_ADMIN_EMAIL in ADMIN_EMAILS:  # never publish a real admin's password
    DEMO_ADMIN_EMAIL = ""
# Shared secret the Sarvam phone agent sends as X-Agent-Token.
AGENT_TOKEN = os.getenv("AGENT_TOKEN", "")
# Identity verification gate between the confirmed summary and the letter (see services/verify.py).
# Tests turn it off except in test_verify.py; production keeps it on.
VERIFY_DOCS = os.getenv("VERIFY_DOCS", "true").strip().lower() in ("1", "true", "yes")
PHONE_TOOL_TIMEOUT = float(os.getenv("PHONE_TOOL_TIMEOUT", "8"))  # seconds a phone tool may take before the agent gets a fallback line
# Outbound call campaigns (Sarvam Instant Outbound API). Any empty = campaigns can be built but no call is placed.
SARVAM_AGENT_API_KEY = os.getenv("SARVAM_AGENT_API_KEY", "")  # workspace key for the agents API (not the speech key above)
SARVAM_ORG_ID = os.getenv("SARVAM_ORG_ID", "")
SARVAM_WORKSPACE_ID = os.getenv("SARVAM_WORKSPACE_ID", "")
SARVAM_OUTBOUND_APP_ID = os.getenv("SARVAM_OUTBOUND_APP_ID", "")  # the Sarvam agent that makes the calls
SARVAM_OUTBOUND_CONNECTION_ID = os.getenv("SARVAM_OUTBOUND_CONNECTION_ID", "")  # telephony connection it dials through
SARVAM_OUTBOUND_FROM = os.getenv("SARVAM_OUTBOUND_FROM", "")  # caller-id number, e.g. +917965863004
SARVAM_MAX_CONCURRENT = max(1, min(4, int(os.getenv("SARVAM_MAX_CONCURRENT", "") or 2)))  # simultaneous calls, capped at 4
VOICE_CALL_TO_OVERRIDE = os.getenv("VOICE_CALL_TO_OVERRIDE", "")  # test mode: every call goes to this one number
APP_URL = os.getenv("APP_URL", "").rstrip("/")  # public base URL; Sarvam posts each call result to <APP_URL>/api/campaigns/webhook/<token>
# Optional spoken text for callers who ask for a person, e.g. "040 1234 5678, Monday to Friday 10 to 5". Empty = promise a callback.
OFFICE_HELPLINE = os.getenv("OFFICE_HELPLINE", "")
PUBLIC_SUPPORT_PHONE = os.getenv("PUBLIC_SUPPORT_PHONE", "+917965863004").strip()
PUBLIC_SUPPORT_HOURS = os.getenv("PUBLIC_SUPPORT_HOURS", "").strip()
LIVE_AGENT_NUMBER = os.getenv("LIVE_AGENT_NUMBER", "").strip()  # a person the phone agent transfers the call to; empty = only the help line is read out
# LiveKit Cloud project (wss://<project>.livekit.cloud) for the desk's talking avatar. Empty = avatar off.
LIVEKIT_URL = os.getenv("LIVEKIT_URL", "")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "")
LIVEKIT_VOICE_ENABLED = os.getenv("LIVEKIT_VOICE_ENABLED", "false").lower() in ("true", "1", "yes")
LIVEKIT_VOICE_AGENT = os.getenv("LIVEKIT_VOICE_AGENT", "cheppu-citizen-voice")
LIVEKIT_VOICE_HEALTH_URL = os.getenv("LIVEKIT_VOICE_HEALTH_URL", "http://voice-agent:8081/")
# Give short pauses room without delaying every reply excessively. Gemini owns turn detection.
LIVEKIT_VOICE_SILENCE_MS = max(500, min(3000, int(os.getenv("LIVEKIT_VOICE_SILENCE_MS", "1100"))))
DESK_AGENT_NAME = "cheppu-desk"

DB_PATH = Path(os.getenv("DB_PATH", str(APP_DIR.parent / "cheppu.db")))
PDF_DIR = Path(os.getenv("PDF_DIR", str(APP_DIR.parent / "letters")))
# One folder per service: service.json (fields, office, documents), text.json (every language), eligibility.json (rules,
# optional) and forms/*.pdf (official blank forms, indexed by the form agent).
SERVICES_DIR = APP_DIR / "data" / "services"
FORMS_DIR = Path(os.getenv("FORMS_DIR", "") or SERVICES_DIR)
FORMS_AUTOSCAN = os.getenv("FORMS_AUTOSCAN", "true").strip().lower() in ("1", "true", "yes")

REQUEST_TYPES: dict = dict(sorted(((p.parent.name, json.loads(p.read_text(encoding="utf-8"))) for p in SERVICES_DIR.glob("*/service.json")),
                                  key=lambda kv: kv[1]["order"]))
VILLAGES: list = json.loads((APP_DIR / "data" / "villages.json").read_text(encoding="utf-8"))


def offered() -> dict:
    """Services a citizen picks from. An official PDF form that belongs to a service is reached through that service."""
    return {k: v for k, v in REQUEST_TYPES.items() if not v.get("service")}


def field_def(rtype: str, key: str) -> dict:
    return next(f for f in REQUEST_TYPES[rtype]["fields"] if f["key"] == key)
