"""Optional pgvector checks. TEST_RAG_DATABASE_URL must point to a disposable test database."""
import os
import uuid
from contextlib import contextmanager

import pytest

from app.services import store


@pytest.fixture
def pg(monkeypatch):
    url = os.environ.get("TEST_RAG_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_RAG_DATABASE_URL to run pgvector storage checks")
    import psycopg
    from psycopg import sql

    schema = "rag_test_" + uuid.uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
            conn.execute("CREATE TABLE doc_chunks (id BIGSERIAL PRIMARY KEY, source TEXT, chunk INTEGER, content TEXT, embedding vector(768))")
            conn.execute("CREATE TABLE doc_texts (source TEXT PRIMARY KEY, content TEXT CHECK (content <> 'invalid'), updated DOUBLE PRECISION)")

            @contextmanager
            def db():
                yield conn

            monkeypatch.setattr(store, "PG", True)
            monkeypatch.setattr(store, "_db", db)
            yield conn
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_document_replace_search_and_delete(pg):
    emb = [1.0] + [0.0] * 767
    store.put_chunks("guide", [("old", emb)], "old original")
    before = store.kb_fingerprint()
    store.put_chunks("guide", [("new one", emb), ("new two", emb)], "new original")
    assert store.kb_fingerprint() != before
    assert store.kb_chunks("guide") == ["new one", "new two"]
    assert store.kb_text("guide") == "new original"
    assert len(store.search_chunks(emb)) == 2
    store.kb_delete("guide")
    assert store.kb_sources() == [] and store.kb_text("guide") == ""


def test_failed_document_replace_preserves_previous_text_and_chunks(pg):
    import psycopg

    emb = [1.0] + [0.0] * 767
    store.put_chunks("guide", [("original", emb)], "original")
    with pytest.raises(psycopg.errors.CheckViolation):
        store.put_chunks("guide", [("replacement", emb)], "invalid")
    assert store.kb_chunks("guide") == ["original"]
    assert store.kb_text("guide") == "original"
