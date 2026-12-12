"""Village meetings (Gram Sabha): which are coming, and the questions citizens ask before them.

Questions come from the website and the phone line. The admin sees the same question once, with how many people asked it, so the most
wanted answers are prepared for the meeting.
"""
import re
from datetime import datetime, timedelta, timezone

from app.services import store
from app.services.privacy import redact

IST = timezone(timedelta(hours=5, minutes=30))
MAX_QUESTIONS = 500  # per meeting: the form is public
_SMALL = {"the", "a", "an", "is", "are", "will", "be", "to", "of", "in", "for", "and", "our", "we", "when", "what", "how", "why", "do", "does", "can", "you", "please"}


def split() -> tuple[list[dict], list[dict]]:
    """(upcoming, soonest first; past, newest first)."""
    now = datetime.now(IST).strftime("%Y-%m-%d %H:%M")
    when = lambda m: f"{m['date']} {m['time']}"
    meetings = store.list_meetings()
    return sorted((m for m in meetings if when(m) >= now), key=when), sorted((m for m in meetings if when(m) < now), key=when, reverse=True)


def find(said: str) -> dict | None:
    """The upcoming meeting meant: the only one, or the one whose name shares most words with what was said. None when unclear."""
    up = split()[0]
    if len(up) < 2:
        return up[0] if up else None
    scores = sorted(((len(_words(said) & _words(m["name"])), i) for i, m in enumerate(up)), key=lambda x: (-x[0], x[1]))
    return up[scores[0][1]] if scores[0][0] > scores[1][0] else None


def ask(mid: str, question: str, name: str = "", channel: str = "web", lang: str = "") -> None:
    """Raises ValueError with what to tell the person."""
    question = redact(" ".join(question.split()))[:500]
    if len(question) < 5:
        raise ValueError("Write your question")
    if not any(m["id"] == mid for m in split()[0]):
        raise ValueError("This meeting is over or was removed")
    if len(store.meeting_questions(mid)) >= MAX_QUESTIONS:
        raise ValueError("This meeting has enough questions already")
    store.add_meeting_question(mid, question, redact(" ".join(name.split()))[:80], channel, lang)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]+[^\s,.!?;:।]*", text.casefold()) if w not in _SMALL}


def ranked(mid: str) -> list[dict]:
    """Most asked first: {question, count, names, channels, last_at}.
    ponytail: the same question is found by shared words (half or more), within one language; group with the LLM if translations must join up."""
    groups: list[dict] = []
    for q in store.meeting_questions(mid):
        words = _words(q["question"])
        g = next((g for g in groups if words and len(words & g["words"]) * 2 >= len(words | g["words"])), None)
        if not g:
            g = {"words": words, "question": q["question"], "count": 0, "names": [], "channels": set(), "last_at": 0}
            groups.append(g)
        g["count"] += 1
        g["last_at"] = q["at"]
        g["channels"].add(q["channel"] or "web")
        if q["name"] and q["name"] not in g["names"]:
            g["names"].append(q["name"])
    groups.sort(key=lambda g: (-g["count"], -g["last_at"]))
    return [{**{k: v for k, v in g.items() if k != "words"}, "channels": sorted(g["channels"])} for g in groups]
