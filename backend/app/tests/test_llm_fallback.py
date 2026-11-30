from app.graph.classifier import classify
from app.graph.drafter import draft, draft_template
from app.graph.extractor import extract
from app.graph.state import Conv
from app.services import llm
from app.tests.conftest import say


def test_llm_failure_falls_back_to_rules(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(llm, "json_call", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline")))
    assert classify("పెన్షన్ రావట్లేదు").types == ["pension_stopped"]
    conv = Conv(id="fallback", request_type="pension_stopped", current_field="applicant_name")
    assert extract("రాము కాదు సోము", conv, "field")["fields"]["applicant_name"] == "సోము"
    conv.fields = {"applicant_name": "రాము", "beneficiary_name": "లక్ష్మమ్మ", "village": "రామాపురం", "mandal": "శంకర్‌పల్లి", "district": "రంగారెడ్డి", "since_when": "రెండు నెలల నుంచి", "description": "పెన్షన్ లేదు"}
    assert draft(conv) == draft_template(conv)


def test_full_flow_continues_when_llm_is_down(client, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(llm, "json_call", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline")))
    sid = client.post("/api/session").json()["session_id"]
    r = say(client, sid, "మా అమ్మకు పెన్షన్ రావడం లేదు")
    assert r["step"] == "CONFIRM_TYPE"
    assert say(client, sid, "అవును")["step"] == "COLLECT"


def test_draft_with_invented_number_uses_template(monkeypatch):
    from app import config
    from app.graph.drafter import LLMDraft

    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(llm, "json_call", lambda *args, **kwargs: LLMDraft(subject="విషయం", body="రాము 5000 రూపాయలు ఇవ్వాలి", readback="5000"))
    conv = Conv(
        id="invented", request_type="pension_stopped",
        fields={"applicant_name": "రాము", "beneficiary_name": "లక్ష్మమ్మ", "village": "రామాపురం", "mandal": "శంకర్‌పల్లి", "district": "రంగారెడ్డి", "since_when": "రెండు నెలల నుంచి", "description": "పెన్షన్ లేదు"},
    )
    assert draft(conv) == draft_template(conv)
