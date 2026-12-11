from app import config
from app.api import avatar

KEYS = {
    "LEMONSLICE_API_KEY": "ls-test", "LEMONSLICE_AGENT_ID": "agent-1", "LEMONSLICE_IMAGE_URL": "",
    "LEMONSLICE_MODEL": "", "LIVEKIT_URL": "wss://cheppu.livekit.cloud",
    "LIVEKIT_API_KEY": "lk-key", "LIVEKIT_API_SECRET": "lk-secret-that-is-long-enough-1234",
}


def _set(monkeypatch, **over):
    for k, v in {**KEYS, **over}.items():
        monkeypatch.setattr(config, k, v)


def test_disabled_without_keys(client, monkeypatch):
    _set(monkeypatch, LEMONSLICE_API_KEY="")
    assert client.post("/api/avatar/session").json() == {"enabled": False}


def test_session_created_with_half_body_and_tokens(client, monkeypatch):
    _set(monkeypatch)
    sent = {}

    class Response:
        def raise_for_status(self): pass
        def json(self): return {"session_id": "s1", "websocket_address": "wss://ls/ws/s1"}

    def fake_post(url, headers, json, timeout):
        sent.update(url=url, headers=headers, json=json)
        return Response()

    monkeypatch.setattr("app.api.avatar.httpx.post", fake_post)
    body = client.post("/api/avatar/session").json()
    assert body["enabled"] is True and body["websocket_address"] == "wss://ls/ws/s1"
    assert body["viewer_token"] and body["sample_rate"] == 24000
    req = sent["json"]
    assert sent["headers"]["X-API-Key"] == "ls-test"
    assert req["agent_id"] == "agent-1" and "agent_image_url" not in req
    assert req["transport_type"] == "websocket-livekit" and req["aspect_ratio"] == "2x3"
    assert req["livekit_properties"]["livekit_url"] == "wss://cheppu.livekit.cloud"
    assert req["livekit_properties"]["livekit_token"] != body["viewer_token"]


def test_image_url_used_when_no_agent_id(monkeypatch):
    _set(monkeypatch, LEMONSLICE_AGENT_ID="", LEMONSLICE_IMAGE_URL="https://example.com/officer.jpg")
    assert avatar.session_body("room")["agent_image_url"] == "https://example.com/officer.jpg"


def test_provider_failure_is_502(client, monkeypatch):
    _set(monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr("app.api.avatar.httpx.post", boom)
    assert client.post("/api/avatar/session").status_code == 502
