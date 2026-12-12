"""WhatsApp copy and Meta letter delivery using a configured approved template with a DOCUMENT header.

Business-initiated messages must be templates, so free-form document messages would fail outside a 24h chat window.
"""
from pathlib import Path

import httpx

from app import config
from app.services import i18n, whatsapp_history


def chat_message(reply: str, choices: list[dict] | None = None, lang: str = i18n.DEFAULT) -> str:
    """WhatsApp-native formatting; the conversation engine keeps owning the words and choices."""
    parts = ["*Cheppu*", reply.strip()]
    if choices:
        parts += ["\n".join(f"{n}. {c['label']}" for n, c in enumerate(choices, 1)), f"_{i18n.ui(lang, 'wa_choices')}_"]
    return "\n\n".join(parts)


def document_caption(title: str, lang: str) -> str:
    return f"*Cheppu* · 📄\n\n*{title}*\n\n_{i18n.ui(lang, 'wa_document')}_"


def enabled() -> bool:
    return bool(config.WHATSAPP_TOKEN and config.WHATSAPP_PHONE_ID)


def _to_e164(mobile: str) -> str:
    digits = "".join(ch for ch in mobile if ch.isdigit())
    return digits if len(digits) > 10 else "91" + digits  # Indian 10-digit mobile


def send_letter(mobile: str, pdf: Path, title: str) -> None:
    """Raises on failure; the caller records the status."""
    base = f"https://graph.facebook.com/{config.GRAPH_VERSION}/{config.WHATSAPP_PHONE_ID}"
    auth = {"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"}
    to, response = mobile, None
    summary = f"[PDF document] {title}"
    try:
        response = httpx.post(
            f"{base}/media", headers=auth, timeout=30,
            data={"messaging_product": "whatsapp", "type": "application/pdf"},
            files={"file": ("cheppu-letter.pdf", pdf.read_bytes(), "application/pdf")},
        )
        response.raise_for_status()
        media_id = response.json()["id"]
        for to in filter(None, [mobile, config.WHATSAPP_OFFICE_TO]):
            response = None
            response = httpx.post(f"{base}/messages", headers=auth, timeout=30, json={
                "messaging_product": "whatsapp", "to": _to_e164(to), "type": "template",
                "template": {
                    "name": config.WHATSAPP_TEMPLATE, "language": {"code": config.WHATSAPP_TEMPLATE_LANG},
                    "components": [
                        {"type": "header", "parameters": [{"type": "document", "document": {"id": media_id, "filename": "cheppu-letter.pdf"}}]},
                        {"type": "body", "parameters": [{"type": "text", "text": title}]},
                    ],
                },
            })
            if response.status_code >= 400:
                raise RuntimeError(f"WhatsApp {response.status_code}")
            whatsapp_history.record(to, "outbound", summary, "sent")
    except Exception as exc:
        error = f"HTTP {response.status_code}" if response is not None and response.status_code >= 400 else "timeout" if isinstance(exc, httpx.TimeoutException) else "delivery_failed"
        whatsapp_history.record(to, "outbound", summary, "failed", error=error)
        raise


if __name__ == "__main__":
    assert _to_e164("98480 12345") == "919848012345"
    assert _to_e164("+91 98480 12345") == "919848012345"
    print("ok")
