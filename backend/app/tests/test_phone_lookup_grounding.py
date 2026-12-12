"""Phone shortcuts must answer the requested detail, not substitute a generic checklist."""
import pytest

from app.services import i18n, phone_lookup, rag, store


@pytest.mark.parametrize("question", [
    "What is the fee for a new pension?",
    "What is on the agenda for the next gram sabha meeting?",
    "Where is the next village meeting?",
    "Who can attend the next village meeting?",
    "What was decided at the previous meeting?",
    "What is the income certificate deadline?",
    "ఫారం రుసుము ఎంత?",
])
def test_specific_questions_reach_grounded_answer(monkeypatch, question):
    asked = []
    monkeypatch.setattr(rag, "answer", lambda q, lang, channel: asked.append(q) or "Confirmed detail from the current record.")
    out = phone_lookup.search(question, "en-IN")
    assert asked == [question]
    assert out["source"] == "knowledge_base"


def test_unrelated_notice_never_substitutes_for_missing_order(monkeypatch):
    monkeypatch.setattr(store, "list_notices", lambda: [
        {"title": "Road repair order", "body": "Road work begins tomorrow.", "kind": "order"},
    ])
    monkeypatch.setattr(rag, "answer", lambda _, lang, __: i18n.ui(lang, "rag_unknown"))
    out = phone_lookup.search("Is there an order about orchard subsidies?", "en-IN")
    assert out["state"] == "NOT_FOUND" and out["speech"]
    assert "Road" not in out["speech"]


def test_meeting_schedule_uses_india_time(monkeypatch):
    from datetime import datetime, timezone

    class FixedClock:
        @staticmethod
        def now(tz):
            return datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(phone_lookup, "datetime", FixedClock)
    monkeypatch.setattr(store, "list_meetings", lambda: [
        {"name": "Already over", "date": "2026-12-13", "time": "01:00", "description": ""},
        {"name": "Upcoming", "date": "2026-12-13", "time": "02:00", "description": ""},
    ])
    assert "Upcoming" in phone_lookup.meetings("en-IN")
    assert "Already over" not in phone_lookup.meetings("en-IN")
