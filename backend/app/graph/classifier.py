"""Classifier agent: free description -> request type(s)."""
import logging

from pydantic import BaseModel

from app import config
from app.config import REQUEST_TYPES
from app.graph.state import TurnState
from app.services import i18n, llm

log = logging.getLogger("cheppu.classifier")


class Classification(BaseModel):
    types: list[str]  # ordered as mentioned; subset of the known keys
    unsupported: bool  # true when the user described a problem Cheppu cannot draft


def classify_rules(text: str) -> Classification:
    low = text.lower()
    hits = []
    for key, rt in REQUEST_TYPES.items():
        kws = set(rt["keywords"]) | set(i18n.all_keywords(key))
        pos = [low.find(k.lower()) for k in kws if k and k.lower() in low]
        if pos:
            hits.append((min(pos), key))
    return Classification(types=[k for _, k in sorted(hits)], unsupported=not hits)


def classify_llm(text: str) -> Classification:
    options = "\n".join(f"- {k}: {v['title_en']}" for k, v in REQUEST_TYPES.items())
    system = (
        "You classify a citizen's spoken problem (any Indian language, dialects, often mixed with English, Hindi or Urdu words) "
        "into supported application-letter types. Interpret by meaning, not exact words. Supported types:\n"
        f"{options}\nReturn every supported type the user mentions, in the order mentioned. "
        "If the problem is not one of these, return types=[] and unsupported=true."
    )
    c = llm.json_call(system, text, Classification, max_tokens=300)
    c.types = [t for t in c.types if t in REQUEST_TYPES]
    if not c.types:
        c.unsupported = True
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
    assert classify_rules("నాకు ఉద్యోగం కావాలి").unsupported
    print("ok")
