"""Drafter agent: formal letter in the office language from confirmed facts only; read-back in the user's language."""
import hashlib
import json
import logging
import re
from collections import defaultdict
from datetime import date

from pydantic import BaseModel

from app import config
from app.graph.state import Conv, Letter, TurnState
from app.services import eligibility, i18n, llm

log = logging.getLogger("cheppu.drafter")
_SAMPLE = re.compile(r"\s*\(SAMPLE - verify before use\)")


def _vars(c: Conv, lang: str) -> dict:
    v = defaultdict(str, {**eligibility.facts(c, lang), **c.fields})
    rel = c.extras.get("relation")
    same_person = c.fields.get("beneficiary_name") == c.fields.get("applicant_name")
    # Rule-based relation words are Telugu; only use them in a letter of the same script.
    if rel and not same_person and (not i18n.script_langs(rel) or lang in i18n.script_langs(rel) or (lang, i18n.script_langs(rel)) == ("mr-IN", {"hi-IN"})):
        v["relation_phrase"] = i18n.letter(lang, "relation_phrase", relation=rel)
    else:
        v["relation_phrase"] = ""
    kind = c.extras.get("issue_kind")
    v["issue_phrase"] = i18n.letter(lang, {"water": "issue_water", "light": "issue_light"}.get(kind, "issue_generic"))
    return v


def _frame(c: Conv, lang: str) -> dict:
    rt = i18n.rtype(lang, c.request_type)
    f = defaultdict(str, c.fields)
    office = _SAMPLE.sub("", rt["office"])
    if c.request_type in ("water_or_streetlight_complaint", "job_card"):  # panchayat office, in the village itself
        where = i18n.letter(lang, "to_village", village=f["village"])
    else:
        where = i18n.letter(lang, "to_mandal", mandal=f["mandal"])
    return {
        "lang": lang,
        "date": date.today().strftime("%d-%m-%Y"),
        "from_lines": [f["applicant_name"], i18n.letter(lang, "from_line2", village=f["village"], mandal=f["mandal"]), i18n.letter(lang, "from_line3", district=f["district"])],
        "to": f"{office}, {where}, {i18n.letter(lang, 'to_district', district=f['district'])}",
        "enclosures": [_SAMPLE.sub("", d) for d in rt["documents"]],
        "signer": f["applicant_name"],
    }


def _readback(c: Conv) -> str:
    """Simple spoken summary in the USER's language, whatever language the letter is in."""
    L = c.lang
    rt = i18n.rtype(L, c.request_type)
    f = defaultdict(str, c.fields)
    subject = rt["subject"].format_map(_vars(c, L))
    office = _SAMPLE.sub("", rt["office"]).split(",")[0]
    if "since_when" in f:
        said = [f["since_when"], f["description"]]
    else:  # services without a "since when": the answers particular to this service, then the village
        known = {"mobile", "applicant_name", "village", "mandal", "district"}
        said = [*eligibility.facts(c, L).values()][:1] + [c.fields[d["key"]] for d in c.field_defs() if d["key"] in c.fields and d["key"] not in known] + [f["village"]]
    return i18n.ui(L, "readback", office=office, name=f["applicant_name"], subject=subject, since=said[0], description=", ".join(said[1:]))


def draft_template(c: Conv) -> Letter:
    lang = c.letter_lang or c.lang
    rt = i18n.rtype(lang, c.request_type)
    v = _vars(c, lang)
    # Answers to questions an admin added are not in the letter's text: list them under it.
    added = [f"{f['label']}: {c.fields[k]}" for k, f in rt["fields"].items() if k.startswith("x_") and c.fields.get(k, "-") != "-"]
    return Letter(subject=rt["subject"].format_map(v), body="\n\n".join([rt["body"].format_map(v), *(["\n".join(added)] if added else [])]), readback=_readback(c), **_frame(c, lang))


class LLMDraft(BaseModel):
    subject: str
    body: str
    readback: str
    from_lines: list[str]
    signer: str


def _digits(s: str) -> set[str]:
    return set(re.findall(r"\d+", s))


_DISTRICT = re.compile(r"(?<![\u0c00-\u0c7f])జిలా(?=లో|కు|కి|ల|[^\u0c00-\u0c7f]|$)")  # not the name జిలానీ


def _spell(s: str) -> str:
    """A slip seen in a Telugu letter: "district" is జిల్లా."""
    return _DISTRICT.sub("జిల్లా", s)


def draft_llm(c: Conv) -> Letter:
    lang = c.letter_lang or c.lang
    tmpl = draft_template(c)
    facts = {**eligibility.facts(c, "en-IN"), **c.fields}
    if c.extras.get("relation"):
        facts["relation_of_beneficiary_to_applicant"] = c.extras["relation"]
    if c.extras.get("issue_kind"):
        facts["issue"] = c.extras["issue_kind"]
    system = (
        "You draft formal application letters to Indian government offices for rural citizens. "
        "Use ONLY the confirmed facts given. Never invent names, dates, amounts, numbers, scheme names, rules or laws. "
        f"Write the letter in {i18n.pack(lang)['name_en']} ({lang}). The facts may be in another language or script: "
        "translate descriptions faithfully and transliterate names and places into the letter's script (do not translate names). "
        "Return: subject (one line); body (2-4 short formal paragraphs, no salutation, no signature, no From/To); "
        "from_lines (3 lines: applicant name, village + mandal, district, transliterated); signer (applicant name, transliterated); "
        f"readback: a short, very simple spoken summary of the letter in {i18n.pack(c.lang)['name_en']} ({c.lang}) "
        "for someone who cannot read."
    )
    user = (
        f"Letter type: {i18n.rtype('en-IN', c.request_type)['title']}\nAddressed to: {tmpl.to}\nConfirmed facts (JSON): {facts}\n"
        f"Reference letter you may improve but must stay faithful to:\nSubject: {tmpl.subject}\n{tmpl.body}"
    )
    d = llm.json_call(system, user, LLMDraft, max_tokens=2000, models=config.GEMINI_DRAFT_MODELS)
    allowed = _digits(" ".join(map(str, facts.values()))) | _digits(tmpl.to)
    if _digits(d.subject + d.body + d.readback + " ".join(d.from_lines)) - allowed:
        raise ValueError("draft introduced numbers not in the confirmed facts")
    if len(d.from_lines) != 3 or not d.signer.strip():
        raise ValueError("draft missing sender lines")
    return tmpl.model_copy(update={"subject": _spell(d.subject), "body": _spell(d.body), "readback": _spell(d.readback), "from_lines": [_spell(x) for x in d.from_lines], "signer": d.signer})


def draft(c: Conv) -> Letter:
    if config.USE_LLM:
        try:
            return draft_llm(c)
        except Exception as e:
            log.warning("drafter LLM failed, using template: %s", e)
    return draft_template(c)


def official(c: Conv) -> Letter | None:
    """The service's own government form with the citizen's answers in it; None when it has none, then a letter is written."""
    from app.services import store, templates

    try:
        tid = templates.official_form(c.request_type)
        t = store.get_template(tid) if tid else None
        if not t:
            return None
        values = templates.service_values(c.request_type, t["data"], {**eligibility.facts(c, "en-IN"), **c.fields})
    except Exception as e:
        log.warning("official form of %s not usable, writing a letter: %s", c.request_type, e)
        return None
    return draft_template(c).model_copy(update={"template_id": tid, "values": values})


def _facts_key(c: Conv) -> str:
    facts = [c.request_type, c.lang, c.letter_lang, date.today().isoformat(), c.fields, c.extras, c.eligibility]
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()


def drafter_node(s: TurnState) -> dict:
    c = s["conv"]
    if c.request_type.startswith("tpl_"):  # admin-uploaded form: fill it, no letter to draft
        from app.services import templates

        c.letter = templates.as_letter(c)
        return {"last": "drafter"}
    key = _facts_key(c)
    if c.letter is None or c.letter_key != key:
        c.letter, c.letter_key = official(c) or draft(c), key
    return {"last": "drafter"}
