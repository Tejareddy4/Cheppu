"""Form agent tests: folder scanning, problem->form matching, answer mapping, and the API.
Runs in mock mode (conftest), so every test exercises the local fallbacks, never Gemini."""
import pytest

from app import config
from app.main import app
from app.services import auth, form_agent, store


@pytest.fixture(autouse=True)
def admin():
    """Saved answers carry names and mobiles: only admins may list them."""
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield
    app.dependency_overrides.pop(auth.require_admin, None)


def seed_form(tid, title, keywords_en, fields, keywords_te=None, office="MRO office", active=True):
    """A minimal analyzed-form row shaped like templates.analyze() output."""
    data = {"title": title, "office": office, "documents": ["Ration card"], "form_lang": "te-IN",
            "source": f"{title}.pdf", "fields": fields,
            "i18n": {"en-IN": {"title": title, "keywords": keywords_en,
                               "fields": {f["key"]: {"label": f["label_en"], "question": f["question_en"]} for f in fields}}}}
    if keywords_te:
        data["i18n"]["te-IN"] = {"title": title, "keywords": keywords_te,
                                 "fields": {f["key"]: {"label": f["label_en"], "question": f["question_en"]} for f in fields}}
    store.save_template(tid, title, data, pdf=b"%PDF-seeded", active=active, by="test")
    return tid


def two_forms():
    pension = seed_form("fmt_pension0001", "Old Age Pension Application",
                        ["pension", "old age", "stipend"], 
                        [{"key": "applicant_name", "kind": "name", "label_en": "Applicant name", "question_en": "Your name?", "example": "Ramu"},
                         {"key": "village", "kind": "place", "label_en": "Village", "question_en": "Which village?", "example": "Ramapuram"}],
                        keywords_te=["పెన్షన్", "వృద్ధాప్య పెన్షన్"])
    water = seed_form("fmt_water000001", "Drinking Water Complaint",
                      ["water", "tap", "borewell"],
                      [{"key": "applicant_name", "kind": "name", "label_en": "Name", "question_en": "Your name?", "example": "Ramu"},
                       {"key": "description", "kind": "free", "label_en": "Problem", "question_en": "What happened?", "example": "No water"}],
                      keywords_te=["నీళ్లు", "తాగునీరు"])
    return pension, water


def test_scan_mock_reports_missing_key():
    """Without an LLM key, new PDFs are reported as failed, not silently skipped."""
    out = form_agent.scan_folder()
    assert out["indexed"] == []
    assert out["failed"], "the service folders have PDFs; they must show up"
    assert all("GEMINI_API_KEY" in f["error"] for f in out["failed"])


def test_match_fallback_english_and_telugu():
    pension, _ = two_forms()
    assert form_agent.match_form("my old age pension stopped two months ago")["form"]["id"] == pension
    assert form_agent.match_form("అమ్మకు పెన్షన్ రావడం లేదు", "te-IN")["form"]["id"] == pension


def test_match_needs_forms():
    for t in store.list_templates():  # the store is shared across the session: clear the catalog
        store.delete_template(t["id"])
    with pytest.raises(ValueError):
        form_agent.match_form("anything at all")  # empty catalog


def test_admin_uploaded_templates_join_the_catalog():
    """Admins upload formates through /admin; once active, citizens can match and fill them too."""
    admin = seed_form("tpl_admin001", "Income Certificate", ["income", "certificate"],
                      [{"key": "applicant_name", "kind": "name", "label_en": "Name", "question_en": "Name?", "example": ""},
                       {"key": "village", "kind": "place", "label_en": "Village", "question_en": "Village?", "example": ""}])
    seed_form("fmt_notyet0001", "Secret Draft Form", ["secret"], [], active=False)  # not reviewed yet
    ids = [f["id"] for f in form_agent.list_forms()]
    assert admin in ids and "fmt_notyet0001" not in ids
    assert form_agent.match_form("need an income certificate")["form"]["id"] == admin
    rec = form_agent.save_record("need an income certificate", admin, {"applicant_name": "Ramu"})
    assert rec["form_id"] == admin and rec["missing"] == ["village"]


def test_map_values_exact_and_loose_keys():
    fields = [{"key": "applicant_name", "kind": "name", "label_en": "Name", "question_en": "Name?", "example": ""},
              {"key": "village", "kind": "place", "label_en": "Village", "question_en": "Village?", "example": ""}]
    data = {"fields": fields, "form_lang": "te-IN"}
    # exact keys: fast path, no LLM even when one is available
    m = form_agent.map_values(data, {"applicant_name": "రాము", "village": " ", "extra": "x"})
    assert m == {"values": {"applicant_name": "రాము"}, "unknown": {"extra": "x"}, "missing": ["village"]}
    assert form_agent.map_values(data, {})["missing"] == ["applicant_name", "village"]


def test_fill_form_writes_via_templates(monkeypatch):
    pension, _ = two_forms()
    monkeypatch.setattr("app.services.templates.fill", lambda tid, values, pdf=None, data=None: b"%PDF-filled")
    pdf, info = form_agent.fill_form(pension, {"applicant_name": "రాము"})
    assert pdf == b"%PDF-filled"
    assert info["values"] == {"applicant_name": "రాము"}


def test_api_save_then_fill_from_record(client, monkeypatch):
    """The requested flow: store problem+answers as JSON, then the agent fills the PDF FROM the record."""
    pension, _ = two_forms()
    monkeypatch.setattr("app.services.templates.fill", lambda tid, values, pdf=None, data=None: b"%PDF-filled")
    r = client.post("/api/forms/save", json={"problem": "my pension stopped", "form_id": pension,
                                             "values": {"applicant_name": "Ramu"}, "lang": "en-IN"})
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["id"].startswith("frm_")
    assert rec["values"] == {"applicant_name": "Ramu"}
    assert rec["missing"] == ["village"]
    assert rec["problem"] == "my pension stopped"
    assert rec["status"] == "saved"
    # the record is listed
    recs = client.get("/api/forms/records").json()["records"]
    mine = next(x for x in recs if x["id"] == rec["id"])
    assert mine["form_title"] == "Old Age Pension Application"
    # no PDF before the first fill
    assert client.get(f"/api/forms/records/{rec['id']}/pdf").status_code == 404
    # fill reads the SAVED record, not the request body: empty body still fills with saved values
    r = client.post("/api/forms/fill", json={"record_id": rec["id"]})
    assert r.status_code == 200
    assert r.content == b"%PDF-filled"
    assert r.headers["x-record-id"] == rec["id"]
    assert client.get(f"/api/forms/records/{rec['id']}/pdf").content == b"%PDF-filled"
    mine = next(x for x in client.get("/api/forms/records").json()["records"] if x["id"] == rec["id"])
    assert mine["status"] == "filled"


def test_api_fill_direct_creates_record(client, monkeypatch):
    """Filling without a record saves one first, so every filled PDF is stored with its JSON."""
    pension, water = two_forms()
    monkeypatch.setattr("app.services.templates.fill", lambda *a, **k: b"%PDF-2")
    r = client.post("/api/forms/fill", json={"form_id": pension, "values": {"applicant_name": "Ramu"},
                                             "problem": "need pension"})
    assert r.status_code == 200
    recs = client.get("/api/forms/records").json()["records"]
    assert any(x["form_id"] == pension and x["problem"] == "need pension" and x["status"] == "filled" for x in recs)
    r = client.post("/api/forms/fill", json={"values": {}})  # neither id given
    assert r.status_code == 422
    assert client.get("/api/forms/records/frm_missing/pdf").status_code == 404


def test_api_forms_match_prepare(client, monkeypatch):
    pension, _ = two_forms()
    monkeypatch.setattr("app.services.templates.fill", lambda tid, values, pdf=None, data=None: b"%PDF-filled")
    r = client.get("/api/forms")
    assert r.status_code == 200
    ids = [f["id"] for f in r.json()["forms"]]
    assert pension in ids
    r = client.post("/api/forms/match", json={"problem": "pension stopped", "lang": "en-IN"})
    assert r.status_code == 200
    body = r.json()
    assert body["form"]["id"] == pension
    assert body["labels"]["applicant_name"]  # labels come back for the UI
    r = client.post("/api/forms/prepare", json={"form_id": pension, "values": {"applicant_name": "Ramu"}})
    assert r.status_code == 200
    assert r.json()["missing"] == ["village"]
    r = client.post("/api/forms/fill", json={"form_id": pension, "values": {"applicant_name": "Ramu"}})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert r.headers["x-missing-fields"] == "village"
    r = client.post("/api/forms/match", json={"problem": "x"})
    assert r.status_code == 422  # too short
    r = client.post("/api/forms/fill", json={"form_id": "fmt_missing", "values": {}})
    assert r.status_code == 404

def test_layout_fills_bordered_cells_and_ticks_the_matching_option():
    """Multi-box rows: one character per bordered cell; a printed option gets a tick in its own blank."""
    from app.services import templates

    cells = [[100, 100 + 20 * i, 18, 18] for i in range(10)]
    data = {"fields": [
        {"key": "mobile", "kind": "phone", "label_en": "", "question_en": "", "page": 0, "boxes": cells, "options": []},
        {"key": "gender", "kind": "free", "label_en": "", "question_en": "", "page": 0,
         "boxes": [[200, 100, 18, 18], [200, 200, 18, 18], [200, 300, 18, 18]],
         "options": ["Male", "Female", "Transgender"]},
        {"key": "occupation", "kind": "free", "label_en": "", "question_en": "", "page": 0,
         "boxes": [[300, 100, 20, 200]], "options": []},
    ]}
    pages = templates.layout(data, {"mobile": "98765 43210", "gender": "Female", "occupation": "Agricultural Labourer"}, 1)
    digits = [p for p in pages[0] if p["text"].isdigit()]
    assert "".join(p["text"] for p in digits) == "9876543210"  # separators stripped, one digit per bordered cell
    assert all(p["center"] for p in digits)
    ticks = [p for p in pages[0] if p["text"] == "\u2713"]
    assert len(ticks) == 1 and ticks[0]["center"] and 200 < ticks[0]["x"] < 221  # in the blank after "Female"
    words = [p for p in pages[0] if p["text"] == "Agricultural Labourer"]
    assert len(words) == 1 and not words[0]["center"]  # long text fills its single blank as before


def test_layout_ticks_the_longest_matching_option_not_a_substring():
    """'Female' contains 'male': the tick must land on Female (exact/longest match wins over Male)."""
    from app.services import templates

    data = {"fields": [{"key": "gender", "kind": "free", "label_en": "", "question_en": "", "page": 0,
                        "boxes": [[100, 100, 20, 20], [200, 100, 20, 20], [300, 100, 20, 20]],
                        "options": ["Male", "Female", "Transgender"]}]}
    pages = templates.layout(data, {"gender": "Female"}, 1)
    ticks = [p for p in pages[0] if p["text"] == "\u2713"]
    assert len(ticks) == 1 and ticks[0]["x"] == 201  # box 2 (x=200), not Male's box (x=100)


def test_layout_leaves_option_rows_alone_when_the_answer_matches_nothing():
    """An answer that is none of the printed choices must not be written across the printed row."""
    from app.services import templates

    data = {"fields": [{"key": "caste", "kind": "free", "label_en": "", "question_en": "", "page": 0,
                        "boxes": [[100, 100, 20, 20], [100, 200, 20, 20], [100, 300, 20, 20]],
                        "options": ["SC", "ST", "BC"]}]}
    pages = templates.layout(data, {"caste": "Kuruma"}, 1)  # "Kuruma" is not a printed choice
    assert pages == [[]]  # the printed row stays untouched
