import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool, UUID4, field_validator

from app.services import auth, callbacks, campaigns, i18n, office, store

router = APIRouter(prefix="/api")
Status = Literal["pending", "in_progress", "unreachable", "resolved", "cancelled"]


@router.get("/contact")
def contact():
    return office.public_contact()


class CallbackIn(BaseModel):
    request_id: UUID4
    mobile: str = Field(min_length=10, max_length=30)
    name: str = Field(default="", max_length=80)
    issue: str = Field(min_length=5, max_length=600)
    lang: str
    consent: StrictBool

    @field_validator("mobile")
    @classmethod
    def mobile_number(cls, value):
        mobile = store.mobile10(value)
        if not re.fullmatch(r"[+\d\s().-]+", value) or not mobile:
            raise ValueError("Enter a valid Indian mobile number")
        return mobile

    @field_validator("lang")
    @classmethod
    def language(cls, value):
        if value not in i18n.LANGS:
            raise ValueError("Choose a supported language")
        return value

    @field_validator("issue", "name")
    @classmethod
    def text(cls, value, info):
        value = value.strip()
        if info.field_name == "issue" and len(value) < 5:
            raise ValueError("Briefly describe what you need help with")
        return value


@router.post("/callbacks", status_code=201)
def request_callback(body: CallbackIn):
    if not body.consent:
        raise HTTPException(400, "Consent to a call is required")
    cid = str(body.request_id)
    try:
        callbacks.request(cid, body.mobile, body.lang, body.name, body.issue)
    except callbacks.TooManyRequests as error:
        raise HTTPException(429, str(error)) from error
    return {"received": True, "reference": "CB-" + cid[:8].upper()}


@router.get("/admin/callbacks")
def callback_queue(status: Status | None = None, page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100), _: dict = Depends(auth.require_admin)):
    return callbacks.list_requests(status or "", page, size)


@router.post("/admin/callbacks/{cid}/call")
def call_now(cid: UUID, actor: dict = Depends(auth.require_admin)):
    if not campaigns.configured():
        raise HTTPException(503, "Calling is not set up on this server")
    try:
        found = callbacks.call_now(str(cid), actor.get("email", ""))
    except callbacks.CannotCall as error:
        raise HTTPException(409, str(error)) from error
    if not found:
        raise HTTPException(404, "Callback request not found")
    return {"ok": True}


class UpdateIn(BaseModel):
    status: Status
    note: str = Field(default="", max_length=1000)


@router.put("/admin/callbacks/{cid}")
def update_callback(cid: UUID, body: UpdateIn, actor: dict = Depends(auth.require_admin)):
    if not callbacks.update(str(cid), body.status, body.note.strip(), actor.get("email", "")):
        raise HTTPException(404, "Callback request not found")
    return {"ok": True}
