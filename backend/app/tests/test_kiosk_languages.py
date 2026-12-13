"""Language switches refresh the pending step without consuming citizen answers."""
import json
import re

import pytest

from app import config
from app.graph.planner import run_turn
from app.graph.state import Conv
from app.graph.drafter import draft_template
from app.services import eligibility, i18n, verify


def assert_copy_tree(source, translated, path=""):
    if isinstance(source, dict):
        missing = set(source) - set(translated)
        assert not missing, f"{path}: missing translation keys {sorted(missing)}"
        for key, value in source.items():
            assert_copy_tree(value, translated[key], f"{path}/{key}")
    elif isinstance(source, list):
        if path.endswith("/keywords"):
            assert translated and all(isinstance(word, str) and word.strip() for word in translated), path
            return
        assert len(source) == len(translated), path
        for index, value in enumerate(source):
            assert_copy_tree(value, translated[index], f"{path}/{index}")
    elif isinstance(source, str):
        assert isinstance(translated, str) and (translated.strip() or not source.strip()), path
        assert sorted(re.findall(r"\{[^{}]+\}", source)) == sorted(re.findall(r"\{[^{}]+\}", translated)), path


def language_maps(node):
    if isinstance(node, dict):
        if isinstance(node.get("en-IN"), str):
            yield node
        else:
            for value in node.values():
                yield from language_maps(value)
    elif isinstance(node, list):
        for value in node:
            yield from language_maps(value)


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_shipped_kiosk_copy_is_complete(lang):
    packs = json.loads((config.APP_DIR / "data/i18n.json").read_text(encoding="utf8"))
    assert_copy_tree(packs["en-IN"]["ui"], packs[lang]["ui"], lang)
    for path in config.SERVICES_DIR.glob("*/text.json"):
        packs = json.loads(path.read_text(encoding="utf8"))
        assert lang in packs, str(path)
        assert_copy_tree(packs["en-IN"], packs[lang], f"{lang}/{path.parent.name}")
    for path in config.SERVICES_DIR.glob("*/eligibility.json"):
        for labels in language_maps(json.loads(path.read_text(encoding="utf8"))):
            assert lang in labels, f"{path}: {labels['en-IN']}"
            assert_copy_tree(labels["en-IN"], labels[lang], f"{lang}/{path.parent.name}")


@pytest.mark.parametrize("lang", i18n.LANGS)
@pytest.mark.parametrize("step", ["DESCRIBE", "CONFIRM_TYPE", "ELIGIBILITY", "COLLECT", "CONFIRM_VALUE", "SUMMARY", "LETTER_LANG", "REVIEW", "DONE"])
def test_switch_refreshes_current_step_and_preserves_answers(lang, step):
    c = Conv(id="language-test", lang="en-IN", step=step, request_type="pension_new",
             current_field="pension_type" if step == "ELIGIBILITY" else "applicant_name", fields={"mobile": "-", "applicant_name": "Lakshmi", "village": "Ramapuram", "mandal": "Mandal", "district": "District"},
             candidates={"applicant_name": "Lakshmi"}, eligibility={"answers": {}}, letter_lang="en-IN")
    if step in ("REVIEW", "DONE"):
        c.letter = draft_template(c)
    fields, candidates = dict(c.fields), dict(c.candidates)
    letter = c.letter.model_dump(exclude={"readback"}) if c.letter else None
    out = run_turn(c, event="lang", lang=lang)
    c = out["conv"]
    assert c.lang == lang and c.step == step
    assert c.fields == fields and c.candidates == candidates
    assert c.eligibility == {"answers": {}}
    assert c.letter_lang == "en-IN"
    if letter:
        assert c.letter.model_dump(exclude={"readback"}) == letter
    choices = out.get("choices", [])
    if step == "DESCRIBE":
        assert {x["label"] for x in choices} == {i18n.rtype(lang, x["value"])["title"] for x in choices}
    elif step in ("CONFIRM_TYPE", "CONFIRM_VALUE"):
        assert choices[0]["label"] == i18n.ui(lang, "yes")
        assert choices[1]["label"] == i18n.ui(lang, "no")
    elif step == "ELIGIBILITY":
        question = eligibility.question(c)
        assert question["question"] in out["reply"]
        assert {x["label"] for x in question["options"]} <= {x["label"] for x in choices}
    elif step == "COLLECT":
        assert i18n.field(lang, "pension_new", "applicant_name")["question"] in out["reply"]
    elif step == "SUMMARY":
        assert choices[0]["label"] == i18n.ui(lang, "all_ok")
    elif step == "REVIEW":
        assert c.letter.readback in out["reply"]
        if lang != "en-IN":
            assert i18n.rtype(lang, "pension_new")["subject"].split("{")[0] in c.letter.readback
    elif step == "DONE":
        assert i18n.rtype(lang, "pension_new")["documents"][0].split(" (SAMPLE")[0] in out["reply"]


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_verification_actions_follow_selected_language(lang):
    c = Conv(id="verification-language", lang=lang, verification={"stage": "asked", "required_doc": "aadhaar"})
    assert verify._doc_display("aadhaar", lang) in verify.ask_reply(c)
    assert verify.later_label(c) == i18n.ui(lang, "verify_later")
    if lang != "en-IN":
        assert verify.later_label(c) != "I'll do it later"


def test_switch_refreshes_official_verification_explanation_without_changing_verdict():
    c = Conv(id="verification-copy", lang="en-IN", step="COLLECT", request_type="pension_new", current_field="applicant_name",
             eligibility={"answers": {"pension_type": "old_age", "age": 40}},
             verification={"stage": "done", "eligible": False, "min_age": 57, "required_doc": "aadhaar", "checked_at": 123})
    original = dict(c.verification)
    c = run_turn(c, event="lang", lang="ta-IN")["conv"]
    assert {key: c.verification[key] for key in original} == original
    assert c.verification["criteria"] == eligibility.about("pension_new", "ta-IN")
    assert c.verification["reason"] == eligibility.failed("pension_new", c.eligibility["answers"], "ta-IN")


def test_spoken_language_change_reuses_the_existing_pdf(monkeypatch, tmp_path):
    from app.services import pdf

    c = Conv(id="cached-language-letter", lang="en-IN", request_type="pension_new", fields={"applicant_name": "Lakshmi", "village": "Ramapuram"}, letter_lang="en-IN")
    c.letter = draft_template(c)
    calls = []
    def render(sid, letter):
        calls.append(sid)
        (tmp_path / f"{sid}.pdf").write_bytes(b"test PDF")
    monkeypatch.setattr(pdf, "PDF_DIR", tmp_path)
    monkeypatch.setattr(pdf, "make_pdf", render)
    monkeypatch.setattr(pdf, "_rendered", {})
    assert pdf.ensure_pdf(c.id, c.letter)
    c.letter.readback = "தமிழில் படித்துக் காட்டுகிறேன்"
    assert not pdf.ensure_pdf(c.id, c.letter)
    assert len(calls) == 1
    c.letter.body += " Changed facts."
    assert pdf.ensure_pdf(c.id, c.letter)
