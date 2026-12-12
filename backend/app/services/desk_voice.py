"""Front desk voice commands: VoiceRx's resolve -> confirm pattern over Cheppu's queue.

1. understand: a closed intent catalog; local rules first, the LLM only when they miss. Model output is a hint, never an ID.
2. resolve: match the hint against today's tokens. Reply navigate | confirm | disambiguate | reject.
   Changes are stored as a pending resolution for 5 minutes; nothing is changed yet.
3. confirm: claim the resolution once (pending -> executing), run it, keep the result for a repeated confirm.
"""
import difflib
import logging
import re
import time
import uuid
from dataclasses import dataclass, field

from pydantic import BaseModel

from app import config
from app.services import desk, store
from app.services.desk import DeskError

log = logging.getLogger("cheppu.desk_voice")

# intent -> (what the desk can say, changes data)
CATALOG = {
    "view_queue": ("Show the queue", False),
    "view_alerts": ("Show alerts", False),
    "search_citizen": ("Find 9876543210", False),
    "walk_in": ("New token for Ramulu 9876543210", True),
    "call_next": ("Call next", True),
    "call": ("Call A-7", True),
    "mark_served": ("A-7 served", True),
    "mark_no_show": ("A-7 no-show", True),
    "handoff": ("Send A-7 to Tahsildar", True),
}
TARGET_STATUS = {"call": "called", "call_next": "called", "mark_served": "served", "mark_no_show": "no_show"}
TTL = 300
LOW_CONFIDENCE = 0.6
NAME_MATCH = 0.8

_COMMAND_WORDS = set(
    "a an the to for of is please now token number no call next mark served serve done complete completed finished "
    "show open find search look up walk in new give add register named name called hand off handoff send transfer move "
    "redirect noshow absent did didn't not come came queue line waiting alerts alert citizen person him her this".split()
)


@dataclass
class Understanding:
    intent: str = "unknown"
    confidence: float = 0.0
    params: dict = field(default_factory=dict)
    source: str = "local"


def _mobile(text: str) -> tuple[str | None, str]:
    """A 10-digit Indian mobile, spoken with spaces or dashes; returns it and the text without it."""
    joined = re.sub(r"(?<=\d)[\s-]+(?=\d)", "", text)
    m = re.search(r"(?<!\d)(?:\+?91)?([6-9]\d{9})(?!\d)", joined)
    return (m.group(1), joined[:m.start()] + joined[m.end():]) if m else (None, text)


def _token(text: str) -> str | None:
    m = re.search(r"\btoken\s*(?:number\s*|no\.?\s*)?(?:a\s*-?\s*)?(\d{1,4})\b|\ba\s*-?\s*(\d{1,4})\b", text, re.I)
    return f"A-{int(m.group(1) or m.group(2)):02d}" if m else None


def _name(text: str) -> str | None:
    """Words left after the command words, digits and tokens: 'mark ramulu served' -> 'Ramulu'."""
    after = re.search(r"\b(?:for|named|name is|called)\s+(.+)", text, re.I)
    src = after.group(1) if after else text
    src = re.sub(r"\btoken\s*\S*|\ba\s*-?\s*\d+\b|\d+", " ", src, flags=re.I)
    src = re.split(r"\bto\b", src, flags=re.I)[0]  # "send ramulu to tahsildar"
    words = [w for w in re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", src) if w.lower() not in _COMMAND_WORDS]
    return " ".join(words).title() or None


def _local(transcript: str) -> Understanding:
    mobile, rest = _mobile(transcript)
    t = rest.lower()
    p = {k: v for k, v in {"mobile": mobile, "token": _token(t), "name": _name(rest)}.items() if v}

    def u(intent, conf):
        return Understanding(intent, conf, p)

    if re.search(r"no[\s-]?show|\babsent\b|did\s?n[o']?t come|not come", t):
        return u("mark_no_show", 0.95)
    if re.search(r"hand\s?-?off|transfer|redirect|\b(?:send|move)\b.*\bto\b", t):
        p["office"] = re.split(r"\bto\b", t)[-1].strip()
        return u("handoff", 0.93)
    if re.search(r"\bnext\b", t) and not p.get("token"):
        return u("call_next", 0.95)
    if re.search(r"\bserved?\b|\bdone\b|\bcompleted?\b|\bfinished\b", t):
        return u("mark_served", 0.94)
    if re.search(r"walk[\s-]?in|new token|\bgive\b.*\btoken\b|\badd\b|\bregister\b", t):
        p.pop("token", None)
        return u("walk_in", 0.93)
    if re.search(r"\bcall\b", t):
        return u("call", 0.95)
    if re.search(r"\balerts?\b", t):
        return u("view_alerts", 0.96)
    if re.search(r"\bqueue\b|\bline\b|\bwaiting\b", t):
        return u("view_queue", 0.95)
    if mobile:
        return u("search_citizen", 0.95 if re.search(r"find|search|look|show|open", t) else 0.8)
    return Understanding()


class _ModelIntent(BaseModel):
    intent: str
    confidence: float = 0.0
    token: str | None = None
    mobile: str | None = None
    name: str | None = None
    office: str | None = None


def _model(transcript: str) -> Understanding:
    """Any language the LLM knows. Its params pass only as short text hints; resolve() matches each against the DB."""
    if not config.USE_LLM:
        return Understanding(source="model")
    from app.services import llm

    catalog = "\n".join(f'- {k}: e.g. "{v[0]}"' for k, v in CATALOG.items())
    r = llm.json_call(
        "You map a government office front-desk clerk's spoken command to one intent. Intents:\n"
        f"{catalog}\n- unknown: anything else.\nTokens look like A-7. Mobile numbers are 10 digits. "
        "Write names in English letters. confidence is 0..1.",
        transcript, _ModelIntent, max_tokens=200,
    )
    if r.intent not in CATALOG:
        return Understanding(source="model")
    params = {k: str(v).strip()[:100] for k, v in r.model_dump(exclude={"intent", "confidence"}).items() if v and str(v).strip()}
    if "token" in params:
        tok = desk.norm_token(re.sub(r"[^\d]", "", params["token"]))
        params.pop("token") if not tok else params.update(token=tok)
    return Understanding(r.intent, max(0.0, min(1.0, r.confidence)), params, "model")


def understand(transcript: str) -> Understanding:
    local = _local(transcript)
    if local.intent != "unknown":
        return local
    try:
        return _model(transcript)
    except Exception as e:  # voice keeps working through a provider outage: the desk gets "try again"
        log.warning("desk intent model failed: %s", e)
        return Understanding(source="model")


def commands() -> list[dict]:
    return [{"intent": k, "example": v[0], "mutating": v[1]} for k, v in CATALOG.items()]


def _label(r: dict) -> str:
    return " ".join(x for x in (r["token"], r["name"] or r["mobile"] or "", f"({r['status'].replace('_', '-')})") if x)


def _targets(params: dict, context: dict) -> list[dict]:
    """Today's tokens the command names: by token, then name, then mobile, then the row selected on screen."""
    def one(tok):
        try:
            return [desk.get(tok)]
        except DeskError:
            return []

    if params.get("token"):
        return one(params["token"])
    rows = [r for r in desk.list_queue()["items"] if r["status"] in ("waiting", "called")]
    if params.get("name"):
        spoken = params["name"].lower()
        return [r for r in rows if r["name"] and (spoken in r["name"].lower()
                or difflib.SequenceMatcher(None, spoken, r["name"].lower()).ratio() >= NAME_MATCH)]
    if params.get("mobile"):
        return [r for r in rows if r["mobile"] == params["mobile"]]
    return one(context["token"]) if context.get("token") else []


def _summary(intent: str, p: dict) -> str:
    who = " ".join(x for x in (p.get("token"), p.get("name") or p.get("mobile")) if x) or "the citizen"
    return {
        "walk_in": f"Give a new token to {' '.join(x for x in (p.get('name'), p.get('mobile')) if x)}",
        "call_next": f"Call next: {who}", "call": f"Call {who}",
        "mark_served": f"Mark {who} served", "mark_no_show": f"Mark {who} no-show",
        "handoff": f"Send {who} to {p.get('office')}",
    }[intent]


def resolve(transcript: str, by: str, context: dict | None = None) -> dict:
    context = context or {}
    u = understand(transcript)
    rid, expires = uuid.uuid4().hex, time.time() + TTL
    base = {"resolutionId": rid, "transcript": transcript, "intent": u.intent, "confidence": u.confidence,
            "mutating": CATALOG.get(u.intent, ("", False))[1], "source": u.source, "expiresAt": expires, "entities": u.params}

    def reject(*suggestions):
        return {**base, "nextAction": "reject", "suggestions": list(suggestions) or [v[0] for v in CATALOG.values()][:5]}

    if u.intent == "unknown" or u.confidence < LOW_CONFIDENCE:
        return {**reject(), "intent": "unknown", "mutating": False}
    p = u.params
    if u.intent in ("view_queue", "view_alerts"):
        return {**base, "nextAction": "navigate", "target": {"screen": u.intent[5:]}}
    if u.intent == "search_citizen":
        if not p.get("mobile"):
            return reject("Say the 10-digit mobile number")
        return {**base, "nextAction": "navigate", "target": {"screen": "citizen", "mobile": p["mobile"]}}

    payload: dict = {}
    candidates: dict = {}
    if u.intent == "walk_in":
        if not (p.get("name") or p.get("mobile")):
            return reject("New token for Ramulu 9876543210")
        payload = {"name": p.get("name"), "mobile": p.get("mobile")}
    elif u.intent == "call_next":
        waiting = desk.list_queue(status="waiting")["items"]
        if not waiting:
            return reject("Nobody is waiting")
        payload = {"token": waiting[0]["token"], "name": waiting[0]["name"], "mobile": waiting[0]["mobile"]}
    else:
        allowed = ("waiting", "called") if u.intent == "handoff" else desk.MOVES[TARGET_STATUS[u.intent]]
        found = _targets(p, context)
        if not found:
            return reject("Say the token number, for example A-7")
        open_ = [r for r in found if r["status"] in allowed]
        if not open_:
            return reject(f"{_label(found[0])} cannot be changed that way")
        if u.intent == "handoff":
            office = desk.match_office(p.get("office") or "")
            if not office:
                return reject(*(f"Send {open_[0]['token']} to {o}" for o in desk.offices()))
            payload["office"] = office
        if len(open_) > 1:
            candidates = {r["token"]: {"token": r["token"], "name": r["name"], "mobile": r["mobile"]} for r in open_}
        else:
            payload.update(token=open_[0]["token"], name=open_[0]["name"], mobile=open_[0]["mobile"])

    store.desk_resolution_put(rid, by, u.intent, payload, candidates, expires)
    if candidates:
        return {**base, "nextAction": "disambiguate", "prompt": "Which one?",
                "candidates": [{"id": r["token"], "label": _label(r)} for r in open_]}
    return {**base, "nextAction": "confirm", "readBack": {"summary": _summary(u.intent, payload)}, "payload": payload}


def _execute(intent: str, p: dict, by: str) -> dict:
    if intent == "walk_in":
        return desk.walk_in(by, name=p.get("name"), mobile=p.get("mobile"))
    if intent == "handoff":
        return desk.handoff(p["token"], p["office"], by)
    return desk.set_status(p["token"], TARGET_STATUS[intent], by)


def confirm(rid: str, by: str, selected: str | None = None, key: str | None = None) -> dict:
    row = store.desk_resolution_get(rid, by)
    if not row:
        raise DeskError(404, "Unknown voice command")
    if row["status"] == "consumed":
        if key and row["confirm_key"] == key:
            return row["result"]  # the same confirm repeated (double tap, retry): same answer, no second change
        raise DeskError(410, "This voice command was already used")
    if row["expires"] <= time.time():
        raise DeskError(410, "This voice command expired; say it again")
    if row["status"] != "pending":
        raise DeskError(409, "This voice command is already running")
    payload = dict(row["payload"])
    if row["candidates"]:
        if selected not in row["candidates"]:
            raise DeskError(422, "Pick one of the offered tokens")
        payload.update(row["candidates"][selected])
    if not store.desk_resolution_claim(rid, by, key):
        raise DeskError(410, "This voice command expired or was already used")
    try:
        result = {"intent": row["intent"], "message": f"{_summary(row['intent'], payload)}: done.",
                  "result": _execute(row["intent"], payload, by)}
    except Exception:
        store.desk_resolution_finish(rid, None)  # back to pending: the desk can fix the cause and say yes again
        raise
    store.desk_resolution_finish(rid, result)
    return result
