"""Webhooks for a hosted phone voice agent (Sarvam). The agent does speech; Cheppu owns the form and answers questions.

Configure the agent with tools that POST here with header X-Agent-Token: AGENT_TOKEN (see backend/phone-agent.md).
/turn and /ask are the plain endpoints; /start, /tools/{tool} and /call-end follow Sarvam's tool-webhook contract.
"""
import hashlib
import logging
import re
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as ToolTimeout

from fastapi import APIRouter, Body, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import config
from app.api.admin import SearchIn
from app.api.admin import kb_search as admin_kb_search
from app.api.session import load_conv, pace, turn
from app.graph.classifier import classify_rules
from app.graph.state import Conv
from app.services import ai, conversations, eligibility, i18n, meetings, phone_lookup, rag, safety, store
from app.services.privacy import redact

router = APIRouter(prefix="/api/agent")
log = logging.getLogger("cheppu.agent")
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="agent-tool")


def _authed(token: str | None) -> bool:
    return bool(config.AGENT_TOKEN and token and secrets.compare_digest(token, config.AGENT_TOKEN))


def _auth(token: str | None) -> None:
    if not config.AGENT_TOKEN:
        raise HTTPException(503, "AGENT_TOKEN is not configured")
    if not _authed(token):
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
    call_id: str = ""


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
            c.candidates["mobile"] = c.own_mobile = digits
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
    from app.services import quality
    with quality.capture(body.question, lang, "phone", conversation_id=_sid(body.call_id) if body.call_id else "", surface="phone_question", input_mode="voice"):
        answer = rag.answer(redact(body.question), lang, "phone")
        quality.mark(answer=answer)
    return {"say": answer}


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
    "callback": {"te-IN": "దయచేసి కార్యాలయాన్ని సంప్రదించి సహాయం లేదా తిరిగి ఫోన్ చేయమని అడగండి. తిరిగి కాల్ చేసే సమయం ఇంకా నిర్ధారించలేదు.",
                 "hi-IN": "कृपया कार्यालय से मदद या वापस फ़ोन करने का अनुरोध करें। वापस कॉल का समय अभी तय नहीं है।",
                 "en-IN": "Please contact the office for help or ask them to call you back. A callback has not been scheduled."},
    "helpline": {"te-IN": "మీరు కార్యాలయానికి ఈ నంబరుకు ఫోన్ చేయవచ్చు: {h}", "hi-IN": "आप कार्यालय को इस नंबर पर फ़ोन कर सकते हैं: {h}",
                 "en-IN": "You can call the office on: {h}"},
    # Said when a lookup fails, is too slow, or the database is down: the caller always hears something useful.
    "fallback": {"te-IN": "క్షమించండి, ఆ వివరం ఇప్పుడు అందడం లేదు. మళ్లీ ప్రయత్నించండి లేదా కార్యాలయంలో నిర్ధారించుకోండి.",
                 "hi-IN": "माफ़ कीजिए, यह जानकारी अभी नहीं मिल रही। फिर कोशिश करें या कार्यालय से पुष्टि करें।",
                 "en-IN": "Sorry, I cannot reach that detail right now. Please try again or confirm it with the office."},
    "no_access": {"te-IN": "మీ దరఖాస్తు స్థితి ఇప్పుడు చూడలేకపోతున్నాను. దయచేసి కార్యాలయాన్ని సంప్రదించండి.",
                  "hi-IN": "अभी आपके आवेदन की स्थिति नहीं देख पा रही। कृपया कार्यालय से संपर्क करें।",
                  "en-IN": "I cannot check your request status right now. Please contact the office for help."},
    "transfer": {"te-IN": "సరే, మిమ్మల్ని మా సిబ్బందికి కలుపుతున్నాను. దయచేసి లైన్‌లో ఉండండి.", "hi-IN": "ठीक है, आपको हमारे कर्मचारी से जोड़ रही हूँ। कृपया लाइन पर रहें।",
                 "en-IN": "OK, I am connecting you to a person. Please stay on the line."},
    "off_topic": {"te-IN": "నేను ప్రభుత్వ సేవల గురించి మాత్రమే సహాయం చేయగలను. మీకు ఏ సేవ కావాలి?", "hi-IN": "मैं सिर्फ़ सरकारी सेवाओं में मदद कर सकती हूँ। आपको कौन सी सेवा चाहिए?",
                  "en-IN": "I can only help with government services. Which service do you need?"},
    "off_topic_end": {"te-IN": "ఈ లైన్ ప్రభుత్వ సేవల కోసం. సేవ కావాలంటే మళ్లీ ఫోన్ చేయండి. ధన్యవాదాలు.", "hi-IN": "यह लाइन सरकारी सेवाओं के लिए है। सेवा चाहिए तो फिर फ़ोन करें। धन्यवाद।",
                      "en-IN": "This line is for government services. Please call again when you need one. Thank you."},
    "question_saved": {"te-IN": "మీ ప్రశ్నను {m} కోసం రాసుకున్నాను.", "hi-IN": "आपका सवाल {m} के लिए लिख लिया है।", "en-IN": "I have noted your question for {m}."},
    "which_meeting": {"te-IN": "ఏ సమావేశం కోసం? {m}", "hi-IN": "किस बैठक के लिए? {m}", "en-IN": "For which meeting? {m}"},
    "no_meeting": {"te-IN": "రాబోయే సమావేశాలు ఇప్పుడు ఏవీ లేవు.", "hi-IN": "अभी कोई आने वाली बैठक नहीं है।", "en-IN": "There is no upcoming meeting right now."},
}
MAX_OFF_TOPIC = 3  # the third off-topic request ends the call
_off_topic: dict[str, int] = {}  # call id -> times warned. ponytail: per process; a restart in the middle of a call forgives the caller


def _say(key: str, lang: str, **kw) -> str:
    return (_SAY[key].get(lang) or _SAY[key]["en-IN"]).format(**kw)


def _token(x_agent_token: str | None, authorization: str | None, key: str | None = None) -> str | None:
    """X-Agent-Token, or Authorization: Bearer, or (a webhook that cannot set headers) ?key=."""
    bearer = authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None
    return x_agent_token or bearer or key


def _out(speech: str, state: str, note: str, **data) -> dict:
    return {"ok": True, "speech": speech, "state": state, "state_note": note, **data}


def _fail(error: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": error, "speech": _say("fallback", "en-IN"), "state": "ERROR",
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
    """On-start hook: gives the agent a call_id to send with every tool call, and what we know about the caller.
    Never fails: a wrong token or a database error still returns a call_id, just without what we know about the caller,
    because an error here would leave the caller listening to silence."""
    w = {"known": "no", "members": [], "last_request": "", "last_status": "", "language": ""}
    if _authed(_token(x_agent_token, authorization, key)):
        try:
            w = _who(_mobile(body))
        except Exception as e:
            log.warning("agent start lookup failed: %s", e)
    note = _greet_note(w) + ("" if w["language"] else " New caller: start in English, then switch to the language they speak.")
    return _out("", "OPEN", note, call_id=uuid.uuid4().hex, language=w["language"] or "en-IN", known=w["known"],
                caller_name=w["members"][0] if len(w["members"]) == 1 else "")


def _t_identify_caller(a: dict, lang: str) -> dict:
    w = _who(_mobile(a))
    return _out("", "OPEN", _greet_note(w), **w)


def _plain(x: str) -> str:  # the sample-data tag is said once at the end, not after every line
    return re.sub(r"\s*\(SAMPLE[^)]*\)", "", x)


def _t_documents_required(a: dict, lang: str) -> dict:
    """The agent may ask for documents before anything else, so a reported danger is said here too, ahead of the checklist."""
    r = _documents_required(a, lang)
    if safety.danger(" ".join(str(a.get(k) or "") for k in ("service", "request_type", "question", "text"))):
        r = {**r, "speech": f"{safety.line(lang)} {r['speech']}".strip(),
             "state_note": "Say the safety line first, calmly, and never tell them it is safe. Then: " + r["state_note"]}
    return r


def _documents_required(a: dict, lang: str) -> dict:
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
        ans = phone_lookup.kb_answer(redact(question), lang)  # within the tool's time limit, like lookup
        if ans and ans != i18n.ui(lang, "rag_unknown"):
            return _out(ans, "ANSWERED", "Say this word for word. Never add documents or offices it did not say.")
    services = [{"key": k, "title": i18n.rtype(lang, k)["title"]} for k, rt in config.offered().items() if not rt.get("template_id")]
    return _out(", ".join(s["title"] for s in services) + ". " + i18n.ui(lang, "ask_problem"), "NEED_SERVICE",
                "Service unclear. Say this, let the caller choose one, then call documents_required again with service set to its key. Never guess documents.",
                services=services)


def _call_id(a: dict) -> str:
    """The on-start hook's call_id; without it (hook off, slow or failed) one per caller number per day, so filing still works."""
    if a.get("call_id"):
        return str(a["call_id"])
    m = _mobile(a)
    return f"num:{m}:{time.strftime('%Y-%m-%d')}" if m else ""


def _t_request(a: dict, lang: str) -> dict:  # start_request and continue_request: the same form engine as /turn
    a = {**a, "call_id": _call_id(a)}
    if not a["call_id"]:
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
    if config.LIVE_AGENT_NUMBER and a.get("_authed"):  # handoff is public, the live agent's number is not
        return _out(_say("transfer", lang), "TRANSFER", "Say this, then use call_transfer at once to the number in transfer_number. If the transfer fails, "
                    "read out the office number instead and never promise a callback.", helpline=bool(config.OFFICE_HELPLINE.strip()), transfer_number=config.LIVE_AGENT_NUMBER)
    h = config.OFFICE_HELPLINE.strip()
    return _out(_say("helpline", lang, h=h) if h else _say("callback", lang), "HANDOFF", "Say this, ask if anything else is needed, then end the call.", helpline=bool(h))


def _t_lookup(a: dict, lang: str) -> dict:
    """Anything the agent does not know: services, forms, notices and orders, meetings, then the knowledge base."""
    question = " ".join(str(a.get(k) or "") for k in ("question", "text", "topic")).strip()
    if not question:
        return _out(phone_lookup.say("none", lang), "NOT_FOUND", "Ask the caller what they want to know, then call lookup again.")
    if safety.danger(question):
        return _out(safety.line(lang), "DANGER", "Say this first, calmly. Then ask if they also want to file a complaint about it (start_request) "
                    "or speak to a person (handoff). Never tell them it is safe.")
    r = phone_lookup.search(redact(question), lang)
    if r["state"] == "NEED_STATUS":  # lookup is public, a caller's status is not
        return _t_status(a, lang) if a.get("_authed") else _fallback("application_status", lang, "no_access")
    if r["state"] == "ANSWERED" and r.get("source") != "knowledge_base":
        store.log_question("phone", lang, redact(question), True)  # KB outcomes are recorded once by kb_answer
    if r["state"] == "ANSWERED":
        return _out(r["speech"], "ANSWERED", "Say this faithfully in the caller's language. Never add documents, offices, dates or rules it did not say.",
                    source=r["source"], **({"request_type": r["service"]} if r.get("service") else {}))
    return _out(r["speech"], "NOT_FOUND", "Say this, then ask if they want to speak to a person; on yes call handoff. "
                "Do not invent missing facts, fees, dates, eligibility or an answer from memory.")


def _t_off_topic(a: dict, lang: str) -> dict:
    """The caller keeps asking for things outside government services: steer back twice, end the call the third time."""
    call = _call_id(a)
    if len(_off_topic) > 1000:
        _off_topic.clear()
    n = _off_topic[call] = _off_topic.get(call, 0) + 1
    if call and n >= MAX_OFF_TOPIC:
        _off_topic.pop(call)
        return _out(_say("off_topic_end", lang), "END_CALL", "Say this, then end the call now.", strikes=n)
    return _out(_say("off_topic", lang), "WARNED", "Say this and wait. Call off_topic again if the next request is also outside government services.", strikes=n)


def _t_meeting_question(a: dict, lang: str) -> dict:
    """A question the caller wants answered at an upcoming village meeting."""
    question, upcoming = str(a.get("question") or a.get("text") or "").strip(), meetings.split()[0]
    if not upcoming:
        return _out(_say("no_meeting", lang), "NO_MEETING", "Say this and ask if they need anything else.")
    m = meetings.find(str(a.get("meeting") or ""))
    if not m:
        return _out(_say("which_meeting", lang, m=", ".join(x["name"] for x in upcoming[:5])), "NEED_MEETING",
                    "Say this, then call meeting_question again with meeting set to the name they choose and the same question.", meetings=[x["name"] for x in upcoming[:5]])
    try:
        meetings.ask(m["id"], question, str(a.get("name") or ""), "phone", lang)
    except ValueError as e:
        return _out("", "NEED_QUESTION", f"Not saved: {e}. Ask the caller for their question in one sentence, then call meeting_question again.")
    return _out(_say("question_saved", lang, m=m["name"]), "SAVED", "Say this. Do not promise that it will be answered at the meeting.", meeting=m["name"], date=m["date"], time=m["time"])


def _t_status(a: dict, lang: str) -> dict:
    """The caller's application or grievance status, by caller number and/or the CH- reference they say."""
    r = phone_lookup.status(_mobile(a), str(a.get("ref") or a.get("reference") or ""), lang)
    if r["found"]:
        return _out(r["speech"], "ANSWERED", "Say this. Read the reference one character at a time. Never read the phone number.",
                    **{k: r[k] for k in ("ref", "status", "title", "office")})
    return _out(r["speech"], "NEED_REF", "Ask for the CH reference from their SMS or WhatsApp, then call application_status again with ref. "
                "If they do not have it, offer an office callback (handoff).")


_TOOLS = {"identify_caller": _t_identify_caller, "documents_required": _t_documents_required,
          "start_request": _t_request, "continue_request": _t_request, "handoff": _t_handoff,
          "off_topic": _t_off_topic, "meeting_question": _t_meeting_question,
          "lookup": _t_lookup, "application_status": _t_status, "grievance_status": _t_status}
# Read-only answers that the public website shows to anyone anyway: they work even when the token is missing or wrong,
# so a mis-set token never silences the help line. Tools that read or write a caller's own data still need the token.
_PUBLIC = {"documents_required", "lookup", "handoff", "off_topic"}


def _fallback(tool: str, lang: str, why: str) -> dict:
    if tool == "identify_caller":  # nothing to say: carry on as with an unknown caller
        return _out("", "OPEN", "Greet the caller and ask which service they need.", known="no", members=[], last_request="",
                    last_status="", language="")
    if tool in ("application_status", "grievance_status") and why == "no_access":
        return _out(_say("no_access", lang), "NO_ACCESS", "Say this, then offer an office callback (handoff). Never say why.")
    return _out(_say("fallback", lang), "FALLBACK",
                "The lookup failed or was slow. Say this and offer office help (handoff). Do not invent missing facts or answer from memory. "
                "Never go silent and never say tool or system names.")


@router.post("/tools/{tool}")
def agent_tool(tool: str, body: dict = Body(default_factory=dict), x_agent_token: str | None = Header(default=None),
               authorization: str | None = Header(default=None), key: str | None = None):
    """Every known tool answers 200 with speech, within PHONE_TOOL_TIMEOUT seconds: on a slow model, a database error or
    a missing token the agent gets a fallback line to say, never an error status that leaves the caller in silence."""
    if tool not in _TOOLS:
        return _fail("unknown_tool", 404)
    lang = _lang(body)
    authed = _authed(_token(x_agent_token, authorization, key))
    if tool not in _PUBLIC and not authed:
        log.warning("agent tool %s refused: missing or wrong agent token", tool)
        return _fallback(tool, lang, "no_access")
    job = _pool.submit(_TOOLS[tool], {**body, "_authed": authed}, lang)
    try:
        return job.result(timeout=config.PHONE_TOOL_TIMEOUT)
    except ToolTimeout:
        log.warning("agent tool %s took longer than %ss", tool, config.PHONE_TOOL_TIMEOUT)
        return _fallback(tool, lang, "slow")
    except Exception as e:
        log.exception("agent tool %s failed: %s", tool, e)
        return _fallback(tool, lang, "error")


@router.post("/call-end")
def call_end(body: dict = Body(default_factory=dict), x_agent_token: str | None = Header(default=None),
             authorization: str | None = Header(default=None), key: str | None = None):
    """End-of-call webhook. Keeps language, duration, outcome, request type, and the conversation with numbers taken out (services/conversations.py)."""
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
    conversations.keep_call(cid, "phone", lang, c.request_type if c else None, body.get("interaction_transcript"))
    return {"ok": True}

