"""Admin-only, bounded WhatsApp activity history."""
import hashlib
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services import auth, evolution, store, whatsapp_history

router = APIRouter(prefix="/api/admin/whatsapp")


@router.get("/history")
def history(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0, le=100000),
            status: Literal["", "received", "pending", "sent", "failed"] = "", direction: Literal["", "inbound", "outbound"] = "",
            _: dict = Depends(auth.require_admin)):
    return store.whatsapp_activity(limit, offset, status, direction)


def _conversation(peer: str) -> dict:
    rows = store.whatsapp_conversations(peer=peer)["items"]
    if not rows:
        raise HTTPException(404, "Conversation not found")
    return rows[0]


@router.get("/conversations")
def conversations(search: str = Query("", max_length=100), limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0, le=100000),
                  _: dict = Depends(auth.require_admin)):
    return store.whatsapp_conversations(search.strip(), limit, offset)


@router.get("/conversations/{peer}/messages")
def messages(peer: str = Path(pattern=r"^[a-f0-9]{24}$"), limit: int = Query(50, ge=1, le=100), before: str | None = Query(None, max_length=64),
             _: dict = Depends(auth.require_admin)):
    conversation = _conversation(peer)
    try:
        return {"conversation": conversation, **store.whatsapp_messages(peer, limit, before)}
    except ValueError:
        raise HTTPException(404, "Message cursor not found") from None


class ReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)
    request_id: UUID

    @field_validator("text", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value


@router.get("/conversations/{peer}/requests/{request_id}")
def request_status(request_id: UUID, peer: str = Path(pattern=r"^[a-f0-9]{24}$"), _: dict = Depends(auth.require_admin)):
    _conversation(peer)
    contact = store.whatsapp_contact(peer)
    if not contact:
        raise HTTPException(409, "This older conversation has no routing contact. Wait for a new incoming message.")
    message = store.whatsapp_message(peer, whatsapp_history.reply_id(peer, str(request_id)))
    if message:
        message.pop("request_hash")
    return {"message": message, "mode": contact["mode"]}


@router.post("/conversations/{peer}/messages")
def reply(body: ReplyIn, peer: str = Path(pattern=r"^[a-f0-9]{24}$"), admin: dict = Depends(auth.require_admin)):
    with whatsapp_history.locks["wa_" + peer]:
        _conversation(peer)
        contact = store.whatsapp_contact(peer)
        if not contact:
            raise HTTPException(409, "This older conversation has no routing contact. Wait for a new incoming message.")
        event_id = whatsapp_history.reply_id(peer, str(body.request_id))
        request_hash = hashlib.sha256(body.text.encode()).hexdigest()

        def existing():
            message = store.whatsapp_message(peer, event_id)
            if message["request_hash"] != request_hash:
                raise HTTPException(409, "This request ID was already used for different text.")
            message.pop("request_hash")
            return {"message": message, "mode": (store.whatsapp_contact(peer) or contact)["mode"]}

        if store.whatsapp_message(peer, event_id):
            return existing()
        if not evolution.enabled():
            raise HTTPException(503, "WhatsApp is not configured. Connect it before sending.")
        try:
            connected = evolution.state() == "open"
        except Exception:
            raise HTTPException(503, "Could not check the WhatsApp connection. No message was sent.") from None
        if not connected:
            raise HTTPException(409, "WhatsApp is disconnected. Link the device before sending.")
        reserved = store.reserve_whatsapp_reply(event_id, peer, contact["phone"][-4:], whatsapp_history._body(body.text),
                                               str(admin["email"])[:254], request_hash)
        if not reserved:
            return existing()
        store.set_whatsapp_mode(peer, "team")
        try:
            evolution.send_text("+" + contact["phone"], body.text, log_history=False)
        except Exception as exc:
            error = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else "timeout" if isinstance(exc, httpx.TimeoutException) else "delivery_failed"
            store.update_whatsapp_activity(event_id, "failed", error)
            raise HTTPException(502, "The send could not be confirmed. It may have reached WhatsApp; check the conversation before sending a new message.") from None
        store.update_whatsapp_activity(event_id, "sent", "")
        return existing()


class ModeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["bot", "team"]


@router.post("/conversations/{peer}/mode")
def mode(body: ModeIn, peer: str = Path(pattern=r"^[a-f0-9]{24}$"), _: dict = Depends(auth.require_admin)):
    with whatsapp_history.locks["wa_" + peer]:
        _conversation(peer)
        if not store.whatsapp_contact(peer):
            raise HTTPException(409, "This older conversation has no routing contact. Wait for a new incoming message.")
        store.set_whatsapp_mode(peer, body.mode)
        return {"mode": body.mode}
