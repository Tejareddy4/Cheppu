"""What each person came for, how it ended, and a call back when that changes.

asked() keeps the services a person only asked about, on a call, WhatsApp or the website, without starting a form.
note() runs after every turn and keeps one row per form a person started: the service, their eligibility answers, the limits they were
checked against, why they could not apply, and the mobile and name once confirmed. sweep() re-checks the people who were turned away.
When the rule, the list of documents or the person's age has changed in their favour, they are put together in one draft campaign per
service and language. An admin looks at it and starts it: nothing here places a call or sends a WhatsApp message.
"""
import logging
import threading
import time
import uuid

from app import config
from app.graph.state import Conv
from app.services import campaigns, eligibility, i18n, profiles, store

log = logging.getLogger("cheppu.intents")
OUTCOMES = ("submitted", "not_eligible", "incomplete", "asked")
YEAR = 365.25 * 86400
SWEEP_EVERY = 6 * 3600
_sweeping = threading.Lock()


# ---- recording ---------------------------------------------------------------

def note(c: Conv, notify: int | None = None) -> None:
    """Save where this person is with the form. Never raises: the conversation must go on when this cannot be saved."""
    if not c.request_type or c.step in ("GREET", "DESCRIBE", "CONFIRM_TYPE"):
        return
    prefix = f"{c.id}:{c.request_type}:"
    if not (c.intent_id or "").startswith(prefix):
        c.intent_id = prefix + uuid.uuid4().hex[:6]
    turned_away = c.step in ("NOT_ELIGIBLE", "NOTIFY") or c.extras.get("notify")
    service = eligibility.service_of(c.request_type)
    try:
        store.save_intent({
            "id": c.intent_id, "session_id": c.id, "channel": c.channel, "lang": c.lang, "request_type": c.request_type,
            "mobile": store.mobile10(c.fields.get("mobile")), "name": c.fields.get("applicant_name"), "notify": notify,
            "outcome": "submitted" if c.step == "DONE" else "not_eligible" if turned_away else "incomplete",
            "answers": c.eligibility.get("answers"), "limits": eligibility.limits(service),
            "reason": eligibility.failed(service, c.eligibility.get("answers") or {}, "en-IN"), "missing": c.missing(),
        })
    except Exception as e:
        log.warning("intent not saved: %s", type(e).__name__)


def asked(session_id: str, channel: str, lang: str, request_type: str, mobile: str | None, name: str | None = None) -> None:
    """They asked about a service but started no form. Kept only when we know the number. Never raises."""
    if not store.mobile10(mobile):
        return
    try:
        store.save_intent({"id": f"{session_id}:{request_type}:asked", "session_id": session_id, "channel": channel, "lang": lang, "request_type": request_type,
                           "mobile": store.mobile10(mobile), "name": name if name != "-" else None, "outcome": "asked", "limits": eligibility.limits(eligibility.service_of(request_type))})
    except Exception as e:
        log.warning("question not saved to the profile: %s", type(e).__name__)


def still_refused(i: dict, lang: str, now: float | None = None) -> str | None:
    """Why they still cannot apply today, or None."""
    service = eligibility.service_of(i["request_type"])
    return eligibility.failed(service, _today(i, service, now or time.time()), lang) if eligibility.rules(service) and i["answers"] else None


def guidance(i: dict, now: float | None = None) -> str:
    """What to tell this person about the service today, in English."""
    now, service = now or time.time(), eligibility.service_of(i["request_type"])
    if i["outcome"] == "submitted" or service not in config.REQUEST_TYPES:
        return ""
    if refused := still_refused(i, "en-IN", now):
        answers = _today(i, service, now)
        low = next((eligibility._min(q, answers, service) for q in eligibility.rules(service)["questions"] if q["key"] == "age"), None)
        if low and isinstance(answers.get("age"), int) and answers["age"] < low:
            return f"Not yet: {refused} They reach {low:g} around {time.localtime(now).tm_year + int(low) - answers['age']}."
        return f"Not yet: {refused} They can apply if this changes."
    out = "They can apply now." if i["outcome"] == "not_eligible" else eligibility.about(service, "en-IN")
    docs = ", ".join(map(_bare, profiles.documents("en-IN", service)))
    return f"{out} Documents to bring: {docs}.".strip() if docs else out


def last_open(mobile: str | None) -> dict | None:
    """The newest service this number asked about or could not finish."""
    try:
        return next((i for p in profiles.people(mobile) for i in p["intents"] if i["outcome"] != "submitted"), None) if mobile else None
    except Exception as e:
        log.warning("profile not read: %s", type(e).__name__)
        return None


def view(i: dict) -> dict:
    """For the admin's citizen profile, in English."""
    labels = {f["key"]: f["label_en"] for f in config.REQUEST_TYPES.get(i["request_type"], {}).get("fields", [])}
    return {**{k: i[k] for k in ("id", "at", "channel", "request_type", "outcome", "reason", "campaign_id")}, "title": profiles._title("en-IN", i["request_type"]),
            "missing": [] if i["outcome"] == "submitted" else [labels.get(k, k) for k in i["missing"]], "notify": i["notify"] != 0, "guidance": guidance(i)}


# ---- who can apply now ---------------------------------------------------------

def _today(i: dict, service: str, now: float) -> dict:
    """The answers as they would be today: older by the full years gone by, and without a "no" that was given to an old limit.
    ponytail: every limit named in a yes/no question today is a ceiling (income, land), so only a raised one can help."""
    a = dict(i["answers"])
    if isinstance(a.get("age"), int):
        a["age"] += int((now - i["at"]) / YEAR)
    raised = [k for k, v in eligibility.limits(service).items() if v > i["limits"].get(k, v)]
    for q in eligibility.rules(service)["questions"]:
        if q["kind"] == "yes_no" and a.get(q["key"]) not in (None, q["expect"]) and any("{%s}" % k in q["question"]["en-IN"] for k in raised):
            a.pop(q["key"])
    return a


def _unanswered(service: str, answers: dict) -> list[str]:
    a, out = {k: v for k, v in answers.items() if v != eligibility.UNSURE}, []
    while q := eligibility.pending(service, a):
        out.append(eligibility.view(service, q, "en-IN")["label"])
        a[q["key"]] = None
    return out


def _known(mobile: str, name: str | None) -> set[str]:
    """Details already saved for this person, so they are not asked to find them again."""
    m = next((m for m in store.members(mobile) if m["name"].strip().casefold() == (name or "").strip().casefold()), None)
    return {k for k, v in (m or {}).get("details", {}).items() if v} | {"mobile"} | ({"applicant_name"} if name else set())


def candidates(now: float | None = None) -> list[dict]:
    """People turned away before who could apply today: {table, key, mobile, name, lang, service, text, whatsapp}."""
    now = now or time.time()
    subs = {s["id"]: {**s, "service": eligibility.service_of(s["request_type"]), "at": profiles._epoch(s["created_at"]),
                      "name": str(s["fields"].get("applicant_name") or "").strip()} for s in store.list_submissions(limit=1_000_000)}
    done, out = store.campaigned_submissions(), []

    def applied_since(mobile: str, name: str | None, service: str, at: float) -> bool:
        who = (name or "").strip().casefold()
        return any(s["mobile"] == mobile and s["service"] == service and s["at"] > at + 1 and who in ("", s["name"].casefold()) for s in subs.values())

    for i in store.list_intents():
        service = eligibility.service_of(i["request_type"])
        sub = subs.get(f"{i['session_id']}:{i['request_type']}") if i["outcome"] == "submitted" else None  # applied anyway: did the office say no?
        refused = sub and sub["status"] == "rejected" and sub["reason"] == "not_eligible" and sub["id"] not in done
        if i["campaign_id"] or not i["mobile"] or i["notify"] == 0 or not i["reason"] or not (i["outcome"] == "not_eligible" or refused):
            continue
        answers = _today(i, service, now)
        if eligibility.failed(service, answers, "en-IN") or applied_since(i["mobile"], i["name"], service, sub["at"] if sub else i["at"]):
            continue
        missing = _unanswered(service, answers)
        if not sub:
            known = _known(i["mobile"], i["name"])
            missing += [f["label_en"] for f in config.REQUEST_TYPES.get(i["request_type"], {}).get("fields", []) if f["key"] in i["missing"] and f["key"] not in known]
        out.append({"table": "intents", "key": i["id"], "mobile": i["mobile"], "name": i["name"] or "", "lang": i["lang"], "service": service,
                    "text": _text(service, i["at"], i["reason"], missing, eligibility.loosened(service, i["answers"], i["limits"], "en-IN")),
                    "whatsapp": _whatsapp(service, i["name"], _lang(i["lang"]), eligibility.loosened(service, i["answers"], i["limits"], _lang(i["lang"])))})

    dropped: dict[str, set] = {}
    for s in subs.values():
        if s["id"] in done or not s["mobile"] or s["status"] != "rejected" or not s["missing_docs"]:
            continue
        if s["service"] not in dropped:
            dropped[s["service"]] = set(store.get_setting(f"dropped_docs:{s['service']}", []))
        if not {_bare(d) for d in s["missing_docs"]} <= dropped[s["service"]] or applied_since(s["mobile"], s["name"], s["service"], s["at"]):
            continue
        out.append({"table": "submissions", "key": s["id"], "mobile": s["mobile"], "name": s["name"], "lang": s["lang"], "service": s["service"],
                    "text": _text(s["service"], s["at"], f"These documents were missing: {', '.join(s['missing_docs'])}. They are no longer needed.", []),
                    "whatsapp": _whatsapp(s["service"], s["name"], _lang(s["lang"]))})
    return out


def _lang(lang: str | None) -> str:
    return lang if lang in i18n.LANGS else i18n.DEFAULT


def _whatsapp(service: str, name: str | None, lang: str, change: tuple[str, str] | None = None) -> str:
    """The same news as a WhatsApp message in the person's language: what changed, the documents, where to apply."""
    title = profiles._title(lang, service)
    out = [f"*{name}*"] if name else []
    out.append(i18n.ui(lang, "can_apply_rule", title=title, rule=change[0], old=change[1]) if change else i18n.ui(lang, "can_apply_now", title=title))
    if docs := profiles.documents(lang, service):
        out.append(i18n.ui(lang, "can_apply_docs") + "\n" + "\n".join(f"- {_bare(d)}" for d in docs))
    if config.APP_URL:
        out.append(i18n.ui(lang, "can_apply_portal", link=config.APP_URL))
    out.append(i18n.ui(lang, "can_apply_office", office=_bare(i18n.rtype(lang, service)["office"])))
    return "\n\n".join(out)


def _text(service: str, at: float, reason: str, missing: list[str], change: tuple[str, str] | None = None) -> str:
    day = time.strftime("%d %B %Y", time.localtime(at))
    out = f"On {day} they asked about {profiles._title('en-IN', service)} and could not go ahead. Reason then: {reason}"
    if change:
        out += f" The government has changed this rule. Now: {change[0]} Earlier the limit was {change[1]}."
    out += " They can apply now."
    if config.APP_URL:
        out += f" Ask them to submit the application on the Cheppu portal, {config.APP_URL}."
    if missing:
        out += f" Details we still need from them: {', '.join(dict.fromkeys(missing))}."
    if docs := profiles.documents("en-IN", service):
        out += f" Documents to keep ready: {', '.join(map(_bare, docs))}."
    return out


def _bare(doc: str) -> str:
    """A checklist line without its "(SAMPLE - verify before use)" mark: taking the mark off does not drop the document."""
    from app.services.service_forms import _SAMPLE

    return doc.replace(_SAMPLE, "").strip()


def documents_changed(service: str, old: list[str], new: list[str]) -> None:
    """Remember documents taken off the list: people rejected only for those can apply again."""
    key = f"dropped_docs:{service}"
    store.set_setting(key, sorted((set(store.get_setting(key, [])) | {_bare(d) for d in old}) - {_bare(d) for d in new}))


# ---- the campaign ---------------------------------------------------------------

def sweep(now: float | None = None) -> dict[str, int]:
    """Put everyone who can apply now into a draft campaign per service and language. Returns {campaign id: people added}."""
    added: dict[str, int] = {}
    with _sweeping:
        for p in candidates(now):
            if campaigns.is_optout(p["mobile"]):
                continue
            cid = _draft(p["service"], _lang(p["lang"]))
            campaigns.add_people(cid, [(p["name"], p["mobile"], p["text"], p["whatsapp"])])
            store.mark_campaigned(p["table"], p["key"], cid)
            added[cid] = added.get(cid, 0) + 1
    if added:
        log.info("follow-up campaigns: %s people in %s drafts", sum(added.values()), len(added))
    return added


def _draft(service: str, lang: str) -> str:
    """The waiting automatic draft for this service and language, or a new one."""
    source = f"auto:{service}:{lang}"
    if rows := store._run("SELECT id FROM campaigns WHERE source=? AND status='draft'", (source,), fetch=True):
        return rows[0][0]
    title, t = profiles._title("en-IN", service), i18n.rtype("en-IN", service)
    cid = campaigns.create(f"Can apply now: {title}", f"Tell them they can now apply for {title}. They asked before and could not, and that has changed. "
                           "Say what changed, what to bring and which details are still needed, and ask if they want to apply.", lang, "automatic", source)
    details = {"about": eligibility.about(service, "en-IN"), "where": _bare(t["office"]), "bring": ", ".join(map(_bare, t["documents"]))}
    campaigns.save_faq(cid, details, campaigns.draft_faq(details) + campaigns.related_faq(title, service))
    return cid


def _safe_sweep() -> None:
    try:
        sweep()
    except Exception as e:
        log.warning("intent sweep failed: %s", type(e).__name__)


def sweep_later() -> None:
    """After a rule or form change: the admin's save does not wait for it."""
    threading.Thread(target=_safe_sweep, daemon=True, name="intents-sweep").start()


def start_worker() -> None:
    """Birthdays: people reach the age limit without anyone changing a rule."""
    def loop():
        while True:
            _safe_sweep()
            time.sleep(SWEEP_EVERY)

    threading.Thread(target=loop, daemon=True, name="intents").start()
