"""Citizen profiles: one saved person's applications, per-service eligibility, and what to fix before applying again.

Built from what is already stored (members + their submissions with status, reason and missing documents), so there is
nothing extra to keep in sync. Autofill itself stays in graph/planner.py (_prefill from the member's saved details).
"""
import logging
import re
import time
from collections import Counter
from datetime import datetime, timezone

from app import config
from app.services import i18n, seal, store

log = logging.getLogger("cheppu.profiles")
STANDING = {"approved": "eligible", "rejected": "rejected", "received": "pending", "in_progress": "pending", "closed": "closed"}


def _title(lang: str, rtype: str) -> str:
    try:
        return i18n.rtype(lang, rtype)["title"]
    except KeyError:  # an admin-uploaded form: English title only
        return config.REQUEST_TYPES.get(rtype, {}).get("title_en", rtype)


def documents(lang: str, rtype: str) -> list[str]:
    try:
        return list(i18n.rtype(lang, rtype)["documents"])
    except KeyError:
        return list(config.REQUEST_TYPES.get(rtype, {}).get("documents", []))


def local_docs(lang: str, rtype: str, english: list[str]) -> list[str]:
    """Missing documents are stored as the English checklist lines; say them in the citizen's language when the line is known."""
    en, loc = documents("en-IN", rtype), documents(lang, rtype)
    return [loc[en.index(d)] if d in en and en.index(d) < len(loc) else d for d in english]


def eligibility(history: list[dict]) -> list[dict]:
    """Per service, the latest application decides: eligible / rejected (with what to fix) / pending / closed."""
    out, seen = [], set()
    for s in history:  # newest first
        if s["request_type"] in seen:
            continue
        seen.add(s["request_type"])
        out.append({"request_type": s["request_type"], "title": _title("en-IN", s["request_type"]), "standing": STANDING.get(s["status"], "pending"),
                    "reason": s.get("reason"), "missing_docs": s.get("missing_docs") or [], "note": s.get("status_note"),
                    "ref": s["ref"], "applied": s["created_at"], "tries": sum(1 for h in history if h["request_type"] == s["request_type"])})
    return out


def profile(member: dict) -> dict:
    history = store.member_history(member["id"])
    return {**member, "history": history, "eligibility": eligibility(history)}


_SAVED_KEYS = ("village", "mandal", "district")  # the personal details every form saves (submit.PERSONAL)
_OPEN = ("received", "in_progress")


def _epoch(ts) -> float:
    d = datetime.fromisoformat(str(ts))  # SQLite: UTC text; Neon: aware datetime
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def people(mobile: str | None = None) -> list[dict]:
    """Every citizen once: each saved person, plus people who applied but were never saved (grouped by number and name).
    An older application with no person linked joins the saved person with the same number and name. Each has 'subs', newest first."""
    members, subs = store.citizen_rows(mobile)
    by_id, by_key = {}, {}
    for mid, mob, name, details, updated in members:
        by_id[mid] = by_key[(mob, name.strip().casefold())] = {"id": mid, "mobile": mob, "name": name, "saved": True, "details": seal.loads(details, {}),"updated": updated, "subs": []}
    # The first application supplies an unsaved person's name and village; sort ties by id so DB row order cannot change it.
    for key, mob, mid, rtype, status, created, fields in sorted(subs, key=lambda r: (str(r[5]), str(r[0]))):
        p = by_id.get(mid)
        if not p:
            f = seal.loads(fields, {})
            name = str(f.get("applicant_name") or "").strip()
            p = by_key.setdefault((mob, name.casefold()), {"id": f"u:{mob or ''}:{name}", "mobile": mob, "name": name, "saved": False,
                                                           "details": {k: f[k] for k in _SAVED_KEYS if f.get(k)}, "updated": None, "subs": []})
        p["subs"].append({"id": key, "request_type": rtype, "status": status or "received", "created_at": created})
    for i in store.list_intents(mobile):  # what they came for, also when nothing was ever submitted
        if not (mob := i["mobile"]):
            continue
        name = (i["name"] or "").strip()
        same = [p for p in by_key.values() if p["mobile"] == mob]
        p = by_key.get((mob, name.casefold())) or (same[0] if not name and len(same) == 1 else None)
        if not p:
            p = by_key[(mob, name.casefold())] = {"id": f"u:{mob}:{name}", "mobile": mob, "name": name, "saved": False, "details": {}, "updated": None, "subs": []}
        p.setdefault("intents", []).append(i)
    people = list(by_id.values()) + [p for p in by_key.values() if not p["saved"]]
    for p in people:
        formed = {i["request_type"] for i in p.get("intents", []) if i["outcome"] != "asked"}  # a form says more than the question before it
        p["intents"] = [i for i in p.get("intents", []) if i["outcome"] != "asked" or i["request_type"] not in formed]
        p["subs"].sort(key=lambda s: (str(s["created_at"]), s["id"]), reverse=True)
    return people


def standings(p: dict) -> dict[str, str]:
    """Per service, where the newest application stands."""
    latest: dict[str, str] = {}
    for s in p["subs"]:
        latest.setdefault(s["request_type"], STANDING.get(s["status"], "pending"))
    return latest


def _digits(q: str) -> str:
    """The number part of a search such as '+91 98480-12345' or '098480' ('' when it has letters)."""
    if not re.fullmatch(r"[\s\d+()-]+", q):
        return ""
    return store.mobile10(q) or "".join(str(int(c)) for c in q if c.isdecimal()).removeprefix("0")


def citizens(q: str = "", standing: str = "", page: int = 1, size: int = 20) -> dict:
    """One page of the citizens list. standing: pending | eligible | rejected | closed | none (no application); a person counts under
    every standing one of their services has (per service the latest application decides, as in eligibility())."""
    q = q.strip().casefold()
    digits = _digits(q)
    rows = []
    for p in people():
        d = p["details"]
        text = " ".join(str(v) for v in (p["name"], *(d.get(k, "") for k in _SAVED_KEYS))).casefold()
        if q and q not in text and not (digits and digits in (p["mobile"] or "")):
            continue
        p["standing"] = dict(Counter(standings(p).values()))
        p["active"] = max([p["updated"] or 0, *(_epoch(s["created_at"]) for s in p["subs"][:1]), *(i["updated"] for i in p["intents"][:1])])  # newest sign of life
        rows.append(p)
    counts = {"all": len(rows), "none": sum(not p["subs"] for p in rows),
              **{k: sum(k in p["standing"] for p in rows) for k in ("pending", "eligible", "rejected", "closed")}}
    if standing:
        rows = [p for p in rows if (not p["subs"] if standing == "none" else standing in p["standing"])]
    rows.sort(key=lambda p: (-p["active"], p["name"].casefold()))
    items = []
    for p in rows[(page - 1) * size:page * size]:
        last = p["subs"][0] if p["subs"] else None
        came = next((i for i in p["intents"] if i["outcome"] != "submitted"), None)  # the newest form they could not finish
        items.append({
            "id": p["id"], "mobile": p["mobile"], "name": p["name"], "village": p["details"].get("village", ""), "saved": p["saved"],
            "applications": len(p["subs"]), "open": sum(s["status"] in _OPEN for s in p["subs"]),
            "latest": last and {"title": _title("en-IN", last["request_type"]), "status": last["status"], "ref": store.ref(last["id"]), "date": str(last["created_at"])},
            "came_for": came and {"title": _title("en-IN", came["request_type"]), "outcome": came["outcome"]},
            "standing": p["standing"], "updated": p["active"] or None,
        })
    return {"items": items, "total": len(rows), "page": page, "size": size, "counts": counts}


def next_steps(history: list[dict], intents: list[dict], now: float | None = None) -> list[dict]:
    """What staff should do for this person now, most urgent first: [{urgent, title, ref, text}]. Per service, the latest application
    decides; a visit counts only when that service was never applied for. intents: as intents.view() gives them."""
    now, out, seen = now or time.time(), [], set()

    def step(rtype: str, text: str, rank: int, ref: str | None = None) -> None:
        out.append((rank, {"urgent": rank == 0, "title": _title("en-IN", rtype), "ref": ref, "text": text}))

    for s in history:  # newest first
        rtype, status = s["request_type"], s["status"]
        if rtype in seen:
            continue
        seen.add(rtype)
        late = status in _OPEN and s.get("due_at") and s["due_at"] < now
        if s.get("citizen_fixed") == "no":
            step(rtype, "The citizen says it is not fixed. Check it and take it up again.", 0, s["ref"])
        elif status == "received":
            step(rtype, ("Overdue. " if late else "") + "Check the request and send it to the right officer.", 0 if late else 1, s["ref"])
        elif status == "in_progress":
            step(rtype, ("Overdue. " if late else "") + "Get the office's decision and record it.", 0 if late else 2, s["ref"])
        elif status == "rejected" and s.get("reason") != "duplicate":
            docs = ", ".join(s.get("missing_docs") or [])
            step(rtype, f"Ask them to bring {docs} and apply again." if docs else "Tell them why it was rejected and what to correct before applying again.", 3, s["ref"])
    for i in intents:  # newest first
        rtype = i["request_type"]
        if rtype in seen or i["outcome"] == "submitted":
            continue
        seen.add(rtype)
        if i["outcome"] == "incomplete":
            missing = ", ".join(i["missing"])
            step(rtype, "Call them to finish the form." + (f" Still missing: {missing}." if missing else ""), 4)
        elif i["outcome"] == "asked":
            step(rtype, "They only asked about this. Offer to start the form.", 5)
        elif i["guidance"].startswith("They can apply now") and not i["campaign_id"]:
            step(rtype, "They could not apply before but can now. Call them.", 3)
    return [x for _, x in sorted(out, key=lambda r: r[0])]


def citizen(cid: str) -> dict | None:
    """One citizen as profile() gives it, plus whether they are saved and the other people on the same number."""
    if cid.startswith("u:"):
        mobile = cid[2:].partition(":")[0]
    else:
        member = store.get_member(cid)
        mobile = member and member["mobile"]
        if not member:
            return None
    household = people(mobile or None)
    me = next((p for p in household if p["id"] == cid), None)
    if not me:
        return None
    keys = {s["id"] for s in me["subs"]}
    history = [s for s in store.list_submissions(mobile or None, limit=1000) if s["id"] in keys]
    from app.services import intents  # intents imports this module

    visits = [intents.view(i) for i in me["intents"]]
    return {"id": me["id"], "mobile": me["mobile"], "name": me["name"], "saved": me["saved"], "details": me["details"], "history": history,
            "intents": visits, "next_steps": next_steps(history, visits),
            "eligibility": eligibility(history), "others": [{"id": p["id"], "name": p["name"]} for p in household if mobile and p["id"] != cid]}


def last_rejection(member_id: str, rtype: str) -> dict | None:
    """The latest application for this service, when it was rejected."""
    try:
        latest = next((s for s in store.member_history(member_id) if s["request_type"] == rtype), None)
    except Exception as e:  # the form must still work if the profile store is down
        log.warning("profile lookup failed: %s", e)
        return None
    return latest if latest and latest["status"] == "rejected" else None


def reapply_note(lang: str, member_id: str | None, rtype: str | None) -> str | None:
    """Spoken when someone applies again after a rejection: why it was rejected and which documents to bring this time."""
    last = last_rejection(member_id, rtype) if member_id and rtype else None
    if not last:
        return None
    reason = i18n.ui(lang, f"reason_{last['reason']}") if last.get("reason") in store.REASONS else ""
    note = i18n.ui(lang, "last_rejected", title=_title(lang, rtype), reason=reason).strip()
    docs = local_docs(lang, rtype, last.get("missing_docs") or [])
    if docs:
        note += " " + i18n.ui(lang, "bring_docs", docs=", ".join(docs))
    if last.get("status_note"):
        note += f" ({last['status_note']})"
    return note
