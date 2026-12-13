"""Office settings an admin changes in /admin Settings: the WhatsApp line (Evolution API) and the help line.

Saved in the `settings` table under "office"; they override .env on startup and on save, like services/ai.py.
"""
import logging
import re
import secrets
from urllib.parse import urlsplit

from app import config
from app.services import store
from app.services.ai import _mask

log = logging.getLogger("cheppu.office")
PLAIN = ("EVOLUTION_API_URL", "EVOLUTION_INSTANCE", "WHATSAPP_WEBHOOK_URL", "WHATSAPP_OFFICE_TO", "OFFICE_HELPLINE", "PUBLIC_SUPPORT_PHONE", "PUBLIC_SUPPORT_HOURS")
SECRET = "EVOLUTION_API_KEY"
ATTRS = (*PLAIN, SECRET, "WHATSAPP_WEBHOOK_SECRET")
WEBHOOK_PATH = "/api/whatsapp/webhook"
_ENV = {a: getattr(config, a) for a in ATTRS}


def _saved() -> dict:
    return store.get_setting("office", {}) or {}


def _apply(s: dict) -> None:
    for a in ATTRS:  # every caller reads config.X at call time, so this takes effect at once
        setattr(config, a, s.get(a) or _ENV[a])


def load() -> None:
    try:
        _apply(_saved())
    except Exception as e:  # DB down: keep .env values
        log.warning("could not load office settings: %s", e)


def view() -> dict:
    s = _saved()
    return {"values": {a: getattr(config, a) for a in PLAIN}, "key": _mask(config.EVOLUTION_API_KEY),
            "key_source": "admin" if s.get(SECRET) else "env" if _ENV[SECRET] else ""}


def _url(v: str, name: str) -> str:
    v = v.strip().rstrip("/")
    if v and (urlsplit(v).scheme not in ("http", "https") or not urlsplit(v).hostname):
        raise ValueError(f"{name} must start with https:// or http://")
    return v


def update(values: dict[str, str], key: str = "") -> None:
    """values: "" goes back to .env. key "" keeps the saved one."""
    s = _saved()
    new = {a: str(values[a]).strip() for a in PLAIN if a in values}
    if new.get("PUBLIC_SUPPORT_PHONE") and not public_phone(new["PUBLIC_SUPPORT_PHONE"]):
        raise ValueError("Public support phone must be an Indian mobile or a number with country code (for example +91 followed by 10 digits)")
    if len(new.get("PUBLIC_SUPPORT_HOURS", "")) > 160:
        raise ValueError("Calling hours must be 160 characters or fewer")
    for a, name in (("EVOLUTION_API_URL", "The Evolution API address"), ("WHATSAPP_WEBHOOK_URL", "The webhook address")):
        if a in new:
            new[a] = _url(new[a], name)
    to = new.get("WHATSAPP_OFFICE_TO")
    if to and not store.mobile10(to):
        raise ValueError("The office WhatsApp number must be a 10-digit mobile")
    moved = "EVOLUTION_API_URL" in new and urlsplit(new.get("EVOLUTION_API_URL") or _ENV["EVOLUTION_API_URL"]).netloc != urlsplit(config.EVOLUTION_API_URL).netloc
    if moved and config.EVOLUTION_API_URL and config.EVOLUTION_API_KEY and not key.strip():
        raise ValueError("The server address changed: enter its API key again, so the old key is not sent to another server")
    s.update({a: v if v != _ENV[a] else "" for a, v in new.items()})  # same as .env: keep following .env
    if key.strip():
        s[SECRET] = key.strip()
    if not (s.get("WHATSAPP_WEBHOOK_URL") or _ENV["WHATSAPP_WEBHOOK_URL"]) and config.APP_URL:
        s["WHATSAPP_WEBHOOK_URL"] = config.APP_URL + WEBHOOK_PATH
    if not (s.get("WHATSAPP_WEBHOOK_SECRET") or _ENV["WHATSAPP_WEBHOOK_SECRET"]):
        s["WHATSAPP_WEBHOOK_SECRET"] = secrets.token_urlsafe(32)  # Evolution sends it back with every message; nobody types it
    store.set_setting("office", {k: v for k, v in s.items() if v})
    _apply(s)


def public_phone(value: str) -> str:
    """Only explicit public configuration becomes a telephone link; never expose transfer/private numbers."""
    number = re.sub(r"[\s().-]", "", value)
    if re.fullmatch(r"[6-9][0-9]{9}", number):
        return "+91" + number
    return number if re.fullmatch(r"\+[1-9][0-9]{7,14}", number) else ""


def public_contact() -> dict:
    number = public_phone(config.PUBLIC_SUPPORT_PHONE)
    return {"phone": number, "hours": config.PUBLIC_SUPPORT_HOURS if number else ""}
