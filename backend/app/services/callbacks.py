"""Citizen-requested calls for the office queue. Saving a request never places a call."""
import time

from app.services import seal, store


class TooManyRequests(ValueError):
    pass


def request(cid: str, mobile: str, lang: str, name: str, issue: str) -> None:
    now = time.time()
    # The existing DB lock serializes retries and the per-number limit in this process.
    with store._db() as connection:
        if connection.execute(store._q("SELECT id FROM callbacks WHERE id=?"), (cid,)).fetchone():
            return
        count = connection.execute(store._q("SELECT COUNT(*) FROM callbacks WHERE mobile=? AND created>?"), (mobile, now - 3600)).fetchone()[0]
        if count >= 3:
            raise TooManyRequests("Please wait before requesting another call")
        connection.execute(store._q("INSERT INTO callbacks (id, created, updated, mobile, lang, detail, status, note) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (id) DO NOTHING"),
                           (cid, now, now, mobile, lang, seal.dumps({"name": name, "issue": issue, "consent": True}), "pending", seal.seal_text("")))


def list_requests(status: str, page: int, size: int) -> dict:
    where, args = (" WHERE status=?", (status,)) if status else ("", ())
    total = store._run("SELECT COUNT(*) FROM callbacks" + where, args, fetch=True)[0][0]
    rows = store._run("SELECT id, created, updated, mobile, lang, detail, status, note, by_email FROM callbacks" + where + " ORDER BY created DESC, id DESC LIMIT ? OFFSET ?", (*args, size, (page - 1) * size), fetch=True)
    items = []
    for cid, created, updated, mobile, lang, detail, state, note, actor in rows:
        items.append({"id": cid, "reference": "CB-" + cid[:8].upper(), "created": created, "updated": updated, "mobile": mobile, "lang": lang,
                      **seal.loads(detail), "status": state, "note": seal.open_text(note), "by_email": actor})
    return {"items": items, "total": total, "page": page, "size": size}


def update(cid: str, status: str, note: str, actor: str) -> bool:
    if not store._run("SELECT id FROM callbacks WHERE id=?", (cid,), fetch=True):
        return False
    store._run("UPDATE callbacks SET status=?, note=?, by_email=?, updated=? WHERE id=?", (status, seal.seal_text(note), actor, time.time(), cid))
    return True
