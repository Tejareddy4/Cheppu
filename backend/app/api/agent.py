"""Webhooks for a hosted phone voice agent (Sarvam). The agent does speech; Cheppu owns the form and answers questions.

Configure the agent with two tools that POST here with header X-Agent-Token: AGENT_TOKEN.
"""
import hashlib
import secrets

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from app import config
from app.api.admin import SearchIn
from app.api.admin import kb_search as admin_kb_search
from app.api.session import load_conv, pace, turn
from app.graph.state import Conv
from app.services import ai, i18n, rag, store
from app.services.privacy import redact

router = APIRouter(prefix="/api/agent")


def _auth(token: str | None) -> None:
    if not config.AGENT_TOKEN:
        raise HTTPException(503, "AGENT_TOKEN is not configured")
    if not token or not secrets.compare_digest(token, config.AGENT_TOKEN):
        raise HTTPException(401, "bad agent token")


class TurnIn(BaseModel):
    call_id: str
    text: str = ""
    lang: str = i18n.DEFAULT
    caller: str | None = None  # caller's number; offered as the WhatsApp number (still confirmed by voice)
    age_band: str | None = None


class AskIn(BaseModel):
    question: str
    lang: str = i18n.DEFAULT


@router.post("/turn")
def agent_turn(body: TurnIn, x_agent_token: str | None = Header(default=None)):
    _auth(x_agent_token)
    sid = "call_" + hashlib.sha256(body.call_id.encode()).hexdigest()[:24]
    if store.load(sid):
        c = load_conv(sid)
    else:
        c = Conv(id=sid, lang=body.lang if body.lang in i18n.LANGS else i18n.DEFAULT, channel="phone")
        digits = "".join(ch for ch in body.caller or "" if ch.isdigit())[-10:]
        if len(digits) == 10:
            c.candidates["mobile"] = digits
        out = turn(c, "", "start", speak=False, age_band=body.age_band)
        if not body.text.strip():
            return {"say": out["reply"], "step": out["step"], "done": False, "pace": out["pace"]}
        c = load_conv(sid)
    keep = c.current_field == "mobile"
    out = turn(c, body.text, "text", transcript=redact(body.text, keep_mobile=keep), speak=False, age_band=body.age_band)
    return {"say": out["reply"], "step": out["step"], "done": out["letter_ready"], "pace": out["pace"]}


@router.post("/ask")
def agent_ask(body: AskIn, x_agent_token: str | None = Header(default=None)):
    _auth(x_agent_token)
    lang = body.lang if body.lang in i18n.LANGS else i18n.DEFAULT
    return {"say": rag.answer(redact(body.question), lang)}


@router.post("/kb/search")
def kb_search(body: SearchIn, x_api_key: str | None = Header(default=None), x_agent_token: str | None = Header(default=None)):
    """Knowledge base search for outside AI models/agents. Header X-API-Key (from /admin) or X-Agent-Token."""
    if not (ai.kb_key_ok(x_api_key) or (config.AGENT_TOKEN and x_agent_token and secrets.compare_digest(x_agent_token, config.AGENT_TOKEN))):
        raise HTTPException(401, "bad API key")
    return admin_kb_search(body)

