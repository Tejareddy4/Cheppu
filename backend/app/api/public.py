"""Public, read-only portal API for the homepage: meetings need no sign-in to be shown."""
import time

from fastapi import APIRouter

from app.services import store

router = APIRouter(prefix="/api")


@router.get("/meetings")
def meetings_portal() -> dict:
    """Upcoming and past meetings for the public homepage — soonest first, then most recent first."""
    now = time.strftime("%Y-%m-%d %H:%M")  # ISO strings sort lexicographically, so string compare is enough
    key = lambda m: f"{m['date']} {m['time']}"
    meetings = store.list_meetings()
    return {
        "upcoming": sorted((m for m in meetings if key(m) >= now), key=key),
        "past": sorted((m for m in meetings if key(m) < now), key=key, reverse=True),
    }
