"""The questions, office and documents of a built-in service, as an admin changed them in /admin Services.

The service folder (data/services/<key>) holds the original. Changes are saved in the `settings` table under "form:<key>"
and laid over it, so web, phone and WhatsApp ask the new questions at once and "reset" goes back to the folder.
"""
import copy
import logging
import re

from app import config
from app.services import i18n, rag, store, templates

log = logging.getLogger("cheppu.service_forms")
CORE = {"mobile", "applicant_name", "village", "mandal", "district"}  # every letter and profile needs these
KINDS = ("free", "name", "number", "phone")  # an added question; "place" belongs to village, mandal and district
MAX_FIELDS = 25
_SAMPLE = " (SAMPLE - verify before use)"
_base: dict[str, tuple[list, dict]] = {}  # service -> (fields, text per language) from its folder


def _original(service: str) -> tuple[list, dict]:
    if service not in _base:
        _base[service] = (copy.deepcopy(config.REQUEST_TYPES[service]["fields"]),
                          {lang: copy.deepcopy(i18n.rtype(lang, service)) for lang in i18n.LANGS})
    return _base[service]


def fixed(service: str) -> set[str]:
    """Fields that cannot be removed or change kind: the letter is written with them."""
    fields, text = _original(service)
    used = {k for t in text.values() for k in re.findall(r"{(\w+)}", t["subject"] + t["body"])}
    return CORE | (used & {f["key"] for f in fields})


def view(service: str) -> dict:
    t, lock = i18n.rtype("en-IN", service), fixed(service)
    return {"office": t["office"], "documents": t["documents"], "changed": bool(store.get_setting(f"form:{service}")),
            "fields": [{"key": f["key"], "kind": f["kind"], "label": t["fields"][f["key"]]["label"], "question": t["fields"][f["key"]]["question"],
                        "example": t["fields"][f["key"]].get("example", ""), "fixed": f["key"] in lock} for f in config.REQUEST_TYPES[service]["fields"]]}


def _apply(service: str, saved: dict | None) -> None:
    fields, text = _original(service)
    rt = config.REQUEST_TYPES[service]
    rt["fields"] = saved["fields"] if saved else copy.deepcopy(fields)
    for lang in i18n.LANGS:
        i18n.pack(lang)["types"][service] = {**copy.deepcopy(text[lang]), **(saved["text"][lang] if saved else {})}
    rt["office_en"] = i18n.rtype("en-IN", service)["office"]


def load_all() -> None:
    for service in [k for k, v in config.REQUEST_TYPES.items() if not v.get("template_id")]:
        try:
            if saved := store.get_setting(f"form:{service}"):
                _apply(service, saved)
        except Exception as e:  # DB down or an old shape: the folder's own questions still work
            log.warning("could not load the form of %s: %s", service, e)


def reset(service: str) -> dict:
    store.set_setting(f"form:{service}", None)
    return _changed(service, None)


def _changed(service: str, saved: dict | None) -> dict:
    """Use the new form everywhere: the questions, free-question answers, and the people rejected for a document it no longer asks for."""
    from app.services import intents

    before = i18n.rtype("en-IN", service)["documents"]
    _apply(service, saved)
    intents.documents_changed(service, before, i18n.rtype("en-IN", service)["documents"])
    rag.sync_later()
    intents.sweep_later()
    return view(service)


def save(service: str, fields: list[dict], office: str, documents: list[str]) -> dict:
    """fields: [{key, label, question, kind, example}] in the order asked; a new one has no key. English (or any language)
    in, every language out. Raises ValueError with what to fix; RuntimeError when the new text could not be translated."""
    now = {f["key"]: f for f in config.REQUEST_TYPES[service]["fields"]}
    old, lock = i18n.rtype("en-IN", service), fixed(service)
    office, documents = office.strip(), [d.strip() for d in documents if d.strip()]
    if not office:
        raise ValueError("The office is needed: the letter is addressed to it")
    out, ask = [], {}  # ask: new English text still to be translated
    for f in fields:
        label, question, key = f["label"].strip(), f["question"].strip(), f.get("key") or ""
        if not label or not question:
            raise ValueError("Every field needs a label and a question")
        if not key:
            if f["kind"] not in KINDS:
                raise ValueError(f"{label}: kind must be one of {', '.join(KINDS)}")
            key = "x_" + (re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40] or "field")
            while key in now or any(o["key"] == key for o in out):
                key += "_2"
        elif key not in now:
            raise ValueError(f"unknown field {key}")
        if any(o["key"] == key for o in out):
            raise ValueError(f"{label} is listed twice")
        kind = now[key]["kind"] if key in lock else f["kind"]
        if kind not in (*KINDS, "place"):
            raise ValueError(f"{label}: unknown kind")
        out.append({**now.get(key, {}), "key": key, "kind": kind, "label_en": label, "example": f.get("example", "").strip() or "-"})
        before = old["fields"].get(key)
        if not before or (before["label"], before["question"]) != (label, question):
            ask[key] = (label, question)
    if gone := lock - {f["key"] for f in out}:
        raise ValueError(f"The letter needs these fields: {', '.join(old['fields'][k]['label'] for k in sorted(gone) if k in old['fields'])}")
    if len(out) > MAX_FIELDS:
        raise ValueError(f"At most {MAX_FIELDS} questions: people answer them by voice")
    out.sort(key=lambda f: f["key"] != "mobile")  # asked first: it loads the household's saved people

    def known(new: str, where: str) -> int | None:
        """Where this English line already stands, so its translations are kept; dropping the SAMPLE mark needs no translation."""
        lines = [old["office"]] if where == "office" else old["documents"]
        return next((n for n, x in enumerate(lines) if new in (x, x.replace(_SAMPLE, ""))), None)

    if known(office, "office") is None:
        ask["office_"] = (office, "")
    ask |= {f"doc_{i}": (d, "") for i, d in enumerate(documents) if known(d, "documents") is None}
    said = {}
    if ask:
        if not config.GEMINI_API_KEY:
            raise RuntimeError("New wording is translated into 11 languages with Gemini: add its key under AI models first")
        try:
            said = templates.translate({"title": old["title"], "fields": [{"key": k, "label_en": a, "question_en": b} for k, (a, b) in ask.items()]})
        except Exception as e:
            raise RuntimeError(f"Could not translate the new wording, nothing was saved: {e}") from e

    text = {}
    for lang in i18n.LANGS:
        t, tr = i18n.rtype(lang, service), (said.get(lang) or {}).get("fields", {})

        def line(new: str, where: str, new_key: str) -> str:
            if lang == "en-IN":
                return new
            n = known(new, where)
            if n is None:
                return tr[new_key]["label"]
            lines = [t["office"]] if where == "office" else t["documents"]
            local = lines[n] if n < len(lines) else new
            return local if _SAMPLE in new else local.replace(_SAMPLE, "")

        text[lang] = {
            "office": line(office, "office", "office_"),
            "documents": [line(d, "documents", f"doc_{i}") for i, d in enumerate(documents)],
            "fields": {f["key"]: {**t["fields"].get(f["key"], {}),
                                  **({"label": ask[f["key"]][0], "question": ask[f["key"]][1]} if f["key"] in ask and lang == "en-IN" else
                                     {k: tr[f["key"]][k] for k in ("label", "question")} if f["key"] in ask else {}),
                                  **({"example": f["example"]} if lang == "en-IN" or f["key"] not in t["fields"] else {})} for f in out},
        }
    saved = {"fields": out, "text": text}
    store.set_setting(f"form:{service}", saved)
    return _changed(service, saved)
