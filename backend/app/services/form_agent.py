"""Form agent: indexes the government PDFs in data/services/<service>/forms/, picks the right form for a
citizen's problem, and writes the citizen's answers into the exact blanks of that PDF.

Flow: scan_folder() -> Gemini reads every new PDF once (fields, boxes, keywords in 11 languages)
-> match_form(problem) picks the form that fits the problem -> map_values() aligns the frontend's
answers to the form's field keys -> templates.fill() writes each value into its blank (fillable
PDF fields, or a drawn overlay so Indic script shapes correctly). Analyzed forms are stored in
the templates table with a "fmt_" id and registered as voice request types, so the voice flow can
use them like any other form. Admin-uploaded templates (uploaded and reviewed in /admin) join the
same catalog once the admin switches them on. Every Gemini step has a local fallback, so the API
still works in mock mode (keyword match, exact-key mapping).
"""
import hashlib
import json
import logging
import re

from pydantic import BaseModel

from app import config

log = logging.getLogger("cheppu.forms")
PREFIX = "fmt_"
MAX_PDF = 10 * 1024 * 1024  # same cap as the admin upload route


# ---- indexing ------------------------------------------------------------

def _tid(pdf: bytes) -> str:
    """Same file always gets the same id, so re-scanning never re-pays for Gemini."""
    return PREFIX + hashlib.sha256(pdf).hexdigest()[:10]


def scan_folder() -> dict:
    """Analyze every new PDF in FORMS_DIR and store it as a form. Idempotent per file hash."""
    from app.services import store, templates

    out = {"indexed": [], "cached": [], "failed": [], "folder": str(config.FORMS_DIR)}
    if not config.FORMS_DIR.exists():
        out["error"] = f"forms folder not found: {config.FORMS_DIR}"
        return out
    for path in sorted(config.FORMS_DIR.rglob("*.pdf")):
        if path.stat().st_size > MAX_PDF:
            out["failed"].append({"file": path.name, "error": "PDF larger than 10 MB"})
            continue
        pdf = path.read_bytes()
        if not pdf.startswith(b"%PDF"):
            out["failed"].append({"file": path.name, "error": "not a PDF file"})
            continue
        tid = _tid(pdf)
        folder = path.relative_to(config.FORMS_DIR).parts[0]
        service = folder if folder in config.REQUEST_TYPES else ""
        if old := store.get_template(tid):
            if old["data"].get("service", "") != service:  # the PDF moved to another service's folder
                data = {**old["data"], "service": service, "source": path.name}
                store.save_template(tid, old["title"], data, active=old["active"])
                if old["active"]:
                    templates.register(tid, data)
            out["cached"].append({"id": tid, "file": path.name})
            continue
        if not config.USE_LLM:
            out["failed"].append({"file": path.name, "error": "GEMINI_API_KEY is needed to read new forms"})
            continue
        try:
            data = templates.analyze(pdf, title_hint=path.stem)
            data["source"] = path.name
            data["file_hash"] = tid[len(PREFIX):]
            data["service"] = service
            store.save_template(tid, data["title"], data, pdf=pdf, active=True, by="services-folder")
            templates.register(tid, data)  # the voice flow can now use it like a built-in type
            out["indexed"].append({"id": tid, "file": path.name, "title": data["title"], "fields": len(data["fields"])})
            log.info("indexed %s as %s (%s, %d fields)", path.name, tid, data["title"], len(data["fields"]))
        except Exception as e:
            log.warning("could not index %s: %s", path.name, e)
            out["failed"].append({"file": path.name, "error": str(e)[:200]})
    return out


def _rows() -> list[dict]:
    """Every ACTIVE form the agent can route to: folder-indexed (fmt_) and admin-uploaded (tpl_)
    alike — admins upload through /admin, review the fields, then switch the form on."""
    from app.services import store

    return [t for t in store.list_templates(active_only=True)]


def list_forms() -> list[dict]:
    """Public catalog: what the frontend needs to list forms and render their input fields."""
    out = []
    for t in _rows():
        d = t["data"]
        out.append({
            "id": t["id"], "title": t["title"], "office": d.get("office", ""), "service": d.get("service", ""),
            "form_lang": d.get("form_lang", "en-IN"),
            "source": d.get("source") or ("admin upload" if not t["id"].startswith(PREFIX) else ""),
            "documents": d.get("documents", []),
            "keywords": (d.get("i18n", {}).get("en-IN") or {}).get("keywords", []),
            "fields": [{"key": f["key"], "kind": f["kind"], "label_en": f["label_en"],
                        "question_en": f["question_en"], "example": f.get("example", "")} for f in d["fields"]],
        })
    return out


def labels_for(data: dict, lang: str = "") -> dict[str, str]:
    """Field labels in the language the citizen reads (fallback: the form's own language, then English)."""
    packs = data.get("i18n", {})
    pack = packs.get(lang) or packs.get(data.get("form_lang", "")) or packs.get("en-IN") or {}
    fields = pack.get("fields", {})
    return {f["key"]: (fields.get(f["key"]) or {}).get("label") or f["label_en"] for f in data["fields"]}


# ---- matching: the problem -> the form -----------------------------------

class _Pick(BaseModel):
    form_id: str
    confidence: float = 0.5
    reason: str = ""


def _catalog(rows: list[dict], lang: str) -> list[dict]:
    out = []
    for t in rows:
        d = t["data"]
        packs = d.get("i18n", {})
        kws: list[str] = []
        for code in dict.fromkeys([c for c in ("en-IN", lang, d.get("form_lang", "")) if c]):
            kws += (packs.get(code) or {}).get("keywords", [])
        entry = {"id": t["id"], "title_en": t["title"], "description": d.get("description", ""), "office": d.get("office", ""),
                 "printed_in": d.get("form_lang", "en-IN"), "keywords": list(dict.fromkeys(kws))[:25],
                 "asks_for": [f["label_en"] for f in d["fields"]][:12]}
        if lang:
            entry["title"] = (packs.get(lang) or {}).get("title") or t["title"]
        out.append(entry)
    return out


def _fallback_match(problem: str, rows: list[dict]) -> _Pick:
    """No LLM: count keyword hits (works for Indic scripts, keywords match as phrases)."""
    text = problem.lower()
    best, best_hits, best_words = None, 0, 0
    for t in rows:
        d = t["data"]
        kws = set()
        for pack in (d.get("i18n") or {}).values():
            kws |= {k.strip().lower() for k in pack.get("keywords", []) if len(k.strip()) > 1}
        kws |= set(re.findall(r"\w{3,}", f"{t['title']} {d.get('office', '')}".lower()))
        kws |= set(re.findall(r"\w{5,}", d.get("description", "").lower()))  # longer words only: the sentence is full of small ones
        hits = sum(1 for k in kws if k in text)
        words = sum(1 for k in kws if " " not in k and k in text)
        if (hits, words) > (best_hits, best_words):
            best, best_hits, best_words = t, hits, words
    if best is None:  # empty catalogs cannot happen (callers check), but stay safe
        best = rows[0]
    score = 0.25 + 0.15 * (best_hits + best_words) if (best_hits or best_words) else 0.2
    return _Pick(form_id=best["id"], confidence=round(min(score, 0.85), 2),
                 reason="matched by keywords" if (best_hits or best_words) else "closest form available")


def match_form(problem: str, lang: str = "") -> dict:
    """The citizen describes their problem in any language; pick the form that fits it best."""
    from app.services import i18n, llm

    rows = _rows()
    if not rows:
        raise ValueError("no forms indexed yet; POST /api/forms/scan first")
    lang = lang if lang in i18n.LANGS else ""
    pick: _Pick | None = None
    if config.USE_LLM:
        catalog = _catalog(rows, lang)
        ids = {c["id"] for c in catalog}
        try:
            pick = llm.json_call(
                "You route Indian citizens to the right government form. The citizen describes their problem in any "
                "language (Indian languages or English). Pick the ONE catalog form that fits the problem best; read "
                "the keywords in every language. If nothing fits well, pick the closest one and say so in the reason. "
                "The reason is one short sentence the citizen understands.",
                json.dumps({"problem": problem, "forms": catalog}, ensure_ascii=False), _Pick, max_tokens=300)
            if pick.form_id not in ids:
                pick = None  # the model invented an id: fall back to keywords
        except Exception as e:
            log.warning("LLM match failed, using keywords: %s", e)
    if pick is None:
        pick = _fallback_match(problem, rows)
    t = next(t for t in rows if t["id"] == pick.form_id)
    public = next(f for f in list_forms() if f["id"] == pick.form_id)
    return {"form": public, "labels": labels_for(t["data"], lang or t["data"].get("form_lang", "")),
            "confidence": max(0.0, min(pick.confidence, 1.0)), "reason": pick.reason}


# ---- mapping: the answers -> the field keys ------------------------------

class _Align(BaseModel):
    map: dict[str, str] = {}  # original answer key -> field key


def map_values(data: dict, values: dict) -> dict:
    """Align the frontend's answers to this form's field keys. Never invents an answer; anything
    that fits no field comes back as `unknown`, every unfilled field as `missing`."""
    from app.services import llm

    keys = {f["key"] for f in data["fields"]}
    clean = {str(k): str(v).strip() for k, v in (values or {}).items() if v is not None and str(v).strip()}
    if not clean:
        return {"values": {}, "unknown": {}, "missing": sorted(keys)}
    if all(k in keys for k in clean):  # fast path: the frontend already used the field keys
        aligned, unknown = dict(clean), {}
    elif config.USE_LLM:
        fields = [{"key": f["key"], "label": f["label_en"]} for f in data["fields"]]
        try:
            got = llm.json_call(
                "Map each answer to the field of this government form it belongs to. Answer keys may be field labels "
                "in any language, or loose names. Copy the answer text exactly as written (same language, same "
                "digits, no reformatting). Never invent values. Drop answers that fit no field. Reply JSON only.",
                json.dumps({"fields": fields, "answers": clean}, ensure_ascii=False), _Align, max_tokens=1200)
            aligned, unknown = {}, {}
            for src, dst in got.map.items():
                dst = re.sub(r"[^a-z0-9_]", "_", str(dst).lower()).strip("_")
                if dst in keys and src in clean and dst not in aligned:
                    aligned[dst] = clean[src]
                else:
                    unknown[src] = clean.get(src, "")
        except Exception as e:
            log.warning("LLM value mapping failed, using exact keys only: %s", e)
            aligned = {k: v for k, v in clean.items() if k in keys}
            unknown = {k: v for k, v in clean.items() if k not in keys}
    else:
        aligned = {k: v for k, v in clean.items() if k in keys}
        unknown = {k: v for k, v in clean.items() if k not in keys}
    return {"values": aligned, "unknown": unknown, "missing": sorted(keys - set(aligned))}


# ---- records: problem + answers as JSON, then the PDF from them ----------

def _record_view(r: dict) -> dict:
    """A submission row as the form-agent API returns it (letter JSON may arrive as str or dict)."""
    letter = r.get("letter")
    if isinstance(letter, str):
        try:
            letter = json.loads(letter or "{}")
        except ValueError:
            letter = {}
    letter = letter if isinstance(letter, dict) else {}
    fields = r.get("fields") or {}
    return {"id": r["id"], "ref": r["ref"], "created_at": str(r.get("created_at") or ""), "lang": r.get("lang") or "",
            "mobile": r.get("mobile") or fields.get("mobile") or "",
            "form_id": letter.get("form_id") or r.get("request_type") or "",
            "form_title": letter.get("form_title") or "", "problem": letter.get("problem") or "",
            "status": letter.get("status") or "saved", "confidence": letter.get("confidence"),
            "reason": letter.get("reason") or "", "labels": letter.get("labels") or {},
            "values": fields, "missing": letter.get("missing") or [], "unknown": letter.get("unknown") or {}}


def _mobile_of(d: dict, values: dict) -> str | None:
    """The citizen's number: the `mobile` blank, else the first phone blank that was answered."""
    return values.get("mobile") or next((values[f["key"]] for f in d["fields"] if f["kind"] == "phone" and values.get(f["key"])), None)


def save_record(problem: str, form_id: str, values: dict, lang: str = "", confidence: float | None = None,
                reason: str = "") -> dict:
    """The citizen's problem and answers, stored as JSON (submissions table) so the fill step -
    now or later - works from the saved data, not from a live request."""
    import uuid

    from app.services import cases, store

    t = store.get_template(form_id)
    if not t:
        raise ValueError(f"form {form_id} not found")
    d = t["data"]
    m = map_values(d, values)
    key = "frm_" + uuid.uuid4().hex[:8]
    letter = {"kind": "form", "status": "saved", "problem": problem, "form_id": form_id,
              "form_title": d.get("title", ""), "labels": labels_for(d, lang or d.get("form_lang", "")),
              "confidence": confidence, "reason": reason, "missing": m["missing"], "unknown": m["unknown"]}
    if not store.add_submission(key, lang or d.get("form_lang", "en-IN"), form_id, _mobile_of(d, m["values"]),
                                m["values"], letter, d.get("office", ""), "forms"):
        raise RuntimeError("could not save the record")
    cases.open_case(key, form_id, m["values"], "forms", problem)
    row = store.get_submission(key)
    if store.mobile10(row["mobile"]):
        cases._send(row["mobile"], cases.status_message(row))
    return _record_view(row)


def list_records(limit: int = 30) -> list[dict]:
    """Saved form-agent requests, newest first (only the agent's own frm_ records)."""
    from app.services import store

    rows = [r for r in store.list_submissions(limit=limit * 4, with_letter=True) if r["id"].startswith("frm_")]
    return [_record_view(r) for r in rows[:limit]]


def fill_record(key: str, values: dict | None = None) -> tuple[bytes, dict]:
    """Load the saved JSON record, write its answers into the matching PDF form, and attach
    the filled PDF back onto the record. Edited answers (values) update the record first, so the
    stored JSON always matches the filled PDF."""
    import time

    from app.services import store, templates

    r = store.get_submission(key)
    if not r:
        raise ValueError(f"record {key} not found")
    form_id = r.get("request_type") or ""
    t = store.get_template(form_id)
    if not t:
        raise ValueError(f"form {form_id} not found")
    stored = r.get("fields") or {}
    if values:  # the citizen loaded a saved record and edited some answers
        m0 = map_values(t["data"], values)
        store.set_submission_fields(key, m0["values"], _mobile_of(t["data"], m0["values"]))
        stored = m0["values"]
    m = map_values(t["data"], stored)
    pdf = templates.fill(form_id, m["values"], pdf=t["pdf"], data=t["data"])
    view = _record_view(r)
    letter = {"kind": "form", "status": "filled", "problem": view["problem"], "form_id": form_id,
              "form_title": t["data"].get("title", ""), "labels": view["labels"], "confidence": view["confidence"],
              "reason": view["reason"], "missing": m["missing"], "unknown": m["unknown"], "filled_at": time.time()}
    store.set_submission_result(key, letter, pdf)
    return pdf, m


# ---- filling -------------------------------------------------------------

def prepare(form_id: str, values: dict, lang: str = "") -> dict:
    """Dry run: what would be written where, and which blanks stay empty (filled by hand at the office)."""
    from app.services import store

    t = store.get_template(form_id)
    if not t:
        raise ValueError(f"form {form_id} not found")
    d = t["data"]
    m = map_values(d, values)
    m["labels"] = labels_for(d, lang or d.get("form_lang", ""))
    m["form"] = next((f for f in list_forms() if f["id"] == form_id), None)
    return m


def fill_form(form_id: str, values: dict) -> tuple[bytes, dict]:
    """Write the answers into the PDF at the exact positions; returns the filled PDF bytes."""
    from app.services import store, templates

    t = store.get_template(form_id)
    if not t:
        raise ValueError(f"form {form_id} not found")
    m = map_values(t["data"], values)
    pdf = templates.fill(form_id, m["values"], pdf=t["pdf"], data=t["data"])
    return pdf, m
