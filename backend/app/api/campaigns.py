"""Outbound call campaigns: admin endpoints (Neon Auth admin) and Sarvam's per-call result webhook."""
from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app import config
from app.services import auth, campaigns, i18n

router = APIRouter(prefix="/api")
MAX_TEXT = 200_000


class NumbersIn(BaseModel):
    text: str = ""


class CampaignIn(NumbersIn):
    name: str
    purpose: str
    lang: str = i18n.DEFAULT


def _get(cid: str) -> dict:
    c = campaigns.get(cid)
    if not c:
        raise HTTPException(404, "campaign not found")
    return c


def _status() -> dict:
    return {"ready": campaigns.configured(), "test_mode": bool(config.VOICE_CALL_TO_OVERRIDE)}


@router.get("/admin/campaigns")
def list_campaigns(_: dict = Depends(auth.require_admin)):
    return {"campaigns": campaigns.list_all(), **_status()}


@router.post("/admin/campaigns")
def create_campaign(body: CampaignIn, user: dict = Depends(auth.require_admin)):
    if not body.name.strip() or not body.purpose.strip():
        raise HTTPException(400, "name and message are required")
    if body.lang not in i18n.LANGS:
        raise HTTPException(400, "unknown language")
    if len(body.text) > MAX_TEXT:
        raise HTTPException(413, "number list too long")
    cid = campaigns.create(body.name, body.purpose, body.lang, user.get("email"))
    res = campaigns.add_numbers(cid, body.text)
    return {**_get(cid), **res}


@router.get("/admin/campaigns/{cid}")
def campaign_detail(cid: str, _: dict = Depends(auth.require_admin)):
    return {**_get(cid), **_status()}


@router.post("/admin/campaigns/{cid}/numbers")
def add_numbers(cid: str, body: NumbersIn, _: dict = Depends(auth.require_admin)):
    if _get(cid)["status"] == "done":
        raise HTTPException(409, "campaign is finished")
    if len(body.text) > MAX_TEXT:
        raise HTTPException(413, "number list too long")
    res = campaigns.add_numbers(cid, body.text)
    return {**_get(cid), **res}


class FaqIn(BaseModel):
    details: dict[str, str] = {}
    faq: list[dict] = []


@router.post("/admin/campaigns/{cid}/faq/draft")
def draft_faq(cid: str, body: FaqIn, _: dict = Depends(auth.require_admin)):
    """Questions and answers drafted from the event details; nothing is saved until PUT .../faq."""
    _get(cid)
    return {"faq": campaigns.draft_faq(body.details)}


@router.post("/admin/campaigns/{cid}/faq/from-document")
def faq_from_document(cid: str, file: UploadFile | None = File(None), text: str = Form(""), _: dict = Depends(auth.require_admin)):
    """Read a meeting notice / minutes: returns details, a drafted FAQ and the standard questions it does not answer (`missing`).
    The document also goes into the knowledge base. Nothing in the campaign is saved until PUT .../faq."""
    from app.api.admin import read_upload
    from app.services import rag, store

    c = _get(cid)
    name, text = read_upload(file, "", text)
    if not text:
        raise HTTPException(400, "No text found. Scanned PDFs need a text layer; paste the text instead.")
    if not config.USE_LLM:
        raise HTTPException(503, "An AI model is needed to read the document")
    try:
        out = campaigns.faq_from_document(text)
    except Exception as e:
        raise HTTPException(502, f"Could not read the document: {e}") from e
    if store.PG and config.GEMINI_API_KEY:
        try:
            rag.ingest(f"campaign document: {c['name']}", text)
        except Exception:
            pass  # the FAQ still works; the knowledge base copy is a bonus
    return out


@router.put("/admin/campaigns/{cid}/faq")
def save_faq(cid: str, body: FaqIn, _: dict = Depends(auth.require_admin)):
    _get(cid)
    campaigns.save_faq(cid, body.details, body.faq)
    return _get(cid)


@router.post("/admin/campaigns/{cid}/start")
def start(cid: str, _: dict = Depends(auth.require_admin)):
    c = _get(cid)
    if c["status"] not in ("draft", "paused"):
        raise HTTPException(409, f"campaign is {c['status']}")
    if not c["counts"].get("queued"):
        raise HTTPException(400, "no numbers waiting to be called")
    campaigns.set_status(cid, "running")
    return _get(cid)


@router.post("/admin/campaigns/{cid}/pause")
def pause(cid: str, _: dict = Depends(auth.require_admin)):
    if _get(cid)["status"] != "running":
        raise HTTPException(409, "campaign is not running")
    campaigns.set_status(cid, "paused")
    return _get(cid)


@router.post("/campaigns/webhook/{token}")
def webhook(token: str, body: dict = Body(default_factory=dict)):
    """Sarvam's call-end result. The unguessable per-call token in the URL is the secret (Sarvam sends no auth header)."""
    call = campaigns.call_by_token(token)
    sent = body.get("attempt_id")
    if not call or (call["sarvam_id"] and sent and str(sent) != call["sarvam_id"]):
        raise HTTPException(404, "unknown call")
    campaigns.apply_result(call, body)
    return {"ok": True}
