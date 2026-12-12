"""Message formatting and delivery contracts; no external messages are sent."""
import httpx
import pytest

from app import config
from app.services import evolution, i18n, store, submit, whatsapp


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_copy_exists_in_every_supported_language(lang):
    ui = i18n.pack(lang)["ui"]
    assert all(ui.get(key) for key in ("wa_choices", "wa_help", "wa_recover", "wa_attachment", "wa_document"))
    text = whatsapp.chat_message("Question?", [{"label": "Yes", "value": "yes"}], lang)
    assert text == f"*Cheppu*\n\nQuestion?\n\n1. Yes\n\n_{ui['wa_choices']}_"
    caption = whatsapp.document_caption("Pension · CH-ABC123", lang)
    assert "\n\n*Pension · CH-ABC123*\n\n" in caption
    assert caption.endswith(f"_{ui['wa_document']}_")


def test_chat_keeps_the_engine_reply_and_choice_order_without_extra_promises():
    reply = "*Request details*\n\n- Village\n- Service\n\n_Please confirm._"
    assert whatsapp.chat_message(reply, lang="en-IN") == "*Cheppu*\n\n" + reply
    choices = [{"label": "Continue", "value": "next"}, {"label": "Go back", "value": "back"}]
    assert "1. Continue\n2. Go back" in whatsapp.chat_message(reply, choices, "en-IN")


def test_meta_document_template_keeps_approved_component_contract(tmp_path, monkeypatch):
    pdf = tmp_path / "letter.pdf"
    pdf.write_bytes(b"%PDF-test")
    monkeypatch.setattr(config, "WHATSAPP_OFFICE_TO", "")
    calls = []

    def post(url, **kwargs):
        calls.append(kwargs)
        return httpx.Response(200, json={"id": "media-id"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(whatsapp.httpx, "post", post)
    whatsapp.send_letter("9848012345", pdf, "Pension · CH-ABC123")
    body = calls[1]["json"]
    assert body["to"] == "919848012345"
    assert body["template"]["name"] == config.WHATSAPP_TEMPLATE
    assert body["template"]["components"] == [
        {"type": "header", "parameters": [{"type": "document", "document": {"id": "media-id", "filename": "cheppu-letter.pdf"}}]},
        {"type": "body", "parameters": [{"type": "text", "text": "Pension · CH-ABC123"}]},
    ]


def test_submission_caption_and_failed_delivery_status(tmp_path, monkeypatch):
    pdf = tmp_path / "letter.pdf"
    sent, statuses = [], []
    monkeypatch.setattr(config, "WHATSAPP_OFFICE_TO", "")
    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "send_document", lambda *args: sent.append(args))
    monkeypatch.setattr(store, "set_whatsapp", lambda *args: statuses.append(args))
    submit._send("test:form", "9848012345", pdf, "Pension · CH-ABC123", "en-IN")
    assert sent[0][3] == whatsapp.document_caption("Pension · CH-ABC123", "en-IN")
    assert statuses[-1][:2] == ("test:form", "sent")

    def fail(*args):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(evolution, "send_document", fail)
    submit._send("test:form", "9848012345", pdf, "Pension", "en-IN")
    assert statuses[-1][1] == "failed"
