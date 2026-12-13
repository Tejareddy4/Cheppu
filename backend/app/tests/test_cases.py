"""Grievance office: numbers match however they are written, cases are routed, checked and logged, services' questions and
the WhatsApp settings can be changed in /admin."""
import copy

import pytest

from app import config
from app.graph.drafter import draft_template
from app.graph.state import Conv
from app.main import app
from app.services import auth, cases, evolution, form_agent, i18n, office, service_forms, store, templates
from app.tests.test_flow import new_mobile

PROBLEM = {"applicant_name": "Ramesh", "village": "Kondapur", "mandal": "Shankarpally", "district": "Rangareddy", "since_when": "two months"}


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def _grievance(mobile: str, text: str, key: str, **extra) -> dict:
    fields = {**PROBLEM, "mobile": mobile, "description": text, **extra}
    store.add_submission(key, "en-IN", "grievance", mobile, fields, {}, "MPDO", "web")
    cases.open_case(key, "grievance", fields, "web")
    return store.get_submission(key)


def test_mobile_is_one_form_however_it_is_written():
    for raw in ("98480 12345", "+91 98480-12345", "09848012345", "0091 9848012345", "౯౮౪౮౦ ౧౨౩౪౫", "९८४८०१२३४५"):
        assert store.mobile10(raw) == "9848012345", raw
    for raw in ("", None, "12345", "1234567890", "98480123456"):
        assert store.mobile10(raw) is None, raw


def test_track_finds_a_request_saved_with_a_formatted_number(client):
    mobile = new_mobile()
    row = _grievance(f"+91 {mobile[:5]} {mobile[5:]}", "Water does not come in our street", f"trk-{mobile}:grievance")
    assert row["mobile"] == mobile
    for number, ref in ((mobile, row["ref"]), (f"0{mobile}", row["ref"].lower().replace("-", " ")), (f"{mobile[:5]}-{mobile[5:]}", row["ref"][3:])):
        hit = client.get("/api/track", params={"mobile": number, "ref": ref})
        assert hit.status_code == 200, hit.text
        assert hit.json()["department"] == "Rural Water Supply" and hit.json()["due_at"] and hit.json()["steps"][0]["kind"] == "received"
        assert "Ramesh" not in hit.text and mobile not in hit.text
    # The number alone says how many and how far, never what was asked or the reference.
    alone = client.get("/api/track", params={"mobile": mobile})
    assert [set(r) for r in alone.json()["requests"]] == [{"submitted_at", "status", "updated_at"}]
    assert row["ref"] not in alone.text
    assert client.get("/api/track", params={"mobile": mobile, "ref": "CH-000000"}).status_code == 404
    assert client.get("/api/track", params={"mobile": "123"}).status_code == 400


def test_old_rows_are_cleaned_once():
    mobile = new_mobile()
    _grievance(mobile, "No road to our colony", f"old-{mobile}:grievance")
    store._run("UPDATE submissions SET mobile=? WHERE session_id=?", (f"+91 {mobile}", f"old-{mobile}:grievance"))
    assert not store.list_submissions(mobile)
    store.set_setting("mobiles_fixed", False)
    store.fix_mobiles()
    assert store.list_submissions(mobile)


def test_pdf_form_is_found_by_its_phone_blank(client):
    data = {"title": "Ration card form", "office": "", "documents": [], "form_lang": "en-IN",
            "fields": [{"key": "contact_no", "kind": "phone", "label_en": "Contact", "question_en": "Number?", "example": "", "page": 0, "box": None}]}
    tid = store.save_template(None, "Ration card form", data, pdf=b"%PDF-", active=False)
    mobile = new_mobile()
    rec = form_agent.save_record("ration card not given", tid, {"contact_no": f"{mobile[:5]} {mobile[5:]}"}, "en-IN")
    hit = client.get("/api/track", params={"mobile": mobile, "ref": rec["ref"]}).json()
    assert hit["title"] == "Ration card form" and hit["department"] == "Civil Supplies"


def test_route_by_words():
    for text, want in (("The transformer burnt and there is no current", "electricity"), ("మా ఊరికి రోడ్డు కావాలి", "panchayat"), ("కుళాయి నీళ్లు రావడం లేదు", "water"), ("Please help me", "general")):
        assert cases.route("grievance", {"description": text})["key"] == want, text
    assert cases.route("pension_new", {})["key"] == "welfare"


def test_water_on_the_road_goes_to_the_right_department():
    """Drain, sewage and a drinking-water pipe all sound like "water on the road"; each has its own owner."""
    for text, want in (("Sewage water is overflowing from the manhole near the school", "panchayat"),
                       ("Drain is blocked and rain water is flooding our street", "panchayat"),
                       ("The drinking water pipe is leaking on the road", "water"),
                       ("Big pothole on the main road", "panchayat"),
                       ("The sewer is leaking", "panchayat"),
                       ("People keep dumping garbage near the temple", "panchayat"),
                       ("మ్యాన్‌హోల్ నుంచి మురుగు నీరు పొంగుతోంది", "panchayat"),
                       ("తాగు నీటి పైప్ లీక్ అవుతోంది", "water"),
                       ("सीवर का पानी सड़क पर बह रहा है", "panchayat")):
        assert cases.route("grievance", {"description": text})["key"] == want, text


def test_case_is_checked_forwarded_and_closed(admin, monkeypatch):
    sent = []
    monkeypatch.setattr(cases, "_send", lambda mobile, text: sent.append((mobile, text)))
    mobile = new_mobile()
    a = _grievance(mobile, "Please help me soon", f"c1-{mobile}:grievance")
    b = _grievance(mobile, "help", f"c2-{mobile}:grievance", since_when="")
    store.set_case(a["id"], due_at=1.0)
    rows = {r["id"]: r for r in admin.get("/api/admin/submissions", params={"mobile": f"+91{mobile}"}).json()}
    assert rows[a["id"]]["overdue"] and not rows[b["id"]]["overdue"] and rows[a["id"]]["department"] == "general"
    failed = " ".join(c["text"] for c in rows[b["id"]]["checks"] if not c["ok"])
    assert "Since when" in failed and "too short" in failed and a["ref"] in failed

    deps = admin.get("/api/admin/departments").json()["departments"]
    try:
        deps = [{**d, "mobile": "98480 00001"} if d["key"] == "health" else d for d in deps]
        assert admin.put("/api/admin/departments", json={"departments": deps}).status_code == 200
        assert admin.put("/api/admin/departments", json={"departments": [{**deps[0], "mobile": "12"}]}).status_code == 400
        url = f"/api/admin/submissions/{a['id']}"
        assert admin.put(f"{url}/case", json={"department": "nope"}).status_code == 400
        r = admin.put(f"{url}/case", json={"department": "health", "assignee": "Dr Rao", "priority": "urgent", "note": "Call the PHC"}).json()
        assert (r["department_name"], r["assignee"], r["priority"]) == ("Health", "Dr Rao", "urgent")
        assert sent[-1][0] == "9848000001" and "Ramesh" not in sent[-1][1] and mobile not in sent[-1][1]
    finally:
        store.set_setting("departments", None)

    assert admin.put(f"{url}/status", json={"status": "rejected"}).status_code == 400  # a reason is needed
    assert admin.put(f"{url}/status", json={"status": "closed"}).status_code == 400  # and what was done
    assert admin.put(f"{url}/status", json={"status": "closed", "note": "Doctor visited"}).status_code == 200
    assert sent[-1][0] == mobile and a["ref"] in sent[-1][1] and "Doctor visited" in sent[-1][1]
    events = admin.get(f"{url}/events").json()["events"]
    assert [e["kind"] for e in events] == ["received", "forwarded", "status"] and events[1]["by"] == "admin@example.com"
    public = admin.get("/api/track", params={"mobile": mobile, "ref": a["ref"]})
    assert "Call the PHC" not in public.text and "Dr Rao" not in public.text and "admin@example.com" not in public.text


def test_service_questions_can_be_changed(admin, monkeypatch):
    url = "/api/admin/services/grievance/form"
    form = next(s for s in admin.get("/api/admin/services").json()["services"] if s["key"] == "grievance")["form"]
    body = {k: copy.deepcopy(form[k]) for k in ("fields", "office", "documents")}
    ward = {"key": "", "label": "Ward number", "question": "Which ward do you live in?", "kind": "free", "example": "Ward 4"}
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    assert admin.put(url, json={**body, "fields": [*body["fields"], ward]}).status_code == 502  # no translator: nothing saved
    assert admin.put(url, json={**body, "fields": [f for f in body["fields"] if f["key"] != "description"]}).status_code == 400
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(templates, "translate", lambda d: {lang: {"fields": {f["key"]: {"label": f"{lang} {f['label_en']}", "question": f"{lang} {f['question_en']}"} for f in d["fields"]}} for lang in i18n.LANGS})
    body["documents"][0] = body["documents"][0].replace(" (SAMPLE - verify before use)", "")
    try:
        r = admin.put(url, json={**body, "fields": [*body["fields"], ward]})
        assert r.status_code == 200 and r.json()["fields"][-1]["key"] == "x_ward_number" and r.json()["changed"]
        te = i18n.rtype("te-IN", "grievance")
        assert te["fields"]["x_ward_number"]["question"] == "te-IN Which ward do you live in?"
        assert "SAMPLE" not in te["documents"][0] and "te-IN" not in te["documents"][0] and "SAMPLE" in te["documents"][1]
        c = Conv(id="x", lang="en-IN", request_type="grievance", fields={**PROBLEM, "mobile": "9848012345", "description": "No road", "x_ward_number": "Ward 4"})
        assert "Ward number: Ward 4" in draft_template(c).body
        service_forms.load_all()
        assert config.REQUEST_TYPES["grievance"]["fields"][-1]["key"] == "x_ward_number"
    finally:
        r = admin.delete(url)
    assert r.json()["fields"] == form["fields"] and not r.json()["changed"]


def test_whatsapp_settings(admin, monkeypatch):
    for a in office.ATTRS:
        monkeypatch.setattr(config, a, getattr(config, a))
    put = lambda values, key="": admin.put("/api/admin/settings", json={"values": values, "key": key})
    try:
        assert put({"EVOLUTION_API_URL": "ftp://x"}).status_code == 400
        r = put({"EVOLUTION_API_URL": "https://evo.example.com/", "WHATSAPP_WEBHOOK_URL": "https://cheppu.example.com/api/whatsapp/webhook"}, "super-secret-key")
        assert r.status_code == 200 and "super-secret" not in r.text and r.json()["key"] == "…-key"
        assert evolution.enabled() and config.EVOLUTION_API_URL == "https://evo.example.com" and len(config.WHATSAPP_WEBHOOK_SECRET) > 30
        assert config.WHATSAPP_WEBHOOK_SECRET not in admin.get("/api/admin/settings").text
        assert put({"EVOLUTION_API_URL": "https://other.example.com"}).status_code == 400  # would send the old key elsewhere
        assert put({"OFFICE_HELPLINE": "040 1234 5678"}).status_code == 200 and config.EVOLUTION_API_KEY == "super-secret-key"
    finally:
        store.set_setting("office", {})


def test_letter_subject_never_calls_a_drain_problem_water_supply():
    from app.graph.extractor import issue_kind

    assert issue_kind("మా వీధిలో మ్యాన్‌హోల్ పొంగి మురుగు నీరు రోడ్డు మీద పారుతోంది") is None
    assert issue_kind("Sewage water is flowing on the road") is None
    assert issue_kind("सड़क पर गड्ढा है") is None
    assert issue_kind("మా ఊరిలో తాగు నీరు రావడం లేదు") == "water"
    assert issue_kind("No drinking water for three days") == "water"
    assert issue_kind("వీధి దీపం వెలగడం లేదు") == "light"
