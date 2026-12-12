"""Citizen profiles: one saved person's applications, per-service eligibility, and what to fix before applying again.

Built from what is already stored (members + their submissions with status, reason and missing documents), so there is
nothing extra to keep in sync. Autofill itself stays in graph/planner.py (_prefill from the member's saved details).
"""
import logging

from app import config
from app.services import i18n, store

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
