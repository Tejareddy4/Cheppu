"""Mobile number by voice, backend submission, voice print, and phone-agent webhooks (mock mode, SQLite)."""
from app import config
from app.services import store
from app.tests.conftest import say
from app.tests.test_flow import fill_to_summary, start


def _done(client, sid):
    r = say(client, sid, "అవును")  # summary ok
    assert r["step"] == "REVIEW"
    r = say(client, sid, "బాగుంది")
    assert r["step"] == "DONE" and r["letter_ready"]
    return r


def test_letter_is_submitted_once_and_print_by_voice(client):
    sid = start(client)["session_id"]
    say(client, sid, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు")
    r = fill_to_summary(client, sid)
    assert next(f["value"] for f in r["fields"] if f["key"] == "mobile") == "9848012345"
    _done(client, sid)
    subs = store.get_submissions(sid)
    assert len(subs) == 1 and subs[0]["mobile"] == "9848012345"
    assert subs[0]["whatsapp_status"] == "skipped"  # no WhatsApp credentials in tests
    r = say(client, sid, "ప్రింట్ చేయి")
    assert r["action"] == "print" and r["step"] == "DONE"
    assert len(store.get_submissions(sid)) == 1  # idempotent
    assert client.get(f"/api/session/{sid}/submission").json()["submissions"][0]["request_type"] == "pension_stopped"
    client.delete(f"/api/session/{sid}")
    assert store.get_submissions(sid) == []


def test_print_is_ignored_before_done(client):
    sid = start(client)["session_id"]
    r = say(client, sid, "print")
    assert r["action"] is None


def test_saying_no_to_mobile_skips_whatsapp(client):
    sid = start(client)["session_id"]
    for t in ["మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు", "అవును", "రాములు", "అవును", "లక్ష్మమ్మ", "అవును",
              "రామాపురం", "అవును", "అవును", "అవును"]:
        r = say(client, sid, t)
    assert r["step"] == "COLLECT" and "9848012345" not in r["reply"]
    r = say(client, sid, "వద్దు")
    assert r["step"] == "SUMMARY", r


def test_age_band_is_kept_and_pace_returned(client):
    sid = start(client)["session_id"]
    r = client.post(f"/api/session/{sid}/text", json={"text": "మా అమ్మకు పెన్షన్ రావడం లేదు", "speak": False, "age_band": "senior"}).json()
    assert r["age_band"] == "senior" and "slowly" in r["pace"]


def test_ask_without_documents_says_unknown(client):
    sid = start(client)["session_id"]
    r = client.post(f"/api/session/{sid}/ask", json={"question": "ఏ పత్రాలు కావాలి?"}).json()
    assert r["say"].startswith("ఆ సమాచారం నా దగ్గర లేదు")


def test_agent_webhook_needs_token(client, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "")
    assert client.post("/api/agent/turn", json={"call_id": "c1"}).status_code == 503
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")
    assert client.post("/api/agent/turn", json={"call_id": "c1"}, headers={"X-Agent-Token": "wrong"}).status_code == 401
    h = {"X-Agent-Token": "secret"}
    r = client.post("/api/agent/turn", json={"call_id": "c1", "lang": "te-IN", "caller": "+91 98480 12345"}, headers=h).json()
    assert r["step"] == "DESCRIBE" and r["say"]
    r = client.post("/api/agent/turn", json={"call_id": "c1", "text": "మా అమ్మకు పెన్షన్ రావడం లేదు"}, headers=h).json()
    assert r["step"] == "CONFIRM_TYPE"
