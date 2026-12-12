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
LATER_WORDS = re.compile(r"__later__|\b(later|afterwards|skip)\b|తర్వాత|ఆలస్యం|ఇంకా|बाद\s*में|के\s*बाद|பிறகு|ನಂತರ|പിന്നീട്|પછી|পরে|ପରେ|ਬਾਅਦ", re.I)

# Spoken lines for the gate. English is the fallback; Telugu gets full phrasing (most common kiosk).
PHRASES = {
    "en-IN": {
        "eligible": "Good news — you appear eligible for this.",
        "not_eligible": "You may not be eligible for this.",
        "cant_check": "I could not check the eligibility rules.",
        "ask_doc": "To finish verification, please show your {doc}: take a photo or upload it on the screen, or say later to skip.",
        "ask_any": "To finish verification, please show a photo ID: take a photo or upload it on the screen, or say later to skip.",
        "not_eligible_continue": "You can still continue if you want — say yes, or no to change your details.",
        "use_screen": "Please use the screen in front of you to take a photo of your {doc}, or say later.",
    },
    "te-IN": {
        "eligible": "మీరు ఇందుకు అర్హులుగా అనిపిస్తోంది.",
        "not_eligible": "మీరు ఇందుకు అర్హులు కాకపోవచ్చు.",
        "cant_check": "అర్హత నియమాలు తనిఖీ చేయలేకపోయాను.",
        "ask_doc": "ధృవీకరణ పూర్తి కోసం మీ {doc} చూపించండి: స్క్రీన్ మీద ఫోటో తీయండి లేదా అప్‌లోడ్ చేయండి. తర్వాత చేస్తానంటే 'తర్వాత' అనండి.",
        "ask_any": "ధృవీకరణ పూర్తి కోసం ఏదైనా గుర్తింపు కార్డు చూపించండి: స్క్రీన్ మీద ఫోటో తీయండి లేదా అప్‌లోడ్ చేయండి. తర్వాత అనండి.",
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
    reason_en: str = ""
    reason_local: str = ""  # in the citizen's language, short
    required_doc: str = "any"  # aadhaar | voter | pan | any


class DocExtract(BaseModel):
    doc_type: str = "other"  # aadhaar | voter | pan | other
    name: str = ""
    dob: str = ""  # as printed, e.g. 15/06/1965
    id_last4: str = ""
    readable: bool = False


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

def eligibility(c) -> dict:
    """Advisory: does the citizen appear eligible, and which proof document should be verified?"""
    from app.services import i18n

    rt = i18n.rtype(c.lang, c.request_type) if c.request_type else {}
    details = {k: v for k, v in c.fields.items() if k not in ("mobile",)}
    e = _json_call([{"text": (
        "A rural citizen applied for an Indian government service. Decide whether they APPEAR eligible from the "
        "collected details, and which identity proof this service needs.\n"
        f"Service: {rt.get('title', '')} (office: {rt.get('office', '')}).\n"
        f"Documents the office asks for: {', '.join(rt.get('documents', []) or ['none listed'])}.\n"
        f"Collected details: {json.dumps(details, ensure_ascii=False)}.\n"
        "eligible: true/false/null (null when the details are not enough to tell). reason_en: at most 2 short sentences, "
        "plain words. reason_local: the same reason in the language of the details (same script). "
        "required_doc: the single best document to verify the person's identity from the list above — "
        "'aadhaar', 'voter' or 'pan'; 'any' if none of those apply. Common sense: pensions/welfare need age or "
        "category proof (aadhaar/voter), tax or money matters often need pan."
    )}], Eligibility, timeout=30)
    if e is None:  # mock mode or the model failed: unknown eligibility, any photo ID
        return {"eligible": None, "reason": "", "required_doc": "any", "checked_at": time.time()}
    return {"eligible": e.eligible, "reason": (e.reason_local or e.reason_en).strip(),
            "required_doc": e.required_doc if e.required_doc in DOCS else "any", "checked_at": time.time()}


def gate(c) -> dict:
    """Run the eligibility check and build what the planner needs for the verification ask."""
    c.verification = {**c.verification, **eligibility(c), "stage": "asked"}
    return ask_reply(c)


def ask_reply(c) -> str:
    v = c.verification
    doc = _doc_display(v.get("required_doc", "any"))
    reason = f" {v.get('reason', '')}".rstrip(".").strip()
    if v.get("eligible") is False:
        line = _p(c, "not_eligible") + (f" {v.get('reason', '')}" if v.get("reason") else "")
        return f"{line} {_p(c, 'not_eligible_continue')}"
    head = _p(c, "eligible") if v.get("eligible") else _p(c, "cant_check")
    ask = _p(c, "ask_doc", doc=doc) if v.get("required_doc", "any") != "any" else _p(c, "ask_any")
    return f"{head}{reason and ' ' + reason}. {ask}"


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
    """Verify an ID photo against the collected details. The model only extracts; the matching is code."""
    try:
        small = _shrink(image)
    except Exception:
        return {"verdict": "fail", "doc_type": "other", "name": "", "name_match": None, "dob": "", "age": None,
                "age_match": None, "id_last4": "", "reason": "The image could not be read. Try another photo.", "at": time.time()}
    x = _json_call([{"text": (
        "Read this identity document photo from India (Aadhaar card, voter ID, PAN card, or another photo ID). "
        "doc_type: aadhaar | voter | pan | other. name: the person's name as printed (transliterate to Latin letters "
        "if the card prints a local script). dob: the date of birth as printed (day/month/year). id_last4: ONLY the "
        "last 4 characters of the ID number. readable: false when the photo is too blurry or dark to read the name."
    )}, {"inlineData": {"mimeType": "image/jpeg", "data": _b64(small)}}], DocExtract, timeout=60)
    if x is None:  # mock mode or model failure: unverifiable, never blocks
        return {"verdict": "concern", "doc_type": "unknown", "name": c.fields.get("applicant_name", ""), "name_match": None,
                "dob": c.fields.get("date_of_birth", ""), "age": None, "age_match": None, "id_last4": "",
                "reason": "The document could not be read automatically. The office will check it.", "at": time.time()}
    return _verdict_from(x.model_dump(), c)


def _verdict_from(x: dict, c) -> dict:
    """Cross-check one extraction against the conv's confirmed fields. Deterministic, no model."""
    stated_name = c.fields.get("applicant_name") or ""
    stated_age = c.fields.get("age")
    stated_dob = c.fields.get("date_of_birth")
    doc_age = _age_from_dob(x.get("dob", ""))
    if stated_dob and doc_age is None and _norm_date(x.get("dob", "")) == _norm_date(stated_dob):
        doc_age = _age_from_dob(stated_dob)  # the card prints a form the parser missed, but it matches
    name_match = _name_match(stated_name, x.get("name", ""))
    age_match = _compare_age(stated_age, doc_age)
    concerns = []
    if not x.get("readable", False):
        concerns.append("The photo is not clear enough to read.")
    if name_match is False:
        concerns.append(f"The name on the card ({x.get('name', '')}) does not match the name given ({stated_name}).")
    if age_match is False:
        concerns.append(f"The age on the card ({doc_age}) does not match the age given ({stated_age}).")
    verdict = "pass" if not concerns else ("fail" if not x.get("readable", False) or (name_match is False and age_match is False) else "concern")
    return {"verdict": verdict, "doc_type": x.get("doc_type", "other"), "name": x.get("name", ""), "name_match": name_match,
            "dob": x.get("dob", ""), "age": doc_age, "age_match": age_match, "id_last4": x.get("id_last4", ""),
            "reason": " ".join(concerns), "at": time.time()}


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


def safe_view(v: dict) -> dict:
    """What the API sends out: no full ID numbers, nothing raw."""
    out = {k: v.get(k) for k in ("stage", "eligible", "reason", "required_doc", "checked_at")}
    if v.get("doc"):
        out["doc"] = {k: v["doc"].get(k) for k in ("verdict", "doc_type", "name", "dob", "age", "name_match", "age_match", "id_last4", "reason", "at")}
    return out


def later(c) -> dict:
    """'I'll do it later': the check is skipped, the conversation continues as before."""
    c.verification = {**c.verification, "stage": "skipped", "at": time.time()}
    return safe_view(c.verification)


def is_later(text: str) -> bool:
    return bool(LATER_WORDS.search(text or ""))
