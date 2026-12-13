"""Planner: the only coordinator. Routes each turn through the agents; agents never call each other."""
import difflib
import re

from langgraph.graph import END, START, StateGraph

from app import config
from app.config import REQUEST_TYPES, field_def
from app.graph.classifier import classifier_node, classify_rules
from app.graph.confirmer import confirmer_node, no_words, yes_words
from app.graph.drafter import drafter_node
from app.graph.extractor import extractor_node, issue_kind
from app.graph.question import question_node
from app.graph.state import CONFIRM_KINDS, Conv, TurnState
from app.services import eligibility, i18n, store
from app.services.privacy import redact

_SPLIT = re.compile(r"[\s,.!?;:।]+")
_COMMON = ("applicant_name", "village", "mandal", "district", "mobile")
NO_CAMERA = ("phone", "whatsapp")  # channels with no verification screen for the ID photo


def _has(low: str, toks: set[str], phrases: list[str]) -> bool:
    """Multi-word phrases match as substrings, single words only as whole tokens."""
    return any((p.lower() in low) if " " in p else (p.lower() in toks) for p in phrases)


def detect_command(text: str, lang: str = i18n.DEFAULT) -> str | None:
    low = text.strip().lower()
    toks = [t for t in _SPLIT.split(low) if t]
    if not toks:
        return None
    if re.search(r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+days?\s+back\b", low):
        return None
    tset = set(toks)
    for kind in ("delete", "restart", "stop", "back", "repeat", "print"):
        for phrase in i18n.commands(lang, kind):
            p = phrase.lower().strip()
            if " " in p:  # multi-word phrases (some are stems, e.g. "డేటా తొలగించ") inside a short utterance
                if p in low and len(toks) <= 6:
                    return kind
            elif len(toks) <= 3 and p in tset:
                return kind
    return None


def advance(c: Conv) -> None:
    """Eligibility questions first, then the next missing field (confirming heard candidates), then SUMMARY.
    Someone who only wants to be told when the rules change gives a number and a name (extras "notify"); planner() ends that at SUMMARY."""
    notify = c.extras.get("notify")
    if not notify and (key := eligibility.next_key(c)):
        c.current_field, c.step = key, "ELIGIBILITY"
        return
    if c.extras.get("self") and not c.extras.get("relation") and not c.extras.get("relation_present") and "applicant_name" in c.fields and "beneficiary_name" in {f["key"] for f in c.field_defs()}:
        c.fields.setdefault("beneficiary_name", c.fields["applicant_name"])
    for key in _notify_missing(c) if notify else c.missing():
        kind = field_def(c.request_type, key)["kind"]
        if key in c.candidates:
            if kind == "place" and (unheard := c.unheard_places()):  # hear them all first: they are read back as one question
                c.current_field, c.step = unheard[0], "COLLECT"
                return
            if kind in CONFIRM_KINDS or kind == "place":
                c.current_field, c.step = key, "CONFIRM_VALUE"
                return
            c.fields[key] = c.candidates.pop(key)
            continue
        c.current_field, c.step = key, "COLLECT"
        return
    c.current_field, c.step = None, "SUMMARY"


def _notify_missing(c: Conv) -> list[str]:
    if c.fields.get("mobile") == "-":  # no number: nobody to call, so no name is needed either
        return []
    return [k for k in ("mobile", "applicant_name") if k not in c.fields]


def _leave_form(c: Conv, notify: bool) -> None:
    """The person cannot apply: keep what they came for (services/intents.py calls them back when that changes) and ask what else they need.
    A number and name they gave are offered again, and still confirmed, when they start another form."""
    from app.services import intents

    intents.note(c, notify=int(notify))
    heard = {k: v for k, v in c.fields.items() if k in ("mobile", "applicant_name") and v != "-"}
    c.request_type, c.fields, c.candidates, c.extras, c.eligibility, c.current_field, c.step, c.fails, c.intent_id = None, {}, heard, {}, {}, None, "DESCRIBE", 0, None


def _load_household(c: Conv) -> bool:
    """After the mobile number is confirmed: if people are saved on it, ask which one this form is for.
    Only on a call or chat from that number: anyone can type a number at a kiosk, and must not be shown who is saved on it."""
    mobile = c.fields.get("mobile", "-")
    if mobile == "-" or mobile != c.own_mobile:
        return False
    try:
        c.members = store.members(mobile)
    except Exception:  # the form must still work if the profile store is down
        c.members = []
    if not c.members:
        return False
    c.current_field, c.step, c.fails = None, "MEMBER", 0
    return True


def _known_person(c: Conv) -> list[str]:
    """Kiosk and website: someone who gives both a number and a name saved on it is that person. Nothing is said when it does not match."""
    mobile, name = c.fields.get("mobile", "-"), c.fields.get("applicant_name", "").casefold()
    if c.members or c.member_id or mobile == "-" or not name or c.extras.get("notify"):
        return []
    try:
        found = store.members(mobile)
    except Exception:  # the form must still work if the profile store is down
        return []
    m = next((m for m in found if difflib.SequenceMatcher(None, m["name"].casefold(), name).ratio() >= .85), None)
    if not m:
        return []
    c.members, c.member_id = [m], m["id"]
    _prefill(c)
    return _loaded(c, m)


def _loaded(c: Conv, m: dict) -> list[str]:
    from app.services.profiles import reapply_note  # applied before and was rejected: say what to fix this time

    again = reapply_note(c.lang, c.member_id, c.request_type)
    return [i18n.ui(c.lang, "member_loaded", name=m["name"])] + ([again] if again else [])


def _prefill(c: Conv) -> None:
    m = next((m for m in c.members if m["id"] == c.member_id), None)
    keys = {f["key"] for f in c.field_defs()}
    for k, v in (m or {}).get("details", {}).items():
        if k in keys and k not in c.fields and v:
            c.fields[k] = v
            c.candidates.pop(k, None)


def _ask(notes: list[str] | None = None, **kw) -> dict:
    return {"next": "question", "notes": notes or [], **kw}


def _not_heard(c: Conv) -> dict:
    c.fails += 1
    notes = [i18n.ui(c.lang, "not_heard")]
    if c.fails % 3 == 0:  # the same question three times over: a person can help better
        notes.append(i18n.ui(c.lang, "need_person"))
        if config.OFFICE_HELPLINE.strip():
            notes.append(i18n.ui(c.lang, "call_office", h=config.OFFICE_HELPLINE.strip()))
    return _ask(notes)


def _eligible_note(c: Conv) -> list[str]:
    """Said once, when the last eligibility question is answered."""
    if c.step in ("ELIGIBILITY", "NOT_ELIGIBLE") or not c.eligibility.get("answers"):
        return []
    return [i18n.ui(c.lang, "office_checks" if eligibility.has_unsure(c) else "eligible_ok")]


def _forget_request(c: Conv) -> None:
    """Not this service: drop what was heard for it. A reported danger stays urgent, and the number they call from stays known."""
    c.request_type, c.pending_types, c.eligibility, c.step = None, [], {}, "DESCRIBE"
    c.candidates = {k: v for k, v in c.candidates.items() if k == "mobile"}
    c.extras = {k: v for k, v in c.extras.items() if k == "danger"}


def _start_form(c: Conv) -> dict:
    """The person agreed to the service and to what was read back with it: use those facts and ask only what is missing."""
    c.fails = 0
    eligibility.use_heard(c)
    for f in c.field_defs():
        if f["key"] in c.candidates and f["kind"] not in CONFIRM_KINDS:
            c.fields[f["key"]] = c.candidates.pop(f["key"])
    if c.eligibility.get("answers") and eligibility.failure(c):
        c.step = "NOT_ELIGIBLE"
        return _ask()
    advance(c)
    return _ask(_eligible_note(c))


def _set_type(c: Conv, rtype: str, pending: list[str] | None = None) -> None:
    c.request_type, c.pending_types, c.fails, c.eligibility = rtype, pending or [], 0, {}


def _label(c: Conv, key: str) -> str:
    return i18n.field(c.lang, c.request_type, key)["label"]


def _start_edit(c: Conv, key: str) -> dict:
    c.fields.pop(key, None)
    c.candidates.pop(key, None)
    c.letter, c.letter_lang = None, None
    c.current_field, c.step, c.fails = key, "COLLECT", 0
    return _ask([i18n.ui(c.lang, "lets_change", label=_label(c, key))])


def _ask_which(c: Conv) -> dict:
    c.step = "SUMMARY"
    return _ask([i18n.ui(c.lang, "which_change")])


def _switch_lang(c: Conv, lang: str | None) -> list[str]:
    if lang and lang in i18n.LANGS and lang != c.lang:
        c.lang = lang
        if c.verification:
            from app.services import verify

            # Rule-based explanations are UI copy, not citizen-entered answers.
            # Rebuild them from the same recorded facts without re-running a check.
            official = verify._official(c)
            if official:
                c.verification.update({key: official[key] for key in ("reason", "criteria")})
        if c.letter:
            # Refresh the spoken review, preserving the chosen PDF language and facts.
            from app.graph.drafter import _readback

            c.letter.readback = _readback(c)
        return [i18n.ui(lang, "language_switched", language=i18n.name(lang))]
    return []


def _on_start(s: TurnState) -> dict:
    c, text, event = s["conv"], s.get("text", "").strip(), s.get("event", "text")
    if event == "start":
        c.step = "DESCRIBE"
        return _ask(greet=True, no_history=True)
    if event == "resume":
        return _ask([i18n.ui(c.lang, "welcome_back")] if c.paused else [], no_history=True)
    if event == "lang":  # tapped the language switcher
        return _ask(_switch_lang(c, s.get("lang")), no_history=True)
    if event == "silence":
        c.silences += 1
        if c.silences >= 2:
            c.silences, c.paused = 0, True
            return _ask([i18n.ui(c.lang, "silent_pause")], say_only=True, no_history=True)
        return _ask(ask_example=True, no_history=True)
    c.silences = 0
    c.paused = False

    # Language is fixed by the user's explicit choice at the start; never switch from what they say.
    notes: list[str] = []

    cmd = detect_command(text, c.lang)
    if cmd == "delete":
        return _ask([i18n.ui(c.lang, "deleted")], say_only=True, deleted=True, no_history=True)
    if cmd == "restart" or text == "__restart__":
        new = Conv(id=c.id, step="DESCRIBE", lang=c.lang, transcript=c.transcript, channel=c.channel, own_mobile=c.own_mobile, lang_chosen=c.lang_chosen)
        return {"conv": new, **_ask(greet=True, no_history=True)}
    if cmd == "stop":
        c.paused = True
        return _ask([i18n.ui(c.lang, "stopped")], say_only=True, no_history=True)
    if cmd == "back":
        if not c.history:
            return _ask([i18n.ui(c.lang, "first_question")], no_history=True)
        new = Conv(**{**c.history[-1], "history": c.history[:-1], "lang": c.lang, "transcript": c.transcript, "intent_id": c.intent_id, "case_keys": c.case_keys})
        return {"conv": new, **_ask([i18n.ui(c.lang, "go_back")], no_history=True)}
    if cmd == "print" and c.step == "DONE" and c.letter:
        return _ask([i18n.ui(c.lang, "print_ok")], say_only=True, no_history=True, action="print")
    if cmd == "repeat":
        if c.last_reply:
            return _ask([c.last_reply], say_only=True, no_history=True, choices=c.last_choices)
        return _ask(no_history=True)

    if len(text) < 2 and not text.isdigit():  # "1" is a valid numbered choice
        return _not_heard(c)
    # A question interrupts collection; it must never become a name, address or confirmation.
    if "?" in text or re.match(r"^(?:what|which|where|when|why|how|who|can i|do i|am i|is there)\b|\beligib", text, re.I) or set(_SPLIT.split(text)) & {"ఏమిటి", "ఎక్కడ", "ఎప్పుడు", "ఎంత", "ఎలా", "ఎందుకు", "क्या", "कहाँ", "कब", "कितना", "कैसे", "क्यों"}:
        try:
            from app.services import phone_lookup

            answer = phone_lookup.answer(redact(text), c.lang, c.channel)
        except Exception:
            answer = i18n.ui(c.lang, "rag_unknown")
        if types := classify_rules(text).types:
            from app.services import intents

            intents.asked(c.id, c.channel, c.lang, types[0], c.own_mobile or c.fields.get("mobile"), c.fields.get("applicant_name"))
            if c.channel == "whatsapp" and c.step == "DESCRIBE":  # a question about a service leads into its form
                _set_type(c, types[0], types[1:])
                c.step = "CONFIRM_TYPE"
        return _ask([answer or i18n.ui(c.lang, "rag_unknown")], no_history=True)
    if c.step == "GREET":
        c.step = "DESCRIBE"
    if c.step == "DESCRIBE":
        if text in REQUEST_TYPES:  # tapped a type button
            _set_type(c, text)
            advance(c)
            return _ask(notes)
        return {"next": "confirmer" if c.last_choices else "classifier", "notes": notes}
    if c.step == "ELIGIBILITY":
        outcome = eligibility.answer(c, text)
        if outcome is None and c.fails >= 2:  # third time: leave it to the office instead of asking for ever
            outcome = eligibility.answer(c, eligibility.UNSURE)
        if outcome is None:
            return _not_heard(c)
        c.fails = 0
        if outcome == "fail":
            c.step = "NOT_ELIGIBLE"
            return _ask(notes)
        advance(c)
        return _ask(notes + _eligible_note(c))
    if c.step == "COLLECT":
        # The verification gate is waiting: 'later' skips it and the pending question follows.
        if config.VERIFY_DOCS and c.verification.get("stage") == "asked":
            from app.services import verify

            if verify.is_later(text):
                verify.later(c)
                return _ask()
        if text.startswith("change:") or text in REQUEST_TYPES or text.startswith("__"):
            return _not_heard(c)
        if c.current_field == "mobile" and set(_SPLIT.split(text.lower())) & no_words(c.lang):  # no mobile: no WhatsApp, no saved profile
            c.fields["mobile"] = "-"
            advance(c)
            return _ask(notes)
        return {"next": "extractor", "extract_mode": "field", "notes": notes}
    if c.step == "LETTER_LANG":
        code = text if text in i18n.LANGS else i18n.lang_from_answer(text)
        if code:
            c.letter_lang, c.step, c.fails = code, "DRAFT", 0
            return {"next": "drafter", "notes": notes}
        return {"next": "confirmer", "notes": notes}
    if c.step == "DRAFT":
        return {"next": "drafter"}
    return {"next": "confirmer", "notes": notes}


def _after_classify(s: TurnState) -> dict:
    c, cl = s["conv"], s["classification"]
    if not cl["types"]:
        c.fails += 1
        if cl.get("vague") or len([t for t in _SPLIT.split(s.get("text", "")) if t]) < 3:  # "hello", "I have a problem": just ask again with an example
            return _ask(ask_example=True)
        c.fails = max(c.fails, 2)  # show what Cheppu can do, numbered
        return _ask([i18n.ui(c.lang, "unsupported")])
    _set_type(c, cl["types"][0], cl["types"][1:])
    c.step = "CONFIRM_TYPE"
    return {"next": "extractor", "extract_mode": "all"}


def _merge(c: Conv, ext: dict, refresh_implied: bool = False) -> None:
    c.extras.update(ext.get("extras", {}))
    for k, v in ext.get("fields", {}).items():
        if not v:
            continue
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
        _merge(c, ext)  # all of it is read back with the service (question.py), and used only after a yes
        c.eligibility["heard"] = {**eligibility.said(c.request_type, s.get("text", "")), **ext.get("answers", {})}
        return _ask()
    key = c.current_field
    if not ext.get("fields", {}).get(key):
        return _not_heard(c)
    c.candidates.pop(key, None)
    c.fields.pop(key, None)  # we are collecting this field again: any old value is stale
    if key == "village" and not ext.get("implied"):
        for dependent in ("mandal", "district"):
            c.fields.pop(dependent, None)
            c.candidates.pop(dependent, None)
    _merge(c, ext, refresh_implied=True)
    c.fails = 0
    kind = field_def(c.request_type, key)["kind"]
    if kind == "place":
        advance(c)  # the next place, or all of them read back as one question
    elif kind not in CONFIRM_KINDS:
        c.fields[key] = c.candidates.pop(key)  # taken as said; the summary reads it back
        advance(c)
    else:
        c.step = "CONFIRM_VALUE"
    notes = []
    if key == "applicant_name" and key in c.fields and (notes := _known_person(c)):
        advance(c)
    return _after_who(c, key, _ask(notes)) if key in c.fields else _ask(notes)


def _intent(d: dict, lang: str) -> dict:
    """Map tapped buttons onto yes / no / change intents."""
    if d["intent"] == "choice":
        v = d["value"]
        if v == "__fine__":
            return {"intent": "yes", "fine": True}
        if v == "__change__":
            return {"intent": "change", "field": None}
        if v.lower() in yes_words(lang):
            return {"intent": "yes", "fine": False}
        if v.lower() in no_words(lang):
            return {"intent": "no", "rest": ""}
        if v.startswith("change:"):
            return {"intent": "change", "field": v.split(":", 1)[1]}
    return d


def _checks_id(c: Conv) -> bool:
    """A benefit or a record needs proof of who is asking. A complaint does not: anyone may report a broken street light."""
    return config.VERIFY_DOCS and REQUEST_TYPES.get(c.request_type, {}).get("identity_check", True)


def _after_who(c: Conv, key: str, out: dict) -> dict:
    """The instant 'who the problem is about' is confirmed, the eligibility check runs — long
    before the letter. The conversation HOLDS here: only the verification ask is spoken (the
    next field question waits), the kiosk opens the photo sheet, and the pending question is
    asked again once the check is done or skipped."""
    if not _checks_id(c) or c.verification.get("stage") or c.extras.get("notify") or c.channel in NO_CAMERA:
        return out
    who = "beneficiary_name" if any(f["key"] == "beneficiary_name" for f in c.field_defs()) else "applicant_name"
    if key != who:
        return out
    from app.services import verify

    line = verify.gate(c)
    return _ask([*out["notes"], line], say_only=True, action="verify", choices=[{"label": verify.later_label(c), "value": "__later__"}])


def _after_confirm(s: TurnState) -> dict:
    c, text = s["conv"], s.get("text", "")
    d = _intent(s["decision"], c.lang)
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
            return _start_form(c)
        if it == "no":
            before, more = c.extras.get("original", ""), d.get("rest") or ""
            c.fails += 1
            _forget_request(c)
            if len(more.split()) >= 3:  # "no, she is 63 years old": hear it again with the correction
                return {"next": "classifier", "text": f"{before}. {more}" if before else more}
            return _ask([i18n.ui(c.lang, "ok")])
        if len([t for t in _SPLIT.split(text) if t]) > 3:  # user re-described the problem
            _forget_request(c)
            return {"next": "classifier"}
        return _not_heard(c)

    if step == "NOT_ELIGIBLE":
        if it == "yes":  # the office decides, so the person may still apply; the admin sees what did not match
            c.eligibility["result"], c.fails = "override", 0
            advance(c)
            return _ask()
        if it == "no":
            c.step, c.fails = "NOTIFY", 0
            return _ask()
        return _not_heard(c)

    if step == "NOTIFY":  # "shall we tell you when this changes?"
        if it == "yes":
            c.extras["notify"], c.fails = "1", 0
            advance(c)
            return _ask()
        if it == "no":
            _leave_form(c, notify=False)
            return _ask([i18n.ui(c.lang, "ok")])
        return _not_heard(c)

    if step == "CONFIRM_VALUE":
        key = c.current_field
        if it == "yes":
            for k in (c.heard_places() if field_def(c.request_type, key)["kind"] == "place" else [key]):
                c.fields[k] = c.candidates.pop(k)
            c.fails = 0
            if key == "mobile" and not c.extras.get("notify") and _load_household(c):
                return _ask()
            notes = _known_person(c) if key == "mobile" else []
            advance(c)
            return _after_who(c, key, _ask(notes))
        rejected = c.candidates.get(key, "")  # remember a rejected place so the same wrong match is never offered again
        if it == "no" and not d.get("rest"):
            c.candidates.pop(key, None)
            if field_def(c.request_type, key)["kind"] == "place":
                c.extras[f"raw_{key}"] = rejected
                for k in c.heard_places():  # they came with the place that was wrong
                    c.candidates.pop(k)
            c.step = "COLLECT"
            return _ask([i18n.ui(c.lang, "say_correct")])
        if it == "no":  # "no, Seetharampuram": the rest is the corrected value
            c.extras[f"raw_{key}"] = rejected
            c.step = "COLLECT"
            return {"next": "extractor", "extract_mode": "field", "text": d["rest"]}
        from app.graph.extractor import validate_candidate
        correction = validate_candidate(text, key, c)
        if len(text.split()) <= 4 and correction and not any(w in text.lower().split() for w in no_words(c.lang) | yes_words(c.lang)):
            c.extras[f"raw_{key}"] = rejected
            c.step = "COLLECT"
            return {"next": "extractor", "extract_mode": "field", "text": text}
        return _not_heard(c)  # unclear: ask the same confirmation again, never save it as the value

    if step == "MEMBER":
        if it == "choice" and str(d["value"]).startswith("member:"):
            which = d["value"].split(":", 1)[1]
            notes = []
            if which != "new" and which.isdigit() and int(which) < len(c.members):
                c.member_id = c.members[int(which)]["id"]
                _prefill(c)
                notes = _loaded(c, c.members[int(which)])
            else:
                c.member_id = None
            c.fails = 0
            advance(c)
            return _ask(notes)
        return _not_heard(c)

    if step == "LETTER_LANG":
        if it == "choice" and d["value"] in i18n.LANGS:
            c.letter_lang, c.step, c.fails = d["value"], "DRAFT", 0
            return {"next": "drafter"}
        if it == "yes":  # "yes" = my own language
            c.letter_lang, c.step, c.fails = c.lang, "DRAFT", 0
            return {"next": "drafter"}
        return _not_heard(c)

    if step in ("SUMMARY", "REVIEW"):
        if it == "change":
            return _start_edit(c, d["field"]) if d.get("field") else _ask_which(c)
        if step == "SUMMARY":
            # Identity verification gate (VERIFY_DOCS, default on): runs once between the confirmed
            # summary and the letter. The later-words check runs first — a tapped "__later__"
            # button arrives as plain text too.
            from app.services import verify

            v = c.verification
            if _checks_id(c) and it == "yes" and c.channel in NO_CAMERA and v.get("stage") not in ("done", "skipped"):
                # A phone call or a WhatsApp chat has no verification screen to take the photo on: skip the
                # check as "later" (the office verifies) and write the letter.
                verify.later(c)
                c.letter_lang, c.step, c.fails = c.lang, "DRAFT", 0
                return {"next": "drafter"}
            if _checks_id(c) and v.get("stage") == "asked" and verify.is_later(s.get("text", "")):
                verify.later(c)  # "I'll do it later": pass the check and write the letter as before
                c.letter_lang, c.step, c.fails = c.lang, "DRAFT", 0
                return {"next": "drafter"}
            if _checks_id(c) and it == "yes" and v.get("stage") not in ("done", "skipped"):
                choices = [{"label": i18n.ui(c.lang, "yes"), "value": i18n.ui(c.lang, "yes")},
                           {"label": verify.later_label(c), "value": "__later__"}]
                if v.get("stage") == "asked":  # yes at the verify prompt: the photo happens on the screen
                    return _ask([verify._p(c, "use_screen", doc=verify._doc_display(v.get("required_doc", "any")))],
                                say_only=True, no_history=True, choices=choices, action="verify")
                return _ask([verify.gate(c)], say_only=True, choices=choices, action="verify")  # eligibility + the ask
            if it == "yes":
                c.letter_lang, c.step, c.fails = c.lang, "DRAFT", 0
                return {"next": "drafter"}
            if it == "no":
                return _ask_which(c)
            return _not_heard(c)
        # REVIEW asks "is the letter right?": yes / fine / "nothing to add" = done, no = ask what to change.
        # Anything else the citizen says is FEEDBACK about the letter — never "didn't hear":
        # route it to the change flow so the extractor can work with it.
        if it == "yes" or text.lower().strip(" ,.!?।") in {w.lower() for w in i18n.words(c.lang, "nothing_more")}:
            c.step, c.fails = "DONE", 0
            return _ask()
        if it == "no":
            return _ask_which(c)
        if len(text.split()) >= 2:  # real feedback, not a stray sound: treat as a change request
            return _ask_which(c)
        return _not_heard(c)

    if step == "DONE":
        if c.pending_types and it == "yes":
            nxt = c.pending_types.pop(0)
            keep = {k: v for k, v in c.fields.items() if k in _COMMON}
            c.request_type, c.fields, c.candidates, c.letter, c.letter_lang, c.eligibility = nxt, keep, {}, None, None, {}
            orig = c.extras.get("original", "")
            c.extras = {"original": orig}
            _prefill(c)
            if nxt == "water_or_streetlight_complaint":
                if kind := issue_kind(orig):
                    c.extras["issue_kind"] = kind
            advance(c)
            return _ask([i18n.ui(c.lang, "lets_write", title=i18n.rtype(c.lang, nxt)["title"])])
        if c.pending_types and it == "no":
            c.pending_types = []
            return _ask([i18n.ui(c.lang, "thanks")], say_only=True)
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
    c = out.get("conv") or s["conv"]
    if c.step == "SUMMARY" and c.extras.get("notify"):  # the number and name are in
        reachable = c.fields.get("mobile", "-") != "-"
        _leave_form(c, notify=reachable)
        out = _ask([i18n.ui(c.lang, "notify_ok" if reachable else "ok")])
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


def _log(c: Conv, role: str, text: str) -> None:
    import time

    c.transcript.append({"role": role, "text": text, "step": c.step, "lang": c.lang, "at": round(time.time(), 1)})


def run_turn(conv: Conv, text: str = "", event: str = "text", lang: str | None = None) -> dict:
    if event == "text" and text.strip():
        _log(conv, "user", text.strip())
    elif event == "silence":
        _log(conv, "user", "(silence)")
    before = conv.snapshot()
    out = GRAPH.invoke({"conv": conv, "text": text, "event": event, "lang": lang, "last": None, "notes": []})
    c: Conv = out["conv"]
    if not out.get("no_history") and (c.step, c.current_field) != (before["step"], before["current_field"]):
        c.history = (c.history + [before])[-20:]
    c.last_reply, c.last_choices = out["reply"], out.get("choices", [])
    if event != "resume":
        _log(c, "cheppu", out["reply"])
    return out
