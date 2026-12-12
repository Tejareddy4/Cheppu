"""Outbound campaigns: number parsing, paced placement, calling window, opt-out, Sarvam's result webhook. Sarvam is never called."""
from datetime import datetime, timedelta, timezone

import pytest

from app import config
from app.main import app
from app.services import auth, campaigns, store

IST = timezone(timedelta(hours=5, minutes=30))
NOON = datetime(2026, 12, 14, 12, 0, tzinfo=IST)
NIGHT = datetime(2026, 12, 14, 22, 0, tzinfo=IST)
LINES = "Ramulu, 98480 12345\nLakshmi,+91 9000011111\nSita;09123456789\nbad,12345\nRamulu again,9848012345\n"


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    store._run("DELETE FROM campaign_calls")
    store._run("DELETE FROM campaigns")
    store._run("DELETE FROM call_optout")
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


@pytest.fixture
def placed(monkeypatch):
    sent = []
    monkeypatch.setattr(campaigns, "place_call", lambda call, camp: sent.append(call["mobile"]) or f"att-{len(sent)}")
    monkeypatch.setattr(config, "SARVAM_MAX_CONCURRENT", 2)
    return sent


def make(c, text=LINES):
    r = c.post("/api/admin/campaigns", json={"name": "Pension", "purpose": "Your pension letter is ready", "lang": "te-IN", "text": text})
    assert r.status_code == 200, r.text
    return r.json()


def detail(c, cid):
    return c.get(f"/api/admin/campaigns/{cid}").json()


def test_parse_numbers():
    ok, rejected = campaigns.parse_numbers("name,mobile\n" + LINES)
    assert ok == [("Ramulu", "9848012345"), ("Lakshmi", "9000011111"), ("Sita", "9123456789")]
    assert [(r["line"], r["reason"]) for r in rejected] == [(5, "no valid 10-digit mobile"), (6, "duplicate")]
    assert campaigns.parse_numbers("9848012345,Ramulu Rao")[0] == [("Ramulu Rao", "9848012345")]  # mobile first works too
    assert campaigns.normalize("5848012345") is None and campaigns.normalize("984801234") is None


def test_create_reports_rejected_and_masks_numbers(admin):
    c = make(admin)
    assert c["status"] == "draft" and c["added"] == 3 and len(c["rejected"]) == 2 and c["counts"] == {"queued": 3}
    assert c["calls"][0]["mobile"] == "******2345" and "98480" not in str(c)
    assert admin.post(f"/api/admin/campaigns/{c['id']}/numbers", json={"text": "Ravi,9848012345\nGita,9999988888"}).json()["added"] == 1  # one is a duplicate
    assert admin.get("/api/admin/campaigns").json()["campaigns"][0]["counts"] == {"queued": 4}


def test_start_places_calls_up_to_the_concurrency_limit(admin, placed):
    c = make(admin)
    assert campaigns.tick(NOON) == 0  # draft: nothing goes out
    assert admin.post(f"/api/admin/campaigns/{c['id']}/start").json()["status"] == "running"
    assert campaigns.tick(NOON) == 2 and placed == ["9848012345", "9000011111"]
    assert campaigns.tick(NOON) == 0  # both slots are busy until a result arrives
    assert detail(admin, c["id"])["counts"] == {"calling": 2, "queued": 1}


def test_pause_stops_placing(admin, placed):
    c = make(admin)
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    assert admin.post(f"/api/admin/campaigns/{c['id']}/pause").json()["status"] == "paused"
    assert campaigns.tick(NOON) == 0 and placed == []


def test_calling_window_guard(admin, placed):
    c = make(admin)
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    assert campaigns.tick(NIGHT) == 0 and not placed
    assert campaigns.tick(NOON.replace(hour=8, minute=59)) == 0
    assert campaigns.tick(NOON.replace(hour=9)) == 2


def test_opted_out_number_is_skipped(admin, placed):
    c = make(admin)
    campaigns.add_optout("9848012345")
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    assert campaigns.tick(NOON) == 2 and placed == ["9000011111", "9123456789"]
    assert detail(admin, c["id"])["counts"] == {"calling": 2, "opted_out": 1}


def test_failed_placement_is_recorded(admin, monkeypatch):
    def boom(call, camp):
        raise campaigns.CallError("Sarvam 500")

    monkeypatch.setattr(campaigns, "place_call", boom)
    c = make(admin, "Ramulu,9848012345")
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    assert campaigns.tick(NOON) == 0
    d = detail(admin, c["id"])
    assert d["calls"][0]["status"] == "failed" and d["calls"][0]["outcome"] == "Sarvam 500" and d["status"] == "done"


def _tokens(cid):
    return [r[0] for r in store._run("SELECT token FROM campaign_calls WHERE campaign_id=? ORDER BY id", (cid,), fetch=True)]


def test_webhook_updates_status_and_rejects_bad_token(admin, placed):
    c = make(admin)
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    campaigns.tick(NOON)
    t1, t2, _ = _tokens(c["id"])
    assert admin.post("/api/campaigns/webhook/not-a-token", json={"status": "connected"}).status_code == 404
    assert admin.post(f"/api/campaigns/webhook/{t1}", json={"status": "connected", "attempt_id": "other"}).status_code == 404
    body = {"status": "connected", "attempt_id": "att-1", "final_agent_variables": {"disposition": "informed"}}
    assert admin.post(f"/api/campaigns/webhook/{t1}", json=body).json() == {"ok": True}
    got = {x["status"]: x for x in detail(admin, c["id"])["calls"]}
    assert got["completed"]["outcome"] == "informed" and got["calling"]["name"] == "Lakshmi"
    # opt-out: the number joins the DNC list
    admin.post(f"/api/campaigns/webhook/{t2}", json={"status": "connected", "final_agent_variables": {"disposition": "opt_out"}})
    assert campaigns.is_optout("9000011111")
    # a redelivered webhook changes nothing
    admin.post(f"/api/campaigns/webhook/{t1}", json={"status": "failed"})
    assert detail(admin, c["id"])["counts"] == {"completed": 1, "opted_out": 1, "queued": 1}


def test_no_answer_retries_once_then_gives_up(admin, placed):
    c = make(admin, "Ramulu,9848012345")
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    campaigns.tick(NOON)
    [t] = _tokens(c["id"])
    campaigns.apply_result(campaigns.call_by_token(t), {"status": "no_answer"}, now=NOON.timestamp())  # as the webhook does, at the test's clock
    assert detail(admin, c["id"])["calls"][0]["status"] == "queued"
    assert campaigns.tick(NOON) == 0  # waits for the retry gap
    later = NOON + timedelta(hours=3)
    assert campaigns.tick(later) == 1
    admin.post(f"/api/campaigns/webhook/{t}", json={"status": "busy"})
    d = detail(admin, c["id"])
    assert d["calls"][0]["status"] == "no_answer" and d["calls"][0]["attempts"] == 2 and placed == ["9848012345"] * 2
    assert campaigns.tick(later + timedelta(hours=3)) == 0 and detail(admin, c["id"])["status"] == "done"


def test_stale_call_is_failed(admin, placed):
    c = make(admin, "Ramulu,9848012345")
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    campaigns.tick(NOON)
    campaigns.tick(NOON + timedelta(minutes=20))
    assert detail(admin, c["id"])["calls"][0]["status"] == "failed"


def test_place_call_request_shape(monkeypatch):
    for k, v in dict(SARVAM_AGENT_API_KEY="k", SARVAM_ORG_ID="org", SARVAM_WORKSPACE_ID="ws", SARVAM_OUTBOUND_APP_ID="app",
                     SARVAM_OUTBOUND_CONNECTION_ID="conn", SARVAM_OUTBOUND_FROM="+917965863004", APP_URL="https://x.test", VOICE_CALL_TO_OVERRIDE="").items():
        monkeypatch.setattr(config, k, v)
    seen = {}

    class R:
        status_code, content, text = 200, b"{}", ""

        def json(self):
            return {"attempt_id": "att-9"}

    monkeypatch.setattr(campaigns.http, "post", lambda url, **kw: seen.update(url=url, **kw) or R())
    camp = {"id": "c1", "purpose": "Letter ready", "lang": "te-IN"}
    assert campaigns.place_call({"name": "Ramulu", "mobile": "9848012345", "token": "tok"}, camp) == "att-9"
    b = seen["json"]
    assert seen["url"].endswith("/orgs/org/workspaces/ws/outbounds") and seen["headers"] == {"X-API-Key": "k"}
    assert b["user_config"] == {"user_phone_number": "+919848012345"}
    assert b["app_config"]["app_id"] == "app" and b["app_config"]["connection_config"] == {"connection_id": "conn", "agent_phone_number": "+917965863004"}
    assert b["app_config"]["agent_variables"]["citizen_name"] == "Ramulu" and b["app_config"]["agent_variables"]["call_token"] == "tok"
    assert b["webhook_config"]["url"] == "https://x.test/api/campaigns/webhook/tok"
    monkeypatch.setattr(config, "VOICE_CALL_TO_OVERRIDE", "+91 70000 00000")  # test mode
    campaigns.place_call({"name": "Ramulu", "mobile": "9848012345", "token": "tok"}, camp)
    assert seen["json"]["user_config"] == {"user_phone_number": "+917000000000"}


def test_admin_auth_required(client):
    for method, path in (("get", "/api/admin/campaigns"), ("post", "/api/admin/campaigns"), ("get", "/api/admin/campaigns/x"),
                         ("post", "/api/admin/campaigns/x/start"), ("post", "/api/admin/campaigns/x/pause"), ("post", "/api/admin/campaigns/x/numbers")):
        assert getattr(client, method)(path, **({"json": {}} if method == "post" else {})).status_code in (401, 403, 503), path


def test_event_faq_is_drafted_saved_and_sent_to_the_agent(admin, monkeypatch):
    c = make(admin)
    details = {"who": "MPDO and the Sarpanch", "when": "Friday 20 December, 10 am", "where": "Panchayat office hall", "duration": "About 2 hours", "about": ""}
    faq = admin.post(f"/api/admin/campaigns/{c['id']}/faq/draft", json={"details": details}).json()["faq"]
    assert [x["a"] for x in faq] == ["MPDO and the Sarpanch", "Friday 20 December, 10 am", "Panchayat office hall", "About 2 hours"]  # empty details skipped
    assert detail(admin, c["id"])["faq"] == []  # a draft is not saved
    faq.append({"q": "Is there food?", "a": "Tea will be served."})
    faq.append({"q": "  ", "a": "dropped: no question"})
    saved = admin.put(f"/api/admin/campaigns/{c['id']}/faq", json={"details": details, "faq": faq}).json()
    assert len(saved["faq"]) == 5 and saved["details"]["where"] == "Panchayat office hall"

    seen = {}
    monkeypatch.setattr(campaigns.http, "post", lambda url, **kw: seen.update(kw) or type("R", (), {"status_code": 200, "content": b"{}", "json": lambda s: {"attempt_id": "a"}})())
    campaigns.place_call({"name": "Ramulu", "mobile": "9848012345", "token": "tok"}, campaigns.get(c["id"], calls=False))
    sent = seen["json"]["app_config"]["agent_variables"]["faq"]
    assert "Q: Where is it? What is the place or location?\nA: Panchayat office hall" in sent and "Tea will be served." in sent


def test_open_question_is_answered_learned_and_called_back(admin, placed, monkeypatch):
    c = make(admin, "Ramulu, 9848012345")
    admin.put(f"/api/admin/campaigns/{c['id']}/faq", json={"details": {"where": "Panchayat hall"}, "faq": [{"q": "Where?", "a": "Panchayat hall"}]})
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    campaigns.tick(NOON)
    token = store._run("SELECT token FROM campaign_calls", fetch=True)[0][0]
    fv = {"disposition": "informed", "open_questions": "- Is there parking?\nnone"}
    admin.post(f"/api/campaigns/webhook/{token}", json={"status": "connected", "attempt_id": "att-1", "final_agent_variables": fv})

    open_q = [u for u in admin.get("/api/admin/calls?days=1").json()["unanswered"] if u["question"] == "Is there parking?"]
    assert len(open_q) == 1 and open_q[0]["channel"] == "outbound" and open_q[0]["call_id"]
    campaigns.tick(NOON)
    assert detail(admin, c["id"])["status"] == "done"

    r = admin.post("/api/admin/questions/answer", json={"question": "Is there parking?", "answer": "Yes, behind the hall.", "call_back": True}).json()
    assert r == {"resolved": 1, "called_back": 1}
    d = detail(admin, c["id"])
    assert {"q": "Is there parking?", "a": "Yes, behind the hall."} in d["faq"]  # learned: every later call knows it
    assert d["status"] == "running" and d["calls"][0]["status"] == "queued"
    assert not [u for u in admin.get("/api/admin/calls?days=1").json()["unanswered"] if u["question"] == "Is there parking?"]

    sent = {}
    monkeypatch.setattr(campaigns, "place_call", lambda call, camp: sent.update(call) or "att-2")
    campaigns.tick(NOON)
    assert "Is there parking?" in sent["followup"] and "behind the hall" in sent["followup"]
    admin.post(f"/api/campaigns/webhook/{token}", json={"status": "connected", "attempt_id": "att-2"})
    assert store._run("SELECT followup FROM campaign_calls", fetch=True)[0][0] is None  # delivered once


def test_faq_from_document_flags_missing_questions(admin, monkeypatch):
    c = make(admin)
    monkeypatch.setattr(config, "USE_LLM", True)
    from app.services import llm
    monkeypatch.setattr(llm, "json_call", lambda system, user, schema, **kw: schema(about="Gram Sabha", when="20 Dec, 10 am", where="School ground",
                                                                                     extra=[{"q": "Is it open to all?", "a": "Yes"}]))
    r = admin.post(f"/api/admin/campaigns/{c['id']}/faq/from-document", data={"text": "Gram Sabha on 20 Dec at 10 am, school ground."}).json()
    assert r["details"]["where"] == "School ground"
    assert set(r["missing"]) == {"who", "duration", "bring", "contact"}
    assert {"q": "Is it open to all?", "a": "Yes"} in r["faq"] and len(r["faq"]) == 4
    assert admin.post(f"/api/admin/campaigns/{c['id']}/faq/from-document", data={"text": " "}).status_code == 400
