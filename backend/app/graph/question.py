"""Question agent: turns the current state into the Telugu reply and tap choices."""
import re

from app.config import REQUEST_TYPES, field_def
from app.graph.state import Conv, TurnState
from app.services import village_match

GREETING = "నమస్కారం. మీ సమస్య ఏంటో చెప్పండి."
NOT_HEARD = "సరిగ్గా వినపడలేదు, మళ్ళీ చెప్పండి."
UNSUPPORTED = (
    "క్షమించండి, ఈ రకమైన లేఖను చెప్పు ఇంకా రాయలేదు. ప్రస్తుతం పెన్షన్ ఆగిపోవడం, నీరు లేదా వీధి దీపం ఫిర్యాదు, "
    "భూమి రికార్డు సవరణ లేఖలు మాత్రమే రాయగలను."
)
STOPPED = "సరే, ఆపేశాను. మీ వివరాలు దాచి ఉంచాను. మళ్ళీ మొదలుపెట్టడానికి మైక్ నొక్కండి."
SILENT_PAUSE = "మీరు మాట్లాడలేదు. ఇప్పటికి ఆపుతున్నాను, మీ వివరాలు దాచి ఉంచాను. తర్వాత మైక్ నొక్కి కొనసాగించండి."
DELETED = "మీ వివరాలు అన్నీ తొలగించాను. ధన్యవాదాలు."
YES_NO = [{"label": "అవును", "value": "అవును"}, {"label": "కాదు", "value": "కాదు"}]
_SAMPLE = re.compile(r"\s*\(SAMPLE - verify before use\)")


def spoken(s: str) -> str:
    return _SAMPLE.sub("", s)


def _numbered(items: list[str]) -> str:
    return " ".join(f"{i}. {x}." for i, x in enumerate(items, 1)) + " నంబర్ చెప్పండి లేదా బటన్ నొక్కండి."


def _type_choices() -> list[dict]:
    return [{"label": rt["title_te"], "value": key} for key, rt in REQUEST_TYPES.items()]


def summary_text(c: Conv) -> str:
    return " ".join(f"{f['label_te']}: {c.fields.get(f['key'], '-')}." for f in c.field_defs())


def build(c: Conv, s: TurnState) -> tuple[str, list[dict]]:
    ex = s.get("ask_example", False)
    many_fails = c.fails >= 2
    step = c.step

    if step in ("GREET", "DESCRIBE"):
        text = GREETING if s.get("greet") else "మీ సమస్య ఏంటో చెప్పండి."
        if ex:
            text += " ఉదాహరణకు: 'మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు'."
        if many_fails:
            ch = _type_choices()
            return text + " లేదా ఇవాటిలో ఒకటి ఎంచుకోండి: " + _numbered([x["label"] for x in ch]), ch
        return text, []

    rt = REQUEST_TYPES[c.request_type]
    if step == "CONFIRM_TYPE":
        text = f"మీ సమస్య: {rt['title_te']}. దీని కోసం లేఖ రాయమంటారా? అవును లేదా కాదు చెప్పండి."
        if many_fails:
            ch = _type_choices()
            return text + " లేదా సరైనది ఎంచుకోండి: " + _numbered([x["label"] for x in ch]), YES_NO + ch
        return text, YES_NO

    if step == "COLLECT":
        fd = field_def(c.request_type, c.current_field)
        text = fd["question_te"]
        if ex or c.fails >= 1:
            text += f" ఉదాహరణకు: {fd['example']}."
        if many_fails and fd["kind"] == "place":
            names = village_match.choices(fd["key"], c.fields.get("village"))
            return text + " " + _numbered(names), [{"label": n, "value": n} for n in names]
        return text, []

    if step == "CONFIRM_VALUE":
        fd = field_def(c.request_type, c.current_field)
        val = c.candidates.get(c.current_field, "")
        return f"{fd['label_te']}: {val}. సరేనా? అవును లేదా కాదు చెప్పండి.", YES_NO

    if step == "SUMMARY":
        text = (
            f"మీరు చెప్పిన వివరాలు: {summary_text(c)} అన్నీ సరిగ్గా ఉన్నాయా? "
            "ఏదైనా మార్చాలంటే, ఉదాహరణకు 'ఊరు పేరు మార్చాలి' అని చెప్పండి."
        )
        ch = [{"label": "అన్నీ సరే", "value": "అవును"}] + [
            {"label": f"{f['label_te']} మార్చాలి", "value": f"change:{f['key']}"} for f in c.field_defs()
        ]
        return text, ch

    if step == "REVIEW" and c.letter:
        text = f"మీ లేఖ సిద్ధమైంది. {c.letter.readback} ఏమైనా మార్చాలా?"
        ch = [{"label": "సరిపోతుంది, PDF ఇవ్వండి", "value": "బాగుంది"}, {"label": "మార్చాలి", "value": "మార్చాలి"}]
        return text, ch

    if step == "DONE":
        docs = " ".join(f"{i}. {spoken(d)}." for i, d in enumerate(rt["documents"], 1))
        text = (
            f"మీ లేఖ PDF సిద్ధంగా ఉంది. దీనిని {spoken(rt['office_te']).replace('గారు', 'గారికి', 1)} లో ఇవ్వండి. "
            f"వెంట ఈ పత్రాలు తీసుకువెళ్ళండి: {docs} ఈ కార్యాలయం, పత్రాల వివరాలు నమూనా మాత్రమే, ఒకసారి సరిచూసుకోండి."
        )
        if c.pending_types:
            nxt = REQUEST_TYPES[c.pending_types[0]]["title_te"]
            return text + f" మీరు ఇంకో సమస్య కూడా చెప్పారు: {nxt}. దాని కోసం కూడా లేఖ రాయమంటారా?", YES_NO
        return text, [{"label": "కొత్త లేఖ", "value": "మొదటి నుంచి"}]

    return "ఒక్క క్షణం.", []


def question_node(s: TurnState) -> dict:
    c = s["conv"]
    notes = s.get("notes", [])
    if s.get("say_only"):
        return {"reply": " ".join(notes), "choices": s.get("choices", []), "last": "question"}
    text, choices = build(c, s)
    return {"reply": " ".join(notes + [text]), "choices": choices, "last": "question"}
