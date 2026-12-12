"""Front desk API (VoiceRx's front-desk contract, mapped to Cheppu): queue tokens, citizen lookup, alerts, voice commands.

Every route needs a signed-in admin. ponytail: desk staff are admins; add a desk role when the two must differ.
"""
import uuid
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app import config
from app.services import auth, desk, desk_voice
from app.services.desk import DeskError

router = APIRouter(prefix="/api/desk")
Status = Literal["waiting", "called", "served", "no_show"]


def _who(user: dict) -> str:
    return str(user.get("email", "")).lower()


def _do(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except DeskError as e:
        raise HTTPException(e.status, str(e)) from e


class WalkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=80)
    mobile: str | None = Field(default=None, pattern=r"^[6-9]\d{9}$")
    request_type: str | None = None
    submission_key: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=240)


class StatusIn(BaseModel):
    status: Status


class HandoffIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    office: str = Field(min_length=2, max_length=120)
    note: str | None = Field(default=None, max_length=240)


class VoiceContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str | None = None


class ResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(min_length=1, max_length=500)
    context: VoiceContext | None = None


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selectedEntityId: str | None = None


@router.get("/queue")
def queue(day: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"), status: Status | None = None,
          _: dict = Depends(auth.require_admin)):
    return desk.list_queue(day, status)


@router.post("/queue/walk-in", status_code=201)
def walk_in(body: WalkIn, user: dict = Depends(auth.require_admin)):
    return _do(desk.walk_in, _who(user), **body.model_dump())


@router.post("/queue/call-next")
def call_next(user: dict = Depends(auth.require_admin)):
    return _do(desk.call_next, _who(user))


@router.post("/queue/{token}/status")
def set_status(token: str, body: StatusIn, user: dict = Depends(auth.require_admin)):
    return _do(desk.set_status, token, body.status, _who(user))


@router.post("/queue/{token}/handoff")
def handoff(token: str, body: HandoffIn, user: dict = Depends(auth.require_admin)):
    return _do(desk.handoff, token, body.office, _who(user), body.note)


@router.get("/citizens/{mobile}")
def citizen(mobile: str = Path(pattern=r"^[6-9]\d{9}$"), _: dict = Depends(auth.require_admin)):
    return desk.citizen(mobile)


@router.get("/alerts")
def alerts(_: dict = Depends(auth.require_admin)):
    return desk.alerts()


@router.get("/voice/commands")
def voice_commands(_: dict = Depends(auth.require_admin)):
    return {"items": desk_voice.commands()}


@router.post("/voice/resolve")
def voice_resolve(body: ResolveIn, user: dict = Depends(auth.require_admin)):
    ctx = body.context.model_dump(exclude_none=True) if body.context else None
    return _do(desk_voice.resolve, body.transcript, _who(user), ctx)


@router.post("/avatar/token")
def avatar_token(user: dict = Depends(auth.require_admin)):
    """A LiveKit join token for a fresh room; joining dispatches the desk agent, which acts as this staff member."""
    if not (config.LIVEKIT_URL and config.LIVEKIT_API_KEY and config.LIVEKIT_API_SECRET):
        raise HTTPException(503, "Avatar is not configured: set LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET")
    from livekit import api as lk  # only needed when the avatar is on

    room = f"desk-{uuid.uuid4().hex[:12]}"
    token = (lk.AccessToken(config.LIVEKIT_API_KEY, config.LIVEKIT_API_SECRET)
             .with_identity(_who(user)).with_ttl(timedelta(minutes=30))
             .with_grants(lk.VideoGrants(room_join=True, room=room))
             .with_room_config(lk.RoomConfiguration(agents=[lk.RoomAgentDispatch(agent_name=config.DESK_AGENT_NAME, metadata=_who(user))]))
             .to_jwt())
    return {"url": config.LIVEKIT_URL, "token": token, "room": room}


@router.post("/voice/{rid}/confirm")
def voice_confirm(rid: str, body: ConfirmIn | None = None, user: dict = Depends(auth.require_admin),
                  idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=64)):
    return _do(desk_voice.confirm, rid, _who(user), body.selectedEntityId if body else None, idempotency_key)
