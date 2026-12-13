"""Every request as a case a grievance office works on: which department owns it, who handles it, when it is due, the
checks before it is accepted, and a history of what was done. Departments are edited in /admin Settings."""
import json
import logging
import re
import threading
import time
from datetime import datetime, timezone

from app import config
from app.services import evolution, i18n, store, whatsapp

log = logging.getLogger("cheppu.cases")
PRIORITIES = ("normal", "urgent")
DONE = ("approved", "rejected", "closed")
DAY = 86400
# 21 days is the central CPGRAMS limit (https://pgportal.gov.in). Each office sets its own in /admin Settings.
DEFAULT_DEPARTMENTS = [
    {"key": key, "name": name, "officer": officer, "mobile": "", "days": 21, "keywords": words} for key, name, officer, words in (
        ("general", "Mandal Parishad (Prajavani cell)", "MPDO", []),
        ("revenue", "Revenue", "Tahsildar", ["land", "pattadar", "passbook", "survey", "mutation", "encroach", "certificate", "భూమి", "పట్టా", "పాస్ బుక్", "సర్వే", "ఆక్రమణ", "ज़मीन", "जमीन", "पट्टा"]),
        ("water", "Rural Water Supply", "Assistant Engineer, RWS", ["water", "tap", "borewell", "pipe", "pipeline", "drinking", "తాగు", "నీళ్ల", "నీరు", "నీటి", "కుళాయి", "బోరు", "పైప్", "पानी", "नल"]),
        ("electricity", "Electricity (DISCOM)", "Assistant Engineer, Electrical", ["electric", "current", "power cut", "transformer", "streetlight", "street light", "కరెంట్", "విద్యుత్", "ట్రాన్స్‌ఫార్మర్", "లైట్", "వీధి దీప", "बिजली", "ट्रांसफार्मर"]),
        ("panchayat", "Panchayat Raj and Rural Development", "Panchayat Secretary", ["road", "drain", "garbage", "sanitation", "job card", "nrega", "sewage", "sewer", "manhole", "overflow", "flood", "gutter", "pothole", "dump", "stray", "mosquito", "రోడ్", "డ్రైనేజీ", "డ్రైన్", "మురుగు", "మ్యాన్‌హోల్", "మ్యాన్ హోల్", "పొంగ", "వరద", "గుంత", "చెత్త", "దోమ", "ఉపాధి", "सड़क", "नाली", "कचरा", "सीवर", "मैनहोल", "गड्ढा"]),
        ("welfare", "Pensions and Welfare", "Welfare Assistant", ["pension", "widow", "disab", "పెన్షన్", "పింఛ", "వితంతు", "వికలాంగ", "पेंशन"]),
        ("civil_supplies", "Civil Supplies", "Civil Supplies Deputy Tahsildar", ["ration", "rice card", "రేషన్", "राशन"]),
        ("health", "Health", "Medical Officer, PHC", ["hospital", "doctor", "medicine", "health", "ఆసుపత్రి", "డాక్టర్", "మందులు", "अस्पताल", "दवा"]),
        ("education", "School Education", "Mandal Education Officer", ["school", "teacher", "scholarship", "పాఠశాల", "స్కూల్", "టీచర్", "బడి", "स्कूल", "शिक्षक"]),
        ("agriculture", "Agriculture", "Mandal Agriculture Officer", ["crop", "seed", "fertili", "rythu", "farmer", "పంట", "విత్తన", "ఎరువు", "రైతు", "फसल", "किसान"]),
    )]
SERVICE_DEPARTMENT = {"income_certificate": "revenue", "land_record_correction": "revenue", "pension_new": "welfare", "pension_stopped": "welfare", "job_card": "panchayat"}


# ---- departments ------------------------------------------------------------

def departments() -> list[dict]:
    return store.get_setting("departments") or DEFAULT_DEPARTMENTS


def save_departments(rows: list[dict]) -> list[dict]:
    """The first department takes whatever matches no other. Raises ValueError with what to fix."""
    out, seen = [], set()
    for r in rows:
        name = r["name"].strip()
        if not name:
            raise ValueError("Every department needs a name")
        mobile = r.get("mobile", "").strip()
        if mobile and not store.mobile10(mobile):
            raise ValueError(f"{name}: the WhatsApp number must be a 10-digit mobile")
        key = r.get("key") or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or f"department_{len(out) + 1}"
        if key in seen:
            raise ValueError(f"{name} is listed twice")
        seen.add(key)
        out.append({"key": key, "name": name, "officer": r.get("officer", "").strip(), "mobile": store.mobile10(mobile) or "", "days": int(r["days"]),
                    "keywords": [w.strip() for w in r.get("keywords", []) if w.strip()]})
    if not out:
        raise ValueError("Keep at least one department")
    store.set_setting("departments", out)
    return out


def route(rtype: str, fields: dict, deps: list[dict] | None = None) -> dict:
    """The department that should handle a request: fixed for a service, else the one whose words the problem uses most.
    ponytail: keyword match; an officer forwards the wrong ones. Ask the LLM here if too many need forwarding."""
    deps = deps or departments()
    by_key = {d["key"]: d for d in deps}
    service = (config.REQUEST_TYPES.get(_registered(rtype)) or {}).get("service") or rtype
    if fixed := by_key.get(SERVICE_DEPARTMENT.get(service, "")):
        return fixed
    text = " ".join(str(fields.get(k) or "") for k in ("description", "location_detail", "problem")).lower()
    score = {d["key"]: sum(bool(re.search(rf"(?<!\w){re.escape(w.lower())}", text)) for w in d["keywords"]) for d in deps}
    best = max(deps, key=lambda d: score[d["key"]])
    if not score[best["key"]] and service == "water_or_streetlight_complaint":
        return by_key.get("panchayat") or deps[0]
    return best  # every score 0: max() keeps the first, the general one


# ---- one case -----------------------------------------------------------------

def _registered(rtype: str) -> str:
    from app.services import templates

    return rtype if rtype in config.REQUEST_TYPES else templates.rkey(rtype)  # form-agent records hold the bare template id


def title(rtype: str, titles: dict[str, str] | None = None) -> str:
    rt = config.REQUEST_TYPES.get(_registered(rtype))
    return rt["title_en"] if rt else (titles if titles is not None else store.template_titles()).get(rtype.removeprefix("tpl_"), rtype)


def open_case(key: str, rtype: str, fields: dict, channel: str, problem: str = "", urgent: bool = False) -> None:
    """Right after a request is saved. Never fails the citizen's submission: an unrouted row is routed when it is read."""
    try:
        d = route(rtype, {**fields, "problem": problem})
        store.set_case(key, department=d["key"], due_at=time.time() + d["days"] * DAY, **({"priority": "urgent"} if urgent else {}))
        store.add_event(key, "received", "", {"channel": channel, "department": d["name"], **({"danger": True} if urgent else {})})
    except Exception as e:
        log.warning("could not open the case for %s: %s", key, e)
    from app.services import case_calls

    case_calls.queue(key, "received")


def _plain(text: str) -> str:
    return re.sub(r"\s*\(SAMPLE[^)]*\)", "", text or "").strip()


def contact(row: dict) -> tuple[str, str]:
    """(office and department, public phone) for this request in its language. Never an officer's own number."""
    from app.services import office

    try:
        place = i18n.rtype(row["lang"], _registered(row["request_type"]))["office"]
    except KeyError:
        place = row["office"]
    department = view([dict(row)])[0]["department_name"]
    place = _plain(place)
    return f"{place} ({department})" if place else department, config.OFFICE_HELPLINE.strip() or office.public_phone(config.PUBLIC_SUPPORT_PHONE)


def contact_text(row: dict) -> str:
    place, phone = contact(row)
    return " ".join([i18n.ui(row["lang"], "can_apply_office", office=place), *([i18n.ui(row["lang"], "call_office", h=phone)] if phone else [])])


def needed_docs(row: dict, lang: str = "en-IN") -> list[str]:
    """What to bring when applying again: the documents the officer ticked as missing, else the service's whole checklist.
    Nothing for a duplicate, and nothing guessed for someone who is not eligible."""
    from app.services import profiles

    rtype = _registered(row["request_type"])
    if row["reason"] == "duplicate":
        return []
    docs = profiles.local_docs(lang, rtype, row["missing_docs"]) if row["missing_docs"] else [] if row["reason"] == "not_eligible" else profiles.documents(lang, rtype)
    return [_plain(d) for d in docs]


def form_link(rtype: str) -> str:
    """The page where this form is filled, or "" when the app's public address is not set."""
    key = _registered(rtype)
    service = (config.REQUEST_TYPES.get(key) or {}).get("service") or key
    if service in config.offered() and not service.startswith("tpl_"):
        page = f"/services/{service}"
    else:
        page = f"/forms/{key.removeprefix('tpl_')}" if key in config.REQUEST_TYPES else "/services"
    return config.APP_URL + page if config.APP_URL else ""


def _created(row: dict) -> float:
    at = datetime.fromisoformat(row["created_at"])
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def checks(row: dict, others: list[dict]) -> list[dict]:
    """What an officer verifies before accepting a request: [{ok, text}]."""
    f = row["fields"]
    rt = config.REQUEST_TYPES.get(_registered(row["request_type"])) or {"fields": []}
    blank = [d["label_en"] for d in rt["fields"] if str(f.get(d["key"]) or "").strip() in ("", "-") and d["key"] != "mobile"]
    out = [{"ok": bool(store.mobile10(row["mobile"])), "text": "Mobile number is valid" if store.mobile10(row["mobile"]) else "No valid mobile number: the citizen cannot be reached"},
           {"ok": not blank, "text": f"Not answered: {', '.join(blank)}" if blank else "Every question is answered"}]
    if "description" in {d["key"] for d in rt["fields"]}:
        clear = len(str(f.get("description") or "").split()) >= 3
        out.append({"ok": clear, "text": "The problem is described" if clear else "The problem is too short to act on: call the citizen"})
    if row.get("eligibility"):
        ok = row["eligibility"].get("result") != "override"
        out.append({"ok": ok, "text": "Answers match the eligibility rules" if ok else "Applied although an answer does not match the rules"})
    if row.get("citizen_fixed") == "no":
        out.append({"ok": False, "text": "The citizen says the problem is not fixed: look at it again"})
    same = [o["ref"] for o in others if o["id"] != row["id"] and row["mobile"] and o["mobile"] == row["mobile"]
            and (o["request_type"], o["department"]) == (row["request_type"], row["department"]) and o["status"] not in DONE]
    out.append({"ok": not same, "text": f"Same number has an open request of this kind: {', '.join(same)}" if same else "No other open request of this kind"})
    return out


def view(rows: list[dict]) -> list[dict]:
    """Rows for the admin: title, department, due date, overdue and the checks."""
    deps, titles, now = departments(), store.template_titles(), time.time()
    by_key = {d["key"]: d for d in deps}
    for r in rows:
        r["title"] = title(r["request_type"], titles)
        d = by_key.get(r["department"]) or route(r["request_type"], r["fields"], deps)
        r["department"], r["department_name"] = d["key"], d["name"]
        r["due_at"] = r["due_at"] or _created(r) + d["days"] * DAY
        r["overdue"] = r["status"] not in DONE and r["due_at"] < now
    for r in rows:  # after every row has its department: a duplicate is the same kind of request to the same department
        r["checks"] = checks(r, rows)
    return rows


def update(key: str, by: str, department: str | None = None, assignee: str | None = None, priority: str | None = None,
           due_at: float | None = None, note: str = "", office_ref: str | None = None) -> None:
    """Forward, assign, set priority or due date, or write an office note. Raises KeyError / ValueError."""
    row = store.get_submission(key)
    if not row:
        raise KeyError(key)
    cur = view([row])[0]
    deps = {d["key"]: d for d in departments()}
    change, log_ = {}, {}
    if department and department != cur["department"]:
        if department not in deps:
            raise ValueError("unknown department")
        change["department"], log_["department"] = department, deps[department]["name"]
    if assignee is not None and assignee.strip() != (cur["assignee"] or ""):
        change["assignee"] = log_["assignee"] = assignee.strip()[:80]
    if priority and priority != cur["priority"]:
        if priority not in PRIORITIES:
            raise ValueError(f"priority must be one of {', '.join(PRIORITIES)}")
        change["priority"] = log_["priority"] = priority
    if due_at and abs(due_at - cur["due_at"]) > 60:
        change["due_at"] = log_["due_at"] = due_at
    if office_ref is not None and office_ref.strip() != (cur.get("office_ref") or ""):
        # The number the receiving office or portal gave: the request is acknowledged, not just sent.
        change["office_ref"] = log_["office_ref"] = office_ref.strip()[:60]
    if note.strip():
        log_["note"] = note.strip()[:500]
    if change:
        store.set_case(key, **change)
    if log_:
        store.add_event(key, "forwarded" if "department" in change else "acknowledged" if change.keys() == {"office_ref"} else "updated", by, log_)
    if "department" in change and (to := deps[department]["mobile"]):
        # The officer gets the problem and the place, never the citizen's name or number.
        place = ", ".join(str(row["fields"][k]) for k in ("village", "mandal") if row["fields"].get(k))
        problem = row["fields"].get("description") or (row.get("letter") or {}).get("problem") or ""
        _send(to, f"{row['ref']}: {cur['title']}\n{place}\n{problem}".strip())


def set_status(key: str, status: str, note: str | None, by: str, reason: str | None = None, missing_docs: list[str] | None = None) -> bool:
    before = store.get_submission(key)
    if not store.set_status(key, status, note, reason, missing_docs):
        return False
    store.add_event(key, "status", by, {"status": status, "note": note or "", "reason": reason if status == "rejected" else None})
    row = store.get_submission(key)
    if row and store.mobile10(row["mobile"]):
        _send(row["mobile"], status_message(row))
        told = ("status", "reason", "status_note", "missing_docs")
        if status == "rejected" and before and [before[k] for k in told] != [row[k] for k in told]:  # saving the same decision twice is one call
            from app.services import case_calls

            case_calls.queue(key, "rejected")
    return True


def status_message(row: dict) -> str:
    lang = row["lang"] or i18n.DEFAULT
    try:
        name = i18n.rtype(lang, _registered(row["request_type"]))["title"]
    except KeyError:
        name = title(row["request_type"])
    lines = [i18n.ui(lang, "case_update", ref=row["ref"], title=name, status=i18n.ui(lang, f"case_{row['status']}"))]
    if row["status"] == "rejected" and row["reason"]:
        lines.append(i18n.ui(lang, f"reason_{row['reason']}"))
    lines += [row["status_note"]] if row["status_note"] else []
    if row["status"] == "rejected" and (docs := needed_docs(row, lang)):
        lines.append(i18n.ui(lang, "bring_docs", docs=", ".join(docs)))
    if row["status"] in ("received", "rejected"):
        lines.append(contact_text({**row, "lang": lang}))
    if row["status"] == "rejected" and row["reason"] != "duplicate" and (link := form_link(row["request_type"])):
        lines.append(i18n.ui(lang, "wa_form_link", title=name, link=link))
    if row["status"] in ("approved", "closed"):  # the office's answer is not the problem fixed: ask the citizen
        link = f" {config.APP_URL}/track?ref={row['ref']}" if config.APP_URL else ""
        lines.append(i18n.ui(lang, "case_fixed_ask", ref=row["ref"], link=link))
    return whatsapp.chat_message("\n\n".join(lines), lang=lang)


def _send(mobile: str, text: str) -> None:
    """WhatsApp in the background. Only Evolution sends free text; Meta needs approved templates."""
    if not evolution.enabled():
        return

    def go():
        try:
            evolution.send_text(mobile, text)
        except Exception as e:
            log.warning("case message failed: %s", type(e).__name__)

    threading.Thread(target=go, daemon=True).start()


def clean_ref(raw: str) -> str:
    """'ch 1a2b3c', '1A2B3C' and 'CH-1a2b3c' are the same reference."""
    x = re.sub(r"[^A-Z0-9]", "", raw.upper()).removeprefix("CH")
    return f"CH-{x[:6]}" if x else ""


def stages(row: dict) -> list[dict]:
    """Where the request really is. A letter is not a filed complaint, and an office closing it is not the citizen saying it
    is fixed, so each step is shown on its own: letter ready, sent to the office, acknowledged, office answered, citizen says."""
    acknowledged = bool(row.get("office_ref")) or row["status"] != "received" or bool(row.get("assignee"))
    return [{"key": "letter", "done": True}, {"key": "sent", "done": True},
            {"key": "acknowledged", "done": acknowledged, "ref": row.get("office_ref") or None},
            {"key": "office_done", "done": row["status"] in DONE},
            {"key": "citizen_fixed", "done": row.get("citizen_fixed") == "yes", "answer": row.get("citizen_fixed")}]


def citizen_says(row: dict, fixed: bool) -> None:
    """The citizen answers "is it fixed?" after the office has answered. A "no" is put in front of the office again."""
    store.set_citizen_fixed(row["id"], fixed)
    store.add_event(row["id"], "citizen", "citizen", {"fixed": fixed})


def public_status(row: dict) -> dict:
    """What a citizen sees with mobile + reference: progress only, no personal details and no officer notes."""
    r = view([row])[0]
    steps = [{"at": e["at"], "kind": e["kind"], "status": e["detail"].get("status"), "department": e["detail"].get("department")}
             for e in store.events(r["id"]) if e["kind"] in ("received", "status", "forwarded")]
    return {"ref": r["ref"], "title": r["title"], "office": r["office"], "submitted_at": r["created_at"], "status": r["status"], "note": r["status_note"],
            "updated_at": r["status_at"], "lang": r["lang"], "department": r["department_name"], "due_at": None if r["status"] in DONE else r["due_at"], "steps": steps,
            "office_ref": r.get("office_ref") or None, "stages": stages(r), "citizen_fixed": r.get("citizen_fixed"), "can_confirm": r["status"] in DONE}
