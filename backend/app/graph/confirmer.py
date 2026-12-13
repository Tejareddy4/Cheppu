"""Confirmer agent: interpret yes / no / change-request / numbered choice, in any supported language."""
import difflib
import re

from app.graph.state import Conv, TurnState
from app.services import i18n

_SPLIT = re.compile(r"[\s,.!?;:।]+")
_FIELD_ORDER = ["village", "mandal", "district", "survey_number", "since_when", "location_detail", "beneficiary_name", "applicant_name", "description"]


def _low(words: list[str]) -> set[str]:
    return {w.lower() for w in words}


def yes_words(lang: str) -> set[str]:
    return _low(i18n.words(lang, "yes"))


def no_words(lang: str) -> set[str]:
    return _low(i18n.words(lang, "no"))


def fine_words(lang: str) -> set[str]:
    return _low(i18n.words(lang, "fine"))


def detect_field(text: str, conv: Conv) -> str | None:
    """Ordered: specific aliases first, so 'village name' does not hit the generic 'name'."""
    low = text.lower()
    keys = {f["key"] for f in conv.field_defs()}
    for key in _FIELD_ORDER:
        if key in keys and any(a.lower() in low for a in i18n.field_aliases(conv.lang, key)):
            return key
    for key in keys:  # admin-uploaded forms: match the field's label in the user's language
        label = i18n.field(conv.lang, conv.request_type, key)["label"].lower()
        if len(label) > 2 and label in low:
            return key
    return None


def interpret(text: str, conv: Conv) -> dict:
    t = text.strip()
    low = t.lower()
    toks = [x for x in _SPLIT.split(low) if x]
    rest_toks = [x for x in _SPLIT.split(t) if x]
    choices = conv.last_choices or []
    L = conv.lang

    # exact tap on a choice button
    for i, ch in enumerate(choices, 1):
        if t == ch.get("value") or t == ch.get("label"):
            return {"intent": "choice", "choice": i, "value": ch["value"]}

    if conv.step in ("SUMMARY", "REVIEW") and any(w.lower() in low for w in i18n.words(L, "change")):
        return {"intent": "change", "field": detect_field(t, conv)}

    if conv.step == "MEMBER":  # a saved person's name, or "new person", said aloud
        for i, ch in enumerate(choices, 1):
            lab = ch["label"].lower()
            if lab in low or any(difflib.SequenceMatcher(None, lab, x).ratio() >= .75 for x in [low, *toks]):
                return {"intent": "choice", "choice": i, "value": ch["value"]}

    numbered_step = conv.step == "MEMBER" or (conv.step in ("DESCRIBE", "CONFIRM_TYPE") and conv.fails >= 2) or (conv.step == "COLLECT" and conv.current_field in ("village", "mandal", "district") and conv.fails >= 2)
    if choices and numbered_step and len(toks) <= 3:
        nums = i18n.numbers(L)
        for x in toks:
            if x in nums and nums[x] <= len(choices):
                return {"intent": "choice", "choice": nums[x], "value": choices[nums[x] - 1]["value"]}

    from app.services import eligibility

    if conv.step in ("CONFIRM_TYPE", "CONFIRM_VALUE", "NOT_ELIGIBLE", "NOTIFY") and eligibility.is_unsure(t, L):
        return {"intent": "unclear", "rest": t}  # "I don't know" is not a no
    yes, no = yes_words(L) | fine_words(L), no_words(L)
    first_no = next((i for i, x in enumerate(toks) if x in no), None)
    first_yes = next((i for i, x in enumerate(toks) if x in yes), None)
    if first_no is not None and (first_yes is None or first_no <= first_yes):
        rest = " ".join(w for w in rest_toks[first_no + 1 :] if w.lower() not in no)
        return {"intent": "no", "rest": rest}
    if first_yes is not None:
        return {"intent": "yes", "fine": bool(set(toks) & fine_words(L))}
    if conv.step == "SUMMARY" and detect_field(t, conv):
        return {"intent": "change", "field": detect_field(t, conv)}
    return {"intent": "unclear", "rest": t}


def confirmer_node(s: TurnState) -> dict:
    return {"decision": interpret(s["text"], s["conv"]), "last": "confirmer"}
