"""Classifier agent: free description -> request type(s)."""
import logging
import re

from pydantic import BaseModel

from app import config
from app.config import offered
from app.graph.state import TurnState
from app.services import eligibility, i18n, llm

log = logging.getLogger("cheppu.classifier")


class Classification(BaseModel):
    types: list[str]  # ordered as mentioned; subset of the known keys
    unsupported: bool  # true when the user described a problem Cheppu cannot draft
    vague: bool = False  # nothing described yet: a greeting, "I have a problem"


_VAGUE = set("i we have has a an the some my is there problem problems issue help need want please sir madam hello hi me to you can with సమస్య ఉంది నాకు ఒక సహాయం కావాలి నమస్కారం समस्या है मुझे एक मदद चाहिए मेरी नमस्ते".split())


_WANTS_PENSION = re.compile(r"\b(?:new|appl\w+|needs?|wants?)\b.{0,40}\bpension\b")
_STOPPED = re.compile(r"\b(?:stop\w*|not|no|never|since|months?|late|pending)\b|n't\b")


def classify_rules(text: str) -> Classification:
    low = text.lower()
    spans: dict[str, list[tuple[int, int]]] = {}
    for key, rt in offered().items():
        kws = {k.lower() for k in (*rt["keywords"], *i18n.all_keywords(key), *(i18n.rtype(code, key)["title"] for code in i18n.LANGS)) if k}
        found = [(low.find(k), low.find(k) + len(k)) for k in kws if k in low]
        if found:
            spans[key] = found

    def covered(key: str) -> bool:
        """"new pension" names the new-pension service; the "pension" inside it does not also mean a stopped pension."""
        rest = [(s, other.startswith("tpl_")) for other, found in spans.items() if other != key for s in found]
        # On a tie, an official form the admin uploaded wins over the built-in letter.
        return all(any(a <= x and y <= b and (b - a > y - x or (official and not key.startswith("tpl_"))) for (a, b), official in rest) for x, y in spans[key])

    if "pension_new" not in spans and "pension_stopped" in spans and (m := _WANTS_PENSION.search(low)) and not _STOPPED.search(low):
        spans["pension_new"] = [m.span()]  # "needs an old age pension"
    if "pension_new" in spans and "pension_stopped" in spans:
        # "widow", "old age": who the person is, not that a pension stopped, when they also ask for a new one.
        who = [w.lower() for q in (eligibility.rules("pension_new") or {}).get("questions", []) for o in q.get("options", []) for w in (*o["words"], *o["label"].values())]
        spans["pension_stopped"] = [(a, b) for a, b in spans["pension_stopped"] if not any(w in low[a:b] for w in who)]
        if not spans["pension_stopped"]:
            del spans["pension_stopped"]
    hits = [(min(found)[0], key) for key, found in spans.items() if not covered(key)]
    vague = not hits and not set(re.split(r"[\s,.!?।]+", low.strip(" .,!?।"))) - _VAGUE
    return Classification(types=[k for _, k in sorted(hits)], unsupported=not hits and not vague, vague=vague)


def classify_llm(text: str) -> Classification:
    about = lambda k, v: v.get("description_en") or (eligibility.about(k, "en-IN") if eligibility.service_of(k) == k else "")
    # An official form is often known by another name: "ration card" is the Food Security Card form.
    called = lambda v: f" [people also say: {', '.join(v['keywords'][:6])}]" if v.get("template_id") and v.get("keywords") else ""
    options = "\n".join(f"- {k}: {v['title_en']}" + (f" ({d})" if (d := about(k, v)) else "") + called(v) for k, v in offered().items())
    system = (
        "You classify a citizen's spoken problem (any Indian language, dialects, often mixed with English, Hindi or Urdu words) "
        "into supported application-letter types. Interpret by meaning, not exact words. Supported types:\n"
        f"{options}\nReturn every supported type the user mentions, in the order mentioned. "
        "If the problem is not one of these, return types=[] and unsupported=true. "
        "When they have not said what the problem is yet (a greeting, 'I have a problem'), return types=[] and vague=true."
    )
    c = llm.json_call(system, text, Classification, max_tokens=300)
    c.types = [t for t in c.types if t in offered()]
    if not c.types:
        c.types = [] if c.vague else classify_rules(text).types[:1]  # the words may name a form the model missed; it is confirmed before use
        c.unsupported = not c.types and not c.vague
    return c


def classify(text: str) -> Classification:
    if config.USE_LLM:
        try:
            return classify_llm(text)
        except Exception as e:  # keep the user moving on LLM failure
            log.warning("classifier LLM failed, using rules: %s", e)
    return classify_rules(text)


def classifier_node(s: TurnState) -> dict:
    return {"classification": classify(s["text"]).model_dump(), "last": "classifier"}


if __name__ == "__main__":
    assert classify_rules("మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు").types == ["pension_stopped"]
    assert classify_rules("మా వీధిలో లైట్లు వెలుగుతలేవు").types == ["water_or_streetlight_complaint"]
    assert classify_rules("పట్టా పాస్ బుక్ లో పేరు తప్పు").types == ["land_record_correction"]
    two = classify_rules("పెన్షన్ రావట్లేదు, నల్లా నీళ్ళు కూడా రావట్లేదు").types
    assert two == ["pension_stopped", "water_or_streetlight_complaint"], two
    assert classify_rules("నాకు కొత్త పెన్షన్ కావాలి").types == ["pension_new"]
    assert classify_rules("నాకు ఉద్యోగం కావాలి").unsupported
    print("ok")
