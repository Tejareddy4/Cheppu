"""WhatsApp chat channel (Evolution API): inbound parsing, webhook auth, and a text message driving a turn. No network."""
import pytest

from app import config
from app.services import evolution, store

H = {"x-cheppu-webhook-secret": "s3cret"}


def payload(text="hello", jid="919848012345@s.whatsapp.net", from_me=False, mid="M1", **key):
    return {"event": "messages.upsert", "instance": "cheppu",
            "data": {"key": {"remoteJid": jid, "fromMe": from_me, "id": mid, **key}, "message": {"conversation": text}}}


def test_parse_inbound():
    m = evolution.parse_inbound(payload("నమస్తే"))
    assert (m.phone, m.text, m.has_audio, m.message_id) == ("919848012345", "నమస్తే", False, "M1")
    lid = evolution.parse_inbound(payload(jid="123@lid", remoteJidAlt="919848099999@s.whatsapp.net"))
    assert lid.phone == "919848099999"
    assert evolution.parse_inbound(payload(from_me=True)) is None
    assert evolution.parse_inbound(payload(jid="1203@g.us")) is None
    voice = payload()
    voice["data"]["message"] = {"ephemeralMessage": {"message": {"audioMessage": {}}}}
    assert evolution.parse_inbound(voice).has_audio


@pytest.fixture
def wa(monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_WEBHOOK_SECRET", "s3cret")
    sent = []
    monkeypatch.setattr(evolution, "send_text", lambda number, text: sent.append((number, text)))
    return sent


def test_webhook_rejects_bad_or_missing_secret(client, wa):
    assert client.post("/api/whatsapp/webhook", json=payload(), headers={"x-cheppu-webhook-secret": "nope"}).status_code == 401
    assert client.post("/api/whatsapp/webhook", json=payload()).status_code == 401
    assert wa == []


def test_webhook_unconfigured_is_503(client, monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_WEBHOOK_SECRET", "")
    assert client.post("/api/whatsapp/webhook", json=payload(), headers=H).status_code == 503


def test_text_message_drives_a_turn_once(client, wa):
    body = payload("మా అమ్మకు పెన్షన్ రావడం లేదు", mid="T1")
    assert client.post("/api/whatsapp/webhook", json=body, headers=H).json() == {"ok": True}
    assert len(wa) == 1 and wa[0][0] == "919848012345" and wa[0][1].strip()
    assert store.load("wa_" + __import__("hashlib").sha256(b"919848012345").hexdigest()[:24])
    client.post("/api/whatsapp/webhook", json=body, headers=H)  # same message id: ignored
    assert len(wa) == 1
