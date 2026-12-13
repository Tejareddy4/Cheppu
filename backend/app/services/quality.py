"""Redacted conversation evidence, staff reviews and conservative regression scores."""
import logging
import math
import re
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar

from app.services import store
from app.services.whatsapp_history import _body

log = logging.getLogger("cheppu.quality")
_current = ContextVar("quality_turn", default=None)
_enabled = ContextVar("quality_enabled", default=True)


def clean(text: str) -> str:
    return _body(re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email removed]", text or ""))


def mark(**values) -> None:
    trace = _current.get()
    if trace is not None:
        trace.update(values)


def enabled() -> bool:
    return _enabled.get()


def conversation_id() -> str:
    return (_current.get() or {}).get("conversation_id", "")


def model_call(job: str, model: str, ms: int, ok: bool) -> None:
    trace = _current.get()
    if trace is not None:
        trace.setdefault("models", []).append({"job": job, "model": model, "ms": ms, "ok": ok})


@contextmanager
def capture(question: str, lang: str, channel: str = "web", *, conversation_id: str = "", surface: str = "knowledge",
            input_mode: str = "unknown", history: str = ""):
    parent = _current.get()
    if parent is not None:
        yield parent
        return
    trace = {"id": uuid.uuid4().hex, "conversation_id": conversation_id or uuid.uuid4().hex, "at": time.time(),
             "channel": channel, "lang": lang, "surface": surface, "input_mode": input_mode,
             "question": question, "history": history, "answer": "", "outcome": "unverified", "sources": [], "models": []}
    token, started = _current.set(trace), time.perf_counter()
    try:
        yield trace
    except Exception:
        trace["outcome"] = "error"
        raise
    finally:
        _current.reset(token)
        trace["ms"] = round((time.perf_counter() - started) * 1000)
        if _enabled.get() and question.strip():
            try:
                safe = {**trace, **{key: clean(trace.get(key, "")) for key in ("question", "answer", "history")},
                        "sources": [{**s, "source": clean(s["source"]), "text": clean(s["text"])} for s in trace["sources"]]}
                trace["saved"] = store.quality_save(safe)
            except Exception as exc:
                log.warning("Quality record not saved: %s", type(exc).__name__)
                trace["saved"] = False


@contextmanager
def evaluation():
    """An evaluation must not become citizen traffic or another knowledge gap."""
    token = _enabled.set(False)
    try:
        yield
    finally:
        _enabled.reset(token)


def dashboard(days: int, conversation_id: str = "") -> dict:
    data = store.quality_rows(time.time() - days * 86400, conversation_id)
    rows = data["items"]
    latencies = sorted(r["ms"] for r in rows)
    reviewed = [r for r in rows if r["review_status"] in ("correct", "incorrect")]
    groups = {}
    for row in rows:
        if row["review_status"] == "resolved" or not (row["outcome"] in ("missing", "error", "fallback") or row["review_status"] == "incorrect"):
            continue
        # Preserve word order, numbers and language: similar questions can have different eligibility rules.
        key = (row["lang"], " ".join(row["question"].casefold().split()))
        group = groups.setdefault(key, {"question": row["question"], "lang": row["lang"], "count": 0, "turn_id": row["id"],
                                       "reason": row["outcome"], "review_status": row["review_status"]})
        group["count"] += 1
    return {**data, "sampled": len(rows), "truncated": data["total"] > len(rows),
            "metrics": {"outcomes": dict(Counter(r["outcome"] for r in rows)), "channels": dict(Counter(r["channel"] for r in rows)),
                        "reviewed": len(reviewed), "correct": sum(r["review_status"] == "correct" for r in reviewed),
                        "p50_ms": latencies[math.ceil(len(latencies) * .5) - 1] if latencies else None,
                        "p95_ms": latencies[math.ceil(len(latencies) * .95) - 1] if latencies else None},
            "gaps": sorted(groups.values(), key=lambda g: -g["count"])}


def source_suggestions(question: str) -> list[dict]:
    """Office-configured references are leads for a reviewer, never fetched or treated as verified evidence."""
    from app import config
    from app.services import eligibility, rag

    words = set(rag.tokenize(question))
    candidates = []
    for key, service in config.offered().items():
        rules = eligibility.rules(key) or {}
        score = len(words & set(rag.tokenize(key.replace("_", " ") + " " + str(service))))
        if score:
            for source in rules.get("sources", []):
                if str(source.get("url", "")).startswith("https://"):
                    candidates.append((score, {"service": service.get("title_en", key), "title": source["title"], "url": source["url"],
                                               "verified_on": rules.get("verified_on")}))
    unique = {}
    for _, source in sorted(candidates, key=lambda pair: -pair[0]):
        unique.setdefault(source["url"], source)
    return list(unique.values())[:8]
