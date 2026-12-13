import pytest

from app.graph import extractor
from app.graph.confirmer import interpret
from app.graph.planner import advance, detect_command
from app.graph.state import Conv
from app.services import llm, village_match


def test_self_fill_requires_rule_evidence_and_no_relation():
    assert extractor.extract_all_rules("my mother has not got her pension", "pension_stopped", "en-IN")["extras"].get("self") is None
    assert extractor.extract_all_rules("I am not getting my pension", "pension_stopped", "en-IN")["extras"].get("self") == "1"
    self_conv = Conv(id="self", request_type="pension_stopped", fields={"mobile": "9000000000", "applicant_name": "Ramu"}, extras={"self": "1"})
    advance(self_conv)
    assert self_conv.fields["beneficiary_name"] == "Ramu"
    relation_conv = Conv(id="relation", request_type="pension_stopped", fields={"mobile": "9000000000", "applicant_name": "Ramu"}, extras={"self": "1", "relation_present": "1"},
                         candidates={"since_when": "two months", "description": "x"})
    advance(relation_conv)
    assert "beneficiary_name" not in relation_conv.fields
    assert relation_conv.current_field == "beneficiary_name"


@pytest.mark.parametrize("bad", ["yes", "no", "ok", "umm", "hmm hmm", "change the village name", "go back"])
def test_candidate_validation_rejects_noise_commands_and_yes_no(bad):
    c = Conv(id="validate", request_type="pension_stopped", current_field="applicant_name")
    assert extractor.validate_candidate(bad, "applicant_name", c) is None
    c.last_reply = "Please tell me your full name"
    assert extractor.validate_candidate("tell me your full name", "applicant_name", c) is None


def test_place_match_returns_session_script_and_implied_values():
    row = next(r for r in __import__("app.config", fromlist=["VILLAGES"]).VILLAGES if r["village_en"] == "Ramapuram")
    assert extractor._place("village", "Ramapuram", {}, "en-IN") == row["village_en"]
    out = {}
    extractor._place("village", "Ramapuram", out, "en-IN")
    assert out["implied"] == {"mandal": row["mandal_en"], "district": row["district_en"]}
    assert village_match.match("village", "unlisted totally different place") is None


def test_unlisted_place_stays_raw_after_rejection():
    c = Conv(id="raw", request_type="pension_stopped", current_field="mandal", lang="en-IN", extras={"raw_mandal": "1"})
    ext = extractor.extract_field_rules("Pedapalem", c.request_type, "mandal", c)
    assert ext["fields"]["mandal"] == "Pedapalem"


def test_command_match_requires_standalone_command_phrase():
    assert detect_command("near the bus stop", "en-IN") is None
    assert detect_command("ten days back", "en-IN") is None
    assert detect_command("back side of the temple", "en-IN") is None
    assert detect_command("go back", "en-IN") == "back"


def test_description_does_not_prefill_location_detail_or_second_type_description():
    ext = extractor.extract_all_rules("The water is not coming in our street", "water_or_streetlight_complaint", "en-IN")
    assert "location_detail" not in ext["fields"]
    c = Conv(id="second", request_type="water_or_streetlight_complaint", fields={"mobile": "9000000000", "applicant_name": "Ramu", "village": "X", "mandal": "Y", "district": "Z"})
    advance(c)
    assert c.current_field == "location_detail"  # must be asked explicitly


def test_short_confirmation_correction_and_choices_are_scoped():
    c = Conv(id="correct", step="CONFIRM_VALUE", request_type="pension_stopped", current_field="applicant_name", candidates={"applicant_name": "Ramu"})
    from app.graph.planner import _after_confirm
    from app.graph.state import TurnState
    result = _after_confirm({"conv": c, "text": "Somu", "decision": {"intent": "unclear"}})
    assert result["next"] == "extractor" and c.extras.get("raw_applicant_name") == "Ramu"
    c.step = "SUMMARY"
    c.last_choices = [{"value": "x", "label": "x"}]
    assert interpret("2", c)["intent"] != "choice"


def test_survey_numbers_and_english_since_rules():
    c = Conv(id="number", request_type="land_record_correction", current_field="survey_number")
    assert extractor.extract_field_rules("survey number one twenty three by four", c.request_type, "survey_number", c)["fields"]["survey_number"] == "123/4"
    assert extractor._survey_number("సర్వే నంబర్ నూట ఇరవై మూడు బై నాలుగు") == "123/4"
    c = Conv(id="since", request_type="pension_stopped", current_field="since_when", lang="en-IN")
    assert extractor.extract_all_rules("my pension stopped since two months", c.request_type, c.lang)["fields"]["since_when"] == "since two months"


def test_llm_name_must_be_grounded_and_free_fields_keep_user_words(monkeypatch):
    from app import config
    from app.graph.extractor import LLMExtraction
    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(llm, "json_call", lambda *a, **k: LLMExtraction(fields={"applicant_name": "Invented Person", "since_when": "rewritten"}))
    c = Conv(id="ground", request_type="pension_stopped", current_field="applicant_name", lang="en-IN")
    got = extractor.extract("my name is Ramu", c, "field")
    assert got["fields"].get("applicant_name") == "Ramu"
    c.current_field = "since_when"
    assert extractor.extract("for two months", c, "field")["fields"]["since_when"] == "for two months"
    assert extractor.clean_value("her Lakshmamma") == "Lakshmamma"
    assert extractor.clean_value("our village is Chintalapadu") == "Chintalapadu"


def test_unlisted_summary_village_clears_old_implied_places():
    from app.graph.planner import _after_extract
    c = Conv(id="summary-village", request_type="water_or_streetlight_complaint", current_field="village", fields={"mobile": "9000000000", "applicant_name": "Ramu", "village": "Old", "mandal": "OldMandal", "district": "OldDistrict"})
    _after_extract({"conv": c, "extraction": {"fields": {"village": "Unlisted"}, "extras": {}}, "extract_mode": "field"})
    assert "mandal" not in c.fields and "district" not in c.fields
    assert c.fields["village"] == "Unlisted"
    c.fields.update(location_detail="temple", since_when="two months", description="x")
    advance(c)
    assert c.current_field == "mandal"


def test_live_prompt_and_silence_window(monkeypatch):
    from app import config
    from app.api import live
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"name": "token"}
    monkeypatch.setattr(config, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(config, "LIVE_SILENCE_MS", 1234)
    monkeypatch.setattr(live.httpx, "post", lambda *a, **k: Response())
    from app.graph.state import Conv
    monkeypatch.setattr(live, "load_conv", lambda sid: Conv(id=sid, lang="te-IN"))
    result = live.create_live("live-test")
    prompt = result["setup"]["setup"]["systemInstruction"]["parts"][0]["text"]
    assert "Use only the Telugu script" in prompt
    assert result["setup"]["setup"]["realtimeInputConfig"]["automaticActivityDetection"]["silenceDurationMs"] == 1234


def test_manhole_letter_is_not_a_drinking_water_complaint(client):
    from app.graph.extractor import issue_kind
    assert issue_kind("The manhole near my house is overflowing with sewage water") == "other"
    assert issue_kind("మా వీధిలో మురుగు నీరు పొంగుతోంది", "water") == "other"
    assert issue_kind("No drinking water for a week") == "water"
    assert issue_kind("Streetlight near the drain is off") == "light"
