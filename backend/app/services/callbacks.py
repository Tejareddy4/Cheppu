"""Citizen-requested calls for the office queue. A new request is queued at once, with nobody pressing "Call now": the campaign
worker phones the citizen on its next pass (every 15 seconds), inside calling hours. A request stays pending for staff when calling
is not set up or the person asked not to be called; staff can still queue it themselves (call_now)."""
import logging
import time

from app.services import campaigns, seal, store

log = logging.getLogger("cheppu.callbacks")
AUTOMATIC = "automatic"  # recorded as the actor when the call is queued the moment the request arrives


class TooManyRequests(ValueError):
    pass


class CannotCall(ValueError):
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
    # A retry of a saved request returned above, so this runs once per request. Outside the lock: queueing takes the same one.
    approve_automatically(cid)


def call_now(cid: str, actor: str) -> bool:
    """Queue Cheppu's phone agent to call this citizen. False when the request is unknown; CannotCall says why not."""
    rows = store._run("SELECT mobile, lang, note FROM callbacks WHERE id=?", (cid,), fetch=True)
    if not rows:
        return False
    mobile, lang, note = rows[0]
    if campaigns.is_optout(mobile):
        raise CannotCall("This person asked not to be called")
    source = campaigns.CALLBACK + cid
    camp = store._run("SELECT id FROM campaigns WHERE source=?", (source,), fetch=True)
    if camp:
        if _calls([cid])[cid]["status"] in ("queued", "calling"):
            raise CannotCall("This call is already in the queue")
        store._run("UPDATE campaign_calls SET status='queued', attempts=0, outcome=NULL, sarvam_id=NULL, next_at=NULL, updated_at=? WHERE campaign_id=?", (time.time(), camp[0][0]))
        camp_id = camp[0][0]
    else:
        camp_id = campaigns.create("CB-" + cid[:8].upper(), "Callback request", lang, actor, source)
        campaigns.add_people(camp_id, [("", mobile, None)])  # the name and the issue stay sealed in `callbacks`
    campaigns.set_status(camp_id, "running")
    update(cid, "in_progress", seal.open_text(note), actor)
    return True


def approve_automatically(cid: str) -> bool:
    """Queue the call for a request that has just arrived, so nobody has to press "Call now". False when the request stays
    pending for staff: calling is not set up, or the person asked not to be called. Never raises: the request is saved either way."""
    if not campaigns.configured():
        return False
    try:
        return call_now(cid, AUTOMATIC)
    except CannotCall as error:
        log.info("callback left for staff: %s", error)
        return False
    except Exception as e:
        log.warning("callback not queued: %s", type(e).__name__)
        return False


def message(cid: str) -> tuple[str, str]:
    """(name, what the agent says) for one callback, read when the call is placed."""
    d = seal.loads(store._run("SELECT detail FROM callbacks WHERE id=?", (cid,), fetch=True)[0][0])
    return d["name"] or "Citizen", ("You asked Cheppu for a phone call. This is that call. You wrote that you need help with: "
                       f"{d['issue']} Please tell us anything more we should know, and ask your questions. The office team will follow up.")


def _calls(ids: list[str]) -> dict[str, dict]:
    """The phone agent's call for each request that has one: {callback id: {status, attempts, outcome}}."""
    if not ids:
        return {}
    rows = store._run("SELECT p.source, c.status, c.attempts, c.outcome FROM campaign_calls c JOIN campaigns p ON p.id=c.campaign_id "
                      f"WHERE p.source IN ({','.join('?' * len(ids))})", tuple(campaigns.CALLBACK + i for i in ids), fetch=True)
    return {s[len(campaigns.CALLBACK):]: {"status": st, "attempts": n, "outcome": o} for s, st, n, o in rows}


def list_requests(status: str, page: int, size: int) -> dict:
    where, args = (" WHERE status=?", (status,)) if status else ("", ())
    total = store._run("SELECT COUNT(*) FROM callbacks" + where, args, fetch=True)[0][0]
    rows = store._run("SELECT id, created, updated, mobile, lang, detail, status, note, by_email FROM callbacks" + where + " ORDER BY created DESC, id DESC LIMIT ? OFFSET ?", (*args, size, (page - 1) * size), fetch=True)
    items, calls = [], _calls([r[0] for r in rows])
    for cid, created, updated, mobile, lang, detail, state, note, actor in rows:
        items.append({"id": cid, "reference": "CB-" + cid[:8].upper(), "created": created, "updated": updated, "mobile": mobile, "lang": lang,
                      **seal.loads(detail), "status": state, "note": seal.open_text(note), "by_email": actor, "call": calls.get(cid)})
    return {"items": items, "total": total, "page": page, "size": size}


def update(cid: str, status: str, note: str, actor: str) -> bool:
    if not store._run("SELECT id FROM callbacks WHERE id=?", (cid,), fetch=True):
        return False
    store._run("UPDATE callbacks SET status=?, note=?, by_email=?, updated=? WHERE id=?", (status, seal.seal_text(note), actor, time.time(), cid))
    return True
