"""Extractor agent: pull field values from what the user said.

mode "all": from the first free description (any field may be present).
mode "field": answer to the question about conv.current_field.
"""
import logging
import re

from pydantic import BaseModel

from app import config
from app.config import field_def
from app.graph.state import Conv, TurnState
from app.services import i18n, llm, village_match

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
    rf"((?:{_QTY}\s+)?\S*(?:నెల|సంవత్సర|ఏళ్|ఏండ్|రోజు|వారా|వారం|month|year|week|day)\S*\s+(?:నుంచి|నుండి|నుంచీ|సంది|సందీ|నుంచే))",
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
_VILLAGE_PAT = re.compile(r"(?:మా\s+)?(?:ఊరు|గ్రామం)\s+(\S+)|(\S+)\s+(?:గ్రామంలో|ఊరిలో|ఊర్లో|ఊళ్ళో|గ్రామం)")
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
    for p in _FILLER_PHRASES:
        s = re.sub(rf"(?i)(^|\s){re.escape(p)}(\s|$)", " ", s)
    toks = [t for t in s.split() if t.lower() not in _FILLER_TOKENS]
    return " ".join(toks).strip()


def _place(kind: str, raw: str, out: dict) -> str:
    row = village_match.match(kind, raw)
    if not row:
        return raw
    out.setdefault("matched", {})[kind] = True
    if kind == "village":  # a known village also tells us mandal and district (still read back)
        out["implied"] = {"mandal": row["mandal"], "district": row["district"]}
    return row[kind]


def _description_extras(text: str, rtype: str) -> dict:
    extras = {"original": text}
    toks = _SPLIT.split(text)
    rel = next((_RELATIONS[t] for t in toks if t in _RELATIONS), None)
    if rel:
        extras["relation"] = rel
    elif rtype == "pension_stopped" and any(t in ("నాకు", "నాకి") for t in toks):
        extras["self"] = "1"
    if rtype == "water_or_streetlight_complaint":
        light = any(w in text.lower() for w in _LIGHT_WORDS)
        extras["issue_kind"] = "light" if light else "water"
    return extras


def extract_all_rules(text: str, rtype: str) -> dict:
    out: dict = {"fields": {}, "extras": _description_extras(text, rtype)}
    m = _SINCE.search(text)
    if m:
        out["fields"]["since_when"] = m.group(1).strip()
    vm = _VILLAGE_PAT.search(text)
    if vm:
        raw = vm.group(1) or vm.group(2)
        if raw not in ("మా", "మన"):
            out["fields"]["village"] = _place("village", raw, out)
    out["fields"]["description"] = text.strip()
    return out


def extract_field_rules(text: str, rtype: str, key: str, conv: Conv) -> dict:
    fd = field_def(rtype, key)
    out: dict = {"fields": {}, "extras": {}}
    if fd["kind"] == "free":
        val = latest_value(text).strip()
        nothing = _NOTHING_MORE | {w.lower() for w in i18n.words(conv.lang, "nothing_more")}
        if key == "description" and text.strip(" .।").lower() in nothing:
            val = conv.extras.get("original") or "-"
    elif fd["kind"] == "number":
        nums = re.findall(r"\d+", latest_value(text))
        val = "/".join(nums) if nums else clean_value(text)
    else:
        val = clean_value(text)
        if fd["kind"] == "place" and val:
            val = _place(key, val, out)
    if val:
        out["fields"][key] = val
    return out


class LLMExtraction(BaseModel):
    fields: dict[str, str | None]
    relation: str | None = None  # Telugu relation of beneficiary to applicant, e.g. తల్లి
    is_self: bool = False  # applicant is the beneficiary
    issue_kind: str | None = None  # "water" | "streetlight" for complaints


def _extract_llm(text: str, rtype: str, keys: list[str]) -> dict:
    defs = [field_def(rtype, k) for k in keys]
    spec = "\n".join(f"- {d['key']}: {d['label_en']} (e.g. {d['example']})" for d in defs)
    system = (
        "You extract facts from an Indian citizen's speech (any Indian language or dialect, may mix English/Hindi/Urdu words). "
        "Interpret by meaning. Only fill a field when the speaker clearly stated it; otherwise null. Never guess or invent "
        "names, places, dates or numbers. If the speaker corrects themselves, use the latest value. Write names and places "
        "in the speaker's own script as spoken. since_when should be a short phrase in the speaker's language, e.g. 'రెండు నెలల నుంచి'. "
        "Never output Aadhaar, bank account or OTP numbers.\nFields:\n" + spec
    )
    r = llm.json_call(system, text, LLMExtraction, max_tokens=600)
    out: dict = {"fields": {}, "extras": {}}
    for k in keys:
        v = (r.fields.get(k) or "").strip()
        if v:
            out["fields"][k] = _place(k, v, out) if field_def(rtype, k)["kind"] == "place" else v
    if r.relation:
        out["extras"]["relation"] = r.relation
    if r.is_self:
        out["extras"]["self"] = "1"
    if r.issue_kind:
        out["extras"]["issue_kind"] = "light" if r.issue_kind == "streetlight" else "water"
    return out


def extract(text: str, conv: Conv, mode: str) -> dict:
    rtype = conv.request_type
    rules = extract_all_rules(text, rtype) if mode == "all" else extract_field_rules(text, rtype, conv.current_field, conv)
    if not config.USE_LLM:
        return rules
    keys = [f["key"] for f in conv.field_defs()] if mode == "all" else [conv.current_field]
    try:
        got = _extract_llm(text, rtype, keys)
    except Exception as e:
        log.warning("extractor LLM failed, using rules: %s", e)
        return rules
    # LLM wins on fields; rules keep extras (original text etc.) the LLM did not set.
    rules["extras"].update(got["extras"])
    if mode == "all":
        got["fields"].setdefault("description", text.strip())
    rules["fields"] = got["fields"] or rules["fields"]
    for k in ("matched", "implied"):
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
    print("ok")
