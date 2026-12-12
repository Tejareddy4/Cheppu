"""Voice answers from the knowledge base: grounded, short, and never a dead end when the model is slow or down."""
import time

from app import config
from app.services import i18n, phone_lookup, rag

HIT = {"source": "policy.md", "used": True, "score": 0.7, "by": "both",
       "text": "# Old age pension\nWho can apply: people aged 60 and above.\n- Submit at the MPDO office (SAMPLE: confirm).\n"
               "See https://example.gov.in/pension for more. The pension is paid every month into the bank account."}


def _boom(*_, **__):
    raise RuntimeError("model down")


def test_extract_answer_is_speakable_and_short():
    said = rag.extract_answer([HIT], max_words=20)
    assert said.startswith("Old age pension.")
    assert "http" not in said and "#" not in said and "SAMPLE" not in said
    assert len(said.split()) <= 20 + 12  # the sample reminder is added after the cap
    assert said.endswith("Please confirm them at the office.")


def test_extract_answer_skips_pieces_not_about_the_question():
    assert rag.extract_answer([{**HIT, "used": False}]) == ""


def test_model_failure_on_phone_says_the_record_not_i_do_not_know(monkeypatch):
    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(rag, "search", lambda q: [HIT])
    monkeypatch.setattr(rag, "json_call", _boom)
    monkeypatch.setattr(rag.store, "log_question", lambda *a, **k: None)
    assert rag.answer("who gets old age pension", "te-IN", "phone").startswith("Old age pension.")
    # A Telugu kiosk user would hear English, so there the honest "I do not know" stays.
    assert rag.answer("who gets old age pension", "te-IN", "web") == i18n.ui("te-IN", "rag_unknown")
    assert rag.answer("who gets old age pension", "en-IN", "web").startswith("Old age pension.")


def test_answer_prompt_knows_today_and_speaks(monkeypatch):
    seen = {}

    def fake(system, question, model, max_tokens):
        seen["system"] = system
        return rag.Answer(answer="People aged 60 and above can apply.")

    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(rag, "json_call", fake)
    assert rag.answer_from("who can apply", "en-IN", [HIT]) == "People aged 60 and above can apply."
    assert "Today is" in seen["system"] and "spoken aloud" in seen["system"] and "no links" in seen["system"]


def test_slow_knowledge_base_answers_from_best_record_within_time(monkeypatch):
    monkeypatch.setattr(config, "PHONE_TOOL_TIMEOUT", 2.5)  # budget 1 s
    monkeypatch.setattr(rag, "answer", lambda q, lang, channel: time.sleep(3) or "too late")
    monkeypatch.setattr(rag, "quick_answer", lambda q: "Old age pension. Submit at the MPDO office.")
    t0 = time.monotonic()
    assert phone_lookup.kb_answer("who gets old age pension", "en-IN") == "Old age pension. Submit at the MPDO office."
    assert time.monotonic() - t0 < 2


def test_failing_knowledge_base_answers_from_best_record(monkeypatch):
    monkeypatch.setattr(rag, "answer", _boom)
    monkeypatch.setattr(rag, "quick_answer", lambda q: "From the record.")
    assert phone_lookup.kb_answer("anything", "en-IN") == "From the record."


def test_lookup_tool_answers_when_model_is_slow(client, monkeypatch):
    monkeypatch.setattr(config, "PHONE_TOOL_TIMEOUT", 3.0)
    monkeypatch.setattr(rag, "answer", lambda q, lang, channel: time.sleep(4) or "too late")
    monkeypatch.setattr(rag, "quick_answer", lambda q: "Free legal aid is given at the mandal legal services desk.")
    r = client.post("/api/agent/tools/lookup", json={"question": "Why is free legal aid not given here?", "lang": "en"})
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "ANSWERED" and body["source"] == "knowledge_base"
    assert body["speech"].startswith("Free legal aid")


def test_quick_answer_finds_a_public_record_without_a_model(client):
    said = rag.quick_answer("documents required for income certificate")
    assert said and len(said.split()) <= 60
