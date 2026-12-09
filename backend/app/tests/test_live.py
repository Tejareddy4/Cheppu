import pytest

from app import config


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
