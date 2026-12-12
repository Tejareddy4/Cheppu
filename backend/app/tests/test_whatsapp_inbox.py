"""Admin inbox routing, idempotency, takeover and privacy with mocked delivery only."""
import threading
import uuid

import httpx
import pytest

from app import config
from app.api import whatsapp_chat
from app.api import whatsapp_history as inbox
from app.graph.state import Conv
from app.main import app
from app.services import auth, evolution, store, whatsapp_history
from app.tests.test_whatsapp_chat import H, payload

PHONE = "919000100001"
OTHER = "919000100002"


@pytest.fixture
def admin(client, monkeypatch):
    store._run("DELETE FROM whatsapp_activity")
    store._run("DELETE FROM whatsapp_contacts")
    whatsapp_chat._seen.clear()
    monkeypatch.setattr(config, "WHATSAPP_WEBHOOK_SECRET", "s3cret")
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "staff@example.test"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "state", lambda: "open")
    monkeypatch.setattr(evolution, "send_text", lambda number, text, **kwargs: calls.append((number, text, kwargs)))
    return calls


def contact(phone=PHONE, name="Lakshmi", text="Where do I apply?"):
    whatsapp_history.record(phone, "inbound", text, "received", name=name, international=True)
    return whatsapp_history.peer_key(phone, international=True)


def send(admin, peer, text="Hello", request_id=None, **extra):
    return admin.post(f"/api/admin/whatsapp/conversations/{peer}/messages",
                      json={"text": text, "request_id": request_id or str(uuid.uuid4()), **extra})


def test_inbox_endpoints_require_admin(client):
    peer = "a" * 24
    for method, path, body in (
        ("get", "/conversations", None), ("get", f"/conversations/{peer}/messages", None),
        ("get", f"/conversations/{peer}/requests/{uuid.uuid4()}", None),
        ("post", f"/conversations/{peer}/messages", {"text": "Hello", "request_id": str(uuid.uuid4())}),
        ("post", f"/conversations/{peer}/mode", {"mode": "team"}),
    ):
        response = getattr(client, method)("/api/admin/whatsapp" + path, **({"json": body} if body else {}))
        assert response.status_code in (401, 403, 503)


def test_list_uses_inbound_name_masks_contact_and_retains_legacy_history(admin, sent):
    body = payload("help", jid=PHONE + "@s.whatsapp.net", mid="inbox-name")
    body["data"]["pushName"] = "Lakshmi token=private-value"
    admin.post("/api/whatsapp/webhook", json=body, headers=H)
    peer = whatsapp_history.peer_key(PHONE, international=True)
    legacy = contact(OTHER, "Old contact", "Old history")
    store._run("DELETE FROM whatsapp_contacts WHERE peer_key=?", (legacy,))
    response = admin.get("/api/admin/whatsapp/conversations").json()
    rows = {row["id"]: row for row in response["items"]}
    assert rows[peer]["name"] == "Lakshmi [credential removed]"
    assert rows[peer]["can_reply"] is True and rows[peer]["phone"] == "******0001"
    assert rows[legacy]["can_reply"] is False
    assert PHONE not in str(response) and OTHER not in str(response) and "private-value" not in str(response)
    assert admin.get("/api/admin/whatsapp/conversations?search=lakshmi").json()["total"] == 1
    assert admin.get("/api/admin/whatsapp/conversations?search=0002").json()["items"][0]["id"] == legacy
    assert send(admin, legacy).status_code == 409
    assert len(sent) == 1  # only the earlier inbound help reply


def test_messages_are_chronological_bounded_and_isolated_by_peer(admin):
    peer = contact(text="First")
    second = whatsapp_history.record(PHONE, "inbound", "Second", "received", international=True)
    third = whatsapp_history.record(PHONE, "inbound", "Third", "received", international=True)
    other = contact(OTHER, "Other citizen", "Other private conversation")
    other_id = store.whatsapp_conversations(peer=other)["items"][0]["last_message"]["id"]
    page = admin.get(f"/api/admin/whatsapp/conversations/{peer}/messages?limit=2").json()
    assert [item["body"] for item in page["items"]] == ["Second", "Third"] and page["has_more"]
    assert [item["id"] for item in page["items"]] == [second, third]
    older = admin.get(f"/api/admin/whatsapp/conversations/{peer}/messages?limit=2&before={second}").json()
    assert [item["body"] for item in older["items"]] == ["First"] and not older["has_more"]
    assert "Other private conversation" not in str(page)
    assert admin.get(f"/api/admin/whatsapp/conversations/{peer}/messages?before={other_id}").status_code == 404
    for query in ("limit=0", "limit=101"):
        assert admin.get(f"/api/admin/whatsapp/conversations/{peer}/messages?{query}").status_code == 422
    for query in ("limit=101", "offset=-1", "offset=100001"):
        assert admin.get("/api/admin/whatsapp/conversations?" + query).status_code == 422


def test_reply_sends_exact_text_only_to_stored_contact_and_replay_never_resends(admin, sent):
    peer = contact()
    contact(OTHER, "Another citizen")
    request_id = str(uuid.uuid4())
    text = "*Hello*\n\nPlease bring your form."
    result = send(admin, peer, text, request_id).json()
    assert result["mode"] == "team"
    assert result["message"]["status"] == "sent" and result["message"]["actor"] == "staff@example.test"
    assert sent == [("+" + PHONE, text, {"log_history": False})]
    assert send(admin, peer, text, request_id).json()["message"]["id"] == result["message"]["id"]
    assert len(sent) == 1
    assert send(admin, peer, "Changed text", request_id).status_code == 409
    assert send(admin, peer, phone=OTHER).status_code == 422
    history = store.whatsapp_messages(peer)["items"]
    assert len([item for item in history if item["direction"] == "outbound"]) == 1
    assert store.whatsapp_contact(whatsapp_history.peer_key(OTHER, True))["mode"] == "bot"


@pytest.mark.parametrize("text", ["", "   ", "x" * 2001])
def test_reply_rejects_empty_or_long_messages(admin, sent, text):
    assert send(admin, contact(), text).status_code == 422
    assert not sent


def test_disconnected_provider_does_not_send_or_reserve(admin, sent, monkeypatch):
    peer = contact()
    monkeypatch.setattr(evolution, "state", lambda: "close")
    assert send(admin, peer).status_code == 409
    assert not sent and len(store.whatsapp_messages(peer)["items"]) == 1


def test_uncertain_failure_is_persisted_and_same_request_does_not_retry(admin, monkeypatch):
    peer = contact()
    attempts = []
    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "state", lambda: "open")

    def fail(*args, **kwargs):
        attempts.append(args)
        raise httpx.ReadTimeout("private provider details")

    monkeypatch.setattr(evolution, "send_text", fail)
    request_id = str(uuid.uuid4())
    failed = send(admin, peer, "Please confirm", request_id)
    assert failed.status_code == 502 and "private provider details" not in failed.text
    replay = send(admin, peer, "Please confirm", request_id).json()
    assert replay["message"]["status"] == "failed" and replay["message"]["error"] == "timeout"
    assert replay["mode"] == "team" and len(attempts) == 1


def test_persisted_pending_reservation_does_not_send_again(admin, sent):
    peer = contact()
    request_id = str(uuid.uuid4())
    event = whatsapp_history.reply_id(peer, request_id)
    import hashlib
    store.reserve_whatsapp_reply(event, peer, "0001", "Hello", "staff@example.test", hashlib.sha256(b"Hello").hexdigest())
    result = send(admin, peer, "Hello", request_id).json()
    assert result["message"]["status"] == "pending" and not sent


def test_request_status_is_read_only_for_missing_pending_sent_and_other_citizens(admin, sent, monkeypatch):
    import hashlib

    peer = contact()
    other = contact(OTHER, "Other citizen")
    missing = str(uuid.uuid4())
    pending = str(uuid.uuid4())
    sent_id = str(uuid.uuid4())
    send(admin, peer, "Team reply", sent_id)
    event = whatsapp_history.reply_id(peer, pending)
    store.reserve_whatsapp_reply(event, peer, "0001", "Pending reply", "staff@example.test", hashlib.sha256(b"Pending reply").hexdigest())

    def no_provider_calls(*args, **kwargs):
        raise AssertionError("A status check must not contact the provider")

    monkeypatch.setattr(evolution, "state", no_provider_calls)
    monkeypatch.setattr(evolution, "send_text", no_provider_calls)
    path = f"/api/admin/whatsapp/conversations/{peer}/requests/"
    assert admin.get(path + missing).json() == {"message": None, "mode": "team"}
    assert admin.get(path + pending).json()["message"]["status"] == "pending"
    result = admin.get(path + sent_id).json()
    assert result["message"]["status"] == "sent" and "request_hash" not in result["message"]
    assert admin.get(f"/api/admin/whatsapp/conversations/{other}/requests/{sent_id}").json()["message"] is None
    assert len(sent) == 1
    store._run("DELETE FROM whatsapp_contacts WHERE peer_key=?", (other,))
    assert admin.get(f"/api/admin/whatsapp/conversations/{other}/requests/{sent_id}").status_code == 409


def test_team_mode_logs_text_and_voice_without_bot_replies_then_resumes(admin, sent, monkeypatch):
    from app.services import stt

    peer = contact()
    assert admin.post(f"/api/admin/whatsapp/conversations/{peer}/mode", json={"mode": "team"}).json() == {"mode": "team"}
    admin.post("/api/whatsapp/webhook", json=payload("help", jid=PHONE + "@s.whatsapp.net", mid="team-text"), headers=H)
    monkeypatch.setattr(evolution, "audio_bytes", lambda key: (b"voice", "audio/ogg"))
    monkeypatch.setattr(stt, "transcribe", lambda *args, **kwargs: ("Voice question OTP 123456", "en-IN"))
    audio = payload(jid=PHONE + "@s.whatsapp.net", mid="team-voice")
    audio["data"]["message"] = {"audioMessage": {}}
    admin.post("/api/whatsapp/webhook", json=audio, headers=H)
    assert not sent
    messages = store.whatsapp_messages(peer)["items"]
    assert any("Voice question" in row["body"] for row in messages) and "123456" not in str(messages)
    monkeypatch.setattr(stt, "transcribe", lambda *args, **kwargs: ("", "en-IN"))
    audio["data"]["key"]["id"] = "team-voice-empty"
    admin.post("/api/whatsapp/webhook", json=audio, headers=H)
    assert not sent
    admin.post(f"/api/admin/whatsapp/conversations/{peer}/mode", json={"mode": "bot"})
    admin.post("/api/whatsapp/webhook", json=payload("help", jid=PHONE + "@s.whatsapp.net", mid="bot-resumed"), headers=H)
    assert len(sent) == 1


@pytest.mark.parametrize("voice", [False, True])
def test_team_mode_delete_erases_routing_and_history_for_ten_digit_international_jid(admin, sent, monkeypatch, voice):
    from app.services import stt

    phone = "6581234567"
    peer = contact(phone, "Singapore citizen")
    contact(OTHER, "Another citizen")
    sid = "wa_" + peer
    store.save(sid, Conv(id=sid, lang="en-IN", channel="whatsapp").model_dump_json())
    admin.post(f"/api/admin/whatsapp/conversations/{peer}/mode", json={"mode": "team"})
    body = payload("delete my data", jid=phone + "@s.whatsapp.net", mid="team-delete")
    if voice:
        body["data"]["message"] = {"audioMessage": {}}
        monkeypatch.setattr(evolution, "audio_bytes", lambda key: (b"voice", "audio/ogg"))
        monkeypatch.setattr(stt, "transcribe", lambda *args, **kwargs: ("delete my data", "en-IN"))
    admin.post("/api/whatsapp/webhook", json=body, headers=H)
    assert store.whatsapp_contact(peer) is None and store.load(sid) is None
    assert not store.whatsapp_messages(peer)["items"]
    assert store.whatsapp_conversations()["total"] == 1
    assert sent[0][0] == "+" + phone and sent[0][2] == {"log_history": False}


def test_team_send_lock_prevents_an_overlapping_bot_reply(admin, monkeypatch):
    peer = contact()
    entered, release = threading.Event(), threading.Event()
    sent, failures = [], []
    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "state", lambda: "open")

    def delivery(*args, **kwargs):
        sent.append(args)
        entered.set()
        assert release.wait(3)

    monkeypatch.setattr(evolution, "send_text", delivery)

    def staff_reply():
        try:
            inbox.reply(inbox.ReplyIn(text="Team response", request_id=uuid.uuid4()), peer, {"email": "staff@example.test"})
        except Exception as exc:
            failures.append(exc)

    staff = threading.Thread(target=staff_reply)
    citizen = threading.Thread(target=lambda: whatsapp_chat.handle(evolution.Inbound(PHONE, "help", False, {}, "while-team-sends")))
    staff.start()
    assert entered.wait(3)
    citizen.start()
    release.set()
    staff.join(3); citizen.join(3)
    assert not staff.is_alive() and not citizen.is_alive() and not failures
    assert len(sent) == 1
    assert store.whatsapp_messages(peer)["items"][-1]["direction"] == "inbound"
