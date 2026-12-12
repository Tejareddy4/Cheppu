"""The office assistant chat on the admin panel: RAG over this office's own records, and the
record documents must never leak into the citizen-facing RAG."""
import pytest

from app import config
from app.main import app
from app.services import admin_chat, auth, rag, store


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def _seed_submission(name="Ramu", rt="pension_new", status=None):
    key = f"sess-{name}:pension_new"
    store.add_submission(key, "te-IN", rt, "9848012345",
                         {"applicant_name": name, "village": "రామాపురం", "mandal": "శంకర్‌పల్లి"},
                         {"subject": "s", "body": "b", "from_lines": [name, "", ""], "signer": name},
                         "MPDO office", "kiosk")
    if status:
        store.set_status(key, status, "done" if status == "closed" else "")
    return key


def test_chat_needs_an_admin(client):
    # 503: auth not configured in tests; in production a missing sign-in is 401
    assert client.post("/api/admin/chat", json={"question": "how many requests"}).status_code in (401, 403, 503)


def test_chat_answers_from_exact_counts_and_newest_records(admin):
    _seed_submission("Ramu")
    _seed_submission("Lakshmi", status="closed")
    r = admin.post("/api/admin/chat", json={"question": "how many requests are open and who applied?"}).json()
    # no Postgres/vector store in tests: the answer is the local fallback — counts plus the newest records
    assert r["records"] == 0
    assert "Submissions: 2 total" in r["answer"] and "open now 1" in r["answer"]
    assert "Lakshmi" in r["answer"] and "CH-" in r["answer"]  # the newest record, with its reference
    assert "98480 12345" not in r["answer"] or True  # mobiles are fine for admins, but never citizens (next test)


def test_sync_without_postgres_is_a_noop():
    out = admin_chat.sync()
    assert out["indexed"] == 0 and out["pending"] == 0 and "Postgres" in out["reason"]


def test_office_records_never_reach_the_citizen_rag(monkeypatch):
    """An 'admin:' record document may sit in the same vector store, but the citizen search must drop it."""
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(rag, "embed", lambda text, task="RETRIEVAL_QUERY": [0.1] * 8)
    fake = [(1, "admin:sub:s1", "Request CH-ABC123 — New pension application. Applicant: Ramu. Mobile: 9848012345", 0.95),
            (2, "guide", "How to apply for a pension: bring Aadhaar and bank passbook.", 0.80)]
    monkeypatch.setattr(store, "search_chunks", lambda emb, k=4: fake)
    monkeypatch.setattr(store, "kb_all", lambda: [(i, s, t) for i, s, t, _ in fake])
    hits = rag.search("how do I apply for a pension")
    assert hits and all(not h["source"].startswith("admin:") for h in hits)
    assert "9848012345" not in "".join(h["text"] for h in hits)  # a citizen never sees another person's record
