"""Outbound call campaigns: admin endpoints (Neon Auth admin) and Sarvam's per-call result webhook."""
from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app import config
from app.services import audience, auth, campaigns, evolution, i18n, intents

router = APIRouter(prefix="/api")


class AudienceIn(BaseModel):
    groups: list[str] = Field(default=[], max_length=200)  # keys from GET /admin/audience
    citizens: list[str] = Field(default=[], max_length=5000)  # ids from GET /admin/citizens


class CampaignIn(AudienceIn):
    name: str
    purpose: str
    lang: str = i18n.DEFAULT
    details: dict[str, str] = {}


class DraftIn(BaseModel):
    description: str = Field(max_length=4000)


def _get(cid: str) -> dict:
    c = campaigns.get(cid)
    if not c:
        raise HTTPException(404, "campaign not found")
    return c


def _status() -> dict:
    return {"ready": campaigns.configured(), "test_mode": bool(config.VOICE_CALL_TO_OVERRIDE), "max_calls": config.SARVAM_MAX_CONCURRENT,
            "whatsapp": evolution.enabled()}


@router.get("/admin/campaigns")
def list_campaigns(_: dict = Depends(auth.require_admin)):
    return {"campaigns": campaigns.list_all(), **_status()}


@router.post("/admin/campaigns")
def create_campaign(body: CampaignIn, user: dict = Depends(auth.require_admin)):
    if not body.name.strip() or not body.purpose.strip():
        raise HTTPException(400, "name and message are required")
    if body.lang not in campaigns.CALL_LANGS:
        raise HTTPException(400, "Calls are made in Telugu, Hindi or English")
    cid = campaigns.create(body.name, body.purpose, body.lang, user.get("email"))
    res = _add(cid, body)
    if any(v.strip() for v in body.details.values()):
        campaigns.save_faq(cid, body.details, campaigns.draft_faq(body.details))
    return {**_get(cid), **res}


def _add(cid: str, body: AudienceIn) -> dict:
    who = audience.resolve(body.groups, body.citizens)
    return {"added": campaigns.add_people(cid, who["people"]), "opted_out": who["opted_out"]}


@router.get("/admin/audience")
def audience_groups(_: dict = Depends(auth.require_admin)):
    """Groups of people to call: everyone, by village, by standing, by service, and by what they came for."""
    return {"groups": audience.options()}


@router.post("/admin/audience/count")
def audience_count(body: AudienceIn, _: dict = Depends(auth.require_admin)):
    """How many numbers this choice calls, each once."""
    who = audience.resolve(body.groups, body.citizens)
    return {"count": len(who["people"]), "opted_out": who["opted_out"]}


@router.post("/admin/campaigns/draft")
def draft_campaign(body: DraftIn, _: dict = Depends(auth.require_admin)):
    """The campaign form filled in from a short description. Nothing is saved until POST /admin/campaigns."""
    if not body.description.strip():
        raise HTTPException(400, "Describe the campaign in a few words")
    try:
        return audience.draft(body.description.strip())
    except Exception as e:
        raise HTTPException(502, f"The AI model could not fill the form: {e}") from e


@router.post("/admin/campaigns/find-people")
def find_people(_: dict = Depends(auth.require_admin)):
    """Look now for people who could not apply before and can today; they go into draft campaigns. Runs by itself too."""
    added = intents.sweep()
    return {"people": sum(added.values()), "campaigns": list(added)}


@router.get("/admin/campaigns/{cid}")
def campaign_detail(cid: str, _: dict = Depends(auth.require_admin)):
    return {**_get(cid), **_status()}


@router.post("/admin/campaigns/{cid}/people")
def add_people(cid: str, body: AudienceIn, _: dict = Depends(auth.require_admin)):
    if _get(cid)["status"] == "done":
        raise HTTPException(409, "campaign is finished")
    res = _add(cid, body)
    return {**_get(cid), **res}


class FaqIn(BaseModel):
    details: dict[str, str] = {}
    faq: list[dict] = []


@router.post("/admin/campaigns/{cid}/faq/draft")
def draft_faq(cid: str, body: FaqIn, _: dict = Depends(auth.require_admin)):
    """Questions and answers drafted from the event details; nothing is saved until PUT .../faq."""
    c = _get(cid)
    return {"faq": campaigns.draft_faq(body.details) + campaigns.related_faq(f"{c['name']}. {c['purpose']}")}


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
    if not c["counts"].get("queued") and not (evolution.enabled() and any(x["whatsapp"] == "queued" for x in c["calls"])):
        raise HTTPException(400, "no numbers waiting to be called")
    campaigns.set_status(cid, "running")
    return _get(cid)


@router.post("/admin/campaigns/{cid}/retry")
def retry(cid: str, _: dict = Depends(auth.require_admin)):
    """Call the failed and unanswered numbers again."""
    _get(cid)
    if not campaigns.retry(cid):
        raise HTTPException(400, "no failed or unanswered numbers")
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
