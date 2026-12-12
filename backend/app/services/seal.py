"""Encryption at rest for citizens' answers, letters, saved details, sessions and conversations.

DATA_KEY (a Fernet key) turns it on. Without it everything is stored as plain JSON, as before. Rows written before the key was
set stay readable and are encrypted the next time they are saved. Losing the key loses the sealed rows: keep a copy of it.
Mobile numbers and names that rows are looked up by stay in plain columns.
"""
import json
from functools import lru_cache

from cryptography.fernet import Fernet

from app import config

_MARK = "enc:"


@lru_cache(maxsize=2)
def _fernet(key: str) -> Fernet:
    return Fernet(key.encode())


def seal_text(text: str) -> str:
    return _MARK + _fernet(config.DATA_KEY).encrypt(text.encode()).decode() if config.DATA_KEY else text


def open_text(text: str) -> str:
    if not text.startswith(_MARK):
        return text
    if not config.DATA_KEY:
        raise RuntimeError("This row is encrypted: set DATA_KEY to the key it was saved with")
    return _fernet(config.DATA_KEY).decrypt(text[len(_MARK):].encode()).decode()


def seal_bytes(data: bytes | None) -> bytes | None:
    return _MARK.encode() + _fernet(config.DATA_KEY).encrypt(data) if data and config.DATA_KEY else data


def open_bytes(data: bytes | None) -> bytes | None:
    if not data or not data.startswith(_MARK.encode()):
        return data
    if not config.DATA_KEY:
        raise RuntimeError("This file is encrypted: set DATA_KEY to the key it was saved with")
    return _fernet(config.DATA_KEY).decrypt(data[len(_MARK):])


def dumps(value) -> str:
    """JSON text for a TEXT or JSONB column; sealed, it is one JSON string."""
    text = json.dumps(value, ensure_ascii=False)
    return json.dumps(seal_text(text)) if config.DATA_KEY else text


def loads(raw, default=None):
    """What dumps() wrote. Neon gives JSONB already parsed, SQLite gives the text."""
    if raw is None or raw == "":
        return default
    if isinstance(raw, str) and not raw.startswith(_MARK):
        raw = json.loads(raw)
    return json.loads(open_text(raw)) if isinstance(raw, str) and raw.startswith(_MARK) else raw
