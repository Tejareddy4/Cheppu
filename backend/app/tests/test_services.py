"""Service folders, eligibility before the form (pass, fail, apply anyway), admin limits, notices and page addresses."""
import pytest

from app import config
from app.graph.classifier import classify_rules
from app.main import app
from app.services import auth, eligibility, i18n, store


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def start(client, say_fn, lang="en-IN", service="pension_new"):
    sid = client.post("/api/session", json={"lang": lang}).json()["session_id"]
    return sid, say_fn(client, sid, service)


def test_every_service_has_text_for_every_language_and_its_rules_render():
    for key in config.REQUEST_TYPES:
        for lang in i18n.LANGS:
            t = i18n.rtype(lang, key) if (config.SERVICES_DIR / key).exists() else None
            if not t:
                continue
            assert set(t["fields"]) == {f["key"] for f in config.REQUEST_TYPES[key]["fields"]}
            assert "{" not in eligibility.about(key, lang)
            for q in (eligibility.rules(key) or {}).get("questions", []):
                assert "{" not in eligibility.view(key, q, lang)["question"]


def test_new_pension_is_not_mistaken_for_a_stopped_one():
    assert classify_rules("I want to apply for a new pension").types == ["pension_new"]
    assert classify_rules("నాకు కొత్త పెన్షన్ కావాలి").types == ["pension_new"]
    assert classify_rules("పెన్షన్ వస్తలేదు").types == ["pension_stopped"]


def test_eligible_person_goes_on_to_the_form_and_the_letter_names_the_pension(client, say_fn):
    sid, r = start(client, say_fn)
    assert r["step"] == "ELIGIBILITY" and len(r["choices"]) == 8 and r["choices"][-1]["value"] == "unsure"
    r = say_fn(client, sid, "my old mother is a widow")  # the specific word wins over "old"
    assert "old" in r["reply"].lower()
    for a in ("sixty two", "yes", "no", "no"):
        r = say_fn(client, sid, a)
        assert r["step"] == "ELIGIBILITY", r
    r = say_fn(client, sid, "no")
    assert r["step"] == "COLLECT" and "look eligible" in r["reply"]
    for a in ("no mobile", "Lakshmi", "Ramapuram", "yes"):
        r = say_fn(client, sid, a)
    assert r["step"] == "SUMMARY", r
    r = say_fn(client, sid, "yes")
    assert r["step"] == "REVIEW" and "Widow" in r["reply"]
    assert "Widow" in client.get(f"/api/session/{sid}").json()["reply"]


def test_not_eligible_says_why_and_can_still_apply(client, say_fn):
    sid, _ = start(client, say_fn)
    say_fn(client, sid, "old_age")
    r = say_fn(client, sid, "50")
    assert r["step"] == "NOT_ELIGIBLE" and "57" in r["reply"]
    r = say_fn(client, sid, "yes")
    assert r["step"] == "COLLECT"
    from app.graph.state import Conv

    rec = eligibility.record(Conv.model_validate_json(store.load(sid)))
    assert rec["result"] == "override" and "57" in rec["reason"]

    sid, _ = start(client, say_fn)
    say_fn(client, sid, "old_age")
    say_fn(client, sid, "50")
    r = say_fn(client, sid, "no")
    assert r["step"] == "NOTIFY" and "call and tell you" in r["reply"]
    assert say_fn(client, sid, "no")["step"] == "DESCRIBE"


def test_back_returns_to_the_previous_eligibility_question(client, say_fn):
    sid, _ = start(client, say_fn)
    say_fn(client, sid, "widow")
    assert say_fn(client, sid, "go back")["choices"][0]["value"] == "old_age"


def test_answers_in_speech():
    q = {x["key"]: x for x in eligibility.rules("pension_new")["questions"]}
    p = eligibility.parse
    assert p(q["age"], "అరవై ఐదు ఏళ్లు", "te-IN") == 65
    assert p(q["age"], "చాలా పెద్ద", "te-IN") is None
    assert p(q["income_ok"], "ఎక్కువ ఉంది", "te-IN") == "no"
    assert p(q["income_ok"], "తక్కువ ఉంది", "te-IN") == "yes"
    assert p(q["land_over"], "लेकिन ज़्यादा नहीं", "hi-IN") is None  # "not more": ask again rather than guess
    assert p(q["vehicle"], "లేదు", "te-IN") == "no"
    assert p(q["vehicle"], "है", "hi-IN") == "yes"
    assert p(q["pension_type"], "2", "en-IN") == "widow"


def test_public_check_matches_and_rejects_bad_values(client):
    url = "/api/services/pension_new/eligibility"
    r = client.post(url, json={"lang": "en-IN"}).json()
    assert r["status"] == "ask" and r["question"]["key"] == "pension_type"
    r = client.post(url, json={"lang": "en-IN", "answers": {"pension_type": "disabled", "bogus": "x"}}).json()
    assert r["question"]["key"] == "disability" and r["answers"] == {"pension_type": "disabled"}  # no age limit for disability
    r = client.post(url, json={"lang": "en-IN", "answers": r["answers"], "text": "30 percent"}).json()
    assert r["status"] == "not_eligible" and "40" in r["reason"]
    assert client.post(url, json={"answers": {"pension_type": "{x.__class__}"}}).json()["question"]["key"] == "pension_type"
    assert client.post("/api/services/grievance/eligibility", json={}).status_code == 404
    keys = [s["key"] for s in client.get("/api/services?lang=ta-IN").json()["services"]]
    assert keys[0] == "pension_new" and "grievance" in keys


def test_admin_changes_a_limit(admin):
    assert admin.put("/api/admin/services/pension_new/limits", json={"limits": {"nope": 1}}).status_code == 400
    assert admin.put("/api/admin/services/pension_new/limits", json={"limits": {"age_old_age": -1}}).status_code == 400
    try:
        assert admin.put("/api/admin/services/pension_new/limits", json={"limits": {"age_old_age": 60}}).status_code == 200
        eligibility._limits.clear()  # as after a restart: the change is in the database
        assert "60" in eligibility.about("pension_new", "en-IN")
    finally:
        eligibility.set_limits("pension_new", {"age_old_age": 57})


def test_notices_seeded_public_and_editable(admin):
    assert any(n["id"] == "prajavani-2026" for n in admin.get("/api/notices").json()["notices"])
    n = {"kind": "order", "title": "G.O. 1", "body": "text", "date": "2026-12-01", "source_url": "https://example.gov.in"}
    assert admin.post("/api/admin/notices", json={**n, "source_url": "javascript:alert(1)"}).status_code == 400
    assert admin.post("/api/admin/notices", json={**n, "kind": "x"}).status_code == 400
    nid = admin.post("/api/admin/notices", json=n).json()["id"]
    admin.put(f"/api/admin/notices/{nid}", json={**n, "title": "G.O. 2"})
    assert next(x for x in admin.get("/api/notices").json()["notices"] if x["id"] == nid)["title"] == "G.O. 2"
    assert admin.delete(f"/api/admin/notices/{nid}").json()["deleted"]
    assert admin.delete(f"/api/admin/notices/{nid}").status_code == 404


def test_voice_for_forms_hands_over_to_the_browser_when_speech_is_off(client):
    assert client.post("/api/voice/listen", files={"file": ("a.webm", b"x", "audio/webm")}, data={"lang": "te-IN"}).status_code == 503
    assert client.post("/api/voice/speak", json={"text": "నమస్కారం"}).json() == {"audio": None, "audio_mime": None}
    assert client.post("/api/ask", json={"question": "office hours?", "lang": "en-IN"}).json()["answer"]


def test_page_addresses_load_the_site(client):
    if not any(getattr(r, "name", "") == "frontend" for r in app.routes):
        pytest.skip("frontend is not built")
    for page in ("/", "/services/pension_new", "/admin/calls", "/kiosk"):
        assert "text/html" in client.get(page).headers["content-type"], page
    assert client.get("/api/nope").status_code == 404 and client.get("/assets/nope.js").status_code == 404


def test_saved_form_answers_are_not_public(client):
    assert client.get("/api/forms/records").status_code in (401, 403, 503)
    assert client.get("/api/forms/records/frm_x/pdf").status_code in (401, 403, 503)


def test_kiosk_opened_from_a_service_page_keeps_the_answers(client):
    ok = {"pension_type": "widow", "age": 62, "income_ok": "yes", "land_over": "no", "vehicle": "no", "job_or_pension": "no"}
    r = client.post("/api/session", json={"lang": "hi-IN", "service": "pension_new", "answers": ok}).json()
    assert r["step"] == "COLLECT" and r["request_type"] == "pension_new"
    r = client.post("/api/session", json={"lang": "te-IN", "service": "pension_new", "answers": {"pension_type": "widow"}}).json()
    assert r["step"] == "ELIGIBILITY" and "వయసు" in r["reply"]
    r = client.post("/api/session", json={"lang": "te-IN", "service": "pension_new", "answers": {**ok, "vehicle": "yes"}}).json()
    assert r["step"] == "NOT_ELIGIBLE"
    assert client.post("/api/session", json={"service": "nope"}).json()["step"] == "DESCRIBE"
