"""Confirmer agent: interpret yes / no / change-request / numbered choice."""
import re

from app.graph.state import Conv, TurnState

_SPLIT = re.compile(r"[\s,.!?;:]+")
YES = {
    "అవును", "అవునండి", "ఔను", "ఔనండి", "అవ్", "హా", "హాఁ", "హాన్", "ఆ", "ఆఁ", "సరే", "సరేనండి", "సరి", "సరిగ్గా",
    "కరెక్ట్", "కరెక్టే", "correct", "yes", "yeah", "ok", "okay", "ఓకే", "haan", "ha", "ji", "జీ", "ఠీక్", "theek",
    "బాగుంది", "సరిపోతుంది", "చాలు", "కావాలి", "రాయండి", "రాయి", "పర్వాలేదు", "అంతే", "ఉన్నాయి", "అన్నీ",
}
NO = {"కాదు", "కాదండి", "లేదు", "లేదండి", "వద్దు", "వద్దండి", "no", "nope", "నో", "nahi", "నహీ", "తప్పు", "wrong", "కాద్", "లే"}
_CHANGE_WORDS = ("మార్చ", "change", "సరిచేయ", "తప్పుగా", "బదలా", "badal")
_NUMBERS = {
    "1": 1, "ఒకటి": 1, "ఒకటో": 1, "మొదటి": 1, "మొదటిది": 1, "one": 1, "ek": 1,
    "2": 2, "రెండు": 2, "రెండో": 2, "రెండోది": 2, "two": 2, "do": 2,
    "3": 3, "మూడు": 3, "మూడో": 3, "మూడోది": 3, "three": 3, "teen": 3,
    "4": 4, "నాలుగు": 4, "four": 4, "5": 5, "ఐదు": 5, "five": 5, "6": 6, "ఆరు": 6, "six": 6,
}
# Ordered: more specific aliases first ("ఊరు పేరు" must not hit the generic "పేరు").
FIELD_ALIASES = [
    ("village", ("ఊరు", "ఊరి", "గ్రామ", "village", "గావ్", "gaon")),
    ("mandal", ("మండల", "mandal")),
    ("district", ("జిల్లా", "district", "జిల్ల")),
    ("survey_number", ("సర్వే", "survey", "నంబర్", "number")),
    ("since_when", ("ఎప్పటి", "నుంచి", "since", "తేదీ", "కాలం")),
    ("location_detail", ("వీధి", "ప్రాంతం", "street", "area", "గల్లీ")),
    ("beneficiary_name", ("అమ్మ పేరు", "నాన్న పేరు", "వారి పేరు", "పెన్షన్ పొందే", "లబ్ధిదారు", "beneficiary", "అమ్మ", "నాన్న")),
    ("applicant_name", ("నా పేరు", "నాపేరు", "మీ పేరు", "my name", "దరఖాస్తు", "పేరు", "name")),
    ("description", ("వివరాలు", "వివరం", "సమస్య", "description", "details")),
]


def detect_field(text: str, conv: Conv) -> str | None:
    low = text.lower()
    keys = {f["key"] for f in conv.field_defs()}
    for key, aliases in FIELD_ALIASES:
        if key in keys and any(a in low for a in aliases):
            return key
    return None


def interpret(text: str, conv: Conv) -> dict:
    t = text.strip()
    low = t.lower()
    toks = [x for x in _SPLIT.split(low) if x]
    rest_toks = [x for x in _SPLIT.split(t) if x]
    choices = conv.last_choices or []

    # exact tap on a choice button
    for i, ch in enumerate(choices, 1):
        if t == ch.get("value") or t == ch.get("label"):
            return {"intent": "choice", "choice": i, "value": ch["value"]}

    if conv.step in ("SUMMARY", "REVIEW") and any(w in low for w in _CHANGE_WORDS):
        return {"intent": "change", "field": detect_field(t, conv)}

    if choices and len(toks) <= 3:
        for x in toks:
            if x in _NUMBERS and _NUMBERS[x] <= len(choices):
                return {"intent": "choice", "choice": _NUMBERS[x], "value": choices[_NUMBERS[x] - 1]["value"]}

    first_no = next((i for i, x in enumerate(toks) if x in NO), None)
    first_yes = next((i for i, x in enumerate(toks) if x in YES), None)
    if first_no is not None and (first_yes is None or first_no <= first_yes):
        rest = " ".join(w for w in rest_toks[first_no + 1 :] if w.lower() not in NO)
        return {"intent": "no", "rest": rest}
    if first_yes is not None:
        return {"intent": "yes"}
    if conv.step == "SUMMARY" and detect_field(t, conv):
        return {"intent": "change", "field": detect_field(t, conv)}
    return {"intent": "unclear", "rest": t}


def confirmer_node(s: TurnState) -> dict:
    return {"decision": interpret(s["text"], s["conv"]), "last": "confirmer"}


if __name__ == "__main__":
    c = Conv(id="x", step="CONFIRM_VALUE", request_type="pension_stopped")
    assert interpret("అవునండి", c)["intent"] == "yes"
    assert interpret("హా సరే", c)["intent"] == "yes"
    d = interpret("కాదు, సీతారాంపురం", c)
    assert d["intent"] == "no" and d["rest"] == "సీతారాంపురం", d
    c.step = "SUMMARY"
    d = interpret("ఊరు పేరు మార్చాలి", c)
    assert d == {"intent": "change", "field": "village"}, d
    assert interpret("నా పేరు మార్చాలి", c)["field"] == "applicant_name"
    c.step = "REVIEW"
    assert interpret("లేదు, బాగుంది", c)["intent"] == "no"
    print("ok")
