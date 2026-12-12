"""A letter is not a filed complaint, and an office closing a case is not the problem fixed: each is its own stage. No network."""
import pytest

from app.main import app
from app.services import auth, store


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def _stages(r):
    return {s["key"]: s for s in r["stages"]}


def test_stages_acknowledgement_and_citizen_fixed(admin):
    key = "stages-sess:water_or_streetlight_complaint"
    store.add_submission(key, "en-IN", "water_or_streetlight_complaint", "9000077777", {"description": "Drain blocked near school"}, {}, "MPDO", "phone")
    ref = store.ref(key)
    track = lambda: admin.get(f"/api/track?mobile=9000077777&ref={ref}").json()

    r = track()
    s = _stages(r)
    assert s["letter"]["done"] and s["sent"]["done"] and not s["acknowledged"]["done"] and not s["office_done"]["done"]
    assert r["office_ref"] is None and r["citizen_fixed"] is None and not r["can_confirm"]
    # Before the office answers, the citizen cannot mark it fixed.
    assert admin.post("/api/track/fixed", json={"mobile": "9000077777", "ref": ref, "fixed": True}).status_code == 409

    # The office records the acknowledgement number it gave: acknowledged, with that number, and logged.
    assert admin.put(f"/api/admin/submissions/{key}/case", json={"office_ref": " PGRS-2026-118 "}).status_code == 200
    r = track()
    assert _stages(r)["acknowledged"] == {"key": "acknowledged", "done": True, "ref": "PGRS-2026-118"} and r["office_ref"] == "PGRS-2026-118"
    events = admin.get(f"/api/admin/submissions/{key}/events").json()["events"]
    assert events[-1]["kind"] == "acknowledged" and events[-1]["detail"]["office_ref"] == "PGRS-2026-118"

    # The office closes it; the citizen says it is not fixed. Office status stays closed, the citizen's answer is kept apart.
    assert admin.put(f"/api/admin/submissions/{key}/status", json={"status": "closed", "note": "Drain cleaned"}).status_code == 200
    assert admin.post("/api/track/fixed", json={"mobile": "9000099999", "ref": ref, "fixed": False}).status_code == 404  # wrong mobile
    r = admin.post("/api/track/fixed", json={"mobile": "90000 77777", "ref": ref.lower(), "fixed": False}).json()
    s = _stages(r)
    assert r["status"] == "closed" and s["office_done"]["done"] and r["citizen_fixed"] == "no" and not s["citizen_fixed"]["done"]
    row = next(x for x in admin.get("/api/admin/submissions").json() if x["ref"] == ref)
    assert row["citizen_fixed"] == "no" and any(not c["ok"] and "not fixed" in c["text"] for c in row["checks"])
    last = admin.get(f"/api/admin/submissions/{key}/events").json()["events"][-1]
    assert last["kind"] == "citizen" and last["detail"] == {"fixed": False}

    # Later the citizen confirms it is fixed.
    r = admin.post("/api/track/fixed", json={"mobile": "9000077777", "ref": ref, "fixed": True}).json()
    assert r["citizen_fixed"] == "yes" and _stages(r)["citizen_fixed"]["done"]


def test_assigning_an_officer_counts_as_acknowledged(admin):
    key = "stages-ack:grievance"
    store.add_submission(key, "te-IN", "grievance", "9000066666", {"description": "Road broken after pipe work"}, {}, "MPDO", "web")
    assert admin.put(f"/api/admin/submissions/{key}/case", json={"assignee": "Panchayat Secretary"}).status_code == 200
    r = admin.get(f"/api/track?mobile=9000066666&ref={store.ref(key)}").json()
    assert _stages(r)["acknowledged"]["done"] and r["office_ref"] is None


def test_overview_shows_where_requests_stand_and_departments(admin):
    key = "stages-stats:water_or_streetlight_complaint"
    store.add_submission(key, "en-IN", "water_or_streetlight_complaint", "9000044444", {"description": "No water for a week"}, {}, "MPDO", "web")
    before = {r["name"]: r["count"] for r in admin.get("/api/admin/stats?days=7").json()["stages"]}
    admin.put(f"/api/admin/submissions/{key}/status", json={"status": "closed", "note": "Pipe repaired"})
    admin.post("/api/track/fixed", json={"mobile": "9000044444", "ref": store.ref(key), "fixed": False})
    s = admin.get("/api/admin/stats?days=7").json()
    after = {r["name"]: r["count"] for r in s["stages"]}
    assert after["Answered by the office"] == before["Answered by the office"] + 1
    assert after["Citizen says not fixed"] == before["Citizen says not fixed"] + 1
    assert after["Sent to the office"] == before["Sent to the office"]  # already counted when it arrived
    assert any(d["count"] >= 1 for d in s["by_department"])


def test_phone_status_reads_the_office_acknowledgement_number(admin):
    from app.services import phone_lookup

    key = "stages-phone:water_or_streetlight_complaint"
    store.add_submission(key, "en-IN", "water_or_streetlight_complaint", "9000066666", {"description": "Streetlight off"}, {}, "MPDO", "phone")
    ref = store.ref(key)
    assert "acknowledged" not in phone_lookup.status("9000066666", ref, "en-IN")["speech"]
    assert admin.put(f"/api/admin/submissions/{key}/case", json={"office_ref": "PGRS-26/9"}).status_code == 200
    speech = phone_lookup.status("9000066666", ref, "en-IN")["speech"]
    assert "acknowledged it with number P G R S 2 6 9." in speech
    assert "నంబరు P G R S 2 6 9 తో" in phone_lookup.status("9000066666", ref, "te-IN")["speech"]


def test_closing_message_asks_the_citizen_if_it_is_fixed(admin, monkeypatch):
    from app import config
    from app.services import cases

    key = "stages-msg:water_or_streetlight_complaint"
    store.add_submission(key, "en-IN", "water_or_streetlight_complaint", "9000055555", {"description": "Drain blocked"}, {}, "MPDO", "web")
    row = lambda: next(r for r in store.list_submissions("9000055555") if r["ref"] == store.ref(key))
    assert "really fixed" not in cases.status_message(row())
    monkeypatch.setattr(config, "APP_URL", "https://cheppu.example")
    assert admin.put(f"/api/admin/submissions/{key}/status", json={"status": "closed", "note": "Drain cleaned"}).status_code == 200
    msg = cases.status_message(row())
    assert "Is the problem really fixed?" in msg and f"https://cheppu.example/track?ref={store.ref(key)}" in msg


def test_citizen_not_fixed_stays_in_the_open_list(admin):
    key = "stages-open:water_or_streetlight_complaint"
    store.add_submission(key, "en-IN", "water_or_streetlight_complaint", "9000044444", {"description": "Drain blocked"}, {}, "MPDO", "web")
    ref = store.ref(key)
    admin.put(f"/api/admin/submissions/{key}/status", json={"status": "closed", "note": "Done"})
    assert ref not in {r["ref"] for r in store.list_submissions(limit=1000, open_only=True)}
    admin.post("/api/track/fixed", json={"mobile": "9000044444", "ref": ref, "fixed": False})
    assert ref in {r["ref"] for r in store.list_submissions(limit=1000, open_only=True)}


def test_overview_still_loads_if_case_stages_fail(admin, monkeypatch):
    from app.services import cases

    def boom(_r):
        raise RuntimeError("odd old row")

    monkeypatch.setattr(cases, "stages", boom)
    r = admin.get("/api/admin/stats?days=7")
    assert r.status_code == 200
    s = r.json()
    assert all(x["count"] == 0 for x in s["stages"]) and s["by_department"] == []
