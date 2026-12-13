"""Questions interrupt the form without changing or losing the pending answer."""
import pytest

from app.api.session import load_conv
from app.graph.planner import run_turn
from app.graph.state import Conv
from app.services import i18n, rag, store


@pytest.mark.parametrize("question", ["Which documents do I need", "How much is the fee?", "పత్రాలు ఎక్కడ ఇవ్వాలి", "कितना शुल्क लगेगा"])
def test_question_does_not_become_a_form_field(question, monkeypatch):
    c = Conv(id="voice-question", lang="en-IN", step="COLLECT", request_type="pension_stopped",
             current_field="applicant_name", fields={"mobile": "-"})
    monkeypatch.setattr(rag, "answer", lambda *args, **kwargs: "Carry the documents listed by the office.")
    out = run_turn(c, question)
    assert out["reply"].startswith("Carry the documents listed by the office.")
    assert c.step == "COLLECT" and c.current_field == "applicant_name"
    assert c.fields == {"mobile": "-"} and not c.candidates and not c.history
    out = run_turn(c, "Lakshmi")
    assert c.step == "CONFIRM_VALUE" and c.candidates["applicant_name"] == "Lakshmi"


def test_question_failure_keeps_the_pending_question(monkeypatch):
    c = Conv(id="voice-recovery", lang="en-IN", step="COLLECT", request_type="pension_stopped", current_field="applicant_name")
    def unavailable(*args, **kwargs):
        raise RuntimeError("provider unavailable")
    monkeypatch.setattr(rag, "answer", unavailable)
    out = run_turn(c, "Where do I submit this?")
    assert i18n.ui(c.lang, "rag_unknown") in out["reply"]
    assert i18n.field(c.lang, c.request_type, c.current_field)["question"] in out["reply"]
    assert not c.fields and not c.candidates and not c.history


def test_question_redacts_identity_numbers_before_retrieval(monkeypatch):
    questions = []
    c = Conv(id="voice-private", lang="en-IN", step="DESCRIBE")
    monkeypatch.setattr(rag, "answer", lambda text, *args, **kwargs: questions.append(text) or "Ask the office.")
    run_turn(c, "Where do I use Aadhaar 1234 5678 9012?")
    assert len(questions) == 1 and "1234" not in questions[0]


@pytest.mark.parametrize("failure", [False, True])
def test_live_rag_tool_keeps_session_unchanged(client, monkeypatch, failure):
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    before = store.load(sid)
    def answer(*args, **kwargs):
        if failure:
            raise RuntimeError("provider unavailable")
        return "Please carry the published checklist."
    monkeypatch.setattr(rag, "answer", answer)
    response = client.post(f"/api/session/{sid}/ask", json={"question": "What papers should I bring?"})
    assert response.status_code == 200
    assert response.json()["say"].endswith(load_conv(sid).last_reply)
    assert response.json()["answer"] == (i18n.ui("en-IN", "rag_unknown") if failure else "Please carry the published checklist.")
    assert store.load(sid) == before


def test_phone_recovery_never_invites_invented_facts(client, monkeypatch):
    from app.api import agent
    def unavailable(*args):
        raise RuntimeError("provider unavailable")
    monkeypatch.setitem(agent._TOOLS, "lookup", unavailable)
    response = client.post("/api/agent/tools/lookup", json={"question": "What is the fee?", "lang": "en-IN"}).json()
    assert response["speech"] and response["state"] == "FALLBACK"
    assert "Do not invent" in response["state_note"]
    assert "answer from your built-in" not in response["state_note"]
    handoff = client.post("/api/agent/tools/handoff", json={"lang": "en-IN"}).json()
    assert "not been scheduled" in handoff["speech"]
