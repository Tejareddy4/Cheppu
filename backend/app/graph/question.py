"""Question agent: turns the current state into the reply (in the user's language) and tap choices."""
import re

from app.config import field_def, offered
from app.graph.state import CONFIRM_KINDS, Conv, TurnState
from app.services import eligibility, i18n, village_match

_SAMPLE = re.compile(r"\s*\(SAMPLE - verify before use\)")
LETTER_LANG_OPTIONS = ("en-IN", "hi-IN")  # offered besides the user's own language


def spoken(s: str) -> str:
    return _SAMPLE.sub("", s)


def yes_no(lang: str) -> list[dict]:
    return [{"label": i18n.ui(lang, "yes"), "value": i18n.ui(lang, "yes")}, {"label": i18n.ui(lang, "no"), "value": i18n.ui(lang, "no")}]


def _numbered(lang: str, items: list[str]) -> str:
    if i18n.CHANNEL.get() == "whatsapp":  # the numbered options are listed under the message
        return ""
    return " ".join(f"{i}. {x}." for i, x in enumerate(items, 1)) + " " + i18n.ui(lang, "numbered_suffix")


def _type_choices(lang: str) -> list[dict]:
    """The first screen is a short menu of services. Official PDF forms register as request types
    too — citizens reach them by describing their problem (the classifier matches their keywords)
    or through the forms and service pages — so they never crowd the picture cards."""
    return [{"label": i18n.rtype(lang, key)["title"], "value": key} for key, rt in offered().items() if not rt.get("template_id")]


def letter_lang_choices(lang: str) -> list[dict]:
    codes = list(dict.fromkeys([lang, *LETTER_LANG_OPTIONS]))
    return [{"label": i18n.name(c), "value": c} for c in codes]


def say_value(kind: str, value: str) -> str:
    """Phone numbers are read digit by digit, in groups, so they can be checked by ear."""
    return f"{' '.join(value[:5])}, {' '.join(value[5:])}" if kind == "phone" and value.isdigit() and i18n.CHANNEL.get() != "whatsapp" else value


def summary_text(c: Conv) -> str:
    return " ".join(f"{i18n.field(c.lang, c.request_type, f['key'])['label']}: {say_value(f['kind'], c.fields.get(f['key'], '-'))}." for f in c.field_defs())


def confirming(c: Conv) -> str:
    """The value being read back. A village comes with its mandal and district, as one question."""
    if c.step != "CONFIRM_VALUE" or not c.current_field:
        return ""
    if field_def(c.request_type, c.current_field)["kind"] != "place":
        return c.candidates.get(c.current_field, "")
    return ", ".join(c.candidates[k] for k in c.heard_places())


def heard_facts(c: Conv) -> str:
    """What the first description already answered, read back once with the service."""
    facts = eligibility.heard_text(c) + [f"{i18n.field(c.lang, c.request_type, f['key'])['label']}: {say_value(f['kind'], c.candidates[f['key']])}"
                                         for f in c.field_defs() if f["key"] in c.candidates and f["key"] != "description" and f["kind"] not in CONFIRM_KINDS]
    return i18n.ui(c.lang, "heard_facts", facts=", ".join(facts)) if facts else ""


def display_prompt(c: Conv) -> str:
    """A short visual cue; the full reply remains available to the voice channel."""
    if c.step in ("GREET", "DESCRIBE"):
        return i18n.ui(c.lang, "ask_problem")
    if c.step == "CONFIRM_TYPE" and c.request_type:
        title, facts = i18n.rtype(c.lang, c.request_type)["title"], heard_facts(c)
        return f"{title}. {facts}" if facts else title
    if c.step == "ELIGIBILITY":
        return eligibility.question(c)["question"]
    if c.step == "COLLECT" and c.request_type:
        return i18n.rtype(c.lang, c.request_type)["fields"][c.current_field]["question"]
    if c.step == "LETTER_LANG":
        return i18n.ui(c.lang, "letter_lang_question")
    return ""


def build(c: Conv, s: TurnState) -> tuple[str, list[dict]]:
    L = c.lang
    ex = s.get("ask_example", False)
    many_fails = c.fails >= 2
    step = c.step

    if step in ("GREET", "DESCRIBE"):
        text = i18n.ui(L, "greeting" if s.get("greet") else "ask_problem")
        if ex:
            text += " " + i18n.ui(L, "example_problem")
        if many_fails:
            ch = _type_choices(L)
            return f"{text} {i18n.ui(L, 'or_choose')} {_numbered(L, [x['label'] for x in ch])}", ch
        # Picture cards from the first question: someone unsure what to say can tap. Spoken text stays short.
        return text, _type_choices(L)

    rt = i18n.rtype(L, c.request_type)
    if step == "MEMBER":
        from app.services.store import MAX_MEMBERS

        ch = [{"label": m["name"], "value": f"member:{i}"} for i, m in enumerate(c.members)]
        text = i18n.ui(L, "which_member")
        if len(c.members) < MAX_MEMBERS:
            ch.append({"label": i18n.ui(L, "new_member"), "value": "member:new"})
        else:
            text += " " + i18n.ui(L, "household_full")
        return f"{text} {_numbered(L, [x['label'] for x in ch])}", ch

    if step == "CONFIRM_TYPE":
        facts = heard_facts(c)
        text = (facts + " " if facts else "") + i18n.ui(L, "confirm_type", title=rt["title"])
        if many_fails:
            ch = _type_choices(L)
            return f"{text} {i18n.ui(L, 'or_choose')} {_numbered(L, [x['label'] for x in ch])}", yes_no(L) + ch
        return text, yes_no(L)

    if step == "ELIGIBILITY":
        q = eligibility.question(c)
        text = q["question"] if c.eligibility.get("answers") else f"{i18n.ui(L, 'eligibility_intro')} {q['question']}"
        if q["kind"] == "yes_no":
            return text, [*yes_no(L), q["unsure"]]
        if q["options"]:
            return f"{text} {_numbered(L, [o['label'] for o in q['options']])}", [*q["options"], q["unsure"]]
        return text, [q["unsure"]]

    if step == "NOT_ELIGIBLE":
        return i18n.ui(L, "not_eligible", reason=eligibility.failure(c)), yes_no(L)

    if step == "NOTIFY":
        return i18n.ui(L, "notify_ask", title=rt["title"]), yes_no(L)

    if step == "COLLECT":
        fd = rt["fields"][c.current_field]
        text = fd["question"]
        if ex or c.fails >= 1:
            text += " " + i18n.ui(L, "example_prefix", example=fd["example"])
        if many_fails and field_def(c.request_type, c.current_field)["kind"] == "place":
            names = village_match.choices(c.current_field, c.fields.get("village"), c.lang)
            return text + " " + _numbered(L, names), [{"label": n, "value": n} for n in names]
        return text, []

    if step == "CONFIRM_VALUE":
        fd = rt["fields"][c.current_field]
        kind = field_def(c.request_type, c.current_field)["kind"]
        value = say_value(kind, c.candidates.get(c.current_field, ""))
        if kind == "place":
            value += "".join(f". {i18n.field(L, c.request_type, k)['label']}: {c.candidates[k]}" for k in c.heard_places() if k != c.current_field)
        return i18n.ui(L, "confirm_value", label=fd["label"], value=value), yes_no(L)

    if step == "SUMMARY":
        text = i18n.ui(L, "summary", summary=summary_text(c))
        ch = [{"label": i18n.ui(L, "all_ok"), "value": i18n.ui(L, "yes")}] + [
            {"label": i18n.ui(L, "change_label", label=rt["fields"][f["key"]]["label"]), "value": f"change:{f['key']}"} for f in c.field_defs()
        ]
        return text, ch

    if step == "LETTER_LANG":
        ch = letter_lang_choices(L)
        return f"{i18n.ui(L, 'letter_lang_question')} {_numbered(L, [x['label'] for x in ch])}", ch

    if step == "REVIEW" and c.letter:
        text = i18n.ui(L, "review", readback=c.letter.readback)
        return text, [{"label": i18n.ui(L, "review_ok"), "value": "__fine__"}, {"label": i18n.ui(L, "review_change"), "value": "__change__"}]

    if step == "DONE":
        docs = " ".join(f"{i}. {spoken(d)}." for i, d in enumerate(rt["documents"], 1))
        text = i18n.ui(L, "done", office=spoken(rt["office"]), docs=docs)
        if c.fields.get("mobile", "-") != "-":
            text += " " + i18n.ui(L, "whatsapp_sent")
        if c.pending_types:
            nxt = i18n.rtype(L, c.pending_types[0])["title"]
            return f"{text} {i18n.ui(L, 'second_problem', title=nxt)}", yes_no(L)
        return text, [{"label": i18n.ui(L, "new_letter"), "value": "__restart__"}]

    return "…", []


def question_node(s: TurnState) -> dict:
    c = s["conv"]
    notes = s.get("notes", [])
    if s.get("say_only"):
        return {"reply": " ".join(notes), "choices": s.get("choices", []), "last": "question"}
    text, choices = build(c, s)
    return {"reply": " ".join(notes + [text]), "choices": choices, "last": "question"}
