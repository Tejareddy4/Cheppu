"""Sessions, submissions, templates, households and RAG chunks.

Neon Postgres when DATABASE_URL is set, else local SQLite (no RAG). JSON is stored as text in both.
"""
import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

from app.config import DATABASE_URL, DB_PATH, PDF_DIR

_lock = threading.Lock()  # ponytail: one global lock, fine for a single-process demo.
PG = bool(DATABASE_URL)
MAX_MEMBERS = 4  # people saved per mobile number
_ready = False

_SCHEMA = [
    "CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated {real} NOT NULL)",
    "CREATE TABLE IF NOT EXISTS submissions (session_id TEXT PRIMARY KEY, created_at {ts} DEFAULT CURRENT_TIMESTAMP, lang TEXT, "
    "request_type TEXT, mobile TEXT, fields {json}, letter {json}, office TEXT, channel TEXT, whatsapp_status TEXT DEFAULT 'pending', whatsapp_error TEXT)",
    "CREATE TABLE IF NOT EXISTS templates (id TEXT PRIMARY KEY, title TEXT NOT NULL, data TEXT NOT NULL, pdf {blob} NOT NULL, "
    "active INTEGER NOT NULL DEFAULT 1, created_by TEXT, created_at {real} NOT NULL)",
    "CREATE TABLE IF NOT EXISTS members (id TEXT PRIMARY KEY, mobile TEXT NOT NULL, name TEXT NOT NULL, details TEXT NOT NULL, updated {real} NOT NULL)",
    "CREATE INDEX IF NOT EXISTS members_mobile ON members (mobile)",
    "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS ai_calls (at {real} NOT NULL, job TEXT, model TEXT, ms INTEGER, ok INTEGER, tokens_in INTEGER, tokens_out INTEGER)",
    "CREATE INDEX IF NOT EXISTS ai_calls_at ON ai_calls (at)",
]
_PG_SCHEMA = [  # knowledge base: pgvector, Neon only
    "CREATE EXTENSION IF NOT EXISTS vector",
    "CREATE TABLE IF NOT EXISTS doc_chunks (id BIGSERIAL PRIMARY KEY, source TEXT NOT NULL, chunk INTEGER NOT NULL, content TEXT NOT NULL, embedding vector(768) NOT NULL)",
    "CREATE INDEX IF NOT EXISTS doc_chunks_embedding ON doc_chunks USING hnsw (embedding vector_cosine_ops)",
]
_NEW_COLUMNS = [("submissions", "member_id", "TEXT"), ("submissions", "pdf", "{blob}")]


def _types(sql: str) -> str:
    return sql.format(**({"real": "DOUBLE PRECISION", "ts": "TIMESTAMPTZ", "json": "JSONB", "blob": "BYTEA"} if PG else
                         {"real": "REAL", "ts": "TEXT", "json": "TEXT", "blob": "BLOB"}))


def _connect():
    if PG:
        import psycopg

        return psycopg.connect(DATABASE_URL, autocommit=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(DB_PATH)


def _conn():
    global _ready
    c = _connect()
    if not _ready:
        for sql in _SCHEMA + (_PG_SCHEMA if PG else []):
            c.execute(_types(sql))
        for table, col, typ in _NEW_COLUMNS:
            try:  # SQLite has no ADD COLUMN IF NOT EXISTS
                c.execute(_types(f"ALTER TABLE {table} ADD COLUMN {col} {typ}"))
            except Exception:
                pass  # column exists already (autocommit, so the connection stays usable)
        _ready = True
    return c


def _q(sql: str) -> str:
    return sql.replace("?", "%s") if PG else sql


_pg_conn = None


@contextmanager
def _db():
    """Hold _lock and give a connection: Neon's is shared and reopened when dropped; SQLite's is per call.
    ponytail: one shared connection behind a global lock; psycopg_pool if requests queue up."""
    global _pg_conn
    with _lock:
        if not PG:
            with _conn() as c:  # commits on exit
                yield c
            return
        if _pg_conn is None or _pg_conn.closed or _pg_conn.broken:
            _pg_conn = _conn()
        yield _pg_conn


def _run(sql: str, args: tuple = (), fetch: bool = False):
    for attempt in (1, 2):
        try:
            with _db() as c:
                cur = c.execute(_q(sql), args)
                return cur.fetchall() if fetch else None
        except Exception as e:
            # Neon closes idle connections (compute suspend): reconnect once. The statement never ran.
            if attempt == 2 or not (PG and type(e).__name__ == "OperationalError"):
                raise
            global _pg_conn
            _pg_conn = None


def _bytes(v) -> bytes | None:
    return bytes(v) if v is not None else None  # psycopg returns memoryview for BYTEA


# ---- sessions -----------------------------------------------------------

def load(sid: str) -> str | None:
    rows = _run("SELECT data FROM sessions WHERE id=?", (sid,), fetch=True)
    return rows[0][0] if rows else None


def save(sid: str, data: str) -> None:
    _run("INSERT INTO sessions (id, data, updated) VALUES (?,?,?) ON CONFLICT (id) DO UPDATE SET data=excluded.data, updated=excluded.updated", (sid, data, time.time()))


def delete(sid: str, submissions: bool = False) -> None:
    """Drop the conversation. Finished submissions stay as the backend copy unless the user asked to delete their data."""
    _run("DELETE FROM sessions WHERE id=?", (sid,))
    if submissions:
        _run("DELETE FROM submissions WHERE session_id LIKE ?", (sid + ":%",))
    for p in PDF_DIR.glob(f"{sid}*.pdf"):
        p.unlink(missing_ok=True)


# ---- submissions --------------------------------------------------------

def add_submission(sid: str, lang: str, rtype: str, mobile: str | None, fields: dict, letter: dict, office: str, channel: str,
                   member_id: str | None = None, pdf: bytes | None = None) -> bool:
    """Insert once per key; False when it was already submitted."""
    rows = _run(
        "INSERT INTO submissions (session_id, lang, request_type, mobile, fields, letter, office, channel, member_id, pdf) VALUES (?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT (session_id) DO NOTHING RETURNING session_id",
        (sid, lang, rtype, mobile, json.dumps(fields, ensure_ascii=False), json.dumps(letter, ensure_ascii=False), office, channel, member_id, pdf),
        fetch=True,
    )
    return bool(rows)


def set_submission_member(key: str, member_id: str) -> None:
    _run("UPDATE submissions SET member_id=? WHERE session_id=?", (member_id, key))


def set_whatsapp(sid: str, status: str, error: str | None = None) -> None:
    _run("UPDATE submissions SET whatsapp_status=?, whatsapp_error=? WHERE session_id=?", (status, error, sid))


_SUB_COLS = ("id", "created_at", "lang", "request_type", "mobile", "member_id", "office", "channel", "whatsapp_status", "whatsapp_error", "fields")


def _sub(r) -> dict:
    d = dict(zip(_SUB_COLS, r))
    d["created_at"] = str(d["created_at"])
    d["fields"] = d["fields"] if isinstance(d["fields"], dict) else json.loads(d["fields"] or "{}")
    return d


def get_submissions(sid: str) -> list[dict]:
    rows = _run(f"SELECT session_id, {', '.join(_SUB_COLS[1:])} FROM submissions WHERE session_id LIKE ?", (sid + ":%",), fetch=True)
    return [_sub(r) for r in rows]


def list_submissions(mobile: str | None = None, limit: int = 200) -> list[dict]:
    where, args = ("WHERE mobile=?", (mobile,)) if mobile else ("", ())
    rows = _run(f"SELECT session_id, {', '.join(_SUB_COLS[1:])} FROM submissions {where} ORDER BY created_at DESC LIMIT ?", (*args, limit), fetch=True)
    return [_sub(r) for r in rows]


def submission_pdf(key: str) -> bytes | None:
    rows = _run("SELECT pdf FROM submissions WHERE session_id=?", (key,), fetch=True)
    return _bytes(rows[0][0]) if rows else None


# ---- templates ----------------------------------------------------------

def save_template(tid: str | None, title: str, data: dict, pdf: bytes | None = None, active: bool = True, by: str | None = None) -> str:
    if tid is None:
        tid = uuid.uuid4().hex[:10]
        _run("INSERT INTO templates (id, title, data, pdf, active, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
             (tid, title, json.dumps(data, ensure_ascii=False), pdf, int(active), by, time.time()))
    else:
        _run("UPDATE templates SET title=?, data=?, active=? WHERE id=?", (title, json.dumps(data, ensure_ascii=False), int(active), tid))
    return tid


def list_templates(active_only: bool = False) -> list[dict]:
    rows = _run("SELECT id, title, data, active, created_by, created_at FROM templates" + (" WHERE active=1" if active_only else "") + " ORDER BY created_at DESC", fetch=True)
    return [{"id": r[0], "title": r[1], "data": json.loads(r[2]), "active": bool(r[3]), "created_by": r[4], "created_at": r[5]} for r in rows]


def get_template(tid: str) -> dict | None:
    rows = _run("SELECT id, title, data, active, pdf FROM templates WHERE id=?", (tid,), fetch=True)
    if not rows:
        return None
    r = rows[0]
    return {"id": r[0], "title": r[1], "data": json.loads(r[2]), "active": bool(r[3]), "pdf": _bytes(r[4])}


def delete_template(tid: str) -> None:
    _run("DELETE FROM templates WHERE id=?", (tid,))


# ---- households: up to MAX_MEMBERS people per mobile -----------------------

def members(mobile: str) -> list[dict]:
    rows = _run("SELECT id, name, details FROM members WHERE mobile=? ORDER BY updated DESC", (mobile,), fetch=True)
    return [{"id": r[0], "name": r[1], "details": json.loads(r[2])} for r in rows]


def save_member(mobile: str, member_id: str | None, name: str, details: dict) -> str | None:
    """Update a saved person, or add a new one. None when the number already has MAX_MEMBERS people."""
    if member_id:
        _run("UPDATE members SET name=?, details=?, updated=? WHERE id=? AND mobile=?",
             (name, json.dumps(details, ensure_ascii=False), time.time(), member_id, mobile))
        return member_id
    with _db() as c:  # count + insert under one lock so two calls cannot both add a 5th person
        n = c.execute(_q("SELECT count(*) FROM members WHERE mobile=?"), (mobile,)).fetchone()[0]
        if n >= MAX_MEMBERS:
            return None
        mid = uuid.uuid4().hex[:12]
        c.execute(_q("INSERT INTO members (id, mobile, name, details, updated) VALUES (?,?,?,?,?)"),
                  (mid, mobile, name, json.dumps(details, ensure_ascii=False), time.time()))
        return mid


# ---- RAG chunks (Postgres only) -------------------------------------------

def put_chunks(source: str, chunks: list[tuple[str, list[float]]]) -> None:
    _run("DELETE FROM doc_chunks WHERE source=?", (source,))
    for i, (text, emb) in enumerate(chunks):
        _run("INSERT INTO doc_chunks (source, chunk, content, embedding) VALUES (?,?,?,?::vector)", (source, i, text, str(emb)))


def search_chunks(emb: list[float], k: int = 4) -> list[tuple[str, str, float]]:
    """(source, text, similarity 0..1), best first."""
    if not PG:
        return []
    return _run("SELECT source, content, 1 - (embedding <=> ?::vector) FROM doc_chunks ORDER BY embedding <=> ?::vector LIMIT ?",
                (str(emb), str(emb), k), fetch=True)


def kb_sources() -> list[dict]:
    if not PG:
        return []
    rows = _run("SELECT source, count(*), sum(length(content)) FROM doc_chunks GROUP BY source ORDER BY source", fetch=True)
    return [{"source": r[0], "chunks": r[1], "chars": int(r[2] or 0)} for r in rows]


def kb_chunks(source: str) -> list[str]:
    return [r[0] for r in _run("SELECT content FROM doc_chunks WHERE source=? ORDER BY chunk", (source,), fetch=True)] if PG else []


def kb_delete(source: str) -> None:
    if PG:
        _run("DELETE FROM doc_chunks WHERE source=?", (source,))


# ---- settings and AI usage ----------------------------------------------

def get_setting(key: str, default=None):
    rows = _run("SELECT value FROM settings WHERE key=?", (key,), fetch=True)
    return json.loads(rows[0][0]) if rows else default


def set_setting(key: str, value) -> None:
    _run("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))


def log_ai(job: str, model: str, ms: int, ok: bool, tokens_in: int = 0, tokens_out: int = 0) -> None:
    _run("INSERT INTO ai_calls (at, job, model, ms, ok, tokens_in, tokens_out) VALUES (?,?,?,?,?,?,?)",
         (time.time(), job, model, ms, int(ok), tokens_in, tokens_out))


def ai_calls(since: float) -> list[tuple]:
    return _run("SELECT at, job, model, ms, ok, tokens_in, tokens_out FROM ai_calls WHERE at>=? ORDER BY at", (since,), fetch=True)


def stats_rows() -> dict:
    """Light columns for the dashboard. ponytail: aggregated in Python; move to SQL GROUP BYs past ~100k rows."""
    return {
        "submissions": _run("SELECT created_at, lang, request_type, channel, whatsapp_status, mobile, member_id FROM submissions", fetch=True),
        "members": _run("SELECT mobile, count(*) FROM members GROUP BY mobile", fetch=True),
        "templates": _run("SELECT active FROM templates", fetch=True),
    }
