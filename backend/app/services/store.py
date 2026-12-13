"""Sessions, submissions, templates, households and RAG chunks.

Neon Postgres when DATABASE_URL is set, else local SQLite (no RAG). JSON is stored as text in both.
"""
import json
import re
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager

from app.config import DATABASE_URL, DB_PATH, PDF_DIR
from app.services import seal

_lock = threading.Lock()  # ponytail: one global lock, fine for a single-process demo.
PG = bool(DATABASE_URL)
MAX_MEMBERS = 4  # people saved per mobile number
_ready = False

_SCHEMA = [
    "CREATE TABLE IF NOT EXISTS quality_turns (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, at {real} NOT NULL, "
    "channel TEXT NOT NULL, lang TEXT NOT NULL, outcome TEXT NOT NULL, ms INTEGER NOT NULL, review_status TEXT NOT NULL, payload TEXT NOT NULL, review TEXT)",
    "CREATE INDEX IF NOT EXISTS quality_turns_at ON quality_turns (at)",
    "CREATE INDEX IF NOT EXISTS quality_turns_conversation ON quality_turns (conversation_id, at)",
    "CREATE TABLE IF NOT EXISTS quality_cases (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, updated {real} NOT NULL, payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS quality_runs (id TEXT PRIMARY KEY, at {real} NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS quality_deleted (conversation_id TEXT PRIMARY KEY, at {real} NOT NULL)",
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
    # Front desk: one row per queue token per day ("A-07"), and pending voice commands awaiting a yes.
    "CREATE TABLE IF NOT EXISTS desk_tokens (id TEXT PRIMARY KEY, day TEXT NOT NULL, seq INTEGER NOT NULL, name TEXT, mobile TEXT, "
    "request_type TEXT, office TEXT, submission_key TEXT, note TEXT, status TEXT NOT NULL, created {real} NOT NULL, "
    "updated {real} NOT NULL, handled {real}, by_email TEXT)",
    "CREATE INDEX IF NOT EXISTS desk_tokens_day ON desk_tokens (day)",
    # Inbound phone calls: no number; id is a hash of the agent's call id. What was said is in `conversations` under the same id.
    "CREATE TABLE IF NOT EXISTS phone_calls (id TEXT PRIMARY KEY, at {real} NOT NULL, lang TEXT, duration INTEGER, outcome TEXT, request_type TEXT, submitted INTEGER)",
    "CREATE TABLE IF NOT EXISTS callbacks (id TEXT PRIMARY KEY, created {real} NOT NULL, updated {real} NOT NULL, "
    "mobile TEXT NOT NULL, lang TEXT NOT NULL, detail TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL, by_email TEXT)",
    "CREATE INDEX IF NOT EXISTS callbacks_created ON callbacks (created)",
    "CREATE INDEX IF NOT EXISTS callbacks_mobile ON callbacks (mobile, created)",
    # Outbound call campaigns (services/campaigns.py). call_optout is the do-not-call list.
    "CREATE TABLE IF NOT EXISTS campaigns (id TEXT PRIMARY KEY, name TEXT NOT NULL, purpose TEXT NOT NULL, lang TEXT NOT NULL, "
    "status TEXT NOT NULL, created_at {real} NOT NULL, created_by TEXT)",
    "CREATE TABLE IF NOT EXISTS campaign_calls (id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, name TEXT, mobile TEXT NOT NULL, "
    "status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, outcome TEXT, sarvam_id TEXT, token TEXT NOT NULL, next_at {real}, updated_at {real} NOT NULL)",
    "CREATE INDEX IF NOT EXISTS campaign_calls_campaign ON campaign_calls (campaign_id)",
    "CREATE INDEX IF NOT EXISTS campaign_calls_token ON campaign_calls (token)",
    "CREATE TABLE IF NOT EXISTS call_optout (mobile TEXT PRIMARY KEY, at {real} NOT NULL)",
    # Citizens' free questions (redacted) and whether Cheppu could answer: the FAQ / gaps view in /admin Calls.
    "CREATE TABLE IF NOT EXISTS questions (at {real} NOT NULL, channel TEXT, lang TEXT, question TEXT NOT NULL, answered INTEGER NOT NULL)",
    "CREATE INDEX IF NOT EXISTS questions_at ON questions (at)",
    "CREATE TABLE IF NOT EXISTS whatsapp_activity (id TEXT PRIMARY KEY, at {real} NOT NULL, peer_key TEXT NOT NULL, "
    "phone_last4 TEXT NOT NULL, direction TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL, message_key TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS whatsapp_activity_at ON whatsapp_activity (at)",
    "CREATE INDEX IF NOT EXISTS whatsapp_activity_peer ON whatsapp_activity (peer_key)",
    "CREATE INDEX IF NOT EXISTS whatsapp_activity_peer_order ON whatsapp_activity (peer_key, at, id)",
    "CREATE TABLE IF NOT EXISTS whatsapp_contacts (peer_key TEXT PRIMARY KEY, phone TEXT NOT NULL, name TEXT NOT NULL, "
    "mode TEXT NOT NULL DEFAULT 'bot', updated {real} NOT NULL)",
    "CREATE TABLE IF NOT EXISTS desk_resolutions (id TEXT PRIMARY KEY, by_email TEXT NOT NULL, intent TEXT NOT NULL, payload TEXT NOT NULL, "
    "candidates TEXT, status TEXT NOT NULL, expires {real} NOT NULL, confirm_key TEXT, result TEXT)",
    # What people want to know from government: notifications, orders (G.O.s), eligibility, grievance routes, guides.
    "CREATE TABLE IF NOT EXISTS notices (id TEXT PRIMARY KEY, data TEXT NOT NULL, created {real} NOT NULL)",
    # What was done on a request, by whom: received, forwarded, updated, status.
    "CREATE TABLE IF NOT EXISTS case_events (id TEXT PRIMARY KEY, submission_key TEXT NOT NULL, at {real} NOT NULL, kind TEXT NOT NULL, by_email TEXT, detail TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS case_events_key ON case_events (submission_key)",
    # Admin meeting notices: saved here and indexed into the knowledge base (doc_chunks) as one document each.
    "CREATE TABLE IF NOT EXISTS meetings (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL, "
    "date TEXT NOT NULL, time TEXT NOT NULL, agenda {json}, created {real} NOT NULL)",
    # Questions citizens ask before a Gram Sabha, so the office can answer the popular ones there.
    "CREATE TABLE IF NOT EXISTS meeting_questions (id TEXT PRIMARY KEY, at {real} NOT NULL, meeting_id TEXT NOT NULL, channel TEXT, lang TEXT, "
    "name TEXT, question TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS meeting_questions_meeting ON meeting_questions (meeting_id)",
    # Every service a person started on, how far they got and why they could not go on (services/intents.py).
    "CREATE TABLE IF NOT EXISTS intents (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, at {real} NOT NULL, updated {real} NOT NULL, channel TEXT, "
    "lang TEXT, mobile TEXT, name TEXT, request_type TEXT NOT NULL, outcome TEXT NOT NULL, answers TEXT, limits TEXT, reason TEXT, missing TEXT, "
    "notify INTEGER, campaign_id TEXT)",
    "CREATE INDEX IF NOT EXISTS intents_mobile ON intents (mobile)",
    # Redacted conversations, so the office can see what was said. `turns` is sealed JSON: [{who, text}].
    "CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, at {real} NOT NULL, updated {real} NOT NULL, channel TEXT NOT NULL, lang TEXT, "
    "request_type TEXT, turns TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS conversations_updated ON conversations (updated)",
]
_PG_SCHEMA = [  # knowledge base: pgvector, Neon only
    "CREATE EXTENSION IF NOT EXISTS vector",
    "CREATE TABLE IF NOT EXISTS doc_chunks (id BIGSERIAL PRIMARY KEY, source TEXT NOT NULL, chunk INTEGER NOT NULL, content TEXT NOT NULL, embedding vector(768) NOT NULL)",
    "CREATE INDEX IF NOT EXISTS doc_chunks_embedding ON doc_chunks USING hnsw (embedding vector_cosine_ops)",
    # The full text of each document: pieces overlap, so they cannot be joined back when the cutting rules change.
    "CREATE TABLE IF NOT EXISTS doc_texts (source TEXT PRIMARY KEY, content TEXT NOT NULL, updated DOUBLE PRECISION NOT NULL)",
]
_NEW_COLUMNS = [("submissions", "member_id", "TEXT"), ("submissions", "pdf", "{blob}"),
                ("whatsapp_activity", "actor", "TEXT DEFAULT ''"), ("whatsapp_activity", "request_hash", "TEXT"),
                ("campaigns", "details", "TEXT"), ("campaigns", "faq", "TEXT"), ("campaign_calls", "followup", "TEXT"),
                ("campaign_calls", "wa_text", "TEXT"), ("campaign_calls", "wa_status", "TEXT"),
                ("questions", "campaign_id", "TEXT"), ("questions", "call_id", "TEXT"), ("questions", "answer", "TEXT"),
                ("questions", "conversation_id", "TEXT"),
                ("submissions", "status", "TEXT"), ("submissions", "status_note", "TEXT"), ("submissions", "status_at", "{real}"),
                ("submissions", "reason", "TEXT"), ("submissions", "missing_docs", "TEXT"), ("submissions", "eligibility", "TEXT"),
                ("submissions", "department", "TEXT"), ("submissions", "assignee", "TEXT"), ("submissions", "priority", "TEXT"), ("submissions", "due_at", "{real}"),
                ("submissions", "campaign_id", "TEXT"), ("campaigns", "source", "TEXT"),
                ("submissions", "office_ref", "TEXT"), ("submissions", "citizen_fixed", "TEXT"), ("submissions", "citizen_fixed_at", "{real}")]
STATUSES = ("received", "in_progress", "approved", "rejected", "closed")
REASONS = ("missing_documents", "not_eligible", "wrong_details", "duplicate", "other")  # why a request was rejected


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
            with closing(_conn()) as c, c:  # commit, then close; SQLite's context manager alone does not close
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


# ---- mobile numbers -------------------------------------------------------

def mobile10(raw: str | None) -> str | None:
    """One form for every way a number is written: '98480 12345', '+91 98480-12345', '09848012345', '౯౮౪౮౦౧౨౩౪౫'.
    None when it is not an Indian mobile."""
    d = "".join(str(int(ch)) for ch in raw or "" if ch.isdecimal()).lstrip("0")
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    return d if re.fullmatch(r"[6-9]\d{9}", d) else None


def _mobile(raw: str | None) -> str | None:
    """What is stored and searched: the 10 digits, or the text as given when it is not a mobile (nothing is lost)."""
    return mobile10(raw) or (raw or "").strip() or None


def fix_mobiles() -> None:
    """Once per database: rows saved before numbers were stored as 10 digits."""
    if get_setting("mobiles_fixed"):
        return
    for key, mobile in _run("SELECT session_id, mobile FROM submissions WHERE mobile IS NOT NULL", fetch=True):
        if (m := _mobile(mobile)) != mobile:
            _run("UPDATE submissions SET mobile=? WHERE session_id=?", (m, key))
    set_setting("mobiles_fixed", True)


# ---- sessions -----------------------------------------------------------

def ping() -> None:
    """Cheap round trip; wakes a suspended Neon compute and re-opens a dropped connection."""
    _run("SELECT 1", fetch=True)


def load(sid: str) -> str | None:
    rows = _run("SELECT data FROM sessions WHERE id=?", (sid,), fetch=True)
    return seal.open_text(rows[0][0]) if rows else None


def save(sid: str, data: str) -> None:
    _run("INSERT INTO sessions (id, data, updated) VALUES (?,?,?) ON CONFLICT (id) DO UPDATE SET data=excluded.data, updated=excluded.updated",
         (sid, seal.seal_text(data), time.time()))


def delete(sid: str, submissions: bool = False) -> None:
    """Drop the conversation. Finished submissions stay as the backend copy unless the user asked to delete their data."""
    _run("DELETE FROM sessions WHERE id=?", (sid,))
    if submissions:
        quality_delete(sid)
        _run("DELETE FROM submissions WHERE session_id LIKE ?", (sid + ":%",))
        _run("DELETE FROM case_events WHERE submission_key LIKE ?", (sid + ":%",))
        _run("DELETE FROM intents WHERE session_id=?", (sid,))
        _run("DELETE FROM conversations WHERE id=?", (sid,))
        if sid.startswith("wa_"):
            _run("DELETE FROM whatsapp_activity WHERE peer_key=?", (sid[3:],))
            _run("DELETE FROM whatsapp_contacts WHERE peer_key=?", (sid[3:],))
    for p in PDF_DIR.glob(f"{sid}*.pdf"):
        p.unlink(missing_ok=True)


# ---- submissions --------------------------------------------------------

def add_submission(sid: str, lang: str, rtype: str, mobile: str | None, fields: dict, letter: dict, office: str, channel: str,
                   member_id: str | None = None, pdf: bytes | None = None, eligibility: dict | None = None) -> bool:
    """Insert once per key; False when it was already submitted."""
    rows = _run(
        "INSERT INTO submissions (session_id, lang, request_type, mobile, fields, letter, office, channel, member_id, pdf, eligibility) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT (session_id) DO NOTHING RETURNING session_id",
        (sid, lang, rtype, _mobile(mobile), seal.dumps(fields), seal.dumps(letter), office, channel, member_id, seal.seal_bytes(pdf),
         seal.dumps(eligibility) if eligibility else None),
        fetch=True,
    )
    return bool(rows)


def update_submission(key: str, lang: str, mobile: str | None, fields: dict, letter: dict, office: str, pdf: bytes | None, eligibility: dict | None) -> None:
    """The citizen corrected a finished letter: the same request, with what they say now."""
    _run("UPDATE submissions SET lang=?, mobile=?, fields=?, letter=?, office=?, pdf=?, eligibility=? WHERE session_id=?",
         (lang, _mobile(mobile), seal.dumps(fields), seal.dumps(letter), office, seal.seal_bytes(pdf), seal.dumps(eligibility) if eligibility else None, key))


def set_submission_member(key: str, member_id: str) -> None:
    _run("UPDATE submissions SET member_id=? WHERE session_id=?", (member_id, key))


def set_whatsapp(sid: str, status: str, error: str | None = None) -> None:
    _run("UPDATE submissions SET whatsapp_status=?, whatsapp_error=? WHERE session_id=?", (status, error, sid))


def add_whatsapp_activity(event_id: str, peer_key: str, last4: str, direction: str, body: str, status: str, error: str, message_key: str, actor: str = "") -> None:
    _run("INSERT INTO whatsapp_activity (id, at, peer_key, phone_last4, direction, body, status, error, message_key, actor) VALUES (?,?,?,?,?,?,?,?,?,?)",
         (event_id, time.time(), peer_key, last4, direction, body, status, error, message_key, actor or ("citizen" if direction == "inbound" else "bot")))


def update_whatsapp_activity(event_id: str, status: str, error: str, body: str | None = None) -> None:
    _run("UPDATE whatsapp_activity SET status=?, error=?, body=COALESCE(?, body) WHERE id=?", (status, error, body, event_id))


def whatsapp_activity(limit: int = 25, offset: int = 0, status: str = "", direction: str = "") -> dict:
    limit, offset = min(100, max(1, limit)), max(0, offset)
    conditions, args = [], []
    for field, value in (("status", status), ("direction", direction)):
        if value:
            conditions.append(f"{field}=?")
            args.append(value)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    total = _run("SELECT count(*) FROM whatsapp_activity" + where, tuple(args), fetch=True)[0][0]
    rows = _run("SELECT id, at, phone_last4, direction, body, status, error FROM whatsapp_activity" + where + " ORDER BY at DESC, id DESC LIMIT ? OFFSET ?",
                (*args, limit, offset), fetch=True)
    items = [dict(zip(("id", "at", "phone", "direction", "body", "status", "error"), row)) for row in rows]
    for item in items:
        item["phone"] = "******" + item["phone"] if item["phone"] else "Unknown"
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def save_whatsapp_contact(peer: str, phone: str, name: str = "") -> None:
    _run("INSERT INTO whatsapp_contacts (peer_key, phone, name, updated) VALUES (?,?,?,?) ON CONFLICT (peer_key) DO UPDATE SET "
         "phone=excluded.phone, name=CASE WHEN excluded.name<>'' THEN excluded.name ELSE whatsapp_contacts.name END, updated=excluded.updated",
         (peer, phone, name, time.time()))


def whatsapp_contact(peer: str) -> dict | None:
    rows = _run("SELECT phone, name, mode FROM whatsapp_contacts WHERE peer_key=?", (peer,), fetch=True)
    return dict(zip(("phone", "name", "mode"), rows[0])) if rows else None


def set_whatsapp_mode(peer: str, mode: str) -> None:
    _run("UPDATE whatsapp_contacts SET mode=?, updated=? WHERE peer_key=?", (mode, time.time(), peer))


_WA_MESSAGE = "id, body, direction, status, at, COALESCE(NULLIF(actor,''), CASE WHEN direction='inbound' THEN 'citizen' ELSE 'bot' END), error"


def _whatsapp_message(row) -> dict:
    return dict(zip(("id", "body", "direction", "status", "at", "actor", "error"), row))


def whatsapp_message(peer: str, event_id: str) -> dict | None:
    rows = _run(f"SELECT {_WA_MESSAGE}, request_hash FROM whatsapp_activity WHERE peer_key=? AND id=?", (peer, event_id), fetch=True)
    return {**_whatsapp_message(rows[0][:7]), "request_hash": rows[0][7]} if rows else None


def reserve_whatsapp_reply(event_id: str, peer: str, last4: str, body: str, actor: str, request_hash: str) -> bool:
    return bool(_run("INSERT INTO whatsapp_activity (id, at, peer_key, phone_last4, direction, body, status, error, message_key, actor, request_hash) "
                     "VALUES (?,?,?,?,'outbound',?,'pending','','',?,?) ON CONFLICT (id) DO NOTHING RETURNING id",
                     (event_id, time.time(), peer, last4, body, actor, request_hash), fetch=True))


def whatsapp_conversations(search: str = "", limit: int = 25, offset: int = 0, peer: str = "") -> dict:
    latest = (" FROM whatsapp_activity a LEFT JOIN whatsapp_contacts c ON c.peer_key=a.peer_key WHERE a.peer_key<>'' AND a.id="
              "(SELECT id FROM whatsapp_activity latest WHERE latest.peer_key=a.peer_key ORDER BY at DESC, id DESC LIMIT 1)")
    args = []
    if peer:
        latest += " AND a.peer_key=?"
        args.append(peer)
    if search:
        latest += " AND (LOWER(COALESCE(c.name,'')) LIKE ? OR a.phone_last4 LIKE ?)"
        args += [f"%{search.lower()}%", f"%{search}%"]
    total = _run("SELECT count(*)" + latest, tuple(args), fetch=True)[0][0]
    rows = _run("SELECT a.peer_key, COALESCE(c.name,''), a.phone_last4, COALESCE(c.mode,'bot'), c.phone IS NOT NULL, "
                "a.id, a.body, a.direction, a.status, a.at, COALESCE(NULLIF(a.actor,''),CASE WHEN a.direction='inbound' THEN 'citizen' ELSE 'bot' END), a.error"
                + latest + " ORDER BY a.at DESC, a.id DESC LIMIT ? OFFSET ?", (*args, limit, offset), fetch=True)
    items = [{"id": row[0], "name": row[1] or "Citizen", "phone": "******" + row[2], "mode": row[3], "can_reply": bool(row[4]),
              "last_message": _whatsapp_message(row[5:])} for row in rows]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def whatsapp_messages(peer: str, limit: int = 50, before: str | None = None) -> dict:
    where, args = " WHERE peer_key=?", [peer]
    if before:
        cursor = whatsapp_message(peer, before)
        if not cursor:
            raise ValueError("Message cursor not found")
        where += " AND (at<? OR (at=? AND id<?))"
        args += [cursor["at"], cursor["at"], cursor["id"]]
    rows = _run(f"SELECT {_WA_MESSAGE} FROM whatsapp_activity" + where + " ORDER BY at DESC, id DESC LIMIT ?", (*args, limit + 1), fetch=True)
    return {"items": [_whatsapp_message(row) for row in reversed(rows[:limit])], "has_more": len(rows) > limit}


_SUB_COLS = ("id", "created_at", "lang", "request_type", "mobile", "member_id", "office", "channel", "whatsapp_status", "whatsapp_error",
             "status", "status_note", "status_at", "reason", "missing_docs", "eligibility", "department", "assignee", "priority", "due_at", "fields",
             "office_ref", "citizen_fixed", "citizen_fixed_at")


def ref(key: str) -> str:
    """Short reference a citizen quotes to track a request: derived from the key, so nothing extra is stored."""
    import hashlib

    return "CH-" + hashlib.sha256(key.encode()).hexdigest()[:6].upper()


def _sub(r) -> dict:
    d = dict(zip(_SUB_COLS, r))
    d["created_at"] = str(d["created_at"])
    d["status"] = d["status"] or "received"
    d["missing_docs"] = json.loads(d["missing_docs"]) if d["missing_docs"] else []
    d["eligibility"] = seal.loads(d["eligibility"])
    d["priority"] = d["priority"] or "normal"
    d["ref"] = ref(d["id"])
    d["fields"] = seal.loads(d["fields"], {})
    return d


def get_submissions(sid: str) -> list[dict]:
    rows = _run(f"SELECT session_id, {', '.join(_SUB_COLS[1:])} FROM submissions WHERE session_id LIKE ? ORDER BY created_at", (sid + ":%",), fetch=True)
    return [_sub(r) for r in rows]


def list_submissions(mobile: str | None = None, limit: int = 200, with_letter: bool = False, open_only: bool = False) -> list[dict]:
    where, args = ("WHERE mobile=?", (_mobile(mobile),)) if mobile else ("", ())
    if open_only:
        where = f"{where} {'AND' if where else 'WHERE'} (status IS NULL OR status IN ('received', 'in_progress') OR citizen_fixed = 'no')"  # a citizen's "not fixed" still needs the office
    cols = f"{', '.join(_SUB_COLS[1:])}{', letter' if with_letter else ''}"
    rows = _run(f"SELECT session_id, {cols} FROM submissions {where} ORDER BY created_at DESC LIMIT ?", (*args, limit), fetch=True)
    return [_with_letter(_sub(r), r) if with_letter else _sub(r) for r in rows]


def set_status(key: str, status: str, note: str | None, reason: str | None = None, missing_docs: list[str] | None = None) -> bool:
    """reason / missing_docs only mean something for 'rejected'; any other status clears them."""
    rejected = status == "rejected"
    rows = _run("UPDATE submissions SET status=?, status_note=?, status_at=?, reason=?, missing_docs=? WHERE session_id=? RETURNING session_id",
                (status, note, time.time(), reason if rejected else None,
                 json.dumps(missing_docs, ensure_ascii=False) if rejected and missing_docs else None, key), fetch=True)
    return bool(rows)


def set_case(key: str, **cols) -> None:
    """cols: department, assignee, priority, due_at."""
    _run(f"UPDATE submissions SET {', '.join(f'{k}=?' for k in cols)} WHERE session_id=?", (*cols.values(), key))


def set_citizen_fixed(key: str, fixed: bool) -> None:
    """The citizen's own answer to "is it fixed?", kept apart from the office's status."""
    _run("UPDATE submissions SET citizen_fixed=?, citizen_fixed_at=? WHERE session_id=?", ("yes" if fixed else "no", time.time(), key))


def add_event(key: str, kind: str, by: str, detail: dict) -> None:
    _run("INSERT INTO case_events (id, submission_key, at, kind, by_email, detail) VALUES (?,?,?,?,?,?)",
         (uuid.uuid4().hex, key, time.time(), kind, by, json.dumps(detail, ensure_ascii=False)))


def events(key: str) -> list[dict]:
    """Oldest first."""
    rows = _run("SELECT at, kind, by_email, detail FROM case_events WHERE submission_key=? ORDER BY at", (key,), fetch=True)
    return [{"at": r[0], "kind": r[1], "by": r[2], "detail": json.loads(r[3])} for r in rows]


def member_history(member_id: str) -> list[dict]:
    """One person's applications, newest first: the profile behind eligibility and re-application advice."""
    rows = _run(f"SELECT session_id, {', '.join(_SUB_COLS[1:])} FROM submissions WHERE member_id=? ORDER BY created_at DESC", (member_id,), fetch=True)
    return [_sub(r) for r in rows]


def submission_pdf(key: str) -> bytes | None:
    rows = _run("SELECT pdf FROM submissions WHERE session_id=?", (key,), fetch=True)
    return seal.open_bytes(_bytes(rows[0][0])) if rows else None


def get_submission(key: str) -> dict | None:
    rows = _run(f"SELECT session_id, {', '.join(_SUB_COLS[1:])}, letter FROM submissions WHERE session_id=?", (key,), fetch=True)
    return _with_letter(_sub(rows[0]), rows[0]) if rows else None


def _with_letter(d: dict, row: tuple) -> dict:
    """Attach the letter JSON, which arrives as a dict on Neon and JSON text on SQLite."""
    try:
        letter = seal.loads(row[len(_SUB_COLS)], {})
    except ValueError:
        letter = {}
    d["letter"] = letter if isinstance(letter, dict) else {}
    return d


def set_submission_fields(key: str, fields: dict, mobile: str | None = None) -> None:
    _run("UPDATE submissions SET fields=?, mobile=COALESCE(?, mobile) WHERE session_id=?", (seal.dumps(fields), _mobile(mobile), key))


def set_submission_result(key: str, letter: dict, pdf: bytes | None = None) -> None:
    """Overwrite the JSON result and attach the filled PDF (COALESCE keeps any existing bytes)."""
    _run("UPDATE submissions SET letter=?, pdf=COALESCE(?, pdf) WHERE session_id=?",
         (seal.dumps(letter), seal.seal_bytes(pdf), key))


# ---- templates ----------------------------------------------------------

def save_template(tid: str | None, title: str, data: dict, pdf: bytes | None = None, active: bool = True, by: str | None = None) -> str:
    data_json = json.dumps(data, ensure_ascii=False)
    if tid is None:
        tid = uuid.uuid4().hex[:10]
        _run("INSERT INTO templates (id, title, data, pdf, active, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
             (tid, title, data_json, pdf, int(active), by, time.time()))
    elif pdf is None:
        # Edit without new bytes: keep the stored PDF. (The upsert below cannot run with a NULL pdf —
        # Postgres checks NOT NULL before ON CONFLICT could pick the old value.)
        _run("UPDATE templates SET title=?, data=?, active=? WHERE id=?", (title, data_json, int(active), tid))
    else:
        # Upsert, so the form agent can store rows under their file-hash id; admin updates keep the stored PDF.
        _run("INSERT INTO templates (id, title, data, pdf, active, created_by, created_at) VALUES (?,?,?,?,?,?,?) "
             "ON CONFLICT(id) DO UPDATE SET title=excluded.title, data=excluded.data, active=excluded.active, "
             "pdf=COALESCE(excluded.pdf, templates.pdf)",
             (tid, title, data_json, pdf, int(active), by, time.time()))
    return tid


def list_templates(active_only: bool = False) -> list[dict]:
    rows = _run("SELECT id, title, data, active, created_by, created_at FROM templates" + (" WHERE active=1" if active_only else "") + " ORDER BY created_at DESC", fetch=True)
    return [{"id": r[0], "title": r[1], "data": json.loads(r[2]), "active": bool(r[3]), "created_by": r[4], "created_at": r[5]} for r in rows]


def template_titles() -> dict[str, str]:
    return dict(_run("SELECT id, title FROM templates", fetch=True))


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
    rows = _run("SELECT id, name, details FROM members WHERE mobile=? ORDER BY updated DESC", (_mobile(mobile),), fetch=True)
    return [{"id": r[0], "name": r[1], "details": seal.loads(r[2], {})} for r in rows]


def get_member(member_id: str) -> dict | None:
    rows = _run("SELECT id, mobile, name, details FROM members WHERE id=?", (member_id,), fetch=True)
    return {"id": rows[0][0], "mobile": rows[0][1], "name": rows[0][2], "details": seal.loads(rows[0][3], {})} if rows else None


def citizen_rows(mobile: str | None = None) -> tuple[list, list]:
    """The citizens list in two light queries: every saved person, and every submission as (key, mobile, member_id, type, status,
    created, fields). Fields are read only where no saved person is linked, to learn the name of someone who applied but was never saved.
    No letters or PDFs. ponytail: whole tables, grouped in Python (profiles.people); SQL GROUP BY paging once there are ~50k applications."""
    where, args = ("WHERE mobile=?", (_mobile(mobile),)) if mobile else ("", ())
    return (_run(f"SELECT id, mobile, name, details, updated FROM members {where}", args, fetch=True),
            _run("SELECT session_id, mobile, member_id, request_type, status, created_at, CASE WHEN member_id IS NULL THEN fields END "
                 f"FROM submissions {where}", args, fetch=True))


def save_member(mobile: str, member_id: str | None, name: str, details: dict) -> str | None:
    """Update a saved person, or add a new one. None when the number already has MAX_MEMBERS people."""
    mobile = _mobile(mobile) or mobile
    if member_id:
        _run("UPDATE members SET name=?, details=?, updated=? WHERE id=? AND mobile=?",
             (name, seal.dumps(details), time.time(), member_id, mobile))
        return member_id
    with _db() as c:  # count + insert under one lock so two calls cannot both add a 5th person
        n = c.execute(_q("SELECT count(*) FROM members WHERE mobile=?"), (mobile,)).fetchone()[0]
        if n >= MAX_MEMBERS:
            return None
        mid = uuid.uuid4().hex[:12]
        c.execute(_q("INSERT INTO members (id, mobile, name, details, updated) VALUES (?,?,?,?,?)"),
                  (mid, mobile, name, seal.dumps(details), time.time()))
        return mid


# ---- intents: what each person came for, and how it ended ------------------

_INTENT_COLS = ("id", "session_id", "at", "updated", "channel", "lang", "mobile", "name", "request_type", "outcome", "answers", "limits",
                "reason", "missing", "notify", "campaign_id")


def save_intent(row: dict) -> None:
    """Insert or update by id. The first `at` stays; a mobile, name or notify answer once given is not lost by a later turn without it."""
    now = time.time()
    d = {**dict.fromkeys(_INTENT_COLS), **row, "at": now, "updated": now, "mobile": _mobile(row.get("mobile")), "answers": seal.dumps(row.get("answers") or {}),
         "limits": json.dumps(row.get("limits") or {}), "missing": json.dumps(row.get("missing") or [], ensure_ascii=False)}
    keep = "".join(f", {k}=COALESCE(excluded.{k}, intents.{k})" for k in ("mobile", "name", "notify", "campaign_id"))
    _run(f"INSERT INTO intents ({', '.join(_INTENT_COLS)}) VALUES ({', '.join('?' * len(_INTENT_COLS))}) ON CONFLICT (id) DO UPDATE SET "
         + ", ".join(f"{k}=excluded.{k}" for k in ("updated", "lang", "request_type", "outcome", "answers", "limits", "reason", "missing")) + keep,
         tuple(d[k] for k in _INTENT_COLS))


def list_intents(mobile: str | None = None) -> list[dict]:
    """Newest first. ponytail: whole table when no number is given; page it once there are ~50k intents."""
    where, args = (" WHERE mobile=?", (_mobile(mobile),)) if mobile else ("", ())
    out = []
    for r in _run(f"SELECT {', '.join(_INTENT_COLS)} FROM intents{where} ORDER BY at DESC", args, fetch=True):
        d = dict(zip(_INTENT_COLS, r))
        out.append({**d, "answers": seal.loads(d["answers"], {}), "limits": json.loads(d["limits"] or "{}"), "missing": json.loads(d["missing"] or "[]")})
    return out


def mark_campaigned(table: str, key: str, campaign_id: str) -> None:
    """Remember that this intent or rejected application was followed up, so the next sweep does not call the person again."""
    col = {"intents": "id", "submissions": "session_id"}[table]
    _run(f"UPDATE {table} SET campaign_id=? WHERE {col}=?", (campaign_id, key))


def campaigned_submissions() -> set[str]:
    return {r[0] for r in _run("SELECT session_id FROM submissions WHERE campaign_id IS NOT NULL", fetch=True)}


# ---- conversations (redacted before they get here) ---------------------------

def save_conversation(cid: str, channel: str, lang: str | None, request_type: str | None, turns: list[dict]) -> None:
    now = time.time()
    _run("INSERT INTO conversations (id, at, updated, channel, lang, request_type, turns) VALUES (?,?,?,?,?,?,?) ON CONFLICT (id) DO UPDATE SET "
         "updated=excluded.updated, lang=excluded.lang, request_type=COALESCE(excluded.request_type, conversations.request_type), turns=excluded.turns",
         (cid, now, now, channel, lang, request_type, seal.dumps(turns)))


def get_conversation(cid: str) -> list[dict]:
    rows = _run("SELECT turns FROM conversations WHERE id=?", (cid,), fetch=True)
    return seal.loads(rows[0][0], []) if rows else []


def list_conversations(channel: str = "", limit: int = 25, offset: int = 0) -> dict:
    where, args = (" WHERE channel=?", (channel,)) if channel else ("", ())
    total = _run("SELECT count(*) FROM conversations" + where, args, fetch=True)[0][0]
    rows = _run(f"SELECT id, at, updated, channel, lang, request_type, turns FROM conversations{where} ORDER BY updated DESC LIMIT ? OFFSET ?",
                (*args, limit, offset), fetch=True)
    return {"total": total, "items": [{**dict(zip(("id", "at", "updated", "channel", "lang", "request_type"), r)), "turns": seal.loads(r[6], [])} for r in rows]}


# ---- front desk queue ------------------------------------------------------

def quality_save(row: dict) -> bool:
    return bool(_run("INSERT INTO quality_turns (id, conversation_id, at, channel, lang, outcome, ms, review_status, payload) "
                     "SELECT ?,?,?,?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM quality_deleted WHERE conversation_id=?) RETURNING id",
                     (row["id"], row["conversation_id"], row["at"], row["channel"], row["lang"], row["outcome"], row["ms"], "pending", seal.dumps(row), row["conversation_id"]), fetch=True))


def quality_rows(since: float, conversation_id: str = "") -> dict:
    where, args = "at>=?", (since,)
    if conversation_id:
        where += " AND conversation_id=?"
        args += (conversation_id,)
    total = _run(f"SELECT count(*) FROM quality_turns WHERE {where}", args, fetch=True)[0][0]
    rows = _run(f"SELECT payload, review_status, review FROM quality_turns WHERE {where} ORDER BY at DESC, id DESC LIMIT 1000", args, fetch=True)
    return {"total": total, "items": [{**seal.loads(p), "review_status": s, "review": seal.loads(r, {})} for p, s, r in rows]}


def quality_get(tid: str) -> dict | None:
    rows = _run("SELECT payload, review_status, review FROM quality_turns WHERE id=?", (tid,), fetch=True)
    return {**seal.loads(rows[0][0]), "review_status": rows[0][1], "review": seal.loads(rows[0][2], {})} if rows else None


def quality_review(tid: str, status: str, review: dict) -> bool:
    return bool(_run("UPDATE quality_turns SET review_status=?, review=? WHERE id=? RETURNING id", (status, seal.dumps(review), tid), fetch=True))


def quality_case_put(cid: str, conversation_id: str, payload: dict) -> None:
    with _db() as c:
        if c.execute(_q("SELECT 1 FROM quality_deleted WHERE conversation_id=?"), (conversation_id,)).fetchone():
            raise ValueError("This conversation was deleted")
        c.execute(_q("INSERT INTO quality_cases (id, conversation_id, updated, payload) VALUES (?,?,?,?) ON CONFLICT (id) DO UPDATE SET updated=excluded.updated, payload=excluded.payload"),
                  (cid, conversation_id, time.time(), seal.dumps(payload)))


def quality_cases() -> list[dict]:
    return [{"id": i, "conversation_id": c, "updated": t, **seal.loads(p)} for i, c, t, p in
            _run("SELECT id, conversation_id, updated, payload FROM quality_cases ORDER BY updated DESC LIMIT 200", fetch=True)]


def quality_case_result(cid: str, approved_at: float, result: dict) -> None:
    with _db() as c:
        row = c.execute(_q("SELECT payload FROM quality_cases WHERE id=?"), (cid,)).fetchone()
        if row:
            payload = seal.loads(row[0])
            if payload["approved_at"] == approved_at:
                c.execute(_q("UPDATE quality_cases SET payload=? WHERE id=?"), (seal.dumps({**payload, "last_result": result}), cid))


def quality_run_save(rid: str, status: str, payload: dict) -> None:
    # Runs store case IDs and scores only; no copied citizen text survives a deletion.
    _run("INSERT INTO quality_runs (id, at, status, payload) VALUES (?,?,?,?) ON CONFLICT (id) DO UPDATE SET status=excluded.status, payload=excluded.payload",
         (rid, time.time(), status, seal.dumps(payload)))


def quality_runs() -> list[dict]:
    return [{"id": i, "at": t, "status": s, **seal.loads(p)} for i, t, s, p in
            _run("SELECT id, at, status, payload FROM quality_runs ORDER BY at DESC LIMIT 20", fetch=True)]


def quality_delete(cid: str) -> None:
    with _db() as c:
        # A late model response must not recreate a conversation after its owner deletes it.
        c.execute(_q("INSERT INTO quality_deleted (conversation_id, at) VALUES (?,?) ON CONFLICT (conversation_id) DO NOTHING"), (cid, time.time()))
        c.execute(_q("DELETE FROM quality_turns WHERE conversation_id=?"), (cid,))
        c.execute(_q("DELETE FROM quality_cases WHERE conversation_id=?"), (cid,))
        c.execute(_q("DELETE FROM questions WHERE conversation_id=?"), (cid,))


_DESK_COLS = ("id", "day", "seq", "name", "mobile", "request_type", "office", "submission_key", "note", "status", "created", "updated", "handled", "by_email")


def _desk(r) -> dict:
    return dict(zip(_DESK_COLS, r))


def desk_add(day: str, by: str, **cols) -> dict:
    """New 'waiting' token with the day's next number. Count + insert under one lock so two desks never share a number."""
    now = time.time()
    with _db() as c:
        seq = c.execute(_q("SELECT coalesce(max(seq), 0) + 1 FROM desk_tokens WHERE day=?"), (day,)).fetchone()[0]
        row = {"id": f"{day}:A-{seq:02d}", "day": day, "seq": seq, **{k: cols.get(k) for k in _DESK_COLS[3:9]},
               "status": "waiting", "created": now, "updated": now, "handled": None, "by_email": by}
        c.execute(_q(f"INSERT INTO desk_tokens ({', '.join(_DESK_COLS)}) VALUES ({', '.join('?' * len(_DESK_COLS))})"),
                  tuple(row[k] for k in _DESK_COLS))
    return row


def desk_list(day: str) -> list[dict]:
    return [_desk(r) for r in _run(f"SELECT {', '.join(_DESK_COLS)} FROM desk_tokens WHERE day=? ORDER BY seq", (day,), fetch=True)]


def desk_get(tid: str) -> dict | None:
    rows = _run(f"SELECT {', '.join(_DESK_COLS)} FROM desk_tokens WHERE id=?", (tid,), fetch=True)
    return _desk(rows[0]) if rows else None


def desk_update(tid: str, from_status: tuple[str, ...], by: str, **cols) -> bool:
    """Change a token only while it is still in one of from_status: two desks acting on one token cannot both win."""
    sets = {**cols, "updated": time.time(), "by_email": by}
    rows = _run(f"UPDATE desk_tokens SET {', '.join(f'{k}=?' for k in sets)} WHERE id=? AND status IN ({', '.join('?' * len(from_status))}) RETURNING id",
                (*sets.values(), tid, *from_status), fetch=True)
    return bool(rows)


def desk_resolution_put(rid: str, by: str, intent: str, payload: dict, candidates: dict | None, expires: float) -> None:
    _run("INSERT INTO desk_resolutions (id, by_email, intent, payload, candidates, status, expires) VALUES (?,?,?,?,?,?,?)",
         (rid, by, intent, json.dumps(payload, ensure_ascii=False), json.dumps(candidates or {}, ensure_ascii=False), "pending", expires))
    _run("DELETE FROM desk_resolutions WHERE expires<?", (time.time() - 86400,))  # keep a day for repeat confirms


def desk_resolution_get(rid: str, by: str) -> dict | None:
    rows = _run("SELECT intent, payload, candidates, status, expires, confirm_key, result FROM desk_resolutions WHERE id=? AND by_email=?",
                (rid, by), fetch=True)
    if not rows:
        return None
    r = rows[0]
    return {"intent": r[0], "payload": json.loads(r[1]), "candidates": json.loads(r[2] or "{}"), "status": r[3], "expires": r[4],
            "confirm_key": r[5], "result": json.loads(r[6]) if r[6] else None}


def desk_resolution_claim(rid: str, by: str, key: str | None) -> bool:
    """pending -> executing, once, before expiry."""
    return bool(_run("UPDATE desk_resolutions SET status='executing', confirm_key=? WHERE id=? AND by_email=? AND status='pending' AND expires>? RETURNING id",
                     (key, rid, by, time.time()), fetch=True))


def desk_resolution_finish(rid: str, result: dict | None) -> None:
    """Consumed with its result, or back to pending (result None) so the desk can retry after an error."""
    if result is None:
        _run("UPDATE desk_resolutions SET status='pending', confirm_key=NULL WHERE id=? AND status='executing'", (rid,))
    else:
        _run("UPDATE desk_resolutions SET status='consumed', result=? WHERE id=?", (json.dumps(result, ensure_ascii=False), rid))


# ---- meetings (admin notices; also indexed into the knowledge base) --------

def _meeting_row(r) -> dict:
    agenda = r[5]
    if isinstance(agenda, str):  # Neon parses JSONB into a list already; SQLite stores JSON text
        agenda = json.loads(agenda or "[]")
    return {"id": r[0], "name": r[1], "description": r[2], "date": r[3], "time": r[4],
            "agenda": agenda or [], "created": r[6]}


def save_meeting(name: str, description: str, date: str, mtime: str, agenda: list[dict], mid: str | None = None) -> str:
    if mid is None:
        mid = uuid.uuid4().hex[:10]
        _run("INSERT INTO meetings (id, name, description, date, time, agenda, created) VALUES (?,?,?,?,?,?,?)",
             (mid, name, description, date, mtime, json.dumps(agenda, ensure_ascii=False), time.time()))
    else:
        _run("UPDATE meetings SET name=?, description=?, date=?, time=?, agenda=? WHERE id=?",
             (name, description, date, mtime, json.dumps(agenda, ensure_ascii=False), mid))
    return mid


def list_meetings() -> list[dict]:
    rows = _run("SELECT id, name, description, date, time, agenda, created FROM meetings ORDER BY date, time, created", fetch=True)
    return [_meeting_row(r) for r in rows]


def get_meeting(mid: str) -> dict | None:
    rows = _run("SELECT id, name, description, date, time, agenda, created FROM meetings WHERE id=?", (mid,), fetch=True)
    return _meeting_row(rows[0]) if rows else None


def delete_meeting(mid: str) -> None:
    _run("DELETE FROM meetings WHERE id=?", (mid,))
    _run("DELETE FROM meeting_questions WHERE meeting_id=?", (mid,))


def add_meeting_question(mid: str, question: str, name: str = "", channel: str = "", lang: str = "") -> None:
    _run("INSERT INTO meeting_questions (id, at, meeting_id, channel, lang, name, question) VALUES (?,?,?,?,?,?,?)",
         (uuid.uuid4().hex, time.time(), mid, channel, lang, name, question))


def meeting_questions(mid: str) -> list[dict]:
    """Oldest first."""
    cols = ("id", "at", "channel", "lang", "name", "question")
    return [dict(zip(cols, r)) for r in _run(f"SELECT {', '.join(cols)} FROM meeting_questions WHERE meeting_id=? ORDER BY at", (mid,), fetch=True)]


# ---- notices (public information; also indexed into the knowledge base) ------

def save_notice(data: dict, nid: str | None = None) -> str:
    nid = nid or uuid.uuid4().hex[:10]
    _run("INSERT INTO notices (id, data, created) VALUES (?,?,?) ON CONFLICT (id) DO UPDATE SET data=excluded.data",
         (nid, json.dumps(data, ensure_ascii=False), time.time()))
    return nid


def list_notices() -> list[dict]:
    """Newest first by the date printed on the notice."""
    rows = [{**json.loads(r[1]), "id": r[0]} for r in _run("SELECT id, data FROM notices ORDER BY created DESC", fetch=True)]
    return sorted(rows, key=lambda n: n.get("date", ""), reverse=True)


def delete_notice(nid: str) -> bool:
    return bool(_run("DELETE FROM notices WHERE id=? RETURNING id", (nid,), fetch=True))


# ---- RAG chunks (Postgres only) -------------------------------------------

def put_chunks(source: str, chunks: list[tuple[str, list[float]]], text: str) -> None:
    """Replace the pieces and full text together; a failed write leaves the previous document searchable."""
    if not chunks:
        return kb_delete(source)
    with _db() as c, c.transaction():
        c.execute(_q("DELETE FROM doc_chunks WHERE source=?"), (source,))
        c.execute(_q(f"INSERT INTO doc_chunks (source, chunk, content, embedding) VALUES {','.join(['(?,?,?,?::vector)'] * len(chunks))}"),
                  tuple(v for i, (t, emb) in enumerate(chunks) for v in (source, i, t, str(emb))))
        c.execute(_q("INSERT INTO doc_texts (source, content, updated) VALUES (?,?,?) ON CONFLICT (source) DO UPDATE SET content=excluded.content, updated=excluded.updated"),
                  (source, text, time.time()))


def search_chunks(emb: list[float], k: int = 4) -> list[tuple[int, str, str, float]]:
    """(id, source, text, similarity 0..1), best first."""
    if not PG:
        return []
    return _run("SELECT id, source, content, 1 - (embedding <=> ?::vector) FROM doc_chunks ORDER BY embedding <=> ?::vector LIMIT ?",
                (str(emb), str(emb), k), fetch=True)


def kb_fingerprint() -> tuple | None:
    """Changes whenever a piece is added or removed: ids only grow, and a removal changes the count."""
    return _run("SELECT max(id), count(*) FROM doc_chunks", fetch=True)[0] if PG else None


def kb_all() -> list[tuple[int, str, str]]:
    return _run("SELECT id, source, content FROM doc_chunks ORDER BY id", fetch=True) if PG else []


def kb_sources() -> list[dict]:
    """`updated` is None for a document last indexed before full texts were kept."""
    if not PG:
        return []
    rows = _run("SELECT c.source, count(*), coalesce(max(length(t.content)), sum(length(c.content))), max(t.updated) "
                "FROM doc_chunks c LEFT JOIN doc_texts t ON t.source=c.source "
                "WHERE c.source NOT LIKE ? GROUP BY c.source ORDER BY c.source", ("admin:%",), fetch=True)
    return [{"source": r[0], "chunks": r[1], "chars": int(r[2] or 0), "updated": r[3]} for r in rows]


def kb_chunks(source: str) -> list[str]:
    return [r[0] for r in _run("SELECT content FROM doc_chunks WHERE source=? ORDER BY chunk", (source,), fetch=True)] if PG else []


def kb_text(source: str) -> str:
    """The full text. Documents from before it was kept were cut at blank lines with no overlap, so joining gives it back."""
    rows = _run("SELECT content FROM doc_texts WHERE source=?", (source,), fetch=True) if PG else []
    return rows[0][0] if rows else "\n\n".join(kb_chunks(source))


def kb_delete(source: str) -> None:
    if PG:
        with _db() as c, c.transaction():
            c.execute(_q("DELETE FROM doc_chunks WHERE source=?"), (source,))
            c.execute(_q("DELETE FROM doc_texts WHERE source=?"), (source,))


def sources_like(prefix: str) -> list[str]:
    """Distinct sources starting with the prefix — the admin chat's record documents ("admin:")."""
    return [r[0] for r in _run("SELECT DISTINCT source FROM doc_chunks WHERE source LIKE ?", (prefix + "%",), fetch=True)] if PG else []


# ---- phone calls -----------------------------------------------------------

def save_call(cid: str, lang: str | None = None, duration: int | None = None, outcome: str | None = None,
              request_type: str | None = None, submitted: bool | None = None) -> None:
    """Create or update a call row; None keeps what is stored, and a 'handoff' outcome sticks."""
    _run("INSERT INTO phone_calls (id, at, lang, duration, outcome, request_type, submitted) VALUES (?,?,?,?,?,?,?) "
         "ON CONFLICT (id) DO UPDATE SET lang=COALESCE(excluded.lang, phone_calls.lang), duration=COALESCE(excluded.duration, phone_calls.duration), "
         "outcome=CASE WHEN phone_calls.outcome='handoff' THEN 'handoff' ELSE COALESCE(excluded.outcome, phone_calls.outcome) END, "
         "request_type=COALESCE(excluded.request_type, phone_calls.request_type), submitted=COALESCE(excluded.submitted, phone_calls.submitted)",
         (cid, time.time(), lang, duration, outcome, request_type, None if submitted is None else int(submitted)))


def get_call(cid: str) -> dict | None:
    rows = _run("SELECT id, at, lang, duration, outcome, request_type, submitted FROM phone_calls WHERE id=?", (cid,), fetch=True)
    return dict(zip(("id", "at", "lang", "duration", "outcome", "request_type", "submitted"), rows[0])) if rows else None


# ---- citizen questions -------------------------------------------------------

def log_question(channel: str, lang: str, question: str, answered: bool, campaign_id: str | None = None, call_id: str | None = None) -> None:
    if question.strip():
        from app.services import quality
        cid = quality.conversation_id()
        _run("INSERT INTO questions (at, channel, lang, question, answered, campaign_id, call_id, conversation_id) "
             "SELECT ?,?,?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM quality_deleted WHERE conversation_id=?)",
             (time.time(), channel, lang, quality.clean(question.strip())[:500], int(answered), campaign_id, call_id, cid, cid))


def questions_since(since: float) -> list[tuple]:
    """(at, channel, lang, question, answered, campaign_id, call_id, answer); `answer` is set once an admin resolved it."""
    return _run("SELECT at, channel, lang, question, answered, campaign_id, call_id, answer FROM questions WHERE at>=? ORDER BY at DESC",
                (since,), fetch=True)


def resolve_question(question: str, answer: str) -> list[tuple]:
    """Mark every open asking of this exact question answered; returns their (campaign_id, call_id)."""
    rows = _run("SELECT campaign_id, call_id FROM questions WHERE question=? AND answered=0 AND answer IS NULL", (question,), fetch=True)
    _run("UPDATE questions SET answer=? WHERE question=? AND answered=0 AND answer IS NULL", (answer, question))
    return rows


def calls_since(since: float) -> dict:
    return {
        "inbound": _run("SELECT at, lang, duration, outcome, request_type, submitted FROM phone_calls WHERE at>=?", (since,), fetch=True),
        "outbound": _run("SELECT updated_at, status, outcome, attempts FROM campaign_calls WHERE updated_at>=? AND attempts>0", (since,), fetch=True),
    }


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
