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


def _gemini(system: str, user: str, max_tokens: int) -> str:
    import httpx

    r = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent",
        headers={"x-goog-api-key": config.GEMINI_API_KEY},
        json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens + 2048, "temperature": 0.2},
        },
        timeout=40,
    )
    r.raise_for_status()
    parts = r.json()["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _claude(system: str, user: str, max_tokens: int) -> str:
    msg = _get_client().messages.create(
        model=config.ANTHROPIC_MODEL, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}]
    )
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in reply")
    return json.loads(m.group(0))


def json_call(system: str, user: str, schema: type[T], max_tokens: int = 1500) -> T:
    schema_hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    sys = f"{system}\n\nReply with ONLY one JSON object matching this JSON schema, no prose:\n{schema_hint}"
    err: Exception | None = None
    for _ in range(2):  # retry once
        try:
            call = _gemini if config.LLM_PROVIDER == "gemini" else _claude
            text = call(sys, user, max_tokens)
            return schema.model_validate(_parse(text))
        except Exception as e:  # bad JSON, validation or network/API error
            err = e
        log.warning("llm call failed: %s", err)
    raise RuntimeError(f"LLM failed: {err}")
