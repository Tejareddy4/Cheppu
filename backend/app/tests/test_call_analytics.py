"""Calls dashboard (inbound, outbound, questions asked and answered) and request status tracking. No network."""
import pytest

from app import config
from app.main import app
from app.services import auth, store

H = {"X-Agent-Token": "secret"}


@pytest.fixture
def admin(client, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def test_calls_dashboard_counts_calls_and_questions(admin):
    before = admin.get("/api/admin/calls?days=7").json()["totals"]
    # An inbound call that asked for a checklist (answered) and a free question the KB cannot answer.
    admin.post("/api/agent/tools/documents_required", json={"service": "pension_stopped", "lang": "en-IN", "call_id": "c-analytics"}, headers=H)
    admin.post("/api/agent/tools/documents_required", json={"question": "When is the next gram sabha meeting?", "lang": "en-IN"}, headers=H)
    admin.post("/api/agent/tools/documents_required", json={"question": "when is the next Gram Sabha meeting", "lang": "en-IN"}, headers=H)
    admin.post("/api/agent/call-end", json={"final_agent_variables": {"call_id": "c-analytics"}, "duration": 90}, headers=H)

    r = admin.get("/api/admin/calls?days=7").json()
    t = r["totals"]
    assert t["inbound"] == before["inbound"] + 1
    assert t["questions"] == before["questions"] + 3 and t["answered"] == before["answered"] + 1
    meeting = next(q for q in r["top_questions"] if "gram sabha" in q["question"].lower())
    assert meeting["count"] >= 2 and meeting["answered"] == 0 and meeting["channels"] == ["phone"]  # grouped despite case/punctuation
    assert any("gram sabha" in u["question"].lower() for u in r["unanswered"])
    assert len(r["per_day"]) == 7 and sum(d["questions"] for d in r["per_day"]) == t["questions"]


def test_calls_dashboard_needs_admin(client):
    assert client.get("/api/admin/calls").status_code in (401, 503)


def test_status_update_and_public_tracking(admin):
    key = "track-sess:pension_stopped"
    store.add_submission(key, "te-IN", "pension_stopped", "9000012345", {}, {}, "MPDO", "web")
    ref = store.ref(key)
    assert ref.startswith("CH-") and len(ref) == 9

    r = admin.get(f"/api/track?mobile=90000%2012345&ref={ref.lower()}").json()
    assert r["status"] == "received" and r["ref"] == ref and "mobile" not in r and "fields" not in r

    assert admin.put(f"/api/admin/submissions/{key}/status", json={"status": "bogus"}).status_code == 400
    assert admin.put("/api/admin/submissions/nope/status", json={"status": "approved"}).status_code == 404
    assert admin.put(f"/api/admin/submissions/{key}/status", json={"status": "in_progress", "note": "With MPDO"}).status_code == 200
    r = admin.get(f"/api/track?mobile=9000012345&ref={ref}").json()
    assert r["status"] == "in_progress" and r["note"] == "With MPDO" and r["updated_at"]

    assert admin.get(f"/api/track?mobile=9000099999&ref={ref}").status_code == 404  # right ref, wrong mobile
    assert admin.get("/api/track?mobile=123&ref=CH-000000").status_code == 400
    assert any(s["ref"] == ref for s in admin.get("/api/admin/submissions").json())
