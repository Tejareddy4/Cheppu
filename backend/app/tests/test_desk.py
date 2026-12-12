"""Front desk: queue tokens and voice commands (resolve -> confirm)."""
import pytest

from app.main import app
from app.services import auth, desk, desk_voice, store


@pytest.fixture
def staff(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "desk@example.com"}
    store._run("DELETE FROM desk_tokens")
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def test_understanding_rules():
    u = desk_voice.understand
    assert (u("A 7 no show").intent, u("A 7 no show").params["token"]) == ("mark_no_show", "A-07")
    assert u("call next").intent == "call_next"
    assert u("token 12 done").params == {"token": "A-12"}
    w = u("new token for Ramulu 98480 12345")
    assert (w.intent, w.params["name"], w.params["mobile"]) == ("walk_in", "Ramulu", "9848012345")
    h = u("send a-3 to tahsildar")
    assert (h.intent, h.params["token"], desk.match_office(h.params["office"])) == ("handoff", "A-03", "Tahsildar")
    assert u("find 9848012345").intent == "search_citizen"
    assert u("what is the weather").intent == "unknown"  # mock mode: no LLM fallback


def test_queue_flow(staff):
    a = staff.post("/api/desk/queue/walk-in", json={"name": "Ramulu", "mobile": "9848012345", "request_type": "pension_stopped"}).json()
    b = staff.post("/api/desk/queue/walk-in", json={"name": "Lakshmi"}).json()
    assert (a["token"], b["token"]) == ("A-01", "A-02") and a["office"].startswith("Mandal Parishad")
    assert staff.post("/api/desk/queue/walk-in", json={}).status_code == 422
    assert staff.post("/api/desk/queue/call-next").json()["token"] == "A-01"
    assert staff.post("/api/desk/queue/A-01/status", json={"status": "served"}).json()["status"] == "served"
    assert staff.post("/api/desk/queue/A-01/status", json={"status": "called"}).status_code == 409  # served is final
    assert staff.post("/api/desk/queue/A-02/handoff", json={"office": "panchayat"}).json()["office"] == "Gram Panchayat Secretary"
    q = staff.get("/api/desk/queue").json()
    assert q["counts"] == {"waiting": 1, "called": 0, "served": 1, "no_show": 0} and q["items"][1]["position"] == 1
    assert staff.get("/api/desk/citizens/9848012345").json()["tokens"][0]["token"] == "A-01"


def test_voice_confirm_once_and_disambiguate(staff):
    for name in ("Ramulu", "Ramulu Naidu", "Ramulu Reddy"):
        staff.post("/api/desk/queue/walk-in", json={"name": name})
    r = staff.post("/api/desk/voice/resolve", json={"transcript": "A 1 served"}).json()
    assert r["nextAction"] == "confirm" and r["readBack"]["summary"] == "Mark A-01 Ramulu served"
    assert desk.get("A-01")["status"] == "waiting"  # nothing changes before the yes

    def yes(rid, key, pick=None):
        return staff.post(f"/api/desk/voice/{rid}/confirm", json={"selectedEntityId": pick}, headers={"Idempotency-Key": key})

    assert yes(r["resolutionId"], "k1").json()["result"]["status"] == "served"
    assert yes(r["resolutionId"], "k1").status_code == 200  # the same retry replays the answer
    assert yes(r["resolutionId"], "k2").status_code == 410  # a second, different yes cannot run it twice

    d = staff.post("/api/desk/voice/resolve", json={"transcript": "call ramulu"}).json()  # A-01 served: two Ramulus left
    assert d["nextAction"] == "disambiguate" and [c["id"] for c in d["candidates"]] == ["A-02", "A-03"]
    assert yes(d["resolutionId"], "k3", "A-09").status_code == 422
    assert yes(d["resolutionId"], "k4", "A-03").json()["result"]["status"] == "called"

    assert staff.post("/api/desk/voice/resolve", json={"transcript": "show alerts"}).json()["target"] == {"screen": "alerts"}
    assert staff.post("/api/desk/voice/resolve", json={"transcript": "A 1 no show"}).json()["nextAction"] == "reject"


def test_avatar_token(staff, monkeypatch):
    import jwt

    from app import config
    monkeypatch.setattr(config, "LIVEKIT_URL", "")
    assert staff.post("/api/desk/avatar/token").status_code == 503
    monkeypatch.setattr(config, "LIVEKIT_URL", "wss://x.livekit.cloud")
    monkeypatch.setattr(config, "LIVEKIT_API_KEY", "APIkey")
    monkeypatch.setattr(config, "LIVEKIT_API_SECRET", "s" * 32)
    r = staff.post("/api/desk/avatar/token").json()
    c = jwt.decode(r["token"], "s" * 32, algorithms=["HS256"])
    assert (c["iss"], c["sub"], c["video"]["room"]) == ("APIkey", "desk@example.com", r["room"])
    assert c["roomConfig"]["agents"][0] == {"agentName": "cheppu-desk", "metadata": "desk@example.com"}
