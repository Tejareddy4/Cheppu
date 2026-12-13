"""Shared isolated API fixtures for the conversation tests."""
import os
import tempfile
from pathlib import Path

_TEST_ROOT = Path(tempfile.mkdtemp(prefix="cheppu-tests-"))
os.environ["MOCK_MODE"] = "true"
os.environ["DATABASE_URL"] = ""  # never touch Neon from tests
os.environ["AGENT_TOKEN"] = ""
os.environ["NEON_AUTH_URL"] = ""
os.environ["ADMIN_EMAILS"] = ""
os.environ["SUPER_ADMIN_EMAIL"] = ""
os.environ["SUPER_ADMIN_PASSWORD"] = ""
os.environ["WHATSAPP_TOKEN"] = ""
os.environ["VERIFY_DOCS"] = "false"  # the identity gate has its own tests; the flow tests skip it
os.environ["EVOLUTION_API_URL"] = ""
os.environ["EVOLUTION_API_KEY"] = ""
os.environ["WHATSAPP_WEBHOOK_SECRET"] = ""
os.environ["DB_PATH"] = str(_TEST_ROOT / "sessions.sqlite3")
os.environ["PDF_DIR"] = str(_TEST_ROOT / "pdfs")

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(autouse=True)
def isolated_quality_records():
    from app.services import rag, store
    for table in ("quality_turns", "quality_cases", "quality_runs", "quality_deleted"):
        store._run(f"DELETE FROM {table}")
    rag._embeddings.clear()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def say(client, sid, text, event="text"):
    response = client.post(f"/api/session/{sid}/text", json={"text": text, "event": event})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def say_fn():
    return say
