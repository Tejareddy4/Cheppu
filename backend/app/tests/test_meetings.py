"""Admin meetings: add, list and remove; the knowledge-base step is skipped without Neon."""
import pytest

from app.main import app
from app.services import auth, store


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)
    store._run("DELETE FROM meetings")


def test_meeting_add_list_remove(admin):
    r = admin.post("/api/admin/meetings", json={
        "name": "Gram Sabha", "description": "Monthly village meeting",
        "date": "2026-12-15", "time": "10:30",
        "agenda": [{"name": "Pension review", "description": "Pending applications"},
                   {"name": "", "description": ""}],
    })
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["id"] and "not indexed" in m["kb"]  # the test DB is SQLite: no knowledge base
    assert [a["name"] for a in m["agenda"]] == ["Pension review"]  # empty agenda rows are dropped

    rows = admin.get("/api/admin/meetings").json()["meetings"]
    assert [x["name"] for x in rows] == ["Gram Sabha"]
    assert rows[0]["date"] == "2026-12-15" and rows[0]["time"] == "10:30"
    assert rows[0]["agenda"][0]["description"] == "Pending applications"

    assert admin.delete(f"/api/admin/meetings/{m['id']}").json()["deleted"] is True
    assert admin.get("/api/admin/meetings").json()["meetings"] == []


def test_meeting_validates_name_date_and_time(admin):
    for body in (
        {"name": "  ", "date": "2026-12-15", "time": "10:30"},
        {"name": "x", "date": "15-12-2026", "time": "10:30"},
        {"name": "x", "date": "2026-12-15", "time": "25:00"},
        {"name": "x", "date": "", "time": "10:30"},
    ):
        assert admin.post("/api/admin/meetings", json=body).status_code == 400, body
    assert admin.delete("/api/admin/meetings/nope").status_code == 404


def test_meeting_row_accepts_neon_jsonb_and_sqlite_text():
    """Neon (psycopg) hands JSONB back as a list; SQLite stores it as JSON text. Both must parse."""
    from app.services.store import _meeting_row

    assert _meeting_row(("id", "n", "d", "2026-12-15", "10:30", [{"name": "x"}], 1.0))["agenda"] == [{"name": "x"}]
    assert _meeting_row(("id", "n", "d", "2026-12-15", "10:30", '[{"name": "x"}]', 1.0))["agenda"] == [{"name": "x"}]
    assert _meeting_row(("id", "n", "d", "2026-12-15", "10:30", None, 1.0))["agenda"] == []


def test_meeting_edit_updates_every_field(admin):
    mid = store.save_meeting("Old name", "old description", "2026-12-15", "10:30",
                             [{"name": "Old item", "description": ""}])
    r = admin.put(f"/api/admin/meetings/{mid}", json={
        "name": "New name", "description": "new description", "date": "2026-12-20", "time": "14:00",
        "agenda": [{"name": "New item", "description": "with a note"}, {"name": "", "description": ""}],
    })
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["id"] == mid and "not indexed" in m["kb"]  # SQLite: the knowledge-base step reports it skipped
    assert m["name"] == "New name" and m["date"] == "2026-12-20" and m["time"] == "14:00"
    assert m["description"] == "new description"
    assert [a["name"] for a in m["agenda"]] == ["New item"]

    rows = admin.get("/api/admin/meetings").json()["meetings"]
    assert [x["name"] for x in rows] == ["New name"] and rows[0]["agenda"][0]["description"] == "with a note"
    admin.delete(f"/api/admin/meetings/{mid}")


def test_meeting_edit_rejects_bad_input_and_missing_id(admin):
    assert admin.put("/api/admin/meetings/nope", json={"name": "x", "date": "2026-12-15", "time": "10:30"}).status_code == 404
    mid = store.save_meeting("Keep", "", "2026-12-15", "10:30", [])
    for body in ({"name": "", "date": "2026-12-15", "time": "10:30"}, {"name": "x", "date": "bad", "time": "10:30"}):
        assert admin.put(f"/api/admin/meetings/{mid}", json=body).status_code == 400, body
    rows = admin.get("/api/admin/meetings").json()["meetings"]
    assert [x["name"] for x in rows] == ["Keep"]  # a failed edit leaves the meeting untouched


def test_public_portal_splits_upcoming_and_past(client):
    """The homepage reads /api/meetings with no sign-in; soonest upcoming first, most recent past first."""
    future = store.save_meeting("Future meet", "", "2099-01-01", "10:00", [])
    past = store.save_meeting("Old meet", "", "2020-01-01", "09:00", [])
    try:
        r = client.get("/api/meetings")
        assert r.status_code == 200
        out = r.json()
        assert [m["name"] for m in out["upcoming"]] == ["Future meet"]
        assert [m["name"] for m in out["past"]] == ["Old meet"]
    finally:
        store.delete_meeting(future)
        store.delete_meeting(past)


def test_meeting_doc_lists_name_date_time_and_agenda(admin):
    from app.api.admin import _meeting_doc

    doc = _meeting_doc({"name": "Gram Sabha", "description": "Monthly meeting",
                        "date": "2026-12-15", "time": "10:30",
                        "agenda": [{"name": "Pension review", "description": "Pending applications"},
                                   {"name": "Water tank", "description": ""}]})
    assert "MEETING NOTICE" in doc and "Name: Gram Sabha" in doc
    assert "Date: 15 December 2026" in doc and "Time: 10:30 AM" in doc
    assert "1. Pension review — Pending applications" in doc and "2. Water tank" in doc


def test_public_meetings_use_india_time_at_utc_date_boundary(monkeypatch):
    from datetime import datetime, timezone
    from app.api import public
    from app.services import meetings

    class FixedClock:
        @staticmethod
        def now(tz):
            return datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(meetings, "datetime", FixedClock)
    monkeypatch.setattr(store, "list_meetings", lambda: [
        {"id": "past", "date": "2026-12-13", "time": "01:00"},
        {"id": "next", "date": "2026-12-13", "time": "02:00"},
    ])
    out = public.meetings_portal()
    assert [m["id"] for m in out["past"]] == ["past"]
    assert [m["id"] for m in out["upcoming"]] == ["next"]
