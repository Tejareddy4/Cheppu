import sqlite3
import threading
import time

from app.config import DB_PATH, PDF_DIR

_lock = threading.Lock()  # ponytail: one global lock, fine for a single-process demo.


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL)")
    return c


def load(sid: str) -> str | None:
    with _lock, _conn() as c:
        row = c.execute("SELECT data FROM sessions WHERE id=?", (sid,)).fetchone()
    return row[0] if row else None


def save(sid: str, data: str) -> None:
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO sessions (id, data, updated) VALUES (?,?,?)", (sid, data, time.time()))


def delete(sid: str) -> None:
    with _lock, _conn() as c:
        c.execute("DELETE FROM sessions WHERE id=?", (sid,))
    for p in PDF_DIR.glob(f"{sid}*.pdf"):
        p.unlink(missing_ok=True)
