"""Status by CH- reference when no caller number reaches us, and dates and times written the way they are spoken."""
import pytest

from app import config
from app.services import phone_lookup, store
from app.tests.test_phone_agent import tool


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")


def test_status_by_reference_alone(client):
    key = "phone-status-ref-1:pension_stopped"
    store.add_submission(key, "en-IN", "pension_stopped", "9123456790", {}, {}, "MPDO office", "phone")
    store.set_status(key, "in_progress", "Sent to the MPDO for verification")
    ref = store.ref(key)
    r = tool(client, "application_status", {"ref": ref.lower().replace("-", " "), "lang": "en"}).json()
    assert r["state"] == "ANSWERED" and r["ref"] == ref and r["status"] == "in_progress"
    assert "9123456790" not in r["speech"]
    # no number and no reference: still asks for the reference
    assert tool(client, "application_status", {"lang": "en"}).json()["state"] == "NEED_REF"
    # a reference that is not on file
    assert tool(client, "application_status", {"ref": "CH-000000", "lang": "en"}).json()["state"] == "NEED_REF"
    # without the agent token the reference alone tells nothing
    assert tool(client, "application_status", {"ref": ref, "lang": "en"}, headers={}).json()["state"] == "NO_ACCESS"


def test_a_number_with_another_reference_does_not_fall_back_to_any_caller(client):
    key = "phone-status-ref-2:pension_stopped"
    store.add_submission(key, "en-IN", "pension_stopped", "9123456791", {}, {}, "MPDO office", "phone")
    # a known number that says someone else's reference: only that number's own requests are searched
    r = tool(client, "application_status", {"caller_number": "9700000002", "ref": store.ref(key), "lang": "en"}).json()
    assert r["state"] == "NEED_REF"


def test_spoken_time_and_date():
    assert phone_lookup.spoken_time("12:00", "te-IN") == "మధ్యాహ్నం 12 గంటలకు"
    assert phone_lookup.spoken_time("10:30", "te-IN") == "ఉదయం 10 గంటల 30 నిమిషాలకు"
    assert phone_lookup.spoken_time("17:00", "hi-IN") == "शाम 5 बजे"
    assert phone_lookup.spoken_time("09:05", "en-IN") == "9:05 AM"
    assert phone_lookup.spoken_time("00:00", "en-IN") == "12 AM"
    assert phone_lookup.spoken_time("noon", "en-IN") == "noon"
    assert phone_lookup.spoken_date("2026-12-13", "en-IN") == "13 December"
    assert phone_lookup.spoken_date("2026-12-13", "te-IN") == "13 డిసెంబర్"
    assert phone_lookup.spoken_date("13/12", "te-IN") == "13/12"


def test_meeting_line_says_the_time_once(monkeypatch):
    monkeypatch.setattr(store, "list_meetings", lambda: [{"name": "Gram Sabha", "date": "2999-01-05", "time": "12:00", "description": ""}])
    te = phone_lookup.meetings("te-IN")
    assert te.count("గంటలకు") == 1 and "12:00" not in te and "2999-01-05" not in te
    assert "5 January at 12 PM" in phone_lookup.meetings("en-IN")
