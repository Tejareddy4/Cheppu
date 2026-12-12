"""Webhooks for a hosted phone voice agent (Sarvam). The agent does speech; Cheppu owns the form and answers questions.

Configure the agent with tools that POST here with header X-Agent-Token: AGENT_TOKEN (see backend/phone-agent.md).
/turn and /ask are the plain endpoints; /start, /tools/{tool} and /call-end follow Sarvam's tool-webhook contract.
"""
import hashlib
import re
import secrets
import uuid

from fastapi import APIRouter, Body, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import config
from app.api.admin import SearchIn
from app.api.admin import kb_search as admin_kb_search
from app.api.session import load_conv, pace, turn
from app.graph.classifier import classify_rules
from app.graph.state import Conv
from app.services import eligibility, ai, i18n, rag, store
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


def _sid(call_id: str) -> str:
    return "call_" + hashlib.sha256(call_id.encode()).hexdigest()[:24]


def _drive(call_id: str, text: str, lang: str, caller: str | None = None, age_band: str | None = None) -> dict:
    """One caller utterance through the form engine; the first call for a call_id opens the form."""
    sid = _sid(call_id)
    if store.load(sid):
        c = load_conv(sid)
    else:
        c = Conv(id=sid, lang=lang if lang in i18n.LANGS else i18n.DEFAULT, channel="phone")
        digits = "".join(ch for ch in caller or "" if ch.isdigit())[-10:]
        if len(digits) == 10:
            c.candidates["mobile"] = digits
        out = turn(c, "", "start", speak=False, age_band=age_band)
        if not text.strip():
            return {"say": out["reply"], "step": out["step"], "done": False, "pace": out["pace"]}
        c = load_conv(sid)
    keep = c.current_field == "mobile"
    out = turn(c, text, "text", transcript=redact(text, keep_mobile=keep), speak=False, age_band=age_band)
    return {"say": out["reply"], "step": out["step"], "done": out["letter_ready"], "pace": out["pace"]}


@router.post("/turn")
def agent_turn(body: TurnIn, x_agent_token: str | None = Header(default=None)):
    _auth(x_agent_token)
    return _drive(body.call_id, body.text, body.lang, body.caller, body.age_band)


@router.post("/ask")
def agent_ask(body: AskIn, x_agent_token: str | None = Header(default=None)):
    _auth(x_agent_token)
    lang = body.lang if body.lang in i18n.LANGS else i18n.DEFAULT
    return {"say": rag.answer(redact(body.question), lang, "phone")}


@router.post("/kb/search")
def kb_search(body: SearchIn, x_api_key: str | None = Header(default=None), x_agent_token: str | None = Header(default=None)):
    """Knowledge base search for outside AI models/agents. Header X-API-Key (from /admin) or X-Agent-Token."""
    if not (ai.kb_key_ok(x_api_key) or (config.AGENT_TOKEN and x_agent_token and secrets.compare_digest(x_agent_token, config.AGENT_TOKEN))):
        raise HTTPException(401, "bad API key")
    return admin_kb_search(body)


# ---- Sarvam tool webhooks: every answer is {ok, speech, state, state_note, ...data}; the agent speaks `speech` and follows `state_note`.

_SAY = {  # ponytail: te/hi/en only; other languages get English and the agent translates
    "verify": {"te-IN": "ఈ వివరాలు నమూనా మాత్రమే. కార్యాలయంలో ఒకసారి నిర్ధారించుకోండి.",
               "hi-IN": "ये जानकारी नमूना है, कृपया कार्यालय में एक बार पुष्टि कर लें।",
               "en-IN": "These details are samples, please confirm at the office."},
    "callback": {"te-IN": "సరే, కార్యాలయం నుంచి ఒకరు మీకు తిరిగి ఫోన్ చేస్తారు.",
                 "hi-IN": "ठीक है, कार्यालय से कोई आपको वापस फ़ोन करेगा।",
                 "en-IN": "Okay, someone from the office will call you back."},
    "helpline": {"te-IN": "మీరు కార్యాలయానికి ఈ నంబరుకు ఫోన్ చేయవచ్చు: {h}", "hi-IN": "आप कार्यालय को इस नंबर पर फ़ोन कर सकते हैं: {h}",
                 "en-IN": "You can call the office on: {h}"},
}


def _say(key: str, lang: str, **kw) -> str:
    return (_SAY[key].get(lang) or _SAY[key]["en-IN"]).format(**kw)


def _token(x_agent_token: str | None, authorization: str | None, key: str | None = None) -> str | None:
    """X-Agent-Token, or Authorization: Bearer, or (a webhook that cannot set headers) ?key=."""
    bearer = authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None
    return x_agent_token or bearer or key


def _out(speech: str, state: str, note: str, **data) -> dict:
    return {"ok": True, "speech": speech, "state": state, "state_note": note, **data}


def _fail(error: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": error, "speech": "", "state": "ERROR",
                         "state_note": "Tell the caller there was a problem and offer the office callback (handoff)."}, status)


def _lang(a: dict) -> str:
    """The agent's lang ('te' or 'te-IN'), else the script of what the caller said, else the default."""
    given = str(a.get("lang") or a.get("language") or "").lower()
    code = next((c for c in i18n.LANGS if given in (c.lower(), c.split("-")[0].lower())), None)
    return code or i18n.detect(str(a.get("text") or a.get("question") or "")) or i18n.DEFAULT


def _mobile(a: dict) -> str:
    digits = "".join(ch for ch in str(a.get("caller_number") or a.get("caller") or a.get("phone_number") or "") if ch.isdigit())[-10:]
    return digits if len(digits) == 10 else ""


def _who(mobile: str) -> dict:
    """What we know about a number: household names and the last request. Never the number itself."""
    last = (store.list_submissions(mobile, limit=1) or [None])[0] if mobile else None
    title = ""
    if last:
        try:
            title = i18n.rtype(last["lang"], last["request_type"])["title"]
        except KeyError:
            pass
    members = [m["name"] for m in store.members(mobile)] if mobile else []
    status = last.get("status", "") if last else ""
    if status == "rejected" and last.get("reason"):
        status += f" ({last['reason'].replace('_', ' ')})"
    return {"known": "yes" if members or last else "no", "members": members, "last_request": title, "last_status": status,
            "language": last["lang"] if last else ""}


def _greet_note(w: dict) -> str:
    who = f" Known on this number: {', '.join(w['members'])}." if w["members"] else ""
    last = f" Their last request was: {w['last_request']}" + (f", status {w['last_status']}" if w["last_status"] else "") + "." if w["last_request"] else ""
    return "Greet the caller and ask which service they need: documents for a service, or filing a request." + who + last


@router.post("/start")
def call_start(body: dict = Body(default_factory=dict), x_agent_token: str | None = Header(default=None),
               authorization: str | None = Header(default=None), key: str | None = None):
    """On-start hook: gives the agent a call_id to send with every tool call, and what we know about the caller."""
    _auth(_token(x_agent_token, authorization, key))
    w = _who(_mobile(body))
    return _out("", "OPEN", _greet_note(w), call_id=uuid.uuid4().hex, language=w["language"], known=w["known"],
                caller_name=w["members"][0] if len(w["members"]) == 1 else "")


def _t_identify_caller(a: dict, lang: str) -> dict:
    w = _who(_mobile(a))
    return _out("", "OPEN", _greet_note(w), **w)


def _plain(x: str) -> str:  # the sample-data tag is said once at the end, not after every line
    return re.sub(r"\s*\(SAMPLE[^)]*\)", "", x)


def _t_documents_required(a: dict, lang: str) -> dict:
    text = " ".join(str(a.get(k) or "") for k in ("service", "request_type", "question", "text"))
    key = next((k for k in (a.get("service"), a.get("request_type")) if k in config.REQUEST_TYPES), None)
    key = key or next(iter(classify_rules(text).types), None)
    if key:
        t = i18n.rtype(lang, key)
        who = eligibility.about(eligibility.service_of(key), lang) if eligibility.service_of(key) in config.REQUEST_TYPES else ""
        speech = ". ".join([t["title"], *([who.rstrip(".।")] if who else []), _plain(t["office"]), *map(_plain, t["documents"])]) + "."
        if "(SAMPLE" in t["office"] + "".join(t["documents"]):
            speech += " " + _say("verify", lang)
        if a.get("call_id"):
            store.save_call(_sid(str(a["call_id"])), lang=lang, request_type=key)
        store.log_question("phone", lang, redact(text.strip()) or t["title"], True)
        return _out(speech, "ANSWERED", "Say this word for word. Then ask if they want to file the request by phone (start_request) or need anything else.",
                    request_type=key, title=t["title"], office=_plain(t["office"]), documents=[_plain(d) for d in t["documents"]])
    question = str(a.get("question") or "").strip()
    if question:  # a free question: the knowledge base, if it knows
        ans = rag.answer(redact(question), lang, "phone")
        if ans != i18n.ui(lang, "rag_unknown"):
            return _out(ans, "ANSWERED", "Say this word for word. Never add documents or offices it did not say.")
    services = [{"key": k, "title": i18n.rtype(lang, k)["title"]} for k in config.offered()]
    return _out(", ".join(s["title"] for s in services) + ". " + i18n.ui(lang, "ask_problem"), "NEED_SERVICE",
                "Service unclear. Say this, let the caller choose one, then call documents_required again with service set to its key. Never guess documents.",
                services=services)


def _t_request(a: dict, lang: str) -> dict:  # start_request and continue_request: the same form engine as /turn
    if not a.get("call_id"):
        return _fail("missing_call_id")
    sid = _sid(str(a["call_id"]))
    r = _drive(str(a["call_id"]), str(a.get("text") or ""), lang, a.get("caller_number") or a.get("caller"), a.get("age_band"))
    c = load_conv(sid)
    store.save_call(sid, lang=c.lang, request_type=c.request_type, submitted=r["done"])
    if r["done"]:
        return _out(r["say"], "DONE", "Request filed; the letter goes to their WhatsApp. Say this, thank them, and end the call.", **r)
    return _out(r["say"], "COLLECT", "Say `speech` word for word at `pace`, wait for the caller, then call continue_request with their exact words. Do not answer for them.", **r)


def _t_handoff(a: dict, lang: str) -> dict:
    if a.get("call_id"):
        store.save_call(_sid(str(a["call_id"])), lang=lang, outcome="handoff")
    h = config.OFFICE_HELPLINE.strip()
    return _out(_say("helpline", lang, h=h) if h else _say("callback", lang), "HANDOFF", "Say this, ask if anything else is needed, then end the call.", helpline=bool(h))


_TOOLS = {"identify_caller": _t_identify_caller, "documents_required": _t_documents_required,
          "start_request": _t_request, "continue_request": _t_request, "handoff": _t_handoff}


@router.post("/tools/{tool}")
def agent_tool(tool: str, body: dict = Body(default_factory=dict), x_agent_token: str | None = Header(default=None),
               authorization: str | None = Header(default=None)):
    _auth(_token(x_agent_token, authorization))
    if tool not in _TOOLS:
        return _fail("unknown_tool", 404)
    return _TOOLS[tool](body, _lang(body))


@router.post("/call-end")
def call_end(body: dict = Body(default_factory=dict), x_agent_token: str | None = Header(default=None),
             authorization: str | None = Header(default=None), key: str | None = None):
    """End-of-call webhook. Keeps language, duration, outcome, request type. The transcript is read for its script only, never stored."""
    _auth(_token(x_agent_token, authorization, key))
    fv = body.get("final_agent_variables") if isinstance(body.get("final_agent_variables"), dict) else {}
    cid = _sid(str(fv.get("call_id") or body.get("call_id") or uuid.uuid4().hex))
    raw = store.load(cid)
    c = Conv.model_validate_json(raw) if raw else None
    said = " ".join(str(t.get("indic_text") or t.get("en_text") or "") for t in body.get("interaction_transcript") or [] if isinstance(t, dict) and t.get("role") == "user")
    lang = _lang({"lang": fv["language"]}) if fv.get("language") else (c.lang if c else i18n.detect(said))
    submitted = bool(c and c.step == "DONE" and c.letter)
    outcome = str(fv.get("disposition") or "")[:40] or ("submitted" if submitted else "incomplete" if c and c.request_type else "answered")
    dur = body.get("duration")
    store.save_call(cid, lang=lang, duration=int(dur) if isinstance(dur, (int, float)) else None, outcome=outcome,
                    request_type=c.request_type if c else None, submitted=submitted)
    return {"ok": True}

