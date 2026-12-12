"""Admin dashboard: AI model settings, usage analytics and the knowledge base API key."""
import time

import pytest

from app import config
from app.main import app
from app.services import ai, auth, store


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)
    store.set_setting("ai", {})
    ai.apply({})


def test_model_and_key_overrides_apply_at_once_and_reset(admin):
    r = admin.put("/api/admin/ai", json={"models": {"text": "m-one, m-two"}, "keys": {"ANTHROPIC_API_KEY": "sk-test-abcd1234"}})
    v = r.json()
    assert config.GEMINI_MODELS == ["m-one", "m-two"] and ai.job_for(config.GEMINI_MODELS) == "text"
    assert v["models"]["text"]["custom"] and v["keys"]["ANTHROPIC_API_KEY"] == {"label": "Anthropic Claude", "masked": "…1234", "source": "admin"}
    assert "sk-test" not in r.text  # keys are never sent back

    admin.put("/api/admin/ai", json={"models": {"text": ""}, "keys": {"ANTHROPIC_API_KEY": None}})
    assert config.GEMINI_MODELS == ai._ENV["GEMINI_MODELS"] and config.ANTHROPIC_API_KEY == ai._ENV["ANTHROPIC_API_KEY"]


def test_stats_counts_ai_usage_and_cost(admin):
    store.log_ai("text", "price-model", 120, True, 1_000_000, 500_000)
    store.log_ai("text", "price-model", 80, False)
    admin.put("/api/admin/ai", json={"prices": {"price-model": {"in": 0.1, "out": 0.4}}})
    s = admin.get("/api/admin/stats?days=7").json()
    assert len(s["per_day"]) == 7 and s["per_day"][-1]["day"] == time.strftime("%Y-%m-%d", time.gmtime())
    m = next(m for m in s["ai_models"] if m["model"] == "price-model")
    assert (m["calls"], m["errors"], m["avg_ms"], m["cost"]) == (2, 1, 100, pytest.approx(0.3))
    assert {"submissions", "households", "people", "forms_live", "kb_docs", "ai_cost"} <= set(s["totals"])


def test_template_edit_without_new_pdf_keeps_stored_pdf(admin, monkeypatch):
    """Saving a template after Gemini read it (no re-upload) must not 500 on the NOT NULL pdf column."""
    from app.services import store, templates

    monkeypatch.setattr(templates, "translate", lambda data: {})

    data = {"fields": [{"key": "mobile", "kind": "phone", "label_en": "Mobile", "question_en": "Your mobile number?"}]}
    tid = store.save_template(None, "Test form", data, pdf=b"%PDF-1.4 test-bytes", active=False)
    try:
        r = admin.put(f"/api/admin/templates/{tid}", json={
            "title": "Renamed form", "office": "MRO", "documents": [], "form_lang": "en-IN",
            "fields": data["fields"], "active": False,
        })
        assert r.status_code == 200, r.text
        t = store.get_template(tid)
        assert t["title"] == "Renamed form" and t["data"]["office"] == "MRO"
        assert t["pdf"] == b"%PDF-1.4 test-bytes"  # the original upload survived the edit
    finally:
        store.delete_template(tid)


def test_kb_api_needs_a_key(admin):
    assert admin.post("/api/agent/kb/search", json={"query": "documents"}).status_code == 401
    key = admin.post("/api/admin/ai/kb-key").json()["key"]
    assert admin.get("/api/admin/ai").json()["kb_key"] is True
    assert admin.post("/api/agent/kb/search", json={"query": "x"}, headers={"X-API-Key": "wrong"}).status_code == 401
    # Accepted; the test DB is SQLite, so the knowledge base itself reports it is unavailable.
    assert admin.post("/api/agent/kb/search", json={"query": "x"}, headers={"X-API-Key": key}).status_code == 503
