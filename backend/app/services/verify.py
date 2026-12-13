"""Identity verification: is the citizen eligible, and does their ID document match the details?

Two checks, both advisory (the office makes the final decision):
1. eligibility — given the request type's rules and the collected details, an LLM says whether the
   person appears eligible and WHICH proof document (aadhaar/voter/pan) this problem needs.
2. document  — a photo of that document (camera or upload) is read by Gemini vision; the extraction
   is cross-checked IN CODE (name similarity, age within +-2 years) so the verdict is deterministic.
   Only the verdict, name, date of birth, age and the last 4 digits are kept; the image is never stored.
"Later" always skips the check — the flow never blocks on verification.
"""
import io
import json
import logging
import re
import time
from difflib import SequenceMatcher
from urllib.parse import quote

from pydantic import BaseModel

from app import config

log = logging.getLogger("cheppu.verify")

DOCS = {"aadhaar": "Aadhaar card", "voter": "voter ID card", "pan": "PAN card", "any": "photo ID"}
LATER_WORDS = re.compile(r"__later__|\b(later|afterwards|skip)\b|తర్వాత|ఆలస్యం|ఇంకా|बाद\s*में|के\s*बाद|பிறகு|ನಂತರ|പിನ്നീട്|પછી|পরে|ପରେ|ਬਾਅਦ", re.I)

# Minimum age per service, checked DETERMINISTICALLY from the ID document's date of birth
# (pensions in Telangana start at 57; voting needs 18; other services have no age bar here).
AGE_MIN_PATTERNS = [("pension", 57), ("పెన్షన్", 57), ("cheyutha", 57), ("aasara", 57), ("voter", 18)]


def min_age_for(request_type: str, title: str = "") -> int | None:
    blob = f"{request_type or ''} {title or ''}".lower()
    for needle, age in AGE_MIN_PATTERNS:
        if needle in blob:
            return age
    return None

# Spoken lines for the gate. English is the fallback; Telugu gets full phrasing (most common kiosk).
PHRASES = {
    "en-IN": {
        "eligible": "Good news — you appear eligible for this.",
        "not_eligible": "You may not be eligible for this.",
        "skipped": "The document check is skipped; you can still complete the form — the office will confirm.",
        "age_bar": "This service needs {age}+ years of age.",
        "verify_intro": "Now let's verify your identity.",
        "ask_doc": "The verification screen is open: take a photo of your {doc}, or upload it. You can also say later to skip it.",
        "ask_any": "The verification screen is open: take a photo of a photo ID, or upload it. You can also say later to skip it.",
        "not_eligible_continue": "You can still continue if you want — say yes, or no to change your details.",
        "use_screen": "Please use the screen in front of you to take a photo of your {doc}, or say later.",
    },
    "te-IN": {
        "eligible": "మీరు ఇందుకు అర్హులుగా అనిపిస్తోంది.",
        "not_eligible": "మీరు ఇందుకు అర్హులు కాకపోవచ్చు.",
        "skipped": "పత్ర తనిఖీ వదిలేస్తున్నాను; మీరు ఫారం పూర్తి చేయవచ్చు — కార్యాలయం ధృవీకరిస్తుంది.",
        "age_bar": "ఈ సేవకు {age} ఏళ్లు పైబడి వయస్సు అవసరం.",
        "verify_intro": "ఇప్పుడు మీ గుర్తింపు ధృవీకరిద్దాం.",
        "ask_doc": "ధృవీకరణ స్క్రీన్ తెరిచి ఉంది: మీ {doc} ఫోటో తీయండి లేదా అప్‌లోడ్ చేయండి. వదిలేయాలంటే 'తర్వాత' అనండి.",
        "ask_any": "ధృవీకరణ స్క్రీన్ తెరిచి ఉంది: ఏదైనా గుర్తింపు కార్డు ఫోటో తీయండి లేదా అప్‌లోడ్ చేయండి. వదిలేయాలంటే 'తర్వాత' అనండి.",
        "not_eligible_continue": "కానీ మీరు కోరుకుంటే కొనసాగవచ్చు — అవును అనండి, లేదా వివరాలు మార్చడానికి కాదు అనండి.",
        "use_screen": "మీ {doc} ఫోటో తీయడానికి ముందు స్క్రీన్ వాడండి, లేదా 'తర్వాత' అనండి.",
    },
}


def _p(c, key, **kw) -> str:
    pack = PHRASES.get(c.lang, PHRASES["en-IN"])
    return pack[key].format(**kw)


def _doc_display(doc: str) -> str:
    return DOCS.get(doc, doc or DOCS["any"])


def later_label(c) -> str:
    """The 'I'll do it later' button label (i18n.json has no such key; English is the fallback)."""
    return {"te-IN": "తర్వాత చేస్తా"}.get(c.lang, "I'll do it later")


class Eligibility(BaseModel):
    eligible: bool | None = None
    criteria_en: str = ""  # the rules the AI states for this service (age bar, category, residence)
    reason_local: str = ""  # short, in the citizen's language
    required_doc: str = "any"  # aadhaar | voter | pan | any
    min_age: int | None = None  # the AI's minimum age for this service


class DocCheck(BaseModel):
    """The AI's decision on the captured document, verified against THIS problem and its criteria."""
    doc_type: str = "other"  # aadhaar | voter | pan | other
    name: str = ""
    dob: str = ""  # as printed, e.g. 15/06/1965
    id_last4: str = ""
    readable: bool = False
    name_matches: bool | None = None
    age_eligible: bool | None = None
    verdict: str = "concern"  # pass | concern | fail — the AI decides
    reason_en: str = ""
    reason_local: str = ""


def _json_call(parts: list[dict], schema: type[BaseModel], timeout: float) -> BaseModel | None:
    """One structured Gemini call; None when the model is unavailable or the answer is unusable."""
    if not config.USE_LLM:
        return None
    from app.services.llm import gemini_generate

    hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    parts = [{**parts[0], "text": parts[0].get("text", "") + f"\n\nReply with ONLY one JSON object matching this JSON schema, no prose:\n{hint}"}] + parts[1:]
    try:
        out = gemini_generate(config.GEMINI_DRAFT_MODELS, {"contents": [{"role": "user", "parts": parts}],
                                                           "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1}}, timeout=timeout)
        text = "".join(p.get("text", "") for p in out if not p.get("thought"))
        m = re.search(r"\{", text)
        obj = json.JSONDecoder().raw_decode(text[m.start():])[0] if m else json.loads(text)
        return schema.model_validate(obj)
    except Exception as e:
        log.warning("verification call failed: %s", e)
        return None


# ---- eligibility ------------------------------------------------------------

def _official(c) -> dict | None:
    """Services with official rules (eligibility.json) were already checked by the questions before the form. Those rules
    decide, with no model: it is instant, and the age bar is the right one (18 for a widow's pension, 57 for old age)."""
    from app.services import eligibility as rules

    r = rules.rules(getattr(c, "request_type", None))
    if not r:
        return None
    service, answers = rules.service_of(c.request_type), (getattr(c, "eligibility", None) or {}).get("answers", {})
    age = next((q for q in r["questions"] if q["key"] == "age"), None)
    reason = rules.failed(service, answers, c.lang)
    sure = not rules.pending(service, answers) and rules.UNSURE not in answers.values()
    bar = rules._min(age, answers, service) if age else None
    return {"eligible": False if reason else True if sure else None, "reason": reason or "", "criteria": rules.about(service, c.lang),
            "required_doc": "aadhaar", "min_age": int(bar) if bar else None, "checked_at": time.time()}


def _age_bar(c, title: str = "") -> int | None:
    if official := _official(c):
        return official["min_age"]
    return (getattr(c, "verification", None) or {}).get("min_age") or min_age_for(getattr(c, "request_type", "") or "", title)

def _ask_model(prompt: str) -> Eligibility | None:
    """The person waits for this answer in the middle of the form, so it uses the quick text models, which back each other up."""
    if not config.USE_LLM:
        return None
    from app.services import llm

    try:
        return llm.json_call("You check who can get an Indian government service. Never invent facts about the citizen.", prompt, Eligibility, max_tokens=500)
    except Exception as e:
        log.warning("eligibility check failed: %s", e)
        return None


def eligibility(c) -> dict:
    """Advisory: does the citizen appear eligible, and which proof document should be verified?
    The age bar is checked in code first (stated age/DOB when the form collects it); the model
    judges the rest. When the answer is 'not eligible', the document step is skipped entirely."""
    from app.services import i18n

    if official := _official(c):
        return official
    rt = {}
    if c.request_type:
        try:
            rt = i18n.rtype(c.lang, c.request_type)
        except KeyError:
            rt = {}
    min_age = min_age_for(c.request_type or "", rt.get("title", ""))
    if min_age:  # a stated age or date of birth below the bar is a hard no, no model needed
        stated = _age_from_dob(c.fields.get("date_of_birth", "")) or _int_or_none(c.fields.get("age"))
        if stated is not None and stated < min_age:
            return {"eligible": False, "reason": f"This service needs {min_age}+ years; the age given is {stated}.",
                    "required_doc": "any", "min_age": min_age, "checked_at": time.time()}
    details = {k: v for k, v in c.fields.items() if k not in ("mobile",)}
    e = _ask_model(
        "You know Indian government services (Telangana and neighbouring states especially). A rural citizen "
        "applied for one. State the eligibility criteria for THIS service yourself — age bar, category, residence, "
        "documents — then decide from the collected details.\n"
        f"Service: {rt.get('title', '')} (office: {rt.get('office', '')}).\n"
        f"Documents the office asks for: {', '.join(rt.get('documents', []) or ['none listed'])}.\n"
        f"Collected details: {json.dumps(details, ensure_ascii=False)}.\n"
        "criteria_en: the eligibility rules in 1-2 short sentences (include the minimum age when the service has one). "
        "min_age: the minimum age in whole years for this service, null when there is none. "
        "eligible: true/false/null (null when the details are not enough to tell). reason_local: the eligibility "
        "decision for the citizen in 1-2 short sentences, in the language of the details (same script). "
        "required_doc: the single best document to verify the person's identity from the list above — "
        "'aadhaar', 'voter' or 'pan'; 'any' if none of those apply.")
    if e is None:  # mock mode or the model failed: unknown eligibility, any photo ID
        return {"eligible": None, "reason": "", "criteria": "", "required_doc": "any", "min_age": min_age, "checked_at": time.time()}
    model_min = e.min_age if e.min_age and e.min_age > 0 else None
    return {"eligible": e.eligible, "reason": (e.reason_local or e.criteria_en).strip(),
            "criteria": e.criteria_en.strip(),
            "required_doc": e.required_doc if e.required_doc in DOCS else "any",
            "min_age": model_min or min_age,  # the AI's bar; the local table is only the fallback
            "checked_at": time.time()}


def gate(c) -> dict:
    """Run the eligibility check and build what the planner needs for the verification ask.
    Not eligible: the document step is skipped (stage 'done') — the result is only shown."""
    c.verification = {**c.verification, **eligibility(c)}
    c.verification["stage"] = "done" if c.verification.get("eligible") is False else "asked"
    return ask_reply(c)


def ask_reply(c) -> str:
    v = c.verification
    doc = _doc_display(v.get("required_doc", "any"))
    if v.get("eligible") is False:  # shown, and the document step is skipped
        line = _p(c, "not_eligible") + (f" {v.get('reason', '')}" if v.get("reason") else "")
        return f"{line} {_p(c, 'skipped')}"
    # Unknown eligibility is normal at this point (the document settles it): a neutral intro, never 'failed'.
    head = _p(c, "eligible") if v.get("eligible") else _p(c, "verify_intro")
    if v.get("min_age"):
        head += f" {_p(c, 'age_bar', age=v['min_age'])}"
    ask = _p(c, "ask_doc", doc=doc) if v.get("required_doc", "any") != "any" else _p(c, "ask_any")
    return f"{head} {ask}"


def _int_or_none(s) -> int | None:
    m = re.search(r"\d+", str(s or ""))
    return int(m.group()) if m else None


# ---- document verification ---------------------------------------------------

def _norm_name(s: str) -> str:
    return re.sub(r"[\s\-–—.]+", "", (s or "").strip().lower())


def _name_match(stated: str, extracted: str) -> bool | None:
    """True/False when both sides are known; None when either name is missing."""
    a, b = _norm_name(stated), _norm_name(extracted)
    if not a or not b:
        return None
    if a == b or a in b or b in a:  # a printed initial or short form still counts
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.75


def _age_from_dob(dob: str) -> int | None:
    from datetime import date, datetime

    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            d = datetime.strptime((dob or "").strip(), fmt).date()
            today = date.today()
            return today.year - d.year - ((today.month, today.day) < (d.month, d.day))
        except (ValueError, TypeError):
            continue
    return None


def _shrink(image: bytes) -> bytes:
    """Downscale for the vision call: faster and cheaper, never stored."""
    from PIL import Image

    img = Image.open(io.BytesIO(image)).convert("RGB")
    img.thumbnail((1024, 1024))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=80)
    return out.getvalue()


def _b64(image: bytes) -> str:
    import base64

    return base64.b64encode(image).decode()


def check_document(c, image: bytes) -> dict:
    """The AI verifies the captured ID against THIS application: it reads the document, compares
    it with the collected details and the eligibility criteria, and decides the verdict. The
    deterministic checks only guard it (a readable age below the AI's bar can never pass)."""
    try:
        small = _shrink(image)
    except Exception:
        return {"verdict": "fail", "doc_type": "other", "name": "", "name_match": None, "dob": "", "age": None,
                "age_match": None, "age_ok": None, "min_age": None, "id_last4": "",
                "reason": "The image could not be read. Try another photo.", "at": time.time()}
    from app.services import i18n

    rt = {}
    if c.request_type:
        try:
            rt = i18n.rtype(c.lang, c.request_type)
        except KeyError:
            rt = {}
    crit = c.verification.get("criteria") or ""
    min_age = _age_bar(c, rt.get("title", ""))
    stated = {k: c.fields.get(k) for k in ("applicant_name", "age", "date_of_birth") if c.fields.get(k)}
    x = _json_call([{"text": (
        f"Verify this citizen's identity document for their government application.\n"
        f"Service applied for: {rt.get('title', '')} (office: {rt.get('office', '')}).\n"
        f"Eligibility criteria for this service: {crit or 'the standard criteria for this kind of service'}.\n"
        f"Minimum age: {min_age if min_age else 'none stated'}.\n"
        f"The citizen gave these details: {json.dumps(stated, ensure_ascii=False)}.\n"
        "Read the identity document in the photo (Aadhaar, voter ID, PAN or another photo ID).\n"
        "doc_type: aadhaar | voter | pan | other. name: as printed (transliterate to Latin letters if the card prints "
        "a local script). dob: the date of birth as printed. id_last4: ONLY the last 4 characters of the ID number. "
        "readable: false when the photo is too blurry or dark to read the name.\n"
        "name_matches: does the printed name belong to the same person as the name given (allow initials, "
        "spouse-name forms and transliteration)? age_eligible: does the date of birth on the card satisfy the "
        "minimum age for this service? null when the card shows no date of birth.\n"
        "verdict: your decision — 'pass' when the document is readable, the person matches and the criteria are "
        "met; 'fail' when the age bar is clearly not met or the person clearly differs; 'concern' when unsure.\n"
        "reason_en: one short sentence. reason_local: the same verdict sentence in the language of the details."
    )}, {"inlineData": {"mimeType": "image/jpeg", "data": _b64(small)}}], DocCheck, timeout=60)
    if x is None:  # model unavailable (mock mode or failure): the deterministic fallback decides
        return _verdict_from({"doc_type": "other", "name": "", "dob": "", "id_last4": "", "readable": False}, c)

    out = {"verdict": x.verdict if x.verdict in ("pass", "concern", "fail") else "concern",
           "doc_type": x.doc_type if x.doc_type in ("aadhaar", "voter", "pan", "other") else "other",
           "name": x.name, "name_match": x.name_matches, "dob": x.dob, "id_last4": x.id_last4,
           "reason": (x.reason_local or x.reason_en).strip(), "min_age": min_age, "at": time.time()}
    out["age"] = _age_from_dob(x.dob)
    out["age_match"] = _compare_age(c.fields.get("age"), out["age"])
    out["age_ok"] = x.age_eligible if x.age_eligible is not None else (None if (min_age is None or out["age"] is None) else out["age"] >= min_age)
    # Safety net, never an upgrade: a readable date of birth below the age bar cannot pass.
    if min_age and out["age"] is not None and out["age"] < min_age:
        out["verdict"] = "fail"
        bar = f"The date of birth on the card makes the age {out['age']}; this service needs {min_age}+ years."
        out["reason"] = f"{out['reason']} {bar}".strip()
    return out


def _verdict_from(x: dict, c) -> dict:
    """Cross-check one extraction against the conv's confirmed fields. Deterministic, no model.
    The age bar comes from the DOCUMENT's date of birth — below the minimum is a hard fail."""
    from app.services import i18n

    stated_name = c.fields.get("applicant_name") or ""
    stated_age = c.fields.get("age")
    stated_dob = c.fields.get("date_of_birth")
    doc_age = _age_from_dob(x.get("dob", ""))
    if stated_dob and doc_age is None and _norm_date(x.get("dob", "")) == _norm_date(stated_dob):
        doc_age = _age_from_dob(stated_dob)  # the card prints a form the parser missed, but it matches
    title = ""
    if getattr(c, "request_type", None):
        from app.services import i18n

        try:
            title = i18n.rtype(c.lang, c.request_type).get("title", "")
        except KeyError:
            title = ""
    min_age = _age_bar(c, title)
    age_ok = None if (min_age is None or doc_age is None) else doc_age >= min_age
    name_match = _name_match(stated_name, x.get("name", ""))
    age_match = _compare_age(stated_age, doc_age)
    concerns = []
    if not x.get("readable", False):
        concerns.append("The photo is not clear enough to read.")
    if name_match is False:
        concerns.append(f"The name on the card ({x.get('name', '')}) does not match the name given ({stated_name}).")
    if age_match is False:
        concerns.append(f"The age on the card ({doc_age}) does not match the age given ({stated_age}).")
    if age_ok is False:
        concerns.append(f"The date of birth on the card makes the age {doc_age}; this service needs {min_age}+ years.")
    verdict = "pass" if not concerns else ("fail" if not x.get("readable", False) or (name_match is False and age_match is False) or age_ok is False else "concern")
    return {"verdict": verdict, "doc_type": x.get("doc_type", "other"), "name": x.get("name", ""), "name_match": name_match,
            "dob": x.get("dob", ""), "age": doc_age, "age_match": age_match, "age_ok": age_ok, "min_age": min_age,
            "id_last4": x.get("id_last4", ""), "reason": " ".join(concerns), "at": time.time()}


def _norm_date(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _compare_age(stated: str | None, doc_age: int | None) -> bool | None:
    if not stated or doc_age is None:
        return None
    try:
        s = int(re.sub(r"\D", "", str(stated)))
    except ValueError:
        return None
    return abs(s - doc_age) <= 2  # rounding and approximate ages: two years of slack


def prefill(c) -> None:
    """The age and date of birth read from an accepted card, offered for questions still open: a number is confirmed by voice,
    and the final summary reads everything back."""
    doc = c.verification.get("doc") or {}
    if doc.get("verdict") not in ("pass", "concern") or doc.get("name_match") is False:
        return
    keys = {f["key"] for f in c.field_defs()}
    for key, value in (("age", doc.get("age")), ("date_of_birth", doc.get("dob"))):
        if key in keys and key not in c.fields and value:
            c.candidates[key] = str(value)


def safe_view(v: dict) -> dict:
    """What the API sends out: no full ID numbers, nothing raw."""
    out = {k: v.get(k) for k in ("stage", "eligible", "reason", "criteria", "required_doc", "min_age", "checked_at")}
    if v.get("doc"):
        out["doc"] = {k: v["doc"].get(k) for k in ("verdict", "doc_type", "name", "dob", "age", "name_match", "age_match", "age_ok", "min_age", "id_last4", "reason", "at")}
    return out


def later(c) -> dict:
    """'I'll do it later': the check is skipped, the conversation continues as before."""
    c.verification = {**c.verification, "stage": "skipped", "at": time.time()}
    return safe_view(c.verification)


def is_later(text: str) -> bool:
    return bool(LATER_WORDS.search(text or ""))
