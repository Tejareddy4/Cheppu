"""Planner: the only coordinator. Routes each turn through the agents; agents never call each other."""
import re

from langgraph.graph import END, START, StateGraph

from app.config import REQUEST_TYPES, field_def
from app.graph.classifier import classifier_node
from app.graph.confirmer import NO, YES, confirmer_node
from app.graph.drafter import drafter_node
from app.graph.extractor import extractor_node
from app.graph.question import DELETED, NOT_HEARD, SILENT_PAUSE, STOPPED, UNSUPPORTED, question_node
from app.graph.state import CONFIRM_KINDS, Conv, TurnState

_SPLIT = re.compile(r"[\s,.!?;:]+")
_FINE = {"బాగుంది", "సరిపోతుంది", "సరే", "ok", "okay", "ఓకే", "చాలు", "అంతే", "పర్వాలేదు", "బాగా", "సరిగ్గా", "theek"}
_COMMON = ("applicant_name", "village", "mandal", "district")


def detect_command(text: str) -> str | None:
    low = text.strip().lower()
    toks = [t for t in _SPLIT.split(low) if t]
    if not toks or len(toks) > 6:  # long utterances are answers, not commands
        return None
    tset = set(toks)
    if ("డేటా" in low or "data" in low or "వివరాలు" in low) and any(w in low for w in ("తొలగించ", "డిలీట్", "delete")):
        return "delete"
    if any(p in low for p in ("మొదటి నుంచి", "మొదటినుంచి", "మళ్ళీ మొదలు", "మళ్లీ మొదలు", "start again", "restart", "కొత్తగా మొదలు")):
        return "restart"
    if tset & {"ఆపు", "ఆపండి", "ఆపేయ్", "ఆపేయండి", "stop", "ఆగు", "ఆగండి", "రుకో"}:
        return "stop"
    if tset & {"వెనక్కి", "వెనక్కు", "back", "వెనుకకు"} or "go back" in low:
        return "back"
    if any(p in low for p in ("మళ్ళీ చెప్పు", "మళ్లీ చెప్పు", "మళ్ళీ చెప్పండి", "మళ్లీ చెప్పండి", "ఇంకోసారి", "repeat", "అర్థం కాలేదు", "phir se", "మళ్ళా చెప్పు")):
        return "repeat"
    return None


def advance(c: Conv) -> None:
    """Move to the next missing field (confirming heard candidates) or to SUMMARY."""
    if c.extras.get("self") and "applicant_name" in c.fields and "beneficiary_name" in {f["key"] for f in c.field_defs()}:
        c.fields.setdefault("beneficiary_name", c.fields["applicant_name"])
    for key in c.missing():
        kind = field_def(c.request_type, key)["kind"]
        if key in c.candidates:
            if kind in CONFIRM_KINDS:
                c.current_field, c.step = key, "CONFIRM_VALUE"
                return
            c.fields[key] = c.candidates.pop(key)
            continue
        c.current_field, c.step = key, "COLLECT"
        return
    c.current_field, c.step = None, "SUMMARY"


def _ask(notes: list[str] | None = None, **kw) -> dict:
    return {"next": "question", "notes": notes or [], **kw}


def _not_heard(c: Conv) -> dict:
    c.fails += 1
    return _ask([NOT_HEARD])


def _set_type(c: Conv, rtype: str, pending: list[str] | None = None) -> None:
    c.request_type, c.pending_types, c.fails = rtype, pending or [], 0


def _start_edit(c: Conv, key: str) -> dict:
    c.fields.pop(key, None)
    c.candidates.pop(key, None)
    c.letter = None
    c.current_field, c.step, c.fails = key, "COLLECT", 0
    return _ask([f"సరే, {field_def(c.request_type, key)['label_te']} మార్చుదాం."])


def _ask_which(c: Conv) -> dict:
    c.step = "SUMMARY"
    return _ask(["ఏది మార్చాలో చెప్పండి."])


def _on_start(s: TurnState) -> dict:
    c, text, event = s["conv"], s.get("text", "").strip(), s.get("event", "text")
    if event == "start":
        c.step = "DESCRIBE"
        return _ask(greet=True, no_history=True)
    if event == "resume":
        return _ask(["మళ్ళీ స్వాగతం."] if c.paused else [], no_history=True)
    if event == "silence":
        c.silences += 1
        if c.silences >= 2:
            c.silences, c.paused = 0, True
            return _ask([SILENT_PAUSE], say_only=True, no_history=True)
        return _ask(ask_example=True, no_history=True)
    c.silences = 0
    c.paused = False

    cmd = detect_command(text)
    if cmd == "delete":
        return _ask([DELETED], say_only=True, deleted=True, no_history=True)
    if cmd == "restart":
        new = Conv(id=c.id, step="DESCRIBE")
        return {"conv": new, **_ask(greet=True, no_history=True)}
    if cmd == "stop":
        c.paused = True
        return _ask([STOPPED], say_only=True, no_history=True)
    if cmd == "back":
        if not c.history:
            return _ask(["ఇదే మొదటి ప్రశ్న."], no_history=True)
        new = Conv(**{**c.history[-1], "history": c.history[:-1]})
        return {"conv": new, **_ask(["సరే, వెనక్కి వెళ్దాం."], no_history=True)}
    if cmd == "repeat":
        if c.last_reply:
            return _ask([c.last_reply], say_only=True, no_history=True, choices=c.last_choices)
        return _ask(no_history=True)

    if len(text) < 2:
        return _not_heard(c)
    if c.step == "GREET":
        c.step = "DESCRIBE"
    if c.step == "DESCRIBE":
        if text in REQUEST_TYPES:  # tapped a type button
            _set_type(c, text)
            advance(c)
            return _ask()
        return {"next": "confirmer" if c.last_choices else "classifier"}
    if c.step == "COLLECT":
        if text.startswith("change:") or text in REQUEST_TYPES:
            return _not_heard(c)
        return {"next": "extractor", "extract_mode": "field"}
    if c.step == "DRAFT":
        return {"next": "drafter"}
    return {"next": "confirmer"}


def _after_classify(s: TurnState) -> dict:
    c, cl = s["conv"], s["classification"]
    if not cl["types"]:
        c.fails += 1
        return _ask([UNSUPPORTED])
    _set_type(c, cl["types"][0], cl["types"][1:])
    c.step = "CONFIRM_TYPE"
    return {"next": "extractor", "extract_mode": "all"}


def _merge(c: Conv, ext: dict, refresh_implied: bool = False) -> None:
    c.extras.update(ext.get("extras", {}))
    for k, v in ext.get("fields", {}).items():
        if k not in c.fields:
            c.candidates[k] = v
    for k, v in ext.get("implied", {}).items():  # a new village refreshes mandal/district
        if refresh_implied and c.fields.get(k, v) != v:
            c.fields.pop(k)  # confirmed value belongs to the old village: re-confirm the new one
        if k not in c.fields and (refresh_implied or k not in c.candidates):
            c.candidates[k] = v


def _after_extract(s: TurnState) -> dict:
    c, ext = s["conv"], s["extraction"]
    if s.get("extract_mode") == "all":
        _merge(c, ext)
        return _ask()
    key = c.current_field
    if not ext.get("fields", {}).get(key):
        return _not_heard(c)
    c.candidates.pop(key, None)
    _merge(c, ext, refresh_implied=True)
    c.fails = 0
    if field_def(c.request_type, key)["kind"] in CONFIRM_KINDS:
        c.step = "CONFIRM_VALUE"
    else:
        c.fields[key] = c.candidates.pop(key)
        advance(c)
    return _ask()


def _intent(d: dict) -> dict:
    """Map tapped buttons onto yes / no / change intents."""
    if d["intent"] == "choice":
        v = d["value"]
        if v in YES or v in _FINE:
            return {**d, "intent": "yes", "text": v}
        if v in NO:
            return {**d, "intent": "no", "rest": ""}
        if v.startswith("change:"):
            return {"intent": "change", "field": v.split(":", 1)[1]}
    return d


def _after_confirm(s: TurnState) -> dict:
    c, text = s["conv"], s.get("text", "")
    d = _intent(s["decision"])
    it = d["intent"]
    step = c.step

    if step == "DESCRIBE":
        if it == "choice" and d["value"] in REQUEST_TYPES:
            _set_type(c, d["value"])
            advance(c)
            return _ask()
        return {"next": "classifier"}

    if step == "CONFIRM_TYPE":
        if it == "choice" and d["value"] in REQUEST_TYPES:
            _set_type(c, d["value"], [t for t in c.pending_types if t != d["value"]])
            advance(c)
            return _ask()
        if it == "yes":
            c.fails = 0
            advance(c)
            return _ask()
        if it == "no":
            c.fails += 1
            c.request_type, c.candidates, c.extras, c.pending_types, c.step = None, {}, {}, [], "DESCRIBE"
            return _ask(["సరే."])
        if len([t for t in _SPLIT.split(text) if t]) > 3:  # user re-described the problem
            c.request_type, c.candidates, c.extras, c.step = None, {}, {}, "DESCRIBE"
            return {"next": "classifier"}
        return _not_heard(c)

    if step == "CONFIRM_VALUE":
        key = c.current_field
        if it == "yes":
            c.fields[key] = c.candidates.pop(key)
            c.fails = 0
            advance(c)
            return _ask()
        if it == "no" and not d.get("rest"):
            c.candidates.pop(key, None)
            c.step = "COLLECT"
            return _ask(["సరే, సరైనది చెప్పండి."])
        new_text = d.get("rest") or text  # "కాదు, సీతారాంపురం" or just the corrected value
        c.step = "COLLECT"
        return {"next": "extractor", "extract_mode": "field", "text": new_text}

    if step in ("SUMMARY", "REVIEW"):
        if it == "change":
            return _start_edit(c, d["field"]) if d.get("field") else _ask_which(c)
        if step == "SUMMARY":
            if it == "yes":
                c.step, c.fails = "DRAFT", 0
                return {"next": "drafter"}
            if it == "no":
                return _ask_which(c)
            return _not_heard(c)
        # REVIEW asks "ఏమైనా మార్చాలా?": no / fine = done, bare yes = wants a change
        toks = {t.lower() for t in _SPLIT.split(d.get("text") or text) if t}
        if it == "no" or (it == "yes" and toks & _FINE):
            c.step, c.fails = "DONE", 0
            return _ask()
        if it == "yes":
            return _ask_which(c)
        return _not_heard(c)

    if step == "DONE":
        if c.pending_types and it == "yes":
            nxt = c.pending_types.pop(0)
            keep = {k: v for k, v in c.fields.items() if k in _COMMON}
            c.request_type, c.fields, c.candidates, c.letter = nxt, keep, {}, None
            orig = c.extras.get("original", "")
            c.extras = {"original": orig}
            if nxt == "water_or_streetlight_complaint":
                light = any(w in orig.lower() for w in ("లైట్", "light", "దీప", "బత్తి"))
                c.extras["issue_phrase"] = "వీధి దీపాలు వెలగని సమస్య" if light else "నీటి సరఫరా సమస్య"
            advance(c)
            return _ask([f"సరే, {REQUEST_TYPES[nxt]['title_te']} లేఖ రాద్దాం."])
        if c.pending_types and it == "no":
            c.pending_types = []
            return _ask(["సరే. ధన్యవాదాలు."], say_only=True)
        return _ask()

    return _ask()


def planner(s: TurnState) -> dict:
    last = s.get("last")
    if last is None:
        out = _on_start(s)
    elif last == "classifier":
        out = _after_classify(s)
    elif last == "extractor":
        out = _after_extract(s)
    elif last == "confirmer":
        out = _after_confirm(s)
    elif last == "drafter":
        s["conv"].step = "REVIEW"
        out = _ask()
    else:
        out = _ask()
    if "notes" in out:
        out["notes"] = s.get("notes", []) + out["notes"]
    return out


def _build():
    g = StateGraph(TurnState)
    g.add_node("planner", planner)
    agents = {"classifier": classifier_node, "extractor": extractor_node, "confirmer": confirmer_node, "drafter": drafter_node}
    for name, fn in agents.items():
        g.add_node(name, fn)
        g.add_edge(name, "planner")
    g.add_node("question", question_node)
    g.add_edge(START, "planner")
    g.add_conditional_edges("planner", lambda s: s["next"], [*agents, "question"])
    g.add_edge("question", END)
    return g.compile()


GRAPH = _build()


def run_turn(conv: Conv, text: str = "", event: str = "text") -> dict:
    before = conv.snapshot()
    out = GRAPH.invoke({"conv": conv, "text": text, "event": event, "last": None, "notes": []})
    c: Conv = out["conv"]
    if not out.get("no_history") and (c.step, c.current_field) != (before["step"], before["current_field"]):
        c.history = (c.history + [before])[-20:]
    c.last_reply, c.last_choices = out["reply"], out.get("choices", [])
    return out
