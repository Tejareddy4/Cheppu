"""Immediate danger is said first (call 112), once, before any form; the request is filed as urgent. No network."""
import pytest

from app import config
from app.services import cases, safety, store

H = {"X-Agent-Token": "secret"}


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")


@pytest.mark.parametrize("text", ["A live wire fell on our road", "మా వీధిలో కరెంట్ తీగ తెగి పడింది", "गली में बिजली का तार गिरा है",
                                  "There is a gas leak in the next house", "ಬೀದಿಯಲ್ಲಿ ವಿದ್ಯುತ್ ತಂತಿ ಬಿದ್ದಿದೆ"])
def test_danger_phrases(text):
    assert safety.danger(text)


@pytest.mark.parametrize("text", ["My pension stopped three months ago", "నీళ్లు రావడం లేదు", "streetlight not working", "", None])
def test_ordinary_requests_are_not_danger(text):
    assert not safety.danger(text)


def test_website_says_112_first_once_and_the_form_goes_on(client):
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    r = client.post(f"/api/session/{sid}/text", json={"text": "A live wire fell near the school", "speak": False}).json()
    assert r["reply"].startswith(safety.line("en-IN")) and len(r["reply"]) > len(safety.line("en-IN"))  # the usual next question follows
    r = client.post(f"/api/session/{sid}/text", json={"text": "the wire is still on the road", "speak": False}).json()
    assert "112" not in r["reply"]  # said once, not on every turn


def test_phone_lookup_answers_danger_first(client):
    r = client.post("/api/agent/tools/lookup", json={"question": "కరెంట్ తీగ తెగి రోడ్డు మీద పడింది", "lang": "te-IN"}, headers=H).json()
    assert r["state"] == "DANGER" and r["speech"] == safety.line("te-IN") and "112" in r["speech"]


def test_danger_request_is_opened_urgent():
    key = "danger-sess:water_or_streetlight_complaint"
    store.add_submission(key, "en-IN", "water_or_streetlight_complaint", "9000055555", {"description": "Live wire on road"}, {}, "MPDO", "phone")
    cases.open_case(key, "water_or_streetlight_complaint", {"description": "Live wire on road"}, "phone", urgent=True)
    assert store.get_submission(key)["priority"] == "urgent"
    assert store.events(key)[-1]["detail"].get("danger") is True


def test_phone_documents_answer_says_112_first(client):
    r = client.post("/api/agent/tools/documents_required", json={"question": "A live wire fell on the road, which documents do I need?", "lang": "en-IN"},
                    headers=H).json()
    assert r["speech"].startswith(safety.line("en-IN")) and "safety line first" in r["state_note"]
    r = client.post("/api/agent/tools/documents_required", json={"service": "pension_new", "lang": "en-IN"}, headers=H).json()
    assert "112" not in r["speech"]


def test_danger_survives_a_no_to_the_guessed_request(client):
    from app.api.session import load_conv

    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    r = client.post(f"/api/session/{sid}/text", json={"text": "A live wire fell from the streetlight pole near the school", "speak": False}).json()
    assert r["step"] == "CONFIRM_TYPE", r
    client.post(f"/api/session/{sid}/text", json={"text": "no", "speak": False})
    c = load_conv(sid)
    assert c.step == "DESCRIBE" and c.extras.get("danger") == "1"
