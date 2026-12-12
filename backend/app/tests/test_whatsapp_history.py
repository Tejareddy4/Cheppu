"""Admin activity diagnostics never persist full phones, credentials or provider error bodies."""
import hashlib

import httpx
import pytest

from app import config
from app.api import whatsapp_chat
from app.graph.state import Conv
from app.main import app
from app.services import auth, evolution, store, whatsapp, whatsapp_history
from app.tests.test_whatsapp_chat import H, payload


@pytest.fixture
def admin(client):
    store._run("DELETE FROM whatsapp_activity")
    store._run("DELETE FROM whatsapp_contacts")
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def test_history_requires_admin(client):
    assert client.get("/api/admin/whatsapp/history").status_code in (401, 403, 503)


def test_history_redacts_before_storage_and_masks_api_phone(admin):
    event_id = whatsapp_history.record(
        "+91 98480 12345", "inbound",
        "Call 98480 12345. Aadhaar 1234 5678 9012. OTP 445566. api_key=super-private. https://example.test/?token=secret",
        "failed", error="provider says secret-token", message_id="phone-919848012345-message")
    assert event_id
    raw = store._run("SELECT * FROM whatsapp_activity WHERE id=?", (event_id,), fetch=True)
    serialized = str(raw)
    for sensitive in ("919848012345", "98480 12345", "1234 5678 9012", "445566", "super-private", "secret-token", "example.test"):
        assert sensitive not in serialized
    response = admin.get("/api/admin/whatsapp/history").json()
    assert response["total"] == 1
    assert response["items"][0]["phone"] == "******2345"
    assert response["items"][0]["error"] == "operation_failed"
    assert "peer_key" not in response["items"][0] and "message_key" not in response["items"][0]


def test_history_filters_paginates_and_updates_status(admin):
    received = whatsapp_history.record("9848012345", "inbound", "Pension question", "received")
    sent = whatsapp_history.record("9848012345", "outbound", "Please confirm", "sent")
    whatsapp_history.record("9000011111", "outbound", "A second answer", "failed", "timeout")
    first = admin.get("/api/admin/whatsapp/history?limit=1").json()
    second = admin.get("/api/admin/whatsapp/history?limit=1&offset=1").json()
    assert first["total"] == second["total"] == 3
    assert first["items"][0]["id"] != second["items"][0]["id"]
    failed = admin.get("/api/admin/whatsapp/history?status=failed&direction=outbound").json()
    assert failed["total"] == 1 and failed["items"][0]["error"] == "timeout"
    whatsapp_history.update(sent, "failed", "HTTP 503")
    assert admin.get("/api/admin/whatsapp/history?status=failed").json()["total"] == 2
    assert admin.get("/api/admin/whatsapp/history?direction=inbound").json()["items"][0]["id"] == received


def test_voice_transcript_update_uses_same_redaction_and_preserves_text_without_override(admin):
    event_id = whatsapp_history.record("9848012345", "inbound", "Voice note", "received")
    whatsapp_history.update(event_id, "received", text="Pension question. Phone 98480 12345. OTP 123456. token=hidden-value")
    item = admin.get("/api/admin/whatsapp/history").json()["items"][0]
    assert "Pension question" in item["body"]
    assert not any(secret in item["body"] for secret in ("98480 12345", "123456", "hidden-value"))
    whatsapp_history.update(event_id, "failed", "processing_failed")
    after = admin.get("/api/admin/whatsapp/history").json()["items"][0]
    assert after["body"] == item["body"] and after["error"] == "processing_failed"


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "offset=100001", "status=delivered", "direction=invalid"])
def test_history_rejects_unbounded_or_unknown_filters(admin, query):
    assert admin.get("/api/admin/whatsapp/history?" + query).status_code == 422


def test_delete_my_data_removes_only_that_whatsapp_peers_history(admin):
    whatsapp_history.record("9848012345", "inbound", "My request", "received")
    whatsapp_history.record("9000011111", "inbound", "Another request", "received")
    sid = "wa_" + hashlib.sha256(b"919848012345").hexdigest()[:24]
    store.delete(sid)
    assert admin.get("/api/admin/whatsapp/history").json()["total"] == 2
    store.delete(sid, submissions=True)
    remaining = admin.get("/api/admin/whatsapp/history").json()
    assert remaining["total"] == 1 and remaining["items"][0]["phone"] == "******1111"


def test_logging_failure_does_not_interrupt_message_delivery(monkeypatch):
    def failed(*args):
        raise RuntimeError("private database connection info")

    monkeypatch.setattr(store, "add_whatsapp_activity", failed)
    monkeypatch.setattr(store, "update_whatsapp_activity", failed)
    assert whatsapp_history.record("9848012345", "inbound", "Hello", "received") is None
    whatsapp_history.update("event", "failed", "delivery_failed")
    assert whatsapp_history.record("9848012345", "other", "Hello", "received") is None


@pytest.fixture
def bridge(admin, monkeypatch):
    whatsapp_chat._seen.clear()
    monkeypatch.setattr(config, "WHATSAPP_WEBHOOK_SECRET", "s3cret")
    state = {"failure": None, "calls": []}

    def call(method, path, body=None, timeout=30):
        state["calls"].append((path, body))
        request = httpx.Request(method, "https://bridge.example.test" + path)
        if state["failure"] == "timeout":
            raise httpx.ReadTimeout("private request details", request=request)
        if state["failure"]:
            return httpx.Response(503, json={"error": "private-provider-response"}, request=request)
        return httpx.Response(201, json={"key": {"id": "fake-provider-id"}}, request=request)

    monkeypatch.setattr(evolution, "_call", call)
    return state


@pytest.mark.parametrize("kind", ["text", "document"])
def test_outbound_provider_acceptance_creates_one_redacted_history_entry(admin, bridge, tmp_path, kind):
    if kind == "text":
        evolution.send_text("9848012345", "Application ready. Phone 98480 12345")
    else:
        pdf = tmp_path / "test.pdf"
        pdf.write_bytes(b"%PDF-private-binary-content")
        evolution.send_document("9848012345", pdf, "test.pdf", "Application ready. Phone 98480 12345")
    items = admin.get("/api/admin/whatsapp/history").json()["items"]
    assert len(items) == 1 and items[0]["status"] == "sent" and items[0]["direction"] == "outbound"
    assert items[0]["phone"] == "******2345" and "98480 12345" not in items[0]["body"]
    assert "Application ready" in items[0]["body"] and "private-binary-content" not in str(items)
    assert len(bridge["calls"]) == 1


@pytest.mark.parametrize("failure,error", [("http", "HTTP 503"), ("timeout", "timeout")])
def test_outbound_provider_failure_is_recorded_and_still_raises(admin, bridge, failure, error):
    bridge["failure"] = failure
    with pytest.raises(httpx.HTTPError):
        evolution.send_text("9848012345", "The response to your question")
    items = admin.get("/api/admin/whatsapp/history").json()["items"]
    assert len(items) == 1 and items[0]["status"] == "failed" and items[0]["error"] == error
    assert "private-provider-response" not in str(items) and "private request details" not in str(items)


def test_duplicate_inbound_webhook_records_once_and_records_one_reply(admin, bridge):
    body = payload("help", jid="919000055555@s.whatsapp.net", mid="history-dedup")
    assert admin.post("/api/whatsapp/webhook", json=body, headers=H).status_code == 200
    assert admin.post("/api/whatsapp/webhook", json=body, headers=H).status_code == 200
    items = admin.get("/api/admin/whatsapp/history").json()["items"]
    assert sorted((item["direction"], item["status"]) for item in items) == [("inbound", "received"), ("outbound", "sent")]
    assert len(bridge["calls"]) == 1


def test_voice_transcript_replaces_placeholder_and_is_redacted_in_history(admin, bridge, monkeypatch):
    from app.services import stt

    phone = "919000066666"
    sid = "wa_" + hashlib.sha256(phone.encode()).hexdigest()[:24]
    c = Conv(id=sid, lang="en-IN", channel="whatsapp")
    store.save(sid, c.model_dump_json())
    monkeypatch.setattr(evolution, "audio_bytes", lambda key: (b"voice-test", "audio/ogg"))
    monkeypatch.setattr(stt, "transcribe", lambda *args, **kwargs: ("Pension question. OTP 123456", "en-IN"))
    monkeypatch.setattr(whatsapp_chat, "turn", lambda *args, **kwargs: {"reply": "Please confirm your request.", "choices": [], "letter_ready": False})
    body = payload(jid=phone + "@s.whatsapp.net", mid="history-voice")
    body["data"]["message"] = {"audioMessage": {}}
    assert admin.post("/api/whatsapp/webhook", json=body, headers=H).status_code == 200
    incoming = admin.get("/api/admin/whatsapp/history?direction=inbound").json()["items"]
    assert len(incoming) == 1 and "Pension question" in incoming[0]["body"]
    assert "123456" not in incoming[0]["body"] and incoming[0]["status"] == "received"


@pytest.mark.parametrize("acknowledgement_fails", [False, True])
def test_delete_data_erases_history_and_never_recreates_it_with_confirmation(admin, bridge, acknowledgement_fails):
    phone = "919000077777"
    sid = "wa_" + hashlib.sha256(phone.encode()).hexdigest()[:24]
    store.save(sid, Conv(id=sid, lang="en-IN", channel="whatsapp").model_dump_json())
    whatsapp_history.record(phone, "inbound", "Previous private request", "received")
    whatsapp_history.record("919000088888", "inbound", "Other citizen", "received")
    bridge["failure"] = "http" if acknowledgement_fails else None
    body = payload("delete my data", jid=phone + "@s.whatsapp.net", mid="history-delete")
    assert admin.post("/api/whatsapp/webhook", json=body, headers=H).status_code == 200
    assert store.load(sid) is None
    remaining = admin.get("/api/admin/whatsapp/history").json()["items"]
    assert len(remaining) == 1 and remaining[0]["phone"] == "******8888"


@pytest.mark.parametrize("failure", [None, "upload", "recipient", "timeout"])
def test_meta_fallback_history_tracks_each_recipient_and_upload_failure(admin, monkeypatch, tmp_path, failure):
    pdf = tmp_path / "letter.pdf"
    pdf.write_bytes(b"%PDF-private-binary-content")
    monkeypatch.setattr(config, "WHATSAPP_OFFICE_TO", "9000011111")
    sent = []

    def post(url, **kwargs):
        request = httpx.Request("POST", url)
        if url.endswith("/media"):
            return httpx.Response(503 if failure == "upload" else 200,
                                  json={"id": "media-test", "private": "do-not-log-provider-body"}, request=request)
        sent.append(kwargs["json"]["to"])
        if failure == "timeout":
            raise httpx.ReadTimeout("private-provider-text", request=request)
        rejected = failure == "recipient" and len(sent) == 2
        return httpx.Response(403 if rejected else 200, json={"messages": [{"id": "test-message"}], "private": "do-not-log-provider-body"}, request=request)

    monkeypatch.setattr(whatsapp.httpx, "post", post)
    if failure:
        with pytest.raises((httpx.HTTPError, RuntimeError)):
            whatsapp.send_letter("9848012345", pdf, "Application ready. Phone 98480 12345")
    else:
        whatsapp.send_letter("9848012345", pdf, "Application ready. Phone 98480 12345")
    items = admin.get("/api/admin/whatsapp/history").json()["items"]
    statuses = {item["phone"]: (item["status"], item["error"]) for item in items}
    expected = {
        None: {"******2345": ("sent", ""), "******1111": ("sent", "")},
        "upload": {"******2345": ("failed", "HTTP 503")},
        "recipient": {"******2345": ("sent", ""), "******1111": ("failed", "HTTP 403")},
        "timeout": {"******2345": ("failed", "timeout")},
    }
    assert statuses == expected[failure] and len(items) == len(statuses)
    assert all("Application ready" in item["body"] for item in items)
    assert not any(secret in str(items) for secret in ("98480 12345", "private-provider-text", "do-not-log-provider-body", "private-binary-content"))
