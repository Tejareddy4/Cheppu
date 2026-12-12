"""Admin-only, bounded WhatsApp activity history."""
from typing import Literal

from fastapi import APIRouter, Depends, Query

from app.services import auth, store

router = APIRouter(prefix="/api/admin/whatsapp")


@router.get("/history")
def history(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0, le=100000),
            status: Literal["", "received", "sent", "failed"] = "", direction: Literal["", "inbound", "outbound"] = "",
            _: dict = Depends(auth.require_admin)):
    return store.whatsapp_activity(limit, offset, status, direction)
