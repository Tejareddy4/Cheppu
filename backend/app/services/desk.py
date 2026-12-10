"""Front desk queue: daily tokens for citizens at the office counter, mapped from VoiceRx's front-desk queue.

A token is 'waiting' until the desk calls it, then 'served' or 'no_show'. A handoff moves it to another office.
Routes in api/desk.py stay thin; the voice layer (desk_voice.py) calls the same functions after a confirmed yes.
"""
import re
import time
from datetime import datetime, timedelta, timezone

from app import config
from app.services import store

IST = timezone(timedelta(hours=5, minutes=30))  # ponytail: one office timezone; make it a setting if Cheppu leaves India
STATUSES = ("waiting", "called", "served", "no_show")
# status -> the statuses it may come from
MOVES = {"called": ("waiting",), "served": ("waiting", "called"), "no_show": ("waiting", "called"), "waiting": ("called", "no_show")}
LONG_WAIT_MIN = 30


class DeskError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def today() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


def norm_token(raw: str) -> str | None:
    """'a 7', 'A-07', '7' -> 'A-07'; None when it is not a token."""
    m = re.fullmatch(r"\s*(?:a\s*-?\s*)?(\d{1,4})\s*", str(raw), re.I)
    return f"A-{int(m.group(1)):02d}" if m else None


def short_office(office: str | None) -> str:
    return (office or "").split(",")[0].strip()


def offices() -> list[str]:
    """Offices a token can be handed to: every request type's office, short form ('Tahsildar')."""
    seen = {short_office(v.get("office_en")) for v in config.REQUEST_TYPES.values()}
    return sorted(o for o in seen if o)


def match_office(spoken: str) -> str | None:
    """'tahsildar' / 'mpdo' / 'panchayat' -> the one office it names; None when none or several match."""
    low = spoken.strip().lower()
    words = [w for w in re.findall(r"[a-z]+", low) if len(w) >= 4] or re.findall(r"[a-z]+", low)
    hits = [o for o in offices() if low == o.lower() or any(w in o.lower() for w in words)]
    return hits[0] if len(hits) == 1 else None


def _row(t: dict, now: float, position: int | None) -> dict:
    end = t["handled"] or now
    return {
        "token": t["id"].split(":", 1)[1], "status": t["status"], "position": position,
        "name": t["name"], "mobile": t["mobile"], "requestType": t["request_type"],
        "title": (config.REQUEST_TYPES.get(t["request_type"] or "") or {}).get("title_en", t["request_type"]),
        "office": t["office"], "submissionKey": t["submission_key"], "note": t["note"],
        "arrivedAt": t["created"], "handledAt": t["handled"], "waitMinutes": int((end - t["created"]) // 60),
        "by": t["by_email"],
    }


def list_queue(day: str | None = None, status: str | None = None) -> dict:
    day = day or today()
    now = time.time()
    rows, pos = [], 0
    for t in store.desk_list(day):
        pos += t["status"] == "waiting"
        rows.append(_row(t, now, pos if t["status"] == "waiting" else None))
    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    return {"day": day, "items": [r for r in rows if not status or r["status"] == status], "counts": counts, "offices": offices()}


def get(token: str) -> dict:
    tok = norm_token(token)
    t = store.desk_get(f"{today()}:{tok}") if tok else None
    if not t:
        raise DeskError(404, f"Token {token} not found today")
    return _row(t, time.time(), None)


def walk_in(by: str, name: str | None = None, mobile: str | None = None, request_type: str | None = None,
            submission_key: str | None = None, note: str | None = None) -> dict:
    """Give a citizen a token. With a submission key, the name, mobile, form and office come from their finished letter."""
    office = None
    if submission_key:
        sub = next((s for s in store.get_submissions(submission_key.split(":")[0]) if s["id"] == submission_key), None)
        if not sub:
            raise DeskError(404, "Submission not found")
        f = sub["fields"]
        name = name or f.get("applicant_name") or next((v for k, v in f.items() if k.endswith("name") and v), None)
        mobile, request_type, office = mobile or sub["mobile"], sub["request_type"], sub["office"]
    if request_type and request_type not in config.REQUEST_TYPES:
        raise DeskError(422, "Unknown request type")
    if not (name or mobile):
        raise DeskError(422, "A name or a mobile number is needed")
    office = office or (config.REQUEST_TYPES.get(request_type or "") or {}).get("office_en")
    t = store.desk_add(today(), by, name=name, mobile=mobile, request_type=request_type,
                       office=short_office(office) or None, submission_key=submission_key, note=note)
    return _row(t, time.time(), None)


def set_status(token: str, status: str, by: str) -> dict:
    cur = get(token)
    if status not in MOVES:
        raise DeskError(422, f"Unknown status {status}")
    handled = time.time() if status in ("served", "no_show") else None
    if not store.desk_update(f"{today()}:{cur['token']}", MOVES[status], by, status=status, handled=handled):
        now = get(token)["status"].replace("_", "-")
        raise DeskError(409, f"{cur['token']} is {now}; it cannot become {status.replace('_', '-')}")
    return get(token)


def call_next(by: str) -> dict:
    waiting = list_queue(status="waiting")["items"]
    if not waiting:
        raise DeskError(409, "Nobody is waiting")
    return set_status(waiting[0]["token"], "called", by)


def handoff(token: str, office: str, by: str, note: str | None = None) -> dict:
    cur = get(token)
    match = match_office(office)
    if not match:
        raise DeskError(422, f"Unknown office: {office}")
    cols = {"office": match, "status": "waiting"}  # a handed-off citizen waits again, at the new counter
    if note:
        cols["note"] = note
    if not store.desk_update(f"{today()}:{cur['token']}", ("waiting", "called"), by, **cols):
        raise DeskError(409, f"{cur['token']} is already {cur['status'].replace('_', '-')}")
    return get(token)


def alerts() -> list[dict]:
    """What needs the desk now: long waits, and letters WhatsApp could not deliver today (UTC day, as the DB stores it)."""
    out = [{"kind": "long_wait", "token": r["token"], "message": f"{r['token']} {r['name'] or r['mobile'] or ''} waiting {r['waitMinutes']} min"}
           for r in list_queue(status="waiting")["items"] if r["waitMinutes"] >= LONG_WAIT_MIN]
    utc_day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out += [{"kind": "whatsapp_failed", "mobile": s["mobile"], "submissionKey": s["id"],
             "message": f"WhatsApp failed for {s['mobile']}: {s['whatsapp_error'] or s['whatsapp_status']}"}
            for s in store.list_submissions(limit=200)
            if s["whatsapp_status"] in ("failed", "error") and s["created_at"][:10] == utc_day]
    return out


def citizen(mobile: str) -> dict:
    """Everything the desk knows about one mobile: household, letters, today's tokens."""
    subs = [{**s, "title": (config.REQUEST_TYPES.get(s["request_type"]) or {}).get("title_en", s["request_type"])} for s in store.list_submissions(mobile)]
    return {"mobile": mobile, "members": store.members(mobile), "submissions": subs,
            "tokens": [r for r in list_queue()["items"] if r["mobile"] == mobile]}
