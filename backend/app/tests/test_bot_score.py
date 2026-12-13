"""The conversation must keep its score in every area, and the rules behind it hold on their own."""
import json

import pytest

from app import config
from app.api.session import load_conv
from app.graph import classifier, extractor
from app.graph.state import Conv
from app.services import eligibility, i18n, llm, store
from app.tests import bot_score
from app.tests.conftest import say


@pytest.mark.parametrize("id_check", [False, True])  # the live site asks for an ID photo
def test_every_area_scores_above_eight(client, monkeypatch, id_check):
    monkeypatch.setattr(config, "VERIFY_DOCS", id_check)
    scores, failed = bot_score.run(client)
    assert min(scores.values()) > 8, bot_score.report(scores, failed)


def test_not_sure_is_kept_for_the_office_and_never_refuses(client):
    sid = client.post("/api/session", json={"lang": "en-IN", "service": "pension_new"}).json()["session_id"]
    for t in ("unsure", "I don't know", "no", "no"):
        r = say(client, sid, t)
    r = say(client, sid, "no")
    assert r["step"] == "COLLECT" and "office will check" in r["reply"] and "look eligible" not in r["reply"]
    rec = eligibility.record(load_conv(sid))
    assert rec["reason"] is None and {"label": "Pension type", "value": "Not sure"} in rec["answers"]
    assert eligibility.facts(load_conv(sid), "en-IN") == {}  # not written into the letter as a type of pension
    q = next(q for q in eligibility.rules("pension_new")["questions"] if q["key"] == "age")
    assert eligibility.parse(q, "I don't know exactly, 60", "en-IN") == 60


def test_every_language_has_the_new_lines():
    for lang in i18n.LANGS:
        for key in ("heard_facts", "not_sure", "office_checks", "need_person", "call_office", "unsupported"):
            assert lang == "en-IN" or i18n.ui(lang, key) != i18n.ui("en-IN", key), (lang, key)
        assert eligibility.is_unsure(i18n.ui(lang, "not_sure"), lang)


def test_facts_are_dropped_when_the_person_says_no(client):
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    r = say(client, sid, "My mother is a 62 year old widow in Ramapuram, she needs a new pension")
    assert "Age: 62" in r["reply"] and "Age: 62" in r["display_prompt"] and "Ramapuram" in r["reply"]
    r = say(client, sid, "no")
    c = load_conv(sid)
    assert r["step"] == "DESCRIBE" and not c.candidates and not c.eligibility and not c.fields
    say(client, sid, "My mother is a 45 year old and needs an old age pension")
    r = say(client, sid, "yes")
    assert r["step"] == "NOT_ELIGIBLE" and "57" in r["reply"]


def test_two_ages_or_a_length_of_time_are_not_taken_as_the_age():
    assert "age" not in eligibility.said("pension_new", "I am 30 years old and my mother is 62 years old")
    assert "age" not in eligibility.said("pension_new", "I applied 20 years ago for a pension")


def test_the_model_can_only_add_answers_the_person_said(monkeypatch):
    text = "My mother is sixty two, her husband died, we do not own any car, the problem is near the temple"
    reply = {"fields": {}, "answers": [
        {"key": "age", "value": "62", "quote": "my mother is sixty two"}, {"key": "vehicle", "value": "no", "quote": "we do not own any car"},
        {"key": "income_ok", "value": "yes", "quote": "we are poor"},  # never said
        {"key": "land_over", "value": "maybe", "quote": "my mother"}, {"key": "invented", "value": "yes", "quote": "my mother"}]}
    monkeypatch.setattr(extractor.config, "USE_LLM", True)
    monkeypatch.setattr(llm, "json_call", lambda s, u, schema, **kw: schema.model_validate(reply))
    out = extractor.extract(text, Conv(id="m", lang="en-IN", request_type="pension_new"), "all")
    assert out["answers"] == {"age": 62, "vehicle": "no"}


def test_a_form_is_found_by_its_everyday_name(monkeypatch):
    seen = {}

    def model(system, user, schema, **kw):
        seen["system"] = system
        return schema(types=[], unsupported=True)

    form = {"title_en": "Application for New Food Security Card", "keywords": ["ration card"], "fields": [], "template_id": "x"}
    monkeypatch.setitem(classifier.offered.__globals__["REQUEST_TYPES"], "tpl_x", form)
    for lang in i18n.LANGS:
        monkeypatch.setitem(i18n.pack(lang)["types"], "tpl_x", {"title": form["title_en"], "keywords": form["keywords"]})
    monkeypatch.setattr(classifier.config, "USE_LLM", True)
    monkeypatch.setattr(llm, "json_call", model)
    assert classifier.classify("I want to get a ration card").types == ["tpl_x"]  # the model missed it
    assert "people also say: ration card" in seen["system"]


def test_names_alike_are_one_person_and_one_letter_is_not(client):
    store.save_member("9100009999", None, "Lakshmi Devi", {"village": "Secretpur"})
    for name, known in (("lakshmi devi", True), ("Lakshmi Bai", False), ("L", False), ("Devi", False)):
        sid = client.post("/api/session", json={"lang": "en-IN", "service": "pension_stopped"}).json()["session_id"]
        for t in ("for two months", "nothing", "9100009999", "yes", name):
            r = say(client, sid, t)
        assert "not hear" not in r["reply"] or len(name) < 2
        assert ("Secretpur" in json.dumps(r)) is known, name
