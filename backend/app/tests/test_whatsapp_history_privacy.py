"""Common copied credentials and formatted international numbers stay out of diagnostics."""
import pytest

from app.services import store, whatsapp_history


@pytest.mark.parametrize("text, secrets", [
    ('{"token": "review-test-token", "password": "review-test-password"}', ["review-test-token", "review-test-password"]),
    ("API key is review-test-key", ["review-test-key"]),
    ("'api_key': 'review test key'", ["review test key"]),
    ('{"password": "review \\"quoted\\" password"}', ["review", "quoted", "password"]),
    ("token=review-test-token, status=failed", ["review-test-token"]),
])
def test_common_credential_formats_are_redacted_before_record_and_update(monkeypatch, text, secrets):
    saved, updated = [], []
    monkeypatch.setattr(store, "add_whatsapp_activity", lambda *args: saved.append(args))
    monkeypatch.setattr(store, "update_whatsapp_activity", lambda *args: updated.append(args))
    event = whatsapp_history.record("9848012345", "inbound", text, "received")
    whatsapp_history.update(event, "received", text=text)
    for body in (saved[0][4], updated[0][3]):
        assert "[credential removed]" in body
        assert all(secret not in body for secret in secrets)


@pytest.mark.parametrize("phone", ["+1 415 555 2671", "+44 (20) 7946 0958", "0044 20 7946 0958", "+91 98480 12345", "98480 12345"])
def test_formatted_international_and_indian_numbers_are_redacted(phone):
    assert whatsapp_history._body(f"Call {phone}. Pension question") == "Call [phone removed]. Pension question"


def test_non_sensitive_service_details_remain_readable():
    text = "Meeting at 10:30 on 2026-12-12. Survey number 123. Fee 50. Token counter opens tomorrow."
    assert whatsapp_history._body(text) == text
