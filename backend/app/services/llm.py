"""LLM calls (Gemini or Claude) that must return strict JSON, validated with Pydantic. Retries once, then raises."""
import json
import logging
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app import config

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
    from app.services import http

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
    import time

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
        except (httpx.TimeoutException, httpx.HTTPStatusError, ValueError) as e:
            if not isinstance(e, ValueError):  # ValueError = answered but empty; already logged as a call
                ai.record(job, model, t0, False)
            err = e
            status = getattr(getattr(e, "response", None), "status_code", 0)
            _cool[model] = time.time() + 60
            log.warning("gemini %s unavailable, trying next: %s", model, e)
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
    import time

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


def json_call(system: str, user: str, schema: type[T], max_tokens: int = 1500, models: list[str] | None = None) -> T:
    schema_hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    sys = f"{system}\n\nReply with ONLY one JSON object matching this JSON schema, no prose:\n{schema_hint}"
    err: Exception | None = None
    for _ in range(2):  # retry once
        try:
            text = _gemini(sys, user, max_tokens, models) if config.LLM_PROVIDER == "gemini" else _claude(sys, user, max_tokens)
            return schema.model_validate(_parse(text))
        except Exception as e:  # bad JSON, validation or network/API error
            err = e
            if isinstance(e, GeminiQuotaError):
                raise
        log.warning("llm call failed: %s", err)
    raise RuntimeError(f"LLM failed: {err}")
