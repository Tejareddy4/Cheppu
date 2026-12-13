"""Extractor agent: pull field values from what the user said.

mode "all": from the first free description (any field may be present).
mode "field": answer to the question about conv.current_field.
"""
import logging
import re
import difflib

from pydantic import BaseModel

from app import config
from app.config import REQUEST_TYPES, field_def
from app.graph.state import Conv, TurnState
from app.services import eligibility, i18n, llm, village_match

log = logging.getLogger("cheppu.extractor")

_SPLIT = re.compile(r"[\s,.!?;:]+")
_CORRECTION = {"కాదు", "కాదండి", "సారీ", "sorry", "no", "నో", "అంటే", "నహీ", "nahi", "కాదుకాదు"}
_FILLER_PHRASES = [
    "my name is", "name is", "నా పేరు", "మా అమ్మ పేరు", "మా నాన్న పేరు", "ఆమె పేరు", "ఆయన పేరు", "వారి పేరు",
    "వాళ్ళ పేరు", "వాళ్ల పేరు", "మా ఊరు", "మా గ్రామం", "మా మండలం", "మా జిల్లా", "ఊరు పేరు", "మండలం పేరు",
    "జిల్లా పేరు", "పేరు", "మాది", "నేను", "మేము",
]
_FILLER_TOKENS = {"అండి", "అండీ", "అని", "గారు", "ది", "ఉంది", "అవుతుంది", "సార్", "sir", "madam", "మేడం", "ji", "జీ"}
_QTY = r"(?:ఒక|ఒకటి|రెండు|మూడు|నాలుగు|ఐదు|అయిదు|ఆరు|ఏడు|ఎనిమిది|తొమ్మిది|పది|పన్నెండు|గత|కొన్ని|చాలా|\d+)"
_SINCE = re.compile(
    rf"((?:since\s+|for\s+|from\s+(?:last\s+)?)(?:\w+\s+)?(?:months?|years?|weeks?|days?)|(?:{_QTY}\s+)?\S*(?:నెల|సంవత్సర|ఏళ్|ఏండ్|రోజు|వారా|వారం|month|year|week|day)\S*\s+(?:నుంచి|నుండి|నుంచీ|సంది|సందీ|నుంచే))",
    re.I,
)
_RELATIONS = {
    "అమ్మ": "తల్లి", "అమ్మకు": "తల్లి", "అమ్మకి": "తల్లి", "తల్లి": "తల్లి", "తల్లికి": "తల్లి",
    "నాన్న": "తండ్రి", "నాన్నకు": "తండ్రి", "నాన్నకి": "తండ్రి", "తండ్రికి": "తండ్రి",
    "భార్య": "భార్య", "భార్యకు": "భార్య", "భర్త": "భర్త", "భర్తకు": "భర్త",
    "అత్త": "అత్తగారు", "అత్తకు": "అత్తగారు", "అత్తమ్మకు": "అత్తగారు", "మామ": "మామగారు", "మామకు": "మామగారు",
    "తాత": "తాతగారు", "తాతకు": "తాతగారు", "నానమ్మ": "నానమ్మ", "నానమ్మకు": "నానమ్మ", "అమ్మమ్మ": "అమ్మమ్మ",
    "అమ్మమ్మకు": "అమ్మమ్మ", "అవ్వ": "అవ్వ", "అవ్వకు": "అవ్వ",
}
_LIGHT_WORDS = ("లైట్", "light", "దీప", "బత్తి", "batti", "స్తంభం", "बत्ती", "लाइट", "बिजली का खंभा", "விளக்கு", "ದೀಪ", "വിളക്ക", "দীপ", "বাতি", "ਬੱਤੀ", "ଆଲୋକ", "લાઇટ", "दिवा")
# Sewage, drains, potholes and garbage are not a drinking-water problem, even when the citizen says "dirty water".
_OTHER_CIVIC_WORDS = ("sewage", "sewer", "drain", "manhole", "gutter", "pothole", "garbage", "dump", "mosquito",
                      "మురుగు", "మ్యాన్‌హోల్", "మ్యాన్ హోల్", "మాన్‌హోల్", "డ్రైనేజ్", "డ్రైనేజీ", "కాలువ", "గుంత", "చెత్త", "దోమ",
                      "सीवर", "मैनहोल", "नाली", "गटर", "गड्ढा", "कचरा", "मच्छर")


def issue_kind(text: str) -> str | None:
    """light, water, or None for other civic problems (the letter then says just "problem", never the wrong one)."""
    low = (text or "").lower()
    if any(w in low for w in _LIGHT_WORDS):
        return "light"
    if any(w in low for w in _OTHER_CIVIC_WORDS):
        return None
    return "water"


_VILLAGE_PAT = re.compile(r"(?:మా\s+)?(?:ఊరు|గ్రామం)\s+(\S+)|(\S+)\s+(?:గ్రామంలో|ఊరిలో|ఊర్లో|ఊళ్ళో|గ్రామం)")
_VILLAGE_EN = re.compile(r"\b(?:in|from) ([A-Z][a-z]{3,})")  # taken only when it is a village we know
_NOTHING_MORE = {"ఏమీ లేదు", "లేదు", "అంతే", "ఏం లేదు", "ఏమి లేదు", "no", "nothing", "అంతే అండి", "లేదండి"}


def latest_value(text: str) -> str:
    """Self-correction: 'రాము కాదు సోము' -> 'సోము'."""
    toks = [t for t in _SPLIT.split(text) if t]
    idx = max((i for i, t in enumerate(toks) if t.lower() in _CORRECTION), default=None)
    if idx is not None and idx < len(toks) - 1:
        toks = toks[idx + 1 :]
    elif idx is not None:
        toks = toks[:idx]
    return " ".join(toks)


def clean_value(text: str) -> str:
    s = " " + latest_value(text) + " "
    for p in ("my name is", "our village is", "her name is", "his name is", "her", "his", "मेरा नाम", "गाँव", "మండలం", "జిల్లా", "మండలము"):
        s = re.sub(rf"(?i)(^|\s){re.escape(p)}(\s|$)", " ", s)
    for p in _FILLER_PHRASES:
        s = re.sub(rf"(?i)(^|\s){re.escape(p)}(\s|$)", " ", s)
    toks = [t for t in s.split() if t.lower() not in _FILLER_TOKENS]
    return " ".join(toks).strip()


def _place(kind: str, raw: str, out: dict, lang: str = "te-IN") -> str:
    row = village_match.match(kind, raw, lang)
    if not row:
        return raw
    out.setdefault("matched", {})[kind] = True
    col = kind if lang == "te-IN" else f"{kind}_en"
    if kind == "village":  # a known village also tells us mandal and district (still read back)
        out["implied"] = {k: row[k if lang == "te-IN" else f"{k}_en"] for k in ("mandal", "district")}
    return row[col]


def _place_unless_rejected(key: str, val: str, out: dict, conv: Conv) -> str:
    """Fuzzy-match a place, unless it would give back the exact place the user just rejected; then keep their words."""
    rejected = conv.extras.get(f"raw_{key}")
    tmp: dict = {}
    matched = _place(key, val, tmp, conv.lang)
    if rejected and matched == rejected:
        return val
    for k, v in tmp.items():
        out.setdefault(k, {}).update(v) if isinstance(v, dict) else out.__setitem__(k, v)
    return matched


def validate_candidate(value: str, key: str, conv: Conv) -> str | None:
    """Shared gate for all extracted COLLECT candidates; return cleaned value or None."""
    value = value.strip()
    if not value:
        return None
    # Split on spaces/punctuation only: \w drops Indic vowel signs and would chop Telugu words into letters.
    toks = [w for w in _SPLIT.split(value.lower()) if w]
    kind = next((f["kind"] for f in conv.field_defs() if f["key"] == key), "free")
    if not toks or (sum(ch.isalpha() for ch in value) < 2 and kind not in ("number", "phone")):
        return None
    if value.lower().strip(" .!?।") in {"ఊఁ", "హ్మ్", "హ్మ్ హ్మ్", "umm", "hmm", "hmm hmm", "uh", "uhh"}:
        return None
    reject = set(w.lower() for group in ("yes", "no", "fine") for w in i18n.words(conv.lang, group))
    if set(toks) & reject:
        return None
    from app.graph.planner import detect_command
    if detect_command(value, conv.lang):
        return None
    change = [w.lower() for code in (conv.lang, "en-IN", "hi-IN") for w in i18n.pack(code)["words"].get("change", [])]
    if any(w in toks for w in change):
        return None
    q = [w.lower() for w in _SPLIT.split(conv.last_reply) if len(w) > 1]
    overlap = len(set(toks) & set(q)) / max(1, len(set(toks)))
    if overlap >= .60:
        return None
    if kind == "free" and len(toks) > 30:
        return " ".join(value.split()[:30])
    limit = 5 if kind == "name" else 4 if kind == "place" else 30
    if len(toks) > limit:
        return None
    # The person's own name given again for a place is a misheard answer, unless a place we know has that name.
    people = {(conv.fields.get(k) or conv.candidates.get(k) or "").casefold() for k in ("applicant_name", "beneficiary_name")}
    if key in ("village", "mandal", "district") and value.casefold() in people and not village_match.match(key, value, conv.lang):
        return None
    return value


def _description_extras(text: str, rtype: str) -> dict:
    extras = {"original": text}
    toks = _SPLIT.split(text)
    rel = next((_RELATIONS[t] for t in toks if t in _RELATIONS), None)
    if not rel and re.search(r"\b(mother|father|mom|dad|wife|husband|grandmother|grandfather)\b|माँ|पिता|माता", text, re.I):
        extras["relation_present"] = "1"
    if rel:
        extras["relation"] = rel
    elif rtype == "pension_stopped" and (
        any(t in ("నాకు", "నాకి", "నేను") for t in toks)
        or re.search(r"\b(i am|i'm|my pension|i have|i don't get|i do not get)\b", text, re.I)
        or re.search(r"मुझे|मेरी पेंशन", text)
    ):
        extras["self"] = "1"
    if rtype == "water_or_streetlight_complaint":
        if kind := issue_kind(text):
            extras["issue_kind"] = kind
    return extras


def extract_all_rules(text: str, rtype: str, lang: str = "te-IN") -> dict:
    out: dict = {"fields": {}, "extras": _description_extras(text, rtype)}
    m = _SINCE.search(text)
    if m:
        out["fields"]["since_when"] = m.group(1).strip()
    vm = _VILLAGE_PAT.search(text)
    if vm:
        raw = vm.group(1) or vm.group(2)
        if raw not in ("మా", "మన"):
            out["fields"]["village"] = _place("village", raw, out, lang)
    elif (vm := _VILLAGE_EN.search(text)) and village_match.match("village", vm.group(1), lang):
        out["fields"]["village"] = _place("village", vm.group(1), out, lang)
    out["fields"]["description"] = text.strip()
    return out



_TELUGU_NUM = {"సున్నా": 0, "ఒకటి": 1, "ఒక": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "ఆరు": 6, "ఏడు": 7, "ఎనిమిది": 8, "తొమ్మిది": 9, "పది": 10, "ఇరవై": 20, "ముప్పై": 30, "నలభై": 40, "యాభై": 50, "అరవై": 60, "డెబ్బై": 70, "ఎనభై": 80, "తొంభై": 90}
_EN_NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}

def _survey_number(text: str) -> str | None:
    s = re.sub(r"(?i)\bsurvey\s+number\b|సర్వే\s*నంబర్", " ", latest_value(text)).strip()
    digits = re.findall(r"\d+", s)
    if digits:
        return "/".join(digits)
    s = re.sub(r"(?i)\b(?:by|bai)\b|బై|[/]", " / ", s)
    parts = [p for p in re.split(r"\s*/\s*", s) if p.strip()]
    def parse(part: str) -> str | None:
        toks = re.findall(r"[A-Za-z]+|[\u0c00-\u0c7f]+", part.lower())
        words = _EN_NUM | _TELUGU_NUM
        vals = [words[t] for t in toks if t in words]
        if not vals:
            return None
        # Conventional spoken grouping: one twenty three -> 123; one hundred twenty three -> 123.
        if len(vals) >= 2 and vals[0] < 10 and vals[1] >= 20:
            n = vals[0] * 100 + sum(vals[1:])
        elif "hundred" in toks:
            n = (vals[0] if vals else 1) * 100 + sum(vals[1:])
        elif any(t in ("నూట", "వంద") for t in toks):
            n = 100 + sum(vals)
        else:
            n = sum(vals)
        return str(n)
    nums = [parse(p) for p in parts]
    nums = [n for n in nums if n is not None]
    return "/".join(nums) if nums else None

def _phone(text: str, lang: str) -> str | None:
    """'98480 12345', 'nine eight four ...', 'double nine' -> 10-digit Indian mobile, else None."""
    words = {k: v for k, v in i18n.numbers(lang).items() if 0 <= v <= 9} | {"zero": 0, "oh": 0, "sunna": 0}
    digits, repeat = "", 1
    for t in _SPLIT.split(text.lower().replace("+", " ")):
        if t in ("double", "triple"):
            repeat = 2 if t == "double" else 3
            continue
        d = t if t.isdigit() else (str(words[t]) if t in words else "")
        digits += d * (repeat if len(d) == 1 else 1)
        repeat = 1
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] in "6789" else None


def extract_field_rules(text: str, rtype: str, key: str, conv: Conv) -> dict:
    fd = field_def(rtype, key)
    out: dict = {"fields": {}, "extras": {}}
    if fd["kind"] == "free":
        val = latest_value(text).strip()
        nothing = _NOTHING_MORE | {w.lower() for w in i18n.words(conv.lang, "nothing_more")}
        if key == "description" and text.strip(" .।").lower() in nothing:
            # Opened from a service page there is no description: the name of the service says what it is about.
            val = conv.extras.get("original") or (i18n.rtype(conv.lang, rtype)["title"] if rtype != "grievance" else "")  # a grievance needs the problem itself
    elif fd["kind"] == "number":
        val = _survey_number(text)
    elif fd["kind"] == "phone":
        val = _phone(text, conv.lang)
    else:
        val = clean_value(text)
        if fd["kind"] == "place" and val:
            val = village_match._clean(val)
            val = _place_unless_rejected(key, val, out, conv)
    if val:
        val = validate_candidate(val, key, conv)
    if val:
        out["fields"][key] = val
    return out


class Said(BaseModel):
    key: str
    value: str
    quote: str  # the speaker's own words that say it


class LLMExtraction(BaseModel):
    fields: dict[str, str | None]
    relation: str | None = None  # Telugu relation of beneficiary to applicant, e.g. తల్లి
    is_self: bool = False  # applicant is the beneficiary
    issue_kind: str | None = None  # "water" | "streetlight" for complaints
    answers: list[Said] = []  # eligibility questions and free details the description already answers


def _extract_llm(text: str, rtype: str, keys: list[str], lang: str = "te-IN", conv: Conv | None = None, everything: bool = False) -> dict:
    defs = [field_def(rtype, k) for k in keys]
    spec = "\n".join(f"- {d['key']}: {d['label_en']} (e.g. {d['example']})" for d in defs)
    system = (
        "You extract facts from an Indian citizen's speech (any Indian language or dialect, may mix English/Hindi/Urdu words). "
        "Interpret by meaning. Only fill a field when the speaker clearly stated it; otherwise null. Never guess or invent "
        "names, places, dates or numbers. If the speaker corrects themselves, use the latest value. Write names and places "
        "in the speaker's own script as spoken. since_when should be a short phrase in the speaker's language, e.g. 'రెండు నెలల నుంచి'. "
        "Never output Aadhaar, bank account or OTP numbers.\nFields:\n" + spec
    )
    questions = {q["key"]: q for q in (eligibility.rules(rtype) or {}).get("questions", [])} if everything else {}
    free = {d["key"] for d in defs if d["kind"] == "free" and d["key"] not in ("description", "since_when")} if everything else set()
    if questions or free:
        kinds = {"choice": lambda q: "one of " + "|".join(o["value"] for o in q["options"]), "number": lambda q: "whole number", "yes_no": lambda q: "yes|no"}
        system += ("\nanswers: only for keys below that the speaker already answered, with quote = their exact words copied from the speech. "
                   "Leave out anything not said outright; never infer income, land, a job or a vehicle.\n"
                   + "\n".join([f"- {k}: {q['question']['en-IN']} ({kinds[q['kind']](q)})" for k, q in questions.items()] + [f"- {k}: {field_def(rtype, k)['label_en']} (free text)" for k in free]))
    r = llm.json_call(system, text, LLMExtraction, max_tokens=600)
    out: dict = {"fields": {}, "extras": {}}
    for k in keys:
        v = (r.fields.get(k) or "").strip()
        if v:
            rule_v = extract_field_rules(text, rtype, k, Conv(id="llm-ground", request_type=rtype, current_field=k)) if k in keys else {"fields": {}}
            source = latest_value(text).lower()
            grounded = any(difflib.SequenceMatcher(None, v.lower(), part.lower()).ratio() >= .5 for part in re.findall(r"\w+", text) + [text])
            if field_def(rtype, k)["kind"] == "free":
                continue
            if not grounded:
                v = rule_v.get("fields", {}).get(k, "")
            if v:
                out["fields"][k] = _place_unless_rejected(k, v, out, conv) if field_def(rtype, k)["kind"] == "place" and conv else v
    flat = " ".join(text.split()).casefold()
    for a in r.answers:  # an answer whose quote is not in the speech word for word is dropped
        quote = " ".join(a.quote.split())
        if not quote or quote.casefold() not in flat:
            continue
        if a.key in questions and (val := eligibility.clean(questions[a.key], a.value)) not in (None, eligibility.UNSURE):
            out.setdefault("answers", {})[a.key] = val
        elif a.key in free:
            out.setdefault("said", {})[a.key] = quote  # the speaker's own words, not the model's
    if r.relation:
        out["extras"]["relation"] = r.relation
    if r.is_self and out["extras"].get("relation") is None:
        out["extras"]["self"] = "1"
    if r.issue_kind and (kind := "light" if r.issue_kind == "streetlight" else issue_kind(text)):
        out["extras"]["issue_kind"] = kind
    return out


def extract(text: str, conv: Conv, mode: str) -> dict:
    rtype = conv.request_type
    raw_key = conv.current_field if mode == "field" and conv.current_field in ("village", "mandal", "district") and conv.extras.get(f"raw_{conv.current_field}") else None
    rules = extract_all_rules(text, rtype, conv.lang) if mode == "all" else extract_field_rules(text, rtype, conv.current_field, conv)
    if not config.USE_LLM or (mode == "field" and field_def(rtype, conv.current_field)["kind"] == "phone"):
        if raw_key:
            conv.extras.pop(f"raw_{raw_key}", None)
        return rules
    keys = [f["key"] for f in conv.field_defs()] if mode == "all" else [conv.current_field]
    try:
        got = _extract_llm(text, rtype, keys, conv.lang, conv, mode == "all")
    except Exception as e:
        log.warning("extractor LLM failed, using rules: %s", e)
        if raw_key:
            conv.extras.pop(f"raw_{raw_key}", None)
        return rules
    if raw_key:
        conv.extras.pop(f"raw_{raw_key}", None)
    # LLM wins on fields; rules keep extras (original text etc.) the LLM did not set.
    rules["extras"].update({k: v for k, v in got["extras"].items() if k != "self" or rules["extras"].get("self")})
    if mode == "all":
        got["fields"].setdefault("description", text.strip())
    for k, v in got["fields"].items():
        fd = next((f for f in REQUEST_TYPES[rtype]["fields"] if f["key"] == k), None)
        if fd is None:
            continue  # the LLM invented a key this request type does not have: skip it, never crash
        if fd["kind"] == "free":
            continue  # retain the speaker's original words from the rules path
        accepted = validate_candidate(v, k, conv)
        if accepted:
            rules["fields"][k] = accepted
    if mode == "field" and rules["fields"].get(conv.current_field):
        rules["fields"][conv.current_field] = validate_candidate(rules["fields"][conv.current_field], conv.current_field, conv)
        if not rules["fields"][conv.current_field]:
            rules["fields"].pop(conv.current_field, None)
    for k, v in got.get("said", {}).items():
        rules["fields"].setdefault(k, v)
    for k in ("matched", "implied", "answers"):
        if k in got:
            rules[k] = got[k]
    return rules


def extractor_node(s: TurnState) -> dict:
    return {"extraction": extract(s["text"], s["conv"], s.get("extract_mode", "field")), "last": "extractor"}


if __name__ == "__main__":
    r = extract_all_rules("మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు", "pension_stopped")
    assert r["fields"]["since_when"] == "రెండు నెలల నుంచి", r
    assert r["extras"]["relation"] == "తల్లి"
    assert latest_value("రాము కాదు సోము") == "సోము"
    assert clean_value("నా పేరు రాములు అండి") == "రాములు"
    c = Conv(id="x", request_type="pension_stopped", current_field="village")
    v = extract_field_rules("మా ఊరు రామాపురం", "pension_stopped", "village", c)
    assert v["fields"]["village"] == "రామాపురం" and v["implied"]["mandal"] == "శంకర్‌పల్లి", v
    assert _phone("98480 12345", "en-IN") == "9848012345"
    assert _phone("+91 98480 12345", "en-IN") == "9848012345"
    assert _phone("nine eight four eight zero one two three four five", "en-IN") == "9848012345"
    assert _phone("double nine eight four eight zero one two three four", "en-IN") == "9984801234"
    assert _phone("12345", "en-IN") is None
    print("ok")
