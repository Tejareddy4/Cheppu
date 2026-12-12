"""Optional inbox migration/storage checks against a disposable TEST_RAG_DATABASE_URL."""
import os
import uuid

import pytest

from app.services import store

PEER = "a" * 24
OTHER = "b" * 24


@pytest.fixture
def inbox_pg(monkeypatch, tmp_path):
    url = os.environ.get("TEST_RAG_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_RAG_DATABASE_URL to run PostgreSQL inbox checks")
    import psycopg
    from psycopg import sql

    schema = "whatsapp_test_" + uuid.uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
            conn.execute("CREATE TABLE whatsapp_activity (id TEXT PRIMARY KEY, at DOUBLE PRECISION NOT NULL, peer_key TEXT NOT NULL, "
                         "phone_last4 TEXT NOT NULL, direction TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL, "
                         "error TEXT NOT NULL, message_key TEXT NOT NULL)")
            conn.execute("INSERT INTO whatsapp_activity VALUES ('legacy',10,%s,'2345','inbound','Previous question','received','','')", (PEER,))
            monkeypatch.setattr(store, "PG", True)
            monkeypatch.setattr(store, "_ready", False)
            monkeypatch.setattr(store, "_pg_conn", None)
            monkeypatch.setattr(store, "_connect", lambda: conn)
            monkeypatch.setattr(store, "PDF_DIR", tmp_path)
            store._conn()  # Exercise the production schema creation and ALTER migrations over old history.
            yield conn
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_postgres_migration_contact_mode_and_private_data_deletion(inbox_pg, monkeypatch):
    legacy = store.whatsapp_conversations(peer=PEER)["items"][0]
    assert legacy["phone"] == "******2345" and legacy["can_reply"] is False
    assert legacy["last_message"]["body"] == "Previous question"
    assert legacy["last_message"]["actor"] == "citizen"
    assert store.whatsapp_message(PEER, "legacy")["request_hash"] is None
    assert inbox_pg.execute("SELECT actor FROM whatsapp_activity WHERE id='legacy'").fetchone() == ("",)

    store.save_whatsapp_contact(PEER, "919848012345", "Test citizen")
    store.set_whatsapp_mode(PEER, "team")
    store.save_whatsapp_contact(PEER, "919848012345")
    summary = store.whatsapp_conversations(search="test citizen")["items"][0]
    assert summary["can_reply"] is True and summary["mode"] == "team"
    assert summary["name"] == "Test citizen" and "919848012345" not in str(summary)
    assert store.whatsapp_conversations(search="2345")["total"] == 1
    assert store.whatsapp_conversations(search="does not match")["total"] == 0
    store.set_whatsapp_mode(PEER, "bot")
    assert store.whatsapp_contact(PEER)["mode"] == "bot"

    monkeypatch.setattr(store, "_ready", False)
    store._conn()  # A second startup must retain existing rows, names and newly added columns.
    assert store.whatsapp_contact(PEER)["name"] == "Test citizen"
    store.save_whatsapp_contact(OTHER, "919000011111", "Other citizen")
    store.add_whatsapp_activity("other", OTHER, "1111", "inbound", "Unrelated request", "received", "", "")
    store.delete("wa_" + PEER)
    assert store.whatsapp_message(PEER, "legacy") is not None
    store.delete("wa_" + PEER, submissions=True)
    assert store.whatsapp_contact(PEER) is None and store.whatsapp_messages(PEER)["items"] == []
    assert store.whatsapp_contact(OTHER) is not None and store.whatsapp_message(OTHER, "other") is not None


def test_postgres_cursor_isolation_order_and_duplicate_reply_reservation(inbox_pg):
    for event, peer in (("a", PEER), ("b", PEER), ("c", PEER), ("other", OTHER)):
        store.add_whatsapp_activity(event, peer, "2345", "inbound", event, "received", "", "")
    inbox_pg.execute("UPDATE whatsapp_activity SET at=20 WHERE id<>'legacy'")
    latest = store.whatsapp_messages(PEER, limit=2)
    assert [item["id"] for item in latest["items"]] == ["b", "c"] and latest["has_more"]
    previous = store.whatsapp_messages(PEER, limit=2, before="b")
    assert [item["id"] for item in previous["items"]] == ["legacy", "a"] and not previous["has_more"]
    assert store.whatsapp_message(PEER, "other") is None
    with pytest.raises(ValueError, match="cursor"):
        store.whatsapp_messages(PEER, before="other")

    assert store.reserve_whatsapp_reply("reply", PEER, "2345", "Original reply", "staff@example.test", "original-hash")
    assert not store.reserve_whatsapp_reply("reply", PEER, "2345", "Duplicate reply", "other@example.test", "different-hash")
    pending = store.whatsapp_message(PEER, "reply")
    assert (pending["body"], pending["actor"], pending["request_hash"], pending["status"]) == (
        "Original reply", "staff@example.test", "original-hash", "pending")
    store.update_whatsapp_activity("reply", "sent", "")
    assert store.whatsapp_message(PEER, "reply")["status"] == "sent"
