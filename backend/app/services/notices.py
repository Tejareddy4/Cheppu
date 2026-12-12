"""Public information people ask about: government notifications, orders (G.O.s), eligibility and grievance routes.
Kept in the notices table, edited in /admin, shown at /notices and indexed into the knowledge base for voice answers."""
import json
import logging

from app import config
from app.services import rag, store

log = logging.getLogger("cheppu.notices")
KINDS = ["notification", "order", "eligibility", "grievance", "guide"]


def source(nid: str) -> str:
    return f"Notice: {nid}"


def doc(n: dict) -> str:
    lines = [f"NOTICE ({n['kind']})", n["title"], f"Date: {n['date']}", n["body"], n.get("title_te", ""), n.get("body_te", "")]
    if n.get("source_url"):
        lines.append(f"Source: {n['source_url']}")
    return "\n".join(x for x in lines if x)


def index(n: dict) -> str:
    """Put one notice into the knowledge base; says in words what happened, for the admin."""
    if not (store.PG and config.GEMINI_API_KEY):
        return "not indexed: the knowledge base needs a Neon database and a Gemini key"
    try:
        return f"indexed into the knowledge base ({rag.ingest(source(n['id']), doc(n))} pieces)"
    except Exception as e:
        log.warning("notice %s not indexed: %s", n["id"], e)
        return f"not indexed: {e}"


def seed() -> None:
    """The first notices, checked against government sites; once only, so an admin's edits and deletions stay."""
    try:
        if store.get_setting("notices_seeded"):
            return
        for n in json.loads((config.APP_DIR / "data" / "notices.json").read_text(encoding="utf-8")):
            store.save_notice({k: v for k, v in n.items() if k != "id"}, n["id"])
        store.set_setting("notices_seeded", True)
    except Exception as e:
        log.warning("notices not seeded: %s", e)
