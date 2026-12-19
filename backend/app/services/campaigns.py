"""Outbound call campaigns: a list of citizens, one Sarvam voice-agent call each, paced and tracked per number.
People Cheppu found by itself (services/intents.py) also get one WhatsApp message each, sent while the campaign runs.

Placement copies the Instant Outbound API shape used by the sibling CRM: POST apps.sarvam.ai/api/outbounds/v1/orgs/{org}/workspaces/{ws}/outbounds
with X-API-Key; Sarvam answers {attempt_id} and later POSTs the result to the per-call webhook_config.url. Never log numbers or names.
"""
import json
import logging
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
from pydantic import BaseModel

from app import config
from app.services import evolution, http, store, whatsapp

log = logging.getLogger("cheppu.campaigns")
IST = timezone(timedelta(hours=5, minutes=30))  # India has no DST, so no tzdata dependency
WINDOW = (9, 20)  # calls only 09:00-20:00 IST
MAX_ATTEMPTS = 2  # no-answer is retried once
RETRY_SECONDS = 2 * 3600
REFUSED_SECONDS = 5 * 60  # Sarvam refused the request (wrong agent, limit reached, outage): the call stays queued and is tried again
STALE_SECONDS = 15 * 60  # a call with no result webhook this long is marked failed
MAX_TEXT = 1200  # what to tell one person, sent to the agent as `followup`
SARVAM_URL = "https://apps.sarvam.ai/api/outbounds/v1/orgs/{org}/workspaces/{ws}/outbounds"
LANG_NAME = {"te": "Telugu", "hi": "Hindi", "en": "English", "ta": "Tamil", "kn": "Kannada", "ml": "Malayalam", "mr": "Marathi",
             "gu": "Gujarati", "bn": "Bengali", "od": "Odia", "pa": "Punjabi"}
CALL_LANGS = ("te-IN", "hi-IN", "en-IN")  # what the Sarvam outbound agent speaks and recognises; a call in any other language is made in English
OPT_OUT = {"opt_out", "opted_out", "do_not_call", "dnc"}  # final variable `disposition` values that add the number to the DNC list


class CallError(Exception):
    """retry: no call went out and nothing is wrong with this number, so it goes back to the queue."""
    def __init__(self, message: str, retry: bool = False):
        super().__init__(message)
        self.retry = retry


def configured() -> bool:
    return all((config.SARVAM_AGENT_API_KEY, config.SARVAM_ORG_ID, config.SARVAM_WORKSPACE_ID, config.SARVAM_OUTBOUND_APP_ID,
                config.SARVAM_OUTBOUND_CONNECTION_ID, config.SARVAM_OUTBOUND_FROM, config.APP_URL))


def in_window(now: datetime) -> bool:
    return WINDOW[0] <= now.astimezone(IST).hour < WINDOW[1]


def mask(mobile: str) -> str:
    return "******" + mobile[-4:]


# ---- campaigns -------------------------------------------------------------

def create(name: str, purpose: str, lang: str, by: str | None, source: str | None = None) -> str:
    """source: "auto:<service>:<lang>" for a draft made by services/intents.py."""
    cid = uuid.uuid4().hex[:12]
    store._run("INSERT INTO campaigns (id, name, purpose, lang, status, created_at, created_by, source) VALUES (?,?,?,?,?,?,?,?)",
               (cid, name.strip()[:80], purpose.strip()[:1000], lang, "draft", time.time(), by, source))
    return cid


def add_people(cid: str, people: list[tuple]) -> int:
    """(name, 10-digit mobile, what to tell this person or None, and optionally a WhatsApp message for them). One call per number: a second person on it adds their text to that call.
    Returns the calls added."""
    rows = store._run("SELECT mobile, followup, wa_text FROM campaign_calls WHERE campaign_id=?", (cid,), fetch=True)
    have, wa_have = {r[0]: r[1] for r in rows}, {r[0]: r[2] for r in rows}
    now, added = time.time(), 0
    for name, mobile, text, *rest in people:
        wa = rest[0] if rest else None
        text = text and (f"{name}: {text}" if name else text)[:MAX_TEXT]
        if mobile in have:
            if text:
                have[mobile] = "\n".join(x for x in (have[mobile], text) if x)[:2 * MAX_TEXT]
                store._run("UPDATE campaign_calls SET followup=? WHERE campaign_id=? AND mobile=?", (have[mobile], cid, mobile))
            if wa and wa not in (wa_have[mobile] or ""):  # two people on one phone: one message with both
                wa_have[mobile] = "\n\n".join(x for x in (wa_have[mobile], wa) if x)
                store._run("UPDATE campaign_calls SET wa_text=?, wa_status='queued' WHERE campaign_id=? AND mobile=?", (wa_have[mobile], cid, mobile))
            continue
        store._run("INSERT INTO campaign_calls (id, campaign_id, name, mobile, status, token, updated_at, followup, wa_text, wa_status) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (f"{time.time_ns():016x}{secrets.token_hex(2)}", cid, name[:60], mobile, "queued", secrets.token_urlsafe(24), now, text, wa, "queued" if wa else None))
        have[mobile], wa_have[mobile] = text, wa
        added += 1
    return added


def _counts(cid: str | None = None) -> dict[str, dict]:
    rows = store._run("SELECT campaign_id, status, count(*) FROM campaign_calls" + (" WHERE campaign_id=?" if cid else "") + " GROUP BY campaign_id, status",
                      (cid,) if cid else (), fetch=True)
    out: dict[str, dict] = {}
    for c, s, n in rows:
        out.setdefault(c, {})[s] = n
    return out


def _outcomes(cid: str | None = None) -> dict[str, dict]:
    """How the answered calls ended, per campaign: the agent's `disposition`, e.g. {"interested": 12, "not_interested": 3}."""
    rows = store._run("SELECT campaign_id, outcome, count(*) FROM campaign_calls WHERE status IN ('completed', 'opted_out') AND outcome IS NOT NULL"
                      + (" AND campaign_id=?" if cid else "") + " GROUP BY campaign_id, outcome", (cid,) if cid else (), fetch=True)
    out: dict[str, dict] = {}
    for c, o, n in rows:
        out.setdefault(c, {})[o] = n
    return out


CALLBACK = "callback:"  # source of the one-call campaign behind a citizen's callback request (services/callbacks.py)
CASE = "case:"  # "case:<received|rejected>:<request>": the one-call campaign behind a status call (services/case_calls.py)
# 0: the citizen asked for this call, 1: news about their request, 2: a campaign an admin made
_KIND = (f"CASE WHEN substr(COALESCE(source, ''), 1, {len(CALLBACK)})='{CALLBACK}' THEN 0 "
         f"WHEN substr(COALESCE(source, ''), 1, {len(CASE)})='{CASE}' THEN 1 ELSE 2 END")
_COLS = ("id", "name", "purpose", "lang", "status", "created_at", "created_by", "source")

# ---- event details and FAQ: what the agent answers when a citizen asks back ("what time?", "where?") ----

DETAIL_KEYS = ("about", "who", "when", "where", "duration", "bring", "contact")
_FAQ_FROM = {  # detail -> the questions citizens ask about it
    "about": "What is this about? What will happen there?",
    "who": "Who is coming? Who will be there?",
    "when": "What is the date and time?",
    "where": "Where is it? What is the place or location?",
    "duration": "How long will it take?",
    "bring": "What should I bring?",
    "contact": "Whom can I contact for more details?",
}
MAX_FAQ = 30


def draft_faq(details: dict) -> list[dict]:
    """One question and answer per filled detail; the admin edits or adds more before saving. No LLM, so it never invents facts."""
    return [{"q": _FAQ_FROM[k], "a": str(details[k]).strip()} for k in DETAIL_KEYS if str(details.get(k) or "").strip()]


def related_faq(text: str, service: str = "") -> list[dict]:
    """Questions and answers from Cheppu's own records for the service or the upcoming meeting a campaign is about: who can apply,
    which documents, and the meeting's agenda. Without service it is a guess from the words, so only show it to the admin to check."""
    from app.graph.classifier import classify_rules
    from app.services import eligibility, i18n, meetings, phone_lookup, profiles

    out = []
    meeting = not service and "meeting" in phone_lookup.kinds(text)
    types = [service] if service else [] if meeting else classify_rules(text).types
    for key in types if len(types) == 1 else []:
        service, title = eligibility.service_of(key), profiles._title("en-IN", key)
        if service in config.REQUEST_TYPES:
            t = i18n.rtype("en-IN", service)
            out += [{"q": f"Who is eligible for {title}? Who can apply?", "a": eligibility.about(service, "en-IN")},
                    {"q": f"Which documents are needed for {title}?", "a": ", ".join(map(phone_lookup._plain, t["documents"]))},
                    {"q": f"Where do I apply for {title}?", "a": phone_lookup._plain(t["office"])}]
    m = meetings.find(text) if meeting else None
    if m:
        agenda = [a for a in m["agenda"] if a.get("name") or a.get("description")]
        out += [{"q": f"When is {m['name']}?", "a": f"{phone_lookup.spoken_date(m['date'], 'en-IN')} at {phone_lookup.spoken_time(m['time'], 'en-IN')}"},
                {"q": f"What is {m['name']} about?", "a": m["description"]},
                {"q": "What is on the agenda? What will be discussed?", "a": "; ".join(a.get("name") or a["description"] for a in agenda)},
                *({"q": f"What will be discussed about {a['name']}?", "a": a["description"]} for a in agenda if a.get("name") and a.get("description")),
                {"q": "Can I ask a question at the meeting?", "a": "Yes. Tell me your question now and I will note it for the meeting."}]
    return clean_faq(out)


class _DocFaq(BaseModel):
    about: str = ""
    who: str = ""
    when: str = ""
    where: str = ""
    duration: str = ""
    bring: str = ""
    contact: str = ""
    extra: list[dict] = []


def faq_from_document(text: str) -> dict:
    """Event details and extra Q&A read from an uploaded notice or minutes. Details the document does not state come back
    in `missing`, so the uploader answers them before saving."""
    from app.services.llm import json_call

    system = (
        "You read a government notice, circular or meeting minutes for a village. Extract ONLY facts written in the document. "
        "Fields: about (what it is), who (who will attend or speak), when (date and time), where (place), duration (how long), "
        "bring (what citizens should bring), contact (whom to contact). Leave a field empty when the document does not say it; never guess. "
        "extra: up to 8 other questions citizens would ask, as {\"q\": question, \"a\": answer}, answered only from the document. "
        "Write in simple English."
    )
    r = json_call(system, text[:20000], _DocFaq, max_tokens=1500)
    details = {k: getattr(r, k).strip() for k in DETAIL_KEYS}
    return {"details": details, "faq": draft_faq(details) + clean_faq(r.extra), "missing": [k for k in DETAIL_KEYS if not details[k]]}


def clean_faq(faq: list[dict]) -> list[dict]:
    out = [{"q": str(x.get("q") or "").strip()[:300], "a": str(x.get("a") or "").strip()[:1000]} for x in faq[:MAX_FAQ]]
    return [x for x in out if x["q"] and x["a"]]


def faq_text(faq: list[dict]) -> str:
    return "\n".join(f"Q: {x['q']}\nA: {x['a']}" for x in faq)


def save_faq(cid: str, details: dict, faq: list[dict]) -> list[dict]:
    """Store the details and FAQ; also put the FAQ in the knowledge base, so the app and the inbound line can answer it too."""
    details = {k: str(details.get(k) or "").strip()[:500] for k in DETAIL_KEYS}
    faq = clean_faq(faq)
    store._run("UPDATE campaigns SET details=?, faq=? WHERE id=?", (json.dumps(details, ensure_ascii=False), json.dumps(faq, ensure_ascii=False), cid))
    camp = get(cid, calls=False)
    if store.PG and config.GEMINI_API_KEY and not camp["auto"]:  # an automatic draft only repeats the service's own page, already indexed
        from app.services import rag

        source = f"campaign: {camp['name']}"
        try:
            rag.ingest(source, f"{camp['name']}\n\n{camp['purpose']}\n\n{faq_text(faq)}") if faq else store.kb_delete(source)
        except Exception as e:
            log.warning("campaign FAQ not indexed: %s", type(e).__name__)
    return faq


def _row(r) -> dict:
    d = dict(zip((*_COLS, "details", "faq"), r))
    d["details"], d["faq"] = json.loads(d["details"] or "{}"), json.loads(d["faq"] or "[]")
    source = d.pop("source") or ""
    d["auto"] = source.startswith("auto:")
    if source.startswith(CALLBACK):
        d["callback_id"] = source[len(CALLBACK):]
    if source.startswith(CASE):
        d["case"] = source[len(CASE):]
    return d


def list_all() -> list[dict]:
    counts, outcomes = _counts(), _outcomes()
    rows = store._run(f"SELECT {', '.join(_COLS)}, details, faq FROM campaigns WHERE {_KIND}=2 ORDER BY created_at DESC", fetch=True)
    return [{**_row(r), "counts": counts.get(r[0], {}), "outcomes": outcomes.get(r[0], {})} for r in rows]


def get(cid: str, calls: bool = True) -> dict | None:
    rows = store._run(f"SELECT {', '.join(_COLS)}, details, faq FROM campaigns WHERE id=?", (cid,), fetch=True)
    if not rows:
        return None
    c = {**_row(rows[0]), "counts": _counts(cid).get(cid, {}), "outcomes": _outcomes(cid).get(cid, {})}
    if calls:
        c["calls"] = [{"id": r[0], "name": r[1], "mobile": mask(r[2]), "status": r[3], "attempts": r[4], "outcome": r[5], "updated_at": r[6], "followup": r[7],
                       "whatsapp": r[8], "whatsapp_text": r[9]} for r in
                      store._run("SELECT id, name, mobile, status, attempts, outcome, updated_at, followup, wa_status, wa_text FROM campaign_calls WHERE campaign_id=? ORDER BY id", (cid,), fetch=True)]
    return c


def set_status(cid: str, status: str) -> None:
    store._run("UPDATE campaigns SET status=? WHERE id=?", (status, cid))


def retry(cid: str) -> int:
    """Queue every failed or unanswered call again and set the campaign running. Returns the calls queued."""
    n = sum(_counts(cid).get(cid, {}).get(s, 0) for s in ("failed", "no_answer"))
    if n:
        store._run("UPDATE campaign_calls SET status='queued', attempts=0, sarvam_id=NULL, next_at=NULL, updated_at=? WHERE campaign_id=? AND status IN ('failed', 'no_answer')",
                   (time.time(), cid))
        set_status(cid, "running")
    return n


# ---- placing calls ---------------------------------------------------------

def _to_number(mobile: str) -> str:
    """The number we dial: the test override when set, else +91 and the 10 digits."""
    d = re.sub(r"\D", "", config.VOICE_CALL_TO_OVERRIDE) if config.VOICE_CALL_TO_OVERRIDE else ""
    return "+" + (d if len(d) > 10 else "91" + d) if d else "+91" + mobile


def _reason(data) -> str:
    """Sarvam's own words for a refusal, {"error": {"message", "data": {"details"}}}, with phone numbers taken out."""
    err = data.get("error") if isinstance(data, dict) else None
    if not isinstance(err, dict):
        return ""
    more = err.get("data")
    text = (more.get("details") if isinstance(more, dict) else None) or err.get("message") or ""
    return re.sub(r"\+?\d{8,}", "(number)", str(text))[:250]


def place_call(call: dict, camp: dict) -> str:
    """Ask Sarvam to call one citizen; returns Sarvam's attempt id, raises CallError."""
    short = (camp["lang"] if camp["lang"] in CALL_LANGS else "en-IN").split("-")[0]
    variables = {"call_token": call["token"], "citizen_name": call["name"] or "", "purpose": camp["purpose"], "lang": short, "language_name": LANG_NAME.get(short, ""),
                 "faq": faq_text(camp.get("faq") or []) or "No extra details were given.",
                 "followup": call.get("followup") or "None."}
    url = SARVAM_URL.format(org=config.SARVAM_ORG_ID, ws=config.SARVAM_WORKSPACE_ID)

    def dial(sent: dict):
        body = {
            "app_config": {
                "app_id": config.SARVAM_OUTBOUND_APP_ID,
                "version_filter": "latest",  # Sarvam defaults to "specific", which then demands app_version (422)
                "connection_config": {"connection_id": config.SARVAM_OUTBOUND_CONNECTION_ID, "agent_phone_number": config.SARVAM_OUTBOUND_FROM},
                "agent_variables": sent,
                "app_overrides": {"initial_language_name": LANG_NAME[short]},
            },
            "user_config": {"user_phone_number": _to_number(call["mobile"])},
            "webhook_config": {"url": f"{config.APP_URL}/api/campaigns/webhook/{call['token']}", "metadata": {"campaign_id": camp["id"]}},
        }
        return http.post(url, json=body, headers={"X-API-Key": config.SARVAM_AGENT_API_KEY}, timeout=20)

    try:
        r = dial(variables)
        if r.status_code == 422:  # the agent does not declare a variable we send: drop exactly those, dial once more
            m = re.search(r"Agent variables '\{([^}]*)\}' not found", r.text)
            unknown = re.findall(r"[\w-]+", m.group(1)) if m else []
            if unknown and not {"call_token", "purpose"} & set(unknown):  # without these it is the wrong agent: the citizen would not hear the message
                r = dial({k: v for k, v in variables.items() if k not in unknown})
    except Exception as e:  # ponytail: a timeout after Sarvam accepted the call is recorded as failed, never dialled twice by itself
        raise CallError(f"request failed: {type(e).__name__}", retry=isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout))) from e
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 300:
        why = _reason(data)
        raise CallError(f"Sarvam {r.status_code}" + (f": {why}" if why else ""), retry="user_phone_number" not in why)
    if not data.get("attempt_id"):
        raise CallError(f"Sarvam {r.status_code}: no attempt id")
    return str(data["attempt_id"])


def _finish(call_id: str, status: str, outcome: str | None = None) -> None:
    store._run("UPDATE campaign_calls SET status=?, outcome=COALESCE(?, outcome), updated_at=? WHERE id=?", (status, outcome, time.time(), call_id))
    rows = store._run("SELECT p.source FROM campaign_calls c JOIN campaigns p ON p.id=c.campaign_id WHERE c.id=?", (call_id,), fetch=True)
    if rows and (rows[0][0] or "").startswith(CASE):  # the office sees in the case whether the citizen was reached
        about, key = rows[0][0][len(CASE):].split(":", 1)
        store.add_event(key, "call", "", {"status": status, "about": about})


def add_optout(mobile: str) -> None:
    store._run("INSERT INTO call_optout (mobile, at) VALUES (?,?) ON CONFLICT (mobile) DO NOTHING", (mobile, time.time()))


def is_optout(mobile: str) -> bool:
    return bool(store._run("SELECT 1 FROM call_optout WHERE mobile=?", (mobile,), fetch=True))


def send_whatsapp() -> bool:
    """Send the next waiting message of a running campaign. One per worker pass: the linked number can be banned for bulk sending.
    Only Evolution sends free text; Meta needs an approved template. While the line is not linked, messages wait."""
    if not evolution.enabled():
        return False
    rows = store._run("SELECT c.id, c.mobile, c.wa_text FROM campaign_calls c JOIN campaigns p ON p.id=c.campaign_id "
                      "WHERE p.status='running' AND c.wa_status='queued' ORDER BY c.id LIMIT 1", fetch=True)
    if not rows:
        return False
    cid, mobile, text = rows[0]
    mark = lambda status: store._run("UPDATE campaign_calls SET wa_status=? WHERE id=?", (status, cid))
    if is_optout(mobile):
        mark("opted_out")
        return False
    try:
        if evolution.state() != "open":
            return False
        mark("failed")  # before sending, so a crash or a timeout never sends it twice
        evolution.send_text(_to_number(mobile), whatsapp.chat_message(text))
    except Exception as e:
        log.warning("campaign WhatsApp not sent: %s", type(e).__name__)
        return False
    mark("sent")
    return True


def tick(now: datetime | None = None) -> int:
    """One worker pass: expire stale calls, send one WhatsApp message, then place queued calls while under the concurrency cap. Returns calls placed.
    ponytail: single process only (no row locking); run one worker, or add SELECT ... FOR UPDATE SKIP LOCKED for several."""
    now = now or datetime.now(timezone.utc)
    t = now.timestamp()
    store._run("UPDATE campaign_calls SET status='failed', outcome='no result received', updated_at=? WHERE status='calling' AND updated_at<?", (t, t - STALE_SECONDS))
    placed = 0
    if in_window(now):
        send_whatsapp()
        busy = store._run("SELECT count(*) FROM campaign_calls WHERE status='calling'", fetch=True)[0][0]
        rows = store._run(
            "SELECT c.id, c.name, c.mobile, c.token, c.campaign_id, c.followup FROM campaign_calls c JOIN campaigns p ON p.id=c.campaign_id "
            "WHERE p.status='running' AND c.status='queued' AND (c.next_at IS NULL OR c.next_at<=?) "
            f"ORDER BY {_KIND}, c.id LIMIT 100", (t,), fetch=True)  # a citizen who asked for a call goes first, then news about a request
        camps: dict[str, dict] = {}
        for cid, name, mobile, token, camp_id, followup in rows:
            if is_optout(mobile):
                _finish(cid, "opted_out", "opted out")
                continue
            if busy >= config.SARVAM_MAX_CONCURRENT:
                break
            camp = camps.setdefault(camp_id, get(camp_id, calls=False))
            if camp.get("callback_id"):  # what they asked for is kept sealed, so it is read only now
                from app.services import callbacks

                try:
                    name, camp["purpose"] = callbacks.message(camp["callback_id"])
                except Exception as e:  # one unreadable request must not hold up the queue
                    log.warning("callback not readable: %s", type(e).__name__)
                    _finish(cid, "failed", "request could not be read")
                    continue
            if camp.get("case"):
                from app.services import case_calls

                try:
                    text = case_calls.message(camp["case"])
                except Exception as e:
                    log.warning("case not readable: %s", type(e).__name__)
                    text = None
                if not text:  # the decision changed before the call went out
                    _finish(cid, "failed", "out of date")
                    continue
                camp["purpose"] = text
            store._run("UPDATE campaign_calls SET status='calling', attempts=attempts+1, updated_at=? WHERE id=?", (t, cid))
            busy += 1
            try:
                sid = place_call({"id": cid, "name": name, "mobile": mobile, "token": token, "followup": followup}, camp)
                store._run("UPDATE campaign_calls SET sarvam_id=? WHERE id=?", (sid, cid))
                placed += 1
            except CallError as e:
                log.warning("campaign call not placed: %s", e)
                if e.retry:
                    store._run("UPDATE campaign_calls SET status='queued', attempts=attempts-1, outcome=?, next_at=?, updated_at=? WHERE id=?", (str(e), t + REFUSED_SECONDS, t, cid))
                    break  # the next number would be refused for the same reason
                _finish(cid, "failed", str(e))
                busy -= 1
    # a running campaign with nothing queued or calling, and no message waiting, is done
    waiting = "status IN ('queued','calling')" + (" OR wa_status='queued'" if evolution.enabled() else "")
    for c in store._run("SELECT id FROM campaigns WHERE status='running'", fetch=True):
        n = store._run(f"SELECT count(*) FROM campaign_calls WHERE campaign_id=? AND ({waiting})", (c[0],), fetch=True)[0][0]
        if not n:
            set_status(c[0], "done")
    return placed


# ---- Sarvam's per-call result ---------------------------------------------

def call_by_token(token: str) -> dict | None:
    rows = store._run("SELECT id, mobile, status, attempts, sarvam_id, token, campaign_id FROM campaign_calls WHERE token=?", (token,), fetch=True)
    if not rows or not secrets.compare_digest(rows[0][5], token):
        return None
    return dict(zip(("id", "mobile", "status", "attempts", "sarvam_id", "token", "campaign_id"), rows[0]))


def open_questions(fv: dict) -> list[str]:
    """The agent's post-call `open_questions`: what the citizen asked that the FAQ could not answer, one per line."""
    raw = fv.get("open_questions")
    lines = raw if isinstance(raw, list) else str(raw or "").splitlines()
    out = [str(x).strip(" -*•\t").strip() for x in lines]
    return [q[:300] for q in out if q and q.lower() not in ("none", "none.", "no", "n/a", "-")][:10]


def follow_up(call_id: str, question: str, answer: str) -> bool:
    """Queue one more call to the citizen who asked, opening with the answer. False when they opted out or the call is unknown."""
    rows = store._run("SELECT c.mobile, c.campaign_id FROM campaign_calls c WHERE c.id=?", (call_id,), fetch=True)
    if not rows or is_optout(rows[0][0]):
        return False
    text = f"Last time you asked: {question} The answer is: {answer}"[:1200]
    store._run("UPDATE campaign_calls SET status='queued', followup=?, next_at=NULL, updated_at=? WHERE id=?", (text, time.time(), call_id))
    store._run("UPDATE campaigns SET status='running' WHERE id=? AND status='done'", (rows[0][1],))
    return True


def apply_result(call: dict, body: dict, now: float | None = None) -> None:
    """Sarvam's call-end body: status connected | no_answer | busy | failed, final_agent_variables.disposition, interaction_transcript (kept redacted)."""
    from app.services import conversations

    now = now or time.time()
    if call["status"] not in ("calling", "queued"):
        return  # redelivered webhook
    fv = body.get("final_agent_variables") if isinstance(body.get("final_agent_variables"), dict) else {}
    disposition = str(fv.get("disposition") or "").strip().lower()[:40]
    camp = get(call["campaign_id"], calls=False) if call.get("campaign_id") else None
    for q in open_questions(fv):  # shown under Calls -> not answered, so an admin can answer and call back
        store.log_question("outbound", camp["lang"] if camp else "", q, False, call.get("campaign_id"), call["id"])
    raw = str(body.get("status") or "").lower()
    conversations.keep_call(f"out_{call['id']}", "outbound", camp["lang"] if camp else None, None, body.get("interaction_transcript"))
    if raw == "connected":
        store._run("UPDATE campaign_calls SET followup=NULL WHERE id=?", (call["id"],))  # a follow-up answer was delivered
    if disposition in OPT_OUT:
        add_optout(call["mobile"])
        _finish(call["id"], "opted_out", disposition)
    elif raw == "connected":
        _finish(call["id"], "completed", disposition or "connected")
    elif raw in ("no_answer", "busy"):
        if call["attempts"] < MAX_ATTEMPTS:
            store._run("UPDATE campaign_calls SET status='queued', outcome=?, next_at=?, updated_at=? WHERE id=?", (raw, now + RETRY_SECONDS, now, call["id"]))
        else:
            _finish(call["id"], "no_answer", raw)
    else:
        _finish(call["id"], "failed", raw or "failed")


# ---- background loop -------------------------------------------------------

def start_worker(every: float = 15) -> None:
    """ponytail: a daemon thread in the web process; with several workers or instances move this to one scheduler."""
    def loop():
        while True:
            try:
                tick()
            except Exception as e:
                log.warning("campaign tick failed: %s", type(e).__name__)
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="campaigns").start()
