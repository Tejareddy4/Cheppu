"""Sessions, submissions and RAG chunks. Neon Postgres when DATABASE_URL is set, else local SQLite (no RAG)."""
import json
import sqlite3
import threading
import time

from app.config import DATABASE_URL, DB_PATH, PDF_DIR

_lock = threading.Lock()  # ponytail: one global lock, fine for a single-process demo.
PG = bool(DATABASE_URL)


def _conn():
    if PG:
        import psycopg

        # ponytail: a connection per call; add psycopg_pool if traffic grows.
        return psycopg.connect(DATABASE_URL, autocommit=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL)")
    c.execute(
        "CREATE TABLE IF NOT EXISTS submissions (session_id TEXT PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP, lang TEXT, "
        "request_type TEXT, mobile TEXT, fields TEXT, letter TEXT, office TEXT, channel TEXT, whatsapp_status TEXT DEFAULT 'pending', whatsapp_error TEXT)"
    )
    return c


def _q(sql: str) -> str:
    return sql.replace("?", "%s") if PG else sql


def _run(sql: str, args: tuple = (), fetch: bool = False):
    with _lock, _conn() as c:
        cur = c.execute(_q(sql), args)
        return cur.fetchall() if fetch else None


def load(sid: str) -> str | None:
    rows = _run("SELECT data FROM sessions WHERE id=?", (sid,), fetch=True)
    return rows[0][0] if rows else None


def save(sid: str, data: str) -> None:
    _run("INSERT INTO sessions (id, data, updated) VALUES (?,?,?) ON CONFLICT (id) DO UPDATE SET data=excluded.data, updated=excluded.updated", (sid, data, time.time()))


def delete(sid: str) -> None:
    _run("DELETE FROM sessions WHERE id=?", (sid,))
    _run("DELETE FROM submissions WHERE session_id LIKE ?", (sid + ":%",))
    for p in PDF_DIR.glob(f"{sid}*.pdf"):
        p.unlink(missing_ok=True)


def add_submission(sid: str, lang: str, rtype: str, mobile: str | None, fields: dict, letter: dict, office: str, channel: str) -> bool:
    """Insert once per session; False when it was already submitted."""
    rows = _run(
        "INSERT INTO submissions (session_id, lang, request_type, mobile, fields, letter, office, channel) VALUES (?,?,?,?,?,?,?,?) "
        "ON CONFLICT (session_id) DO NOTHING RETURNING session_id",
        (sid, lang, rtype, mobile, json.dumps(fields, ensure_ascii=False), json.dumps(letter, ensure_ascii=False), office, channel),
        fetch=True,
    )
    return bool(rows)


def set_whatsapp(sid: str, status: str, error: str | None = None) -> None:
    _run("UPDATE submissions SET whatsapp_status=?, whatsapp_error=? WHERE session_id=?", (status, error, sid))


def get_submissions(sid: str) -> list[dict]:
    rows = _run("SELECT session_id, request_type, mobile, whatsapp_status, whatsapp_error FROM submissions WHERE session_id LIKE ?", (sid + ":%",), fetch=True)
    return [dict(zip(("id", "request_type", "mobile", "whatsapp_status", "whatsapp_error"), r)) for r in rows]


def put_chunks(source: str, chunks: list[tuple[str, list[float]]]) -> None:
    _run("DELETE FROM doc_chunks WHERE source=?", (source,))
    for i, (text, emb) in enumerate(chunks):
        _run("INSERT INTO doc_chunks (source, chunk, content, embedding) VALUES (?,?,?,?::vector)", (source, i, text, str(emb)))


def search_chunks(emb: list[float], k: int = 4) -> list[tuple[str, str]]:
    if not PG:
        return []
    return _run("SELECT source, content FROM doc_chunks ORDER BY embedding <=> ?::vector LIMIT ?", (str(emb), k), fetch=True)
