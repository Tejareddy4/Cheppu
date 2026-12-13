"""Conversation capture, review permissions, deletion races and honest scoring. No external services."""
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.fernet import Fernet

from app import config
from app.main import app
from app.services import auth, evaluation, i18n, phone_lookup, quality, rag, store


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "reviewer@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


@pytest.fixture(autouse=True)
def embeddings(monkeypatch):
    monkeypatch.setattr(rag, "_embeddings", rag.OrderedDict())


def turn(question="What is the office fee?", answer="The test fee is 20 rupees.", **kwargs):
    with quality.capture(question, "en-IN", **kwargs) as trace:
        quality.mark(answer=answer)
    return store.quality_get(trace["id"])


def approve(admin, row):
    return admin.put(f"/api/admin/quality/turns/{row['id']}/review", json={"status": "correct", "source_url": "https://example.gov.in/test",
        "evidence": "Test fixture only. The fee is 20 rupees.", "expected_answer": "The fee is 20 rupees."})


def test_portal_captures_actual_answer_and_followups_without_trusting_browser_history(admin, monkeypatch):
    monkeypatch.setattr(rag, "answer", lambda *a, **k: "Ask at the test counter.")
    cid = str(uuid.uuid4())
    body = {"question": "Where is the test counter?", "lang": "en-IN", "conversation_id": cid, "input_mode": "voice"}
    a = admin.post("/api/ask", json=body).json()
    body.update(question="And when?", history=[{"question": "Made up by browser", "answer": "Invented answer"}])
    b = admin.post("/api/ask", json=body).json()
    rows = admin.get(f"/api/admin/quality?conversation_id=portal_{uuid.UUID(cid).hex}").json()["items"]
    assert len(rows) == 2 and {r["id"] for r in rows} == {a["turn_id"], b["turn_id"]}
    assert all(r["answer"] == "Ask at the test counter." and r["input_mode"] == "voice" for r in rows)
    assert all(r["question"] != "Made up by browser" for r in rows)
    assert "Invented answer" in rows[0]["history"]
    assert admin.post("/api/ask", json={**body, "conversation_id": "someone-else"}).status_code == 422
    assert admin.post("/api/ask", json={**body, "input_mode": "admin"}).status_code == 422


def test_new_quality_routes_require_admin(client):
    for path in ("", "/cases", "/runs", "/turns/" + uuid.uuid4().hex):
        assert client.get("/api/admin/quality" + path).status_code in (401, 503)
    assert client.post("/api/admin/quality/runs", json={"case_ids": [str(uuid.uuid4())]}).status_code in (401, 503)


def test_redaction_and_encryption_cover_answer_context_and_evidence(monkeypatch):
    monkeypatch.setattr(config, "DATA_KEY", Fernet.generate_key().decode())
    secret = 'Phone +91 98480 12345 Aadhaar 1234 5678 9012 OTP 445566 email test@example.com token=very-secret https://private.example/x'
    with quality.capture(secret, "en-IN", history=secret) as trace:
        quality.mark(answer=secret, sources=[{"source": "test", "text": secret, "used": True, "score": .8, "by": "words"}])
    raw = store._run("SELECT payload FROM quality_turns WHERE id=?", (trace["id"],), fetch=True)[0][0]
    assert "enc:" in raw and "Phone" not in raw
    row = store.quality_get(trace["id"])
    data = json.dumps({key: row[key] for key in ("question", "answer", "history", "sources")}, ensure_ascii=False)
    for value in ("98480", "1234", "445566", "test@example", "very-secret", "private.example"):
        assert value not in data
    store.quality_delete(trace["conversation_id"])


def test_delete_chat_deletes_cases_and_blocks_a_late_response(admin):
    cid = uuid.uuid4()
    row = turn(conversation_id="portal_" + cid.hex)
    assert approve(admin, row).status_code == 200
    assert admin.post("/api/admin/quality/cases", json={"turn_id": row["id"], "facts": ["The fee is 20 rupees."]}).status_code == 200
    assert admin.delete(f"/api/ask/{cid}").status_code == 200
    assert not store.quality_get(row["id"])
    assert all(c["id"] != row["id"] for c in store.quality_cases())
    assert turn(conversation_id="portal_" + cid.hex) is None
    with pytest.raises(ValueError):
        store.quality_case_put(row["id"], "portal_" + cid.hex, {})


def test_delete_chat_also_removes_legacy_question_log_and_blocks_late_logging(client):
    cid = uuid.uuid4()
    with quality.capture("Original question", "en-IN", conversation_id="portal_" + cid.hex):
        store.log_question("web", "en-IN", "Original question", False)
    assert store._run("SELECT count(*) FROM questions WHERE conversation_id=?", ("portal_" + cid.hex,), fetch=True)[0][0] == 1
    client.delete(f"/api/ask/{cid}")
    with quality.capture("Late question", "en-IN", conversation_id="portal_" + cid.hex):
        store.log_question("web", "en-IN", "Late question", False)
    assert store._run("SELECT count(*) FROM questions WHERE conversation_id=?", ("portal_" + cid.hex,), fetch=True)[0][0] == 0


def test_phone_lookup_logs_one_final_outcome(client):
    before = len(store.questions_since(0))
    response = client.post("/api/agent/tools/lookup", json={"question": "unrecorded asteroid mineral claim", "lang": "en-IN"})
    assert response.status_code == 200
    assert len(store.questions_since(0)) == before + 1


def test_citizen_deletion_cannot_target_a_kiosk_session(client):
    cid = uuid.uuid4()
    row = turn(conversation_id=cid.hex)
    client.delete(f"/api/ask/{cid}")
    assert store.quality_get(row["id"])
    store.delete(cid.hex, submissions=True)
    assert store.quality_get(row["id"]) is None


def test_telemetry_failure_does_not_break_answer(client, monkeypatch):
    monkeypatch.setattr(store, "quality_save", lambda row: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(rag, "answer", lambda *a, **k: "The office will confirm.")
    response = client.post("/api/ask", json={"question": "What documents?"})
    assert response.status_code == 200 and response.json()["recorded"] is False


def test_review_requires_evidence_and_does_not_publish(admin, monkeypatch):
    row = turn()
    monkeypatch.setattr(rag, "ingest", lambda *a: pytest.fail("Review must not publish"))
    url = f"/api/admin/quality/turns/{row['id']}/review"
    assert admin.put(url, json={"status": "correct"}).status_code == 422
    assert admin.put(url, json={"status": "resolved", "source_url": "javascript:alert(1)", "evidence": "text"}).status_code == 422
    assert admin.post("/api/admin/quality/cases", json={"turn_id": row["id"], "facts": ["20 rupees"]}).status_code == 422
    assert approve(admin, row).json()["published"] is False
    assert admin.post("/api/admin/quality/cases", json={"turn_id": row["id"], "facts": [" "]}).status_code == 422
    assert admin.post("/api/admin/quality/cases", json={"turn_id": row["id"], "facts": ["20 rupees"]}).status_code == 200
    case = next(c for c in store.quality_cases() if c["id"] == row["id"])
    assert case["approved_by"] == "reviewer@example.com"


def test_no_unreviewed_answer_is_counted_correct(admin):
    cid = uuid.uuid4().hex
    row = turn(conversation_id=cid)
    metrics = quality.dashboard(7, cid)["metrics"]
    assert metrics["reviewed"] == metrics["correct"] == 0
    approve(admin, row)
    assert quality.dashboard(7, cid)["metrics"]["correct"] == 1


def test_gaps_keep_different_numbers_and_languages_separate():
    cid = uuid.uuid4().hex
    for q, lang in [("Age 60 pension", "en-IN"), ("Age 60 pension", "en-IN"), ("Age 65 pension", "en-IN"), ("Age 60 pension", "te-IN")]:
        with quality.capture(q, lang, conversation_id=cid):
            quality.mark(outcome="missing")
    gaps = quality.dashboard(7, cid)["gaps"]
    assert len(gaps) == 3 and gaps[0]["count"] == 2


def test_capture_isolated_between_threads_and_nested_calls_do_not_duplicate():
    def one(n):
        with quality.capture(str(n), "en-IN") as outer:
            with quality.capture("nested", "en-IN"):
                quality.mark(answer=str(n))
        return outer["id"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [store.quality_get(tid) for tid in pool.map(one, range(8))]
    assert all(r["question"] == r["answer"] for r in rows)


def test_rag_records_retrieval_failure_as_error_not_missing(monkeypatch):
    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(rag, "search", lambda q: (_ for _ in ()).throw(RuntimeError("provider down")))
    with quality.capture("Question", "en-IN") as trace:
        assert rag.answer("Question", "en-IN") == i18n.ui("en-IN", "rag_unknown")
    row = store.quality_get(trace["id"])
    assert row["outcome"] == "error" and "retrieval_ms" in row


def test_model_refusal_is_a_gap_even_with_retrieved_evidence(monkeypatch):
    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(rag, "search", lambda q: [{"source": "test", "text": "Unrelated details", "used": True, "score": .7, "by": "words"}])
    monkeypatch.setattr(rag, "json_call", lambda *a, **k: rag.Answer(answer="Not in these records.", supported=False))
    with quality.capture("What fee?", "en-IN") as trace:
        answer = rag.answer("What fee?", "en-IN")
    assert answer == i18n.ui("en-IN", "rag_unknown")
    assert store.quality_get(trace["id"])["outcome"] == "missing"


def test_embedding_cache_reuses_only_vector_and_respects_model_and_expiry(monkeypatch):
    calls = []
    now = [10]
    monkeypatch.setattr(rag.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(rag, "embed", lambda text: calls.append(text) or [len(calls)])
    assert rag.query_embedding("query") == rag.query_embedding("query") == [1]
    monkeypatch.setattr(config, "GEMINI_EMBED_MODEL", "changed")
    assert rag.query_embedding("query") == [2]
    now[0] += 121
    assert rag.query_embedding("query") == [3]
    for i in range(130):
        rag.query_embedding(str(i))
    assert len(rag._embeddings) == 128


def test_embedding_cache_never_caches_failures(monkeypatch):
    calls = []
    def fail(text):
        calls.append(text)
        raise RuntimeError("offline")
    monkeypatch.setattr(rag, "embed", fail)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            rag.query_embedding("test")
    assert len(calls) == 2 and not rag._embeddings


@pytest.mark.parametrize("answer,points,claims,passed", [
    ("20 rupees", ["covered"], ["supported"], True),
    ("25 rupees", ["covered"], ["supported"], False),
    ("20 rupees", ["contradicted"], ["supported"], False),
    ("20 rupees and guaranteed approval", ["covered"], ["supported", "unsupported"], False),
    ("20 rupees", ["missing"], ["supported"], False),
    ("20 rupees", ["partial"], ["supported"], False),
])
def test_judge_cannot_pass_wrong_numbers_or_unsupported_claims(answer, points, claims, passed):
    judgment = evaluation.Judgment(points=[evaluation.Point(index=i, verdict=v) for i, v in enumerate(points)],
                                     claims=[evaluation.Claim(verdict=v) for v in claims])
    assert evaluation.score(["20 rupees"], answer, judgment)["passed"] is passed


def test_missing_or_duplicate_fact_judgments_are_errors():
    judgment = evaluation.Judgment(points=[evaluation.Point(index=0, verdict="covered")] * 2, claims=[evaluation.Claim(verdict="supported")])
    with pytest.raises(ValueError):
        evaluation.score(["one", "two"], "answer", judgment)


def test_expected_refusal_is_deterministic_but_cannot_accept_a_fabricated_answer(monkeypatch):
    case = {"expect_refusal": True, "lang": "te-IN", "question": "Who won?", "facts": ["Not covered"], "evidence": "No sports information"}
    monkeypatch.setattr(evaluation.llm, "json_call", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("judge unavailable")))
    assert evaluation.judge(case, i18n.ui("te-IN", "rag_unknown"))["passed"] is True
    with pytest.raises(RuntimeError):
        evaluation.judge(case, "India won the match")


def test_evaluation_results_do_not_recreate_deleted_cases():
    row = turn()
    payload = {"approved_at": 10, "question": "Test", "facts": ["Test fact"]}
    store.quality_case_put(row["id"], row["conversation_id"], payload)
    store.quality_delete(row["conversation_id"])
    store.quality_case_result(row["id"], 10, {"answer": "Late result"})
    assert not store.quality_cases()


def test_evaluation_errors_count_as_failed_and_do_not_pollute_traffic(admin, monkeypatch):
    row = turn()
    approve(admin, row)
    admin.post("/api/admin/quality/cases", json={"turn_id": row["id"], "facts": ["20 rupees"]})
    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(rag, "_answer", lambda *a, **k: "20 rupees")
    monkeypatch.setattr(evaluation, "judge", lambda *a: (_ for _ in ()).throw(RuntimeError("judge down")))
    before = store.quality_rows(0)["total"]
    response = admin.post("/api/admin/quality/runs", json={"case_ids": [row["id"]]})
    assert response.status_code == 202
    run = next(r for r in store.quality_runs() if r["id"] == response.json()["id"])
    assert run["pass_rate"] == 0 and run["target_met"] is False and run["total"] == 1
    assert store.quality_rows(0)["total"] == before
    assert not evaluation.running.locked()


def test_workflow_cases_cannot_be_replayed_as_knowledge_questions(admin):
    row = turn(surface="application")
    approve(admin, row)
    assert admin.post("/api/admin/quality/cases", json={"turn_id": row["id"], "facts": ["20 rupees"]}).status_code == 422


def test_late_phone_generation_is_not_recorded_as_the_answer(monkeypatch):
    finished = threading.Event()
    release = threading.Event()
    monkeypatch.setattr(config, "PHONE_TOOL_TIMEOUT", 2.01)
    def slow(*a, **k):
        release.wait(5)
        quality.mark(answer="Late answer that was never heard")
        finished.set()
        return "Late answer that was never heard"
    monkeypatch.setattr(rag, "answer", slow)
    monkeypatch.setattr(rag, "quick_answer", lambda q: "Actual fallback")
    question = "A timed out knowledge question"
    try:
        assert phone_lookup.kb_answer(question, "en-IN") == "Actual fallback"
    finally:
        release.set()
    assert finished.wait(2)
    rows = [r for r in store.quality_rows(0)["items"] if r["question"] == question]
    assert len(rows) == 1 and rows[0]["answer"] == "Actual fallback" and rows[0]["outcome"] == "fallback"


def test_eligibility_turns_link_to_the_same_conversation(client):
    cid = uuid.uuid4()
    first = client.post("/api/services/pension_new/eligibility", json={"lang": "en-IN", "conversation_id": str(cid)}).json()
    option = first["question"]["options"][0]["value"]
    response = client.post("/api/services/pension_new/eligibility", json={"lang": "en-IN", "conversation_id": str(cid), "text": str(option)})
    assert response.status_code == 200
    rows = quality.dashboard(7, "portal_" + cid.hex)["items"]
    assert len(rows) == 1 and rows[0]["surface"] == "eligibility"
    assert "answers" not in rows[0]


def test_record_fallback_captures_only_final_answer_and_evidence(client, monkeypatch):
    monkeypatch.setattr(rag, "_answer", lambda *a, **k: i18n.ui("en-IN", "rag_unknown"))
    response = client.post("/api/ask", json={"question": "documents for income certificate", "lang": "en-IN"}).json()
    row = store.quality_get(response["turn_id"])
    assert row["answer"] == response["answer"] and "Tahsildar" in row["answer"]
    assert row["outcome"] == "unverified" and row["answer_origin"] == "records"
    assert row["sources"][-1]["text"] == row["answer"]
    assert store.quality_rows(0)["total"] == 1
    assert store._run("SELECT count(*) FROM questions WHERE conversation_id=?", (row["conversation_id"],), fetch=True)[0][0] == 1


def test_record_fallback_wrapper_preserves_rag_followup_history(client, monkeypatch):
    seen = []
    monkeypatch.setattr(rag, "_answer", lambda q, lang, extract=False, **kw: seen.append(kw["history"]) or "Counter A")
    response = client.post("/api/ask", json={"question": "Where do I submit it?", "lang": "en-IN",
        "history": [{"question": "Income certificate?", "answer": "Bring identity proof."}]}).json()
    assert response["answer"] == "Counter A" and "Income certificate" in seen[0]


def test_workflow_evidence_includes_the_safety_message_actually_returned(client):
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    response = client.post(f"/api/session/{sid}/text", json={"text": "A live wire fell near the school", "speak": False}).json()
    row = store.quality_rows(0, sid)["items"][0]
    assert row["answer"] == quality.clean(response["reply"]) and "112" in row["answer"]


def test_provider_workers_keep_the_conversation_trace():
    from app.services import http
    with quality.capture("Provider trace", "en-IN") as trace:
        def call(provider):
            quality.model_call("text", provider, 10, True)
            return "Answer"
        quality.mark(answer=http.first_good("text", ["test"], call, .1))
    assert store.quality_get(trace["id"])["models"] == [{"job": "text", "model": "test", "ms": 10, "ok": True}]
