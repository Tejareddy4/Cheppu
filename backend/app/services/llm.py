"""Try configured text providers in order; validate every response with the same Pydantic schema."""
import json
import logging
import re
import time
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app import config
from app.services import http

log = logging.getLogger("cheppu.llm")
T = TypeVar("T", bound=BaseModel)
_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=30, max_retries=0)
    return _client


_good: dict[str, str] = {}  # chain -> last model that answered; tried first next time
_cool: dict[str, float] = {}  # model -> time until which it is skipped (429: 10 min, 5xx/timeout: 1 min)


_no_think: set[str] = set()  # models that answered 400 to thinkingConfig


def _with_thinking(model: str, body: dict) -> dict:
    """Send the body as is, minus thinkingConfig for a model that refused it."""
    gc = body.get("generationConfig", {})
    if model not in _no_think or "thinkingConfig" not in gc:
        return body
    return {**body, "generationConfig": {k: v for k, v in gc.items() if k != "thinkingConfig"}}


def _post(model: str, body: dict, timeout: float):
    return http.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": config.GEMINI_API_KEY},
        json=body,
        timeout=timeout,
    )


class GeminiQuotaError(RuntimeError):
    """The project's current quota is exhausted; use the local fallback."""


def gemini_generate(models: list[str], body: dict, timeout: float = 8) -> list[dict]:
    """POST generateContent down a model chain; on overload (429/5xx) or timeout try the next. Returns the parts."""
    import httpx

    key = models[0]
    order = list(dict.fromkeys([m for m in [_good.get(key), *models] if m]))
    ready = [m for m in order if _cool.get(m, 0) < time.time()]
    if not ready:
        raise GeminiQuotaError("Gemini model cooling down")
    from app.services import ai

    job = ai.job_for(models)
    err: Exception | None = None
    for model in ready:
        t0 = time.monotonic()
        try:
            r = _post(model, _with_thinking(model, body), timeout)
            if r.status_code == 400 and model not in _no_think and "thinking" in r.text.lower() and "thinkingConfig" in body.get("generationConfig", {}):
                _no_think.add(model)  # this model rejects the thinking level: drop it and ask once more, no cooldown
                r = _post(model, _with_thinking(model, body), timeout)
            if r.status_code == 429:
                retry_after = r.headers.get("retry-after", "")
                try:
                    delay = min(max(float(retry_after), 60), 3600)
                except ValueError:
                    delay = 600
                _cool[model] = time.time() + delay
                ai.record(job, model, t0, False)
                raise GeminiQuotaError(f"{model} quota exceeded")
            if r.status_code in (500, 503, 504):
                raise httpx.HTTPStatusError(f"{model} busy ({r.status_code})", request=r.request, response=r)
            r.raise_for_status()
            data = r.json()
            use = data.get("usageMetadata") or {}
            ai.record(job, model, t0, True, use.get("promptTokenCount", 0), use.get("candidatesTokenCount", 0) + use.get("thoughtsTokenCount", 0))
            parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts")
            if not parts:
                raise ValueError(f"{model} returned no content")
            _good[key] = model
            return parts
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError, GeminiQuotaError) as e:
            if not isinstance(e, (ValueError, GeminiQuotaError)):  # empty content and quota were already recorded
                ai.record(job, model, t0, False)
            err = e
            if not isinstance(e, GeminiQuotaError):
                _cool[model] = time.time() + 60
            log.warning("gemini %s unavailable (%s), trying next", model, type(e).__name__)
    raise RuntimeError(f"all Gemini models failed: {err}")


def _gemini(system: str, user: str, max_tokens: int, models: list[str] | None = None) -> str:
    gen = {"responseMimeType": "application/json", "maxOutputTokens": max_tokens + 2048, "temperature": 0.2}
    if models is config.GEMINI_DRAFT_MODELS and config.GEMINI_DRAFT_THINKING:
        # Flash models think at MEDIUM by default; the letter is a rewrite of a template, so LOW is enough and much faster.
        gen["thinkingConfig"] = {"thinkingLevel": config.GEMINI_DRAFT_THINKING}
    parts = gemini_generate(models or config.GEMINI_MODELS, {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": gen,
    })
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _claude(system: str, user: str, max_tokens: int) -> str:
    from app.services import ai

    t0 = time.monotonic()
    try:
        msg = _get_client().messages.create(
            model=config.ANTHROPIC_MODEL, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}]
        )
    except Exception:
        ai.record("claude", config.ANTHROPIC_MODEL, t0, False)
        raise
    ai.record("claude", config.ANTHROPIC_MODEL, t0, True, msg.usage.input_tokens, msg.usage.output_tokens)
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in reply")
    return json.loads(m.group(0))


def _chat(provider: str, system: str, user: str, max_tokens: int, schema: dict) -> str:
    from app.services import ai

    sarvam, t0 = provider == "sarvam", time.monotonic()
    job, model = f"{provider}_text", config.SARVAM_TEXT_MODEL if sarvam else config.OPENAI_TEXT_MODEL
    try:
        r = http.post("https://api.sarvam.ai/v2/chat/completions" if sarvam else "https://api.openai.com/v1/chat/completions",
                      headers={"api-subscription-key": config.SARVAM_API_KEY} if sarvam else {"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                      json={"model": model,
                            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                            "max_tokens": max_tokens, "temperature": 0.2,
                            "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}}}, timeout=8)
        r.raise_for_status()
    except Exception:
        ai.record(job, model, t0, False)
        raise
    use = r.json().get("usage") or {}
    ai.record(job, model, t0, True, use.get("prompt_tokens", 0), use.get("completion_tokens", 0))
    return r.json()["choices"][0]["message"]["content"]


def json_call(system: str, user: str, schema: type[T], max_tokens: int = 1500, models: list[str] | None = None) -> T:
    schema_hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    sys = f"{system}\n\nReply with ONLY one JSON object matching this JSON schema, no prose:\n{schema_hint}"

    def ask(provider: str) -> T:  # bad JSON or a reply that does not fit the schema counts as a failure too
        text = (_gemini(sys, user, max_tokens, models) if provider == "gemini" else
                _claude(sys, user, max_tokens) if provider == "anthropic" else _chat(provider, system, user, max_tokens, schema.model_json_schema()))
        fields = schema.model_fields  # models write null for "nothing to say": use the default where there is one
        return schema.model_validate({k: v for k, v in _parse(text).items() if v is not None or k not in fields or fields[k].is_required()})

    patience = config.PATIENCE["draft" if models is config.GEMINI_DRAFT_MODELS else "text"]
    try:
        return http.first_good("text", config.text_order(), ask, patience)
    except Exception as e:
        raise RuntimeError("All configured text providers are unavailable") from e
