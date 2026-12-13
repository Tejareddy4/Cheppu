"""AI model settings the admin can change at runtime (models, API keys, prices) and the AI usage log.

Settings live in the `settings` table under "ai" and override .env values on startup and on save.
"""
import hashlib
import logging
import secrets
import threading
import time

from app import config
from app.services import store

log = logging.getLogger("cheppu.ai")

# job -> (config attribute, label, holds a fallback chain). A chain is tried in order when a model is busy.
JOBS = {
    "text": ("GEMINI_MODELS", "Understanding answers", True),
    "draft": ("GEMINI_DRAFT_MODELS", "Letters and reading PDF forms", True),
    "stt": ("GEMINI_STT_MODELS", "Speech to text", True),
    "tts": ("GEMINI_TTS_MODELS", "Text to speech", True),
    "live": ("LIVE_MODEL", "Live voice conversation", False),
    "embed": ("GEMINI_EMBED_MODEL", "Knowledge base search (768-dim embeddings)", False),
    "claude": ("ANTHROPIC_MODEL", "Claude (used when no Gemini key)", False),
    "voice": ("GEMINI_VOICE", "Gemini voice name", False),
    "sarvam_text": ("SARVAM_TEXT_MODEL", "Sarvam text fallback", False),
    "openai_text": ("OPENAI_TEXT_MODEL", "OpenAI text fallback", False),
    "openai_stt": ("OPENAI_STT_MODEL", "OpenAI transcription fallback", False),
    "openai_tts": ("OPENAI_TTS_MODEL", "OpenAI speech fallback", False),
}
KEYS = {
    "GEMINI_API_KEY": "Google Gemini",
    "ANTHROPIC_API_KEY": "Anthropic Claude",
    "SARVAM_API_KEY": "Sarvam (speech, used first)",
    "OPENAI_API_KEY": "OpenAI (text and speech fallback)",
}
_ENV = {attr: getattr(config, attr) for attr, _, _ in JOBS.values()} | {k: getattr(config, k) for k in KEYS}


def _saved() -> dict:
    return store.get_setting("ai", {}) or {}


def apply(s: dict | None = None) -> None:
    """Put saved overrides (or .env defaults) into config. Callers read config.X at call time, so this takes effect at once."""
    s = _saved() if s is None else s
    for job, (attr, _, chain) in JOBS.items():
        v = (s.get("models") or {}).get(job) or _ENV[attr]
        setattr(config, attr, ([m.strip() for m in v.split(",") if m.strip()] if isinstance(v, str) else list(v)) if chain else v)
    for k in KEYS:
        setattr(config, k, (s.get("keys") or {}).get(k) or _ENV[k])
    config.refresh()
    config.provider_cooldowns.clear()
    from app.services import llm
    llm._cool.clear()
    llm._client = None


def load() -> None:
    try:
        apply()
    except Exception as e:  # DB down: keep .env values
        log.warning("could not load AI settings: %s", e)


def _mask(v: str) -> str:
    return f"…{v[-4:]}" if len(v) > 8 else ("set" if v else "")


def view() -> dict:
    s = _saved()
    models = {job: {"label": label, "chain": chain, "value": ", ".join(v) if isinstance(v := getattr(config, attr), list) else v,
                    "default": ", ".join(d) if isinstance(d := _ENV[attr], list) else d, "custom": bool((s.get("models") or {}).get(job))}
              for job, (attr, label, chain) in JOBS.items()}
    keys = {k: {"label": label, "masked": _mask(getattr(config, k)),
                "source": "admin" if (s.get("keys") or {}).get(k) else ("env" if _ENV[k] else "")} for k, label in KEYS.items()}
    return {"models": models, "keys": keys, "prices": s.get("prices") or {},
            "status": {"llm": config.LLM_PROVIDER or "none", "speech": config.SPEECH_PROVIDER or "browser", "mock": config.MOCK_MODE,
                       "text_ready": config.text_order(),
                       "stt_ready": [p for p in config.speech_order() if config.provider_ready("stt", p)],
                       "tts_ready": [p for p in config.speech_order() if config.provider_ready("tts", p)]},
            "kb_key": bool(s.get("kb_key_hash"))}


def update(models: dict, keys: dict, prices: dict) -> None:
    """models: job -> value ("" = back to .env). keys: name -> new value ("" = keep, None = remove the admin override)."""
    s = _saved()
    s["models"] = {j: str(v).strip() for j, v in {**(s.get("models") or {}), **models}.items() if j in JOBS and str(v or "").strip()}
    saved_keys = dict(s.get("keys") or {})
    for k, v in keys.items():
        if k not in KEYS:
            continue
        if v is None:
            saved_keys.pop(k, None)
        elif v.strip():
            saved_keys[k] = v.strip()
    s["keys"] = saved_keys
    s["prices"] = {m.strip(): {"in": float(p.get("in") or 0), "out": float(p.get("out") or 0)} for m, p in prices.items() if m.strip()}
    store.set_setting("ai", s)
    apply(s)


# ---- knowledge base API key ----------------------------------------------

def new_kb_key() -> str:
    key = "ckb_" + secrets.token_urlsafe(24)
    s = _saved()
    s["kb_key_hash"] = hashlib.sha256(key.encode()).hexdigest()
    store.set_setting("ai", s)
    return key  # shown once; only the hash is kept


def kb_key_ok(key: str | None) -> bool:
    if not key:
        return False
    h = _saved().get("kb_key_hash")
    return bool(h and secrets.compare_digest(hashlib.sha256(key.encode()).hexdigest(), h))


# ---- usage log ------------------------------------------------------------

def job_for(models) -> str:
    for job, (attr, _, _) in JOBS.items():
        if getattr(config, attr) is models:
            return job
    return "other"


def record(job: str, model: str, started: float, ok: bool, tokens_in: int = 0, tokens_out: int = 0) -> None:
    """Log one AI call without slowing the caller."""
    ms = int((time.monotonic() - started) * 1000)
    from app.services import quality
    quality.model_call(job, model, ms, ok)

    def write():
        try:
            store.log_ai(job, model, ms, ok, tokens_in, tokens_out)
        except Exception as e:
            log.debug("usage log failed: %s", e)

    threading.Thread(target=write, daemon=True).start()


def cost(model: str, tokens_in: int, tokens_out: int, prices: dict) -> float | None:
    p = prices.get(model)
    return (tokens_in * p["in"] + tokens_out * p["out"]) / 1e6 if p else None
