"""Website and kiosk questions: when the knowledge base does not know, the service, meeting and notice records answer."""
from app.services import i18n, phone_lookup, rag


def test_records_answer_when_the_knowledge_base_does_not_know(client, monkeypatch):
    monkeypatch.setattr(rag, "answer", lambda q, lang, channel=None, record=True: i18n.ui(lang, "rag_unknown"))
    r = client.post("/api/ask", json={"question": "documents for income certificate", "lang": "en-IN"}).json()
    assert "Tahsildar" in r["answer"]
    r = client.post("/api/ask", json={"question": "ఆదాయ ధృవీకరణ పత్రానికి ఏ పత్రాలు కావాలి", "lang": "te-IN"}).json()
    assert "తహసీల్దార్" in r["answer"]
    # nothing in the records either: still the honest "I do not know"
    r = client.post("/api/ask", json={"question": "who won the cricket match", "lang": "te-IN"}).json()
    assert r["answer"] == i18n.ui("te-IN", "rag_unknown")


def test_the_knowledge_base_answer_still_comes_first(client, monkeypatch):
    monkeypatch.setattr(rag, "answer", lambda q, lang, channel=None, record=True: "From the knowledge base.")
    assert client.post("/api/ask", json={"question": "documents for income certificate", "lang": "en-IN"}).json()["answer"] == "From the knowledge base."


def test_a_failing_knowledge_base_never_raises(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no credits")
    monkeypatch.setattr(rag, "answer", boom)
    assert "Tahsildar" in phone_lookup.answer("documents for income certificate", "en-IN", "web")


def test_kiosk_question_mid_form_uses_the_records(client, monkeypatch):
    monkeypatch.setattr(rag, "answer", lambda q, lang, channel=None, record=True: i18n.ui(lang, "rag_unknown"))
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    r = client.post(f"/api/session/{sid}/ask", json={"question": "what documents for income certificate"}).json()
    assert "Tahsildar" in r["answer"]


def test_records_answer_is_logged_once_as_answered(client, monkeypatch):
    from app.services import store
    monkeypatch.setattr(rag, "_answer", lambda q, lang, extract=False: i18n.ui(lang, "rag_unknown"))
    logged = []
    monkeypatch.setattr(store, "log_question", lambda *a: logged.append(a))
    assert "Tahsildar" in phone_lookup.answer("documents for income certificate", "en-IN", "web")
    assert logged == [("web", "en-IN", "documents for income certificate", True)]
    logged.clear()
    phone_lookup.answer("who won the cricket match", "en-IN", "web")
    assert logged == [("web", "en-IN", "who won the cricket match", False)]
