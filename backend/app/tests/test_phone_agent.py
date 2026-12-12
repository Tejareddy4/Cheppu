"""Phone agent tool webhooks (Sarvam): auth, documents, form turns, handoff, call-end record. No network."""
import hashlib

import pytest

from app import config
from app.services import i18n, store

H = {"X-Agent-Token": "secret"}


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")
    monkeypatch.setattr(config, "OFFICE_HELPLINE", "")


def tool(client, name, body, headers=H):
    return client.post(f"/api/agent/tools/{name}", json=body, headers=headers)


def cid(call_id):
    return "call_" + hashlib.sha256(call_id.encode()).hexdigest()[:24]


def test_bad_token_is_rejected(client):
    assert tool(client, "documents_required", {}, headers={}).status_code == 401
    assert tool(client, "documents_required", {}, headers={"X-Agent-Token": "wrong"}).status_code == 401
    assert client.post("/api/agent/call-end", json={}).status_code == 401
    assert client.post("/api/agent/start", json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert tool(client, "documents_required", {}, headers={"Authorization": "Bearer secret"}).status_code == 200  # reference-style header
    assert tool(client, "nope", {}).status_code == 404


def test_documents_required_checklist_in_telugu(client):
    r = tool(client, "documents_required", {"service": "pension_stopped", "lang": "te-IN"}).json()
    t = i18n.rtype("te-IN", "pension_stopped")
    assert r["ok"] and r["state"] == "ANSWERED" and r["request_type"] == "pension_stopped"
    assert r["office"].startswith("మండల పరిషత్") and len(r["documents"]) == len(t["documents"])
    assert t["title"] in r["speech"] and all(d in r["speech"] for d in r["documents"]) and "SAMPLE" not in r["speech"]
    # no lang sent: the Telugu script of the caller's words picks the language
    r = tool(client, "documents_required", {"text": "మా అమ్మకు పెన్షన్ రావడం లేదు"}).json()
    assert r["request_type"] == "pension_stopped" and r["title"] == t["title"]


def test_documents_required_unknown_service_lists_services(client):
    r = tool(client, "documents_required", {"service": "passport", "lang": "en"}).json()
    assert r["state"] == "NEED_SERVICE" and "documents" not in r
    assert [s["key"] for s in r["services"]] == list(config.REQUEST_TYPES)
    assert "Pension stopped" in r["speech"]


def test_turn_wrapper_asks_first_question_and_continues(client):
    r = tool(client, "start_request", {"call_id": "t1", "lang": "te-IN", "caller_number": "+91 98480 12345"}).json()
    assert r["state"] == "COLLECT" and r["step"] == "DESCRIBE" and r["speech"] == r["say"] and r["pace"]
    r = tool(client, "continue_request", {"call_id": "t1", "text": "మా అమ్మకు పెన్షన్ రావడం లేదు"}).json()
    assert r["step"] == "CONFIRM_TYPE"
    c = store.get_call(cid("t1"))
    assert c["lang"] == "te-IN" and not c["submitted"]
    assert tool(client, "continue_request", {"text": "x"}).status_code == 400  # no call_id


def test_handoff_helpline_or_callback(client, monkeypatch):
    r = tool(client, "handoff", {"call_id": "h1", "lang": "en"}).json()
    assert r["state"] == "HANDOFF" and not r["helpline"] and "call you back" in r["speech"]
    monkeypatch.setattr(config, "OFFICE_HELPLINE", "040 1234 5678, 10 to 5")
    r = tool(client, "handoff", {"call_id": "h2", "lang": "en"}).json()
    assert r["helpline"] and "040 1234 5678" in r["speech"]
    assert store.get_call(cid("h2"))["outcome"] == "handoff"
    client.post("/api/agent/call-end", json={"final_agent_variables": {"call_id": "h2", "disposition": "answered"}}, headers=H)
    assert store.get_call(cid("h2"))["outcome"] == "handoff"  # call-end does not overwrite a handoff


def test_identify_caller_returns_names_not_numbers(client):
    store.save_member("9000011122", None, "Lakshmi", {})
    r = tool(client, "identify_caller", {"caller_number": "+919000011122"}).json()
    assert r["known"] == "yes" and r["members"] == ["Lakshmi"] and "9000011122" not in str(r)
    assert tool(client, "identify_caller", {}).json()["known"] == "no"
    s = client.post("/api/agent/start", json={"caller_number": "9000011122"}, headers=H).json()
    assert s["call_id"] and s["caller_name"] == "Lakshmi"


def test_call_end_stores_a_minimal_record(client):
    tool(client, "documents_required", {"call_id": "e1", "service": "land_record_correction", "lang": "hi-IN"})
    r = client.post("/api/agent/call-end", headers=H, json={
        "duration": 71.4, "final_agent_variables": {"call_id": "e1", "language": "hi"},
        "interaction_transcript": [{"role": "user", "indic_text": "मेरा नंबर 98480 12345 है"}]})
    assert r.json() == {"ok": True}
    c = store.get_call(cid("e1"))
    assert c["lang"] == "hi-IN" and c["duration"] == 71 and c["outcome"] == "answered"
    assert c["request_type"] == "land_record_correction" and not c["submitted"]
    assert "98480" not in str(c)
    # webhook that cannot set headers: ?key=
    assert client.post("/api/agent/call-end?key=secret", json={"call_id": "e2"}).json() == {"ok": True}
    assert store.get_call(cid("e2"))["outcome"] == "answered"
