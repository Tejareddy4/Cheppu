"""The demo password is public: that account must never change anything."""
import pytest

from app import config
from app.main import app
from app.services import auth


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(config, "NEON_AUTH_URL", "https://auth.example.test/auth")
    monkeypatch.setattr(config, "ADMIN_EMAILS", {"boss@example.test"})
    monkeypatch.setattr(config, "DEMO_ADMIN_EMAIL", "demo@example.test")
    monkeypatch.setattr(config, "DEMO_ADMIN_PASSWORD", "look-around")
    monkeypatch.setattr(auth, "verify", lambda token: {"email": token, "emailVerified": True})
    return {"Authorization": "Bearer demo@example.test"}


def test_demo_reads_but_cannot_write(client, demo):
    assert client.get("/api/admin/me", headers=demo).status_code == 200
    assert client.get("/api/admin/stats", headers=demo).status_code == 200
    for method, path in [("PUT", "/api/admin/settings"), ("DELETE", "/api/admin/kb"), ("POST", "/api/admin/campaigns"),
                         ("POST", "/api/whatsapp/connection/link"), ("GET", "/api/whatsapp/connection")]:
        assert client.request(method, path, headers=demo, json={}).status_code == 403, path
    assert client.get("/api/admin/me", headers={"Authorization": "Bearer other@example.test"}).status_code == 403


def test_every_admin_write_route_is_closed_to_demo():
    open_writes = {r.path for r in app.routes for m in getattr(r, "methods", None) or () if m not in ("GET", "HEAD", "OPTIONS") and auth.demo_allowed(m, r.path)}
    assert open_writes <= auth._DEMO_MAY_POST


def test_credentials_are_published_only_when_both_are_set(client, demo, monkeypatch):
    assert client.get("/api/admin/config").json()["demo"] == {"email": "demo@example.test", "password": "look-around"}
    monkeypatch.setattr(config, "DEMO_ADMIN_PASSWORD", "")
    assert client.get("/api/admin/config").json()["demo"] is None
