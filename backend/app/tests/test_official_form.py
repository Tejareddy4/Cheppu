"""A built-in service hands in its official government form, filled with the citizen's answers, not a plain letter."""
import io

import pytest
from app import config
from app.graph import drafter
from app.graph.state import Conv
from app.services import pdf, store, templates
from app.tests.conftest import say
from app.tests.test_submit import _blank_pdf, _chromium_ok

FIELDS = [("mobile", "phone"), ("applicant_name", "name"), ("father_or_husband_name", "name"), ("village", "place"), ("mandal", "place"),
          ("mandal_2", "free"), ("district", "place"), ("total_income", "number"), ("purpose_of_certificate", "free")]
ANSWERS = {"mobile": "9848012345", "applicant_name": "Ramulu", "village": "Ramapuram", "mandal": "Shankarpally", "district": "Rangareddy",
           "income_source": "Farming", "annual_income": "80000", "purpose": "Scholarship"}


@pytest.fixture
def income_form():
    fields = [{"key": k, "kind": kind, "label_en": k, "question_en": k, "example": "SAMPLE VALUE", "page": 0, "box": [100, 60 + 30 * i, 150, 14]}
              for i, (k, kind) in enumerate(FIELDS)]
    data = {"title": "Income Certificate", "office": "Tahsildar", "documents": [], "form_lang": "en-IN", "service": "income_certificate",
            "source": "income-general.pdf", "fields": fields, "i18n": {"en-IN": {"title": "Income Certificate", "keywords": [], "fields": {}}}}
    tid = store.save_template("fmt_income_test", data["title"], data, pdf=_blank_pdf())
    templates.register("fmt_income_test", data)
    yield "fmt_income_test"
    templates.unregister("fmt_income_test")
    store.delete_template("fmt_income_test")


def _conv() -> Conv:
    return Conv(id="official-form", lang="en-IN", step="DRAFT", request_type="income_certificate", fields=dict(ANSWERS))


def _text(data: bytes) -> str:
    from pypdf import PdfReader

    return " ".join(PdfReader(io.BytesIO(data)).pages[0].extract_text().split())


def test_every_service_names_a_form_that_exists():
    for key, rt in config.REQUEST_TYPES.items():
        if form := rt.get("form"):
            assert (config.SERVICES_DIR / key / "forms" / form["file"]).exists(), key


def test_income_certificate_uses_the_official_form(income_form):
    c = _conv()
    drafter.drafter_node({"conv": c})
    assert c.letter.template_id == income_form
    v = c.letter.values
    assert v["total_income"] == "80000" and v["purpose_of_certificate"] == "Scholarship"
    assert v["mandal"] == v["mandal_2"] == "Shankarpally"
    assert "father_or_husband_name" not in v and "SAMPLE VALUE" not in v.values()  # not asked: left blank, never the example


def test_a_letter_is_still_written_without_the_form():
    c = _conv()
    drafter.drafter_node({"conv": c})
    assert c.letter.template_id is None and c.letter.body


def test_filled_form_downloads_from_the_website(client, income_form):
    if not _chromium_ok():
        pytest.skip("Playwright Chromium cannot launch")
    c = _conv()
    drafter.drafter_node({"conv": c})
    c.step = "REVIEW"
    store.save(c.id, c.model_dump_json())
    r = say(client, c.id, "yes")
    assert r["letter_ready"], r
    got = client.get(f"/api/session/{c.id}/letter.pdf?download=1")
    assert got.status_code == 200 and got.headers["content-disposition"].startswith("attachment")
    assert "Ramulu" in _text(got.content) and "SAMPLE VALUE" not in _text(got.content)
    saved = store.get_submissions(c.id)[0]
    assert "Ramulu" in _text(store.submission_pdf(saved["id"]))  # the office gets the same filled form


def test_broken_form_falls_back_to_the_letter(income_form, monkeypatch):
    if not _chromium_ok():
        pytest.skip("Playwright Chromium cannot launch")
    c = _conv()
    drafter.drafter_node({"conv": c})
    monkeypatch.setattr(templates, "fill", lambda *a, **k: 1 / 0)
    assert pdf.make_pdf("official-form-broken", c.letter).read_bytes().startswith(b"%PDF")


def test_long_names_shrink_into_their_blank():
    if not _chromium_ok():
        pytest.skip("Playwright Chromium cannot launch")
    from playwright.sync_api import sync_playwright

    long = "Venkata Satyanarayana Lakshmi Narasimha Reddy Chowdary Garu"
    boxes = [([10, 10, 150, 12], "Ravi"), ([10, 40, 150, 12], long), ([10, 70, 150, 40], long + " " + long), ([10, 130, 20, 12], long)]
    page_boxes: list[dict] = []
    for box, text in boxes:
        templates._put(page_boxes, box, text)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.set_content(templates._OVERLAY.render(w=595, h=842, pages=[page_boxes], fonts=[]))
        page.evaluate(templates._FIT)
        got = page.evaluate("""() => [...document.querySelectorAll('.v')].map(e => { const a = e.getBoundingClientRect(), b = e.firstElementChild.getBoundingClientRect();
            return {inside: b.left >= a.left - 1 && b.right <= a.right + 1 && b.top >= a.top - 1 && b.bottom <= a.bottom + 1, size: parseFloat(e.style.fontSize), wrap: e.classList.contains('wrap')}; })""")
        browser.close()
    assert all(g["inside"] for g in got), got
    assert got[0]["size"] > 8 and got[2]["wrap"] and got[2]["size"] >= 7


def test_option_row_gets_only_the_tick_and_dates_split():
    row = {"key": "gender", "page": 0, "boxes": [[100, 10, 20, 20], [200, 10, 20, 20]], "options": ["Male", "Female"]}
    day = {"key": "application_date", "page": 0, "boxes": [[10, 50, 21, 11], [40, 50, 24, 11], [80, 50, 14, 11]], "options": []}
    cells = {"key": "ration", "page": 0, "boxes": [[i * 20, 90, 20, 20] for i in range(4)], "options": []}
    out = templates.layout({"fields": [row, day, cells]}, {"gender": "Female", "application_date": "15/06/2026", "ration": "WA-12"}, 1)[0]
    assert [x["text"] for x in out] == ["✓", "15", "06", "26", "W", "A", "1", "2"]
