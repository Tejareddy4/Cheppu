"""Outbound campaigns: choosing people, the AI draft, paced placement, calling window, opt-out, Sarvam's result webhook. Sarvam is never called."""
from datetime import datetime, timedelta, timezone

import pytest

from app import config
from app.main import app
from app.services import auth, campaigns, store

IST = timezone(timedelta(hours=5, minutes=30))
NOON = datetime(2026, 12, 14, 12, 0, tzinfo=IST)
NIGHT = datetime(2026, 12, 14, 22, 0, tzinfo=IST)
PEOPLE = [("Ramulu", "9848012345", None), ("Lakshmi", "9000011111", None), ("Sita", "9123456789", None)]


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


def make(c, people=PEOPLE):
    r = c.post("/api/admin/campaigns", json={"name": "Pension", "purpose": "Your pension letter is ready", "lang": "te-IN"})
    assert r.status_code == 200, r.text
    campaigns.add_people(r.json()["id"], people)
    return detail(c, r.json()["id"])


def detail(c, cid):
    return c.get(f"/api/admin/campaigns/{cid}").json()


def test_one_call_per_number_and_numbers_are_masked(admin):
    c = make(admin)
    assert c["status"] == "draft" and c["counts"] == {"queued": 3} and not c["auto"]
    assert c["calls"][0]["mobile"] == "******2345" and "9848012345" not in str(c)
    assert campaigns.add_people(c["id"], [("Ravi", "9848012345", "can apply now"), ("Gita", "9999988888", None)]) == 1  # one number is already there
    d = detail(admin, c["id"])
    assert d["counts"] == {"queued": 4} and d["calls"][0]["followup"] == "Ravi: can apply now"


def test_people_are_chosen_by_village_by_intent_or_one_by_one(admin):
    store.save_member("9100000001", None, "Aruna", {"village": "Audpur"})
    store.save_member("9100000001", None, "Anil", {"village": "Audpur"})  # the same phone: one call
    store.save_member("9100000002", None, "Bala", {"village": "Elsewhere"})
    store.save_intent({"id": "aud1", "session_id": "aud1", "mobile": "9100000003", "name": "Chitra", "request_type": "pension_new", "outcome": "not_eligible"})
    groups = {g["key"]: g for g in admin.get("/api/admin/audience").json()["groups"]}
    assert groups["village:Audpur"]["count"] == 1 and "could not apply" in groups["intent:pension_new:not_eligible"]["label"]
    bala = admin.get("/api/admin/citizens?q=9100000002").json()["items"][0]["id"]
    pick = {"groups": ["village:Audpur"], "citizens": [bala]}
    assert admin.post("/api/admin/audience/count", json=pick).json() == {"count": 2, "opted_out": 0}
    campaigns.add_optout("9100000002")
    c = admin.post("/api/admin/campaigns", json={"name": "Camp", "purpose": "Eye camp", "details": {"where": "School"}, **pick}).json()
    assert c["added"] == 1 and c["opted_out"] == 1 and c["faq"][0]["a"] == "School"
    assert admin.post(f"/api/admin/campaigns/{c['id']}/people", json={"groups": ["intent:pension_new:not_eligible"]}).json()["added"] >= 1


def test_draft_fills_the_form_and_keeps_only_real_groups(admin, monkeypatch):
    store.save_member("9100000004", None, "Aruna", {"village": "Draftpur"})
    url, note = "/api/admin/campaigns/draft", {"description": "Tell Draftpur people about the eye camp on Friday"}
    assert admin.post(url, json=note).json()["purpose"] == note["description"]  # no AI: the note is the message
    monkeypatch.setattr(config, "USE_LLM", True)
    from app.services import llm
    monkeypatch.setattr(llm, "json_call", lambda system, user, schema, **kw: schema(name="Eye camp", purpose="There is an eye camp.", when="Friday", lang="xx",
                                                                                     groups=["village:Draftpur", "village:Invented"]))
    r = admin.post(url, json=note).json()
    assert r["groups"] == ["village:Draftpur"] and r["details"]["when"] == "Friday" and r["lang"] == "te-IN" and r["ai"]
    assert admin.post(url, json={"description": " "}).status_code == 400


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
    c = make(admin, PEOPLE[:1])
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    assert campaigns.tick(NOON) == 0
    d = detail(admin, c["id"])
    assert d["calls"][0]["status"] == "failed" and d["calls"][0]["outcome"] == "Sarvam 500" and d["status"] == "done"


class Reply:
    def __init__(self, code, body):
        self.status_code, self.body, self.content, self.text = code, body, b"{}", str(body)

    def json(self):
        return self.body


def _refused(details):
    return Reply(422, {"error": {"message": "(422) Invalid Parameter", "data": {"details": details}}})


def test_a_refused_call_keeps_the_campaign_and_shows_the_reason(admin, monkeypatch):
    wrong_agent = _refused("Agent variables '{'purpose', 'call_token'}' not found in agent variables of app 'X'")
    posts = []
    monkeypatch.setattr(campaigns.http, "post", lambda url, **kw: posts.append(url) or wrong_agent)
    c = make(admin)
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    assert campaigns.tick(NOON) == 0 and len(posts) == 1  # not tried on everyone, and never dialled without the message
    d = detail(admin, c["id"])
    assert d["status"] == "running" and d["counts"] == {"queued": 3}
    assert d["calls"][0]["attempts"] == 0 and "not found in agent variables" in d["calls"][0]["outcome"]
    monkeypatch.setattr(campaigns.http, "post", lambda url, **kw: Reply(200, {"attempt_id": "a"}))  # the setting is corrected
    assert campaigns.tick(NOON + timedelta(minutes=6)) == 2


def test_a_bad_number_fails_alone_and_can_be_called_again(admin, monkeypatch):
    monkeypatch.setattr(campaigns.http, "post", lambda url, **kw: _refused("user_config.user_phone_number: Invalid phone number `+919848012345`"))
    c = make(admin, PEOPLE[:1])
    url = f"/api/admin/campaigns/{c['id']}/retry"
    assert admin.post(url).status_code == 400
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    campaigns.tick(NOON)
    d = detail(admin, c["id"])
    assert d["status"] == "done" and d["counts"] == {"failed": 1} and "Invalid phone number" in d["calls"][0]["outcome"] and "9848012345" not in str(d)
    d = admin.post(url).json()
    assert d["status"] == "running" and d["counts"] == {"queued": 1} and d["calls"][0]["attempts"] == 0


def test_two_calls_at_a_time_across_campaigns(admin, placed):
    ids = [make(admin, [p])["id"] for p in PEOPLE]
    for i in ids:
        admin.post(f"/api/admin/campaigns/{i}/start")
    assert campaigns.tick(NOON) == 2 and campaigns.tick(NOON) == 0
    assert detail(admin, ids[2])["status"] == "running" and detail(admin, ids[2])["counts"] == {"queued": 1}  # waits its turn
    admin.post(f"/api/campaigns/webhook/{_tokens(ids[0])[0]}", json={"status": "connected"})
    assert campaigns.tick(NOON) == 1 and detail(admin, ids[2])["counts"] == {"calling": 1}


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
    c = make(admin, PEOPLE[:1])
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
    c = make(admin, PEOPLE[:1])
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
                         ("post", "/api/admin/campaigns/x/start"), ("post", "/api/admin/campaigns/x/pause"), ("post", "/api/admin/campaigns/x/people"), ("get", "/api/admin/audience"), ("post", "/api/admin/campaigns/draft")):
        assert getattr(client, method)(path, **({"json": {}} if method == "post" else {})).status_code in (401, 403, 503), path


def test_event_faq_is_drafted_saved_and_sent_to_the_agent(admin, monkeypatch):
    c = make(admin)
    details = {"who": "MPDO and the Sarpanch", "when": "Friday 20 December, 10 am", "where": "Panchayat office hall", "duration": "About 2 hours", "about": ""}
    faq = admin.post(f"/api/admin/campaigns/{c['id']}/faq/draft", json={"details": details}).json()["faq"]
    assert [x["a"] for x in faq] [:4] == ["MPDO and the Sarpanch", "Friday 20 December, 10 am", "Panchayat office hall", "About 2 hours"]  # empty details skipped
    assert any("Who can apply" in x["q"] for x in faq[4:])  # and what Cheppu knows about the service, for the admin to check
    faq = faq[:4]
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


def test_meeting_campaign_gets_the_agenda_as_questions(request):
    mid = store.save_meeting("Ramapuram Gram Sabha", "The yearly village meeting.", "2999-01-05", "10:00",
                             [{"name": "Drinking water", "description": "The new tank and its cost."}, {"name": "Roads", "description": ""}])
    request.addfinalizer(lambda: store.delete_meeting(mid))
    faq = {x["q"]: x["a"] for x in campaigns.related_faq("Ramapuram Gram Sabha. Please come to the village meeting on roads and water")}
    assert "5 January" in faq["When is Ramapuram Gram Sabha?"] and faq["What is on the agenda? What will be discussed?"] == "Drinking water; Roads"
    assert faq["What will be discussed about Drinking water?"] == "The new tank and its cost."
    assert not any("Who can apply" in q for q in faq)  # "water" in a meeting's agenda is not the complaint service
    assert campaigns.related_faq("Polio drops on Sunday") == []
    assert any("Who can apply" in x["q"] for x in campaigns.related_faq("x", "pension_new"))


@pytest.mark.parametrize("lang, name", [("te-IN", "Telugu"), ("hi-IN", "Hindi"), ("en-IN", "English"), ("ta-IN", "English")])
def test_a_call_opens_in_the_campaign_language(monkeypatch, lang, name):
    """The agent itself opens in Telugu, so every language is sent, English too; one it does not speak falls back to English."""
    seen = {}
    monkeypatch.setattr(campaigns.http, "post", lambda url, **kw: seen.update(kw) or type("R", (), {"status_code": 200, "content": b"{}", "json": lambda s: {"attempt_id": "a"}})())
    campaigns.place_call({"name": "Ramulu", "mobile": "9848012345", "token": "tok"}, {"id": "c1", "name": "x", "purpose": "y", "lang": lang, "faq": []})
    assert f"'initial_language_name': '{name}'" in str(seen["json"])


def test_the_call_token_opens_a_form_only_while_the_call_is_on(admin, placed, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")
    c = make(admin, PEOPLE[:1])
    token = store._run("SELECT token FROM campaign_calls", fetch=True)[0][0]
    start = lambda **kw: admin.post("/api/agent/tools/start_request", json={"call_id": token, "service": "income_certificate", "lang": "te", **kw}).json()["state"]
    assert start() == "FALLBACK"  # still queued
    admin.post(f"/api/admin/campaigns/{c['id']}/start")
    campaigns.tick(NOON)
    assert start() == "COLLECT"
    from app.api.agent import _session
    assert _session(token).lang == "te-IN" and _session(token).candidates["mobile"] == "9848012345" and _session(token).own_mobile is None
    store.add_submission("outbound-status:job_card", "te-IN", "job_card", "9848012345", {}, {}, "MPDO office", "phone")
    assert admin.post("/api/agent/tools/application_status", json={"call_id": token, "lang": "te", "service": "job_card"}).json()["state"] in ("ANSWERED", "CHOOSE")
    admin.post("/api/agent/tools/continue_request", json={"call_id": token, "text": "yes", "lang": "en"})
    assert _session(token).lang == "en-IN"  # the form follows the citizen into another language


def test_campaign_languages_are_the_ones_the_agent_speaks(admin):
    assert admin.post("/api/admin/campaigns", json={"name": "Pension", "purpose": "Ready", "lang": "ta-IN"}).status_code == 400


def test_open_question_is_answered_learned_and_called_back(admin, placed, monkeypatch):
    c = make(admin, PEOPLE[:1])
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
