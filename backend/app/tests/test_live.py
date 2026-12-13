import pytest
import json
import jwt
import httpx

from app import config


@pytest.fixture(autouse=True)
def no_livekit_by_default(monkeypatch):
    monkeypatch.setattr(config, "LIVEKIT_VOICE_ENABLED", False)


def configure_livekit(monkeypatch):
    monkeypatch.setattr(config, "LIVEKIT_VOICE_ENABLED", True)
    monkeypatch.setattr(config, "LIVEKIT_URL", "wss://test.livekit.cloud")
    monkeypatch.setattr(config, "LIVEKIT_API_KEY", "test-api-key")
    monkeypatch.setattr(config, "LIVEKIT_API_SECRET", "test-secret-" * 4)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "provider-secret")


def test_livekit_room_token_is_scoped_and_dispatches_correct_agent(client, monkeypatch):
    configure_livekit(monkeypatch)
    monkeypatch.setattr("app.services.livekit_voice.httpx.get", lambda *a, **k: httpx.Response(200))
    monkeypatch.setattr("app.api.live.httpx.post", lambda *a, **k: pytest.fail("Must not mint a Gemini browser token"))
    sid = client.post("/api/session", json={"lang": "te-IN"}).json()["session_id"]
    body = client.post(f"/api/session/{sid}/live").json()
    assert body["transport"] == "livekit" and body["enabled"]
    claims = jwt.decode(body["token"], config.LIVEKIT_API_SECRET, algorithms=["HS256"])
    assert claims["video"]["room"] == body["room"]
    assert claims["video"]["canPublishSources"] == ["microphone"]
    assert claims["video"]["canUpdateOwnMetadata"] is False
    assert not claims["video"].get("roomAdmin")
    assert claims["exp"] - claims["nbf"] == 300
    dispatch = claims["roomConfig"]["agents"][0]
    assert dispatch["agentName"] == config.LIVEKIT_VOICE_AGENT
    assert json.loads(dispatch["metadata"]) == {"identity": claims["sub"], "lang": "te-IN"}
    assert "provider-secret" not in json.dumps(body)
    assert "test-secret" not in json.dumps(body)


def test_unavailable_worker_preserves_direct_voice_fallback(client, monkeypatch):
    configure_livekit(monkeypatch)
    def offline(*a, **k):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr("app.services.livekit_voice.httpx.get", offline)
    monkeypatch.setattr("app.api.live.httpx.post", lambda *a, **k: httpx.Response(
        200, json={"name": "ephemeral"}, request=httpx.Request("POST", "https://example.test")))
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    body = client.post(f"/api/session/{sid}/live").json()
    assert body["token"] == "ephemeral" and "ws_url" in body
    assert client.get("/api/session/livekit/status").json() == {"configured": True, "ready": False, "transport": "gemini"}


def test_livekit_never_issues_room_for_missing_session(client, monkeypatch):
    configure_livekit(monkeypatch)
    monkeypatch.setattr("app.services.livekit_voice.httpx.get", lambda *a, **k: pytest.fail("Session must be checked first"))
    assert client.post("/api/session/missing/live").status_code == 404


def test_live_token_endpoint_shape_and_setup(client, monkeypatch):
    class Response:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"name": "ephemeral-test-token"}
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr("app.api.live.httpx.post", lambda *args, **kwargs: Response())
    sid = client.post("/api/session", json={"lang": "te-IN"}).json()["session_id"]
    result = client.post(f"/api/session/{sid}/live")
    assert result.status_code == 200
    body = result.json()
    assert body["token"] == "ephemeral-test-token" and body["enabled"] is True
    assert body["live_langs"] == ["te-IN", "hi-IN", "ta-IN", "kn-IN", "ml-IN", "en-IN"]
    setup = body["setup"]["setup"]
    declaration = setup["tools"][0]["functionDeclarations"][0]
    assert declaration["behavior"] == "BLOCKING"
    assert "Telugu" in setup["systemInstruction"]["parts"][0]["text"]


def test_live_missing_key_returns_503(client, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    sid = client.post("/api/session").json()["session_id"]
    assert client.post(f"/api/session/{sid}/live").status_code == 503
