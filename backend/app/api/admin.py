"""Admin API: PDF form templates, submissions (backend copies) and households. Every route needs a Neon Auth admin."""
import io
import logging
import time
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app import config
from app.services import ai, auth, rag, store, templates

log = logging.getLogger("cheppu.admin")
router = APIRouter(prefix="/api/admin")
MAX_PDF = 10 * 1024 * 1024


@router.get("/config")
def admin_config():
    """Public: what the admin page needs to show its sign-in form."""
    return {"auth_url": config.NEON_AUTH_URL or None}


@router.get("/me")
def me(user: dict = Depends(auth.require_admin)):
    return {"email": user.get("email"), "name": user.get("name")}


def _summary(t: dict) -> dict:
    d = t["data"]
    return {"id": t["id"], "title": t["title"], "active": t["active"], "office": d.get("office", ""), "documents": d.get("documents", []),
            "form_lang": d.get("form_lang"), "fields": d["fields"], "request_type": templates.rkey(t["id"])}


@router.get("/templates")
def list_templates(_: dict = Depends(auth.require_admin)):
    return [_summary(t) for t in store.list_templates()]


@router.post("/templates")
def upload_template(file: UploadFile = File(...), title: str = Form(""), user: dict = Depends(auth.require_admin)):
    pdf = file.file.read(MAX_PDF + 1)
    if len(pdf) > MAX_PDF:
        raise HTTPException(413, "PDF larger than 10 MB")
    if not pdf.startswith(b"%PDF"):
        raise HTTPException(400, "not a PDF file")
    if not config.GEMINI_API_KEY:
        raise HTTPException(503, "GEMINI_API_KEY is needed to read the form")
    try:
        data = templates.analyze(pdf, title.strip())
    except Exception as e:
        log.warning("template analysis failed: %s", e)
        raise HTTPException(502, f"Could not read the form: {e}") from e
    # New templates start inactive: the admin checks the fields and the preview, then turns it on.
    tid = store.save_template(None, data["title"], data, pdf=pdf, active=False, by=user.get("email"))
    return _summary(store.get_template(tid))


class FieldIn(BaseModel):
    key: str
    kind: str
    label_en: str
    question_en: str
    example: str = ""
    personal: bool = False
    page: int = 0
    box: list[float] | None = None
    boxes: list[list[float]] | None = None  # bordered cells: one per digit/option blank (see templates.layout)
    options: list[str] = []                 # printed option words, same order as boxes


class TemplateIn(BaseModel):
    title: str
    office: str = ""
    documents: list[str] = []
    form_lang: str = "en-IN"
    fields: list[FieldIn]
    active: bool = False


@router.put("/templates/{tid}")
def update_template(tid: str, body: TemplateIn, _: dict = Depends(auth.require_admin)):
    t = store.get_template(tid)
    if not t:
        raise HTTPException(404, "template not found")
    old = t["data"]
    data = {**old, "title": body.title, "office": body.office, "documents": body.documents, "form_lang": body.form_lang,
            "fields": [f.model_dump() for f in body.fields]}
    templates.normalize(data)
    changed = [(f["key"], f["label_en"], f["question_en"]) for f in data["fields"]] != [(f["key"], f["label_en"], f["question_en"]) for f in old["fields"]]
    if changed or body.title != t["title"]:  # the title lives in its own column, not always inside data
        try:
            data["i18n"] = templates.translate(data)
        except Exception as e:
            raise HTTPException(502, f"Could not translate the questions: {e}") from e
    store.save_template(tid, body.title, data, active=body.active)
    templates.unregister(tid)
    if body.active:
        templates.register(tid, data)
    return _summary(store.get_template(tid))


@router.delete("/templates/{tid}")
def delete_template(tid: str, _: dict = Depends(auth.require_admin)):
    templates.unregister(tid)
    store.delete_template(tid)
    return {"deleted": True}


@router.get("/templates/{tid}/pdf")
def template_pdf(tid: str, _: dict = Depends(auth.require_admin)):
    t = store.get_template(tid)
    if not t:
        raise HTTPException(404, "template not found")
    return Response(t["pdf"], media_type="application/pdf")


@router.get("/templates/{tid}/preview")
def preview(tid: str, _: dict = Depends(auth.require_admin)):
    """The form filled with each field's example, so the admin can check where values land."""
    t = store.get_template(tid)
    if not t:
        raise HTTPException(404, "template not found")

    def _preview_value(f: dict) -> str:
        opts = [o for o in (f.get("options") or []) if o]
        if opts:  # option fields preview as a tick in a middle blank (what a real answer draws)
            return opts[len(opts) // 2]
        return f.get("example") or f["label_en"]

    values = {f["key"]: _preview_value(f) for f in t["data"]["fields"]}
    # form_lang "te-IN" here only skips transliteration: examples are shown as written.
    return Response(templates.fill(tid, values, pdf=t["pdf"], data={**t["data"], "form_lang": "te-IN"}), media_type="application/pdf")


@router.get("/submissions")
def submissions(mobile: str | None = None, _: dict = Depends(auth.require_admin)):
    rows = store.list_submissions(mobile.strip() if mobile else None)
    titles = {k: v.get("title_en", k) for k, v in config.REQUEST_TYPES.items()}
    for r in rows:
        r["title"] = titles.get(r["request_type"], r["request_type"])
    return rows


@router.get("/submissions/{key}/pdf")
def submission_pdf(key: str, _: dict = Depends(auth.require_admin)):
    pdf = store.submission_pdf(key)
    if not pdf:
        raise HTTPException(404, "no PDF saved for this submission")
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{key.replace(":", "-")}.pdf"'})


@router.get("/households/{mobile}")
def household(mobile: str, _: dict = Depends(auth.require_admin)):
    return {"mobile": mobile, "max_members": store.MAX_MEMBERS, "members": store.members(mobile)}


# ---- knowledge base -------------------------------------------------------

def _need_kb() -> None:
    if not (store.PG and config.GEMINI_API_KEY):
        raise HTTPException(503, "The knowledge base needs DATABASE_URL (Neon) and a Gemini key")


@router.get("/kb")
def kb_list(_: dict = Depends(auth.require_admin)):
    return {"enabled": bool(store.PG and config.GEMINI_API_KEY), "docs": store.kb_sources()}


@router.get("/kb/doc")
def kb_doc(source: str, _: dict = Depends(auth.require_admin)):
    return {"source": source, "chunks": store.kb_chunks(source)}


@router.post("/kb")
def kb_upload(file: UploadFile | None = File(None), name: str = Form(""), text: str = Form(""), _: dict = Depends(auth.require_admin)):
    """Add or replace a document: a .pdf / .md / .txt file, or pasted text with a name."""
    _need_kb()
    if file is not None and file.filename:
        raw = file.file.read(MAX_PDF + 1)
        if len(raw) > MAX_PDF:
            raise HTTPException(413, "File larger than 10 MB")
        if raw.startswith(b"%PDF"):
            from pypdf import PdfReader

            text = "\n\n".join((p.extract_text() or "").strip() for p in PdfReader(io.BytesIO(raw)).pages)
        else:
            text = raw.decode("utf-8", errors="replace")
        name = name.strip() or file.filename
    name, text = name.strip(), text.strip()
    if not name or not text:
        raise HTTPException(400, "No text found. Scanned PDFs need a text layer; paste the text instead.")
    try:
        n = rag.ingest(name, text)
    except Exception as e:
        raise HTTPException(502, f"Could not index the document: {e}") from e
    return {"source": name, "chunks": n}


@router.delete("/kb")
def kb_remove(source: str, _: dict = Depends(auth.require_admin)):
    store.kb_delete(source)
    return {"deleted": True}


@router.post("/kb/sync")
def kb_sync(_: dict = Depends(auth.require_admin)):
    """Re-index the built-in office checklists and app/data/policies/ files."""
    _need_kb()
    return {"synced": {name: rag.ingest(name, text) for name, text in rag.builtin_sources().items()}}


class SearchIn(BaseModel):
    query: str
    k: int = 4
    lang: str = "en-IN"
    answer: bool = False


def kb_search(body: SearchIn) -> dict:
    _need_kb()
    out = {"hits": rag.search(body.query, max(1, min(body.k, 20)))}
    if body.answer:
        out["answer"] = rag.answer(body.query, body.lang)
    return out


@router.post("/kb/search")
def kb_try(body: SearchIn, _: dict = Depends(auth.require_admin)):
    return kb_search(body)


# ---- meetings ---------------------------------------------------------------

class AgendaItemIn(BaseModel):
    name: str = ""
    description: str = ""


class MeetingIn(BaseModel):
    name: str
    description: str = ""
    date: str  # YYYY-MM-DD
    time: str  # HH:MM
    agenda: list[AgendaItemIn] = []


def _pretty(value: str, fmt: str, out: str) -> str:
    try:
        return datetime.strptime(value, fmt).strftime(out).lstrip("0")
    except ValueError:
        return value


def _meeting_doc(m: dict) -> str:
    """The meeting as one knowledge-base document, so citizens can ask about it by voice."""
    lines = ["MEETING NOTICE", f"Name: {m['name']}",
             f"Date: {_pretty(m['date'], '%Y-%m-%d', '%d %B %Y')}",
             f"Time: {_pretty(m['time'], '%H:%M', '%I:%M %p')}"]
    if m.get("description"):
        lines.append(f"Description: {m['description']}")
    items = [(i.get("name", "").strip(), i.get("description", "").strip()) for i in m.get("agenda", [])]
    items = [(n, d) for n, d in items if n or d]
    if items:
        lines.append("Agenda:")
        lines += [f"{k}. {n}" + (f" — {d}" if d else "") for k, (n, d) in enumerate(items, 1)]
    return "\n".join(lines)


def _kb_ready() -> bool:
    return bool(store.PG and config.GEMINI_API_KEY)


def _meeting_fields(body: MeetingIn) -> tuple[str, str, str, list[dict]]:
    name, date, mtime = body.name.strip(), body.date.strip(), body.time.strip()
    if not name:
        raise HTTPException(400, "The meeting needs a name")
    for label, value, fmt, hint in (("date", date, "%Y-%m-%d", "2026-12-31"), ("time", mtime, "%H:%M", "23:59")):
        try:
            datetime.strptime(value, fmt)
        except ValueError as e:
            raise HTTPException(400, f"Check the {label}; it should look like {hint}") from e
    return name, date, mtime, [a.model_dump() for a in body.agenda if a.name.strip() or a.description.strip()]


def _index_meeting(m: dict, old_name: str | None = None) -> str:
    """(Re-)index the meeting notice; when the name changed, the old document is dropped."""
    if old_name and old_name != m["name"] and store.PG:
        store.kb_delete(f"Meeting: {old_name}")
    if not _kb_ready():
        return "not indexed: the knowledge base needs a Neon database and a Gemini key"
    try:
        source = f"Meeting: {m['name']}"
        return f"indexed into the knowledge base ({rag.ingest(source, _meeting_doc(m))} pieces)"
    except Exception as e:
        log.warning("meeting %s not indexed: %s", m["name"], e)
        return f"not indexed: {e}"


@router.get("/meetings")
def meetings_list(_: dict = Depends(auth.require_admin)):
    return {"enabled": _kb_ready(), "meetings": store.list_meetings()}


@router.post("/meetings")
def meeting_add(body: MeetingIn, _: dict = Depends(auth.require_admin)):
    name, date, mtime, agenda = _meeting_fields(body)
    mid = store.save_meeting(name, body.description.strip(), date, mtime, agenda)
    m = store.get_meeting(mid)
    return {**m, "kb": _index_meeting(m)}


@router.put("/meetings/{mid}")
def meeting_update(mid: str, body: MeetingIn, _: dict = Depends(auth.require_admin)):
    old = store.get_meeting(mid)
    if not old:
        raise HTTPException(404, "meeting not found")
    name, date, mtime, agenda = _meeting_fields(body)
    store.save_meeting(name, body.description.strip(), date, mtime, agenda, mid=mid)
    m = store.get_meeting(mid)
    return {**m, "kb": _index_meeting(m, old_name=old["name"])}


@router.delete("/meetings/{mid}")
def meeting_remove(mid: str, _: dict = Depends(auth.require_admin)):
    m = store.get_meeting(mid)
    if not m:
        raise HTTPException(404, "meeting not found")
    store.delete_meeting(mid)
    if _kb_ready():
        source = f"Meeting: {m['name']}"
        # Two meetings with the same name share one knowledge-base document; the survivor is re-indexed.
        twin = next((x for x in store.list_meetings() if x["name"] == m["name"]), None)
        if twin:
            try:
                rag.ingest(source, _meeting_doc(twin))
            except Exception as e:
                log.warning("meeting %s not re-indexed: %s", m["name"], e)
        else:
            store.kb_delete(source)
    return {"deleted": True}


# ---- AI models --------------------------------------------------------------

@router.get("/ai")
def ai_get(_: dict = Depends(auth.require_admin)):
    return ai.view()


class AiIn(BaseModel):
    models: dict[str, str] = {}
    keys: dict[str, str | None] = {}
    prices: dict[str, dict[str, float]] = {}


@router.put("/ai")
def ai_put(body: AiIn, _: dict = Depends(auth.require_admin)):
    ai.update(body.models, body.keys, body.prices)
    return ai.view()


@router.post("/ai/kb-key")
def ai_kb_key(_: dict = Depends(auth.require_admin)):
    return {"key": ai.new_kb_key()}


# ---- analytics ------------------------------------------------------------------

@router.get("/stats")
def stats(days: int = 30, _: dict = Depends(auth.require_admin)):
    days = max(1, min(days, 365))
    since = time.time() - days * 86400
    start = time.strftime("%Y-%m-%d", time.gmtime(since))
    day_list = [time.strftime("%Y-%m-%d", time.gmtime(since + 86400 * (i + 1))) for i in range(days)]
    rows = store.stats_rows()
    titles = {k: v.get("title_en", k) for k, v in config.REQUEST_TYPES.items()}
    subs = [r for r in rows["submissions"] if str(r[0])[:10] >= start]
    per_day = Counter(str(r[0])[:10] for r in subs)
    wa = Counter(r[4] or "pending" for r in subs if r[5] and r[5] != "-")
    members = rows["members"]

    calls = store.ai_calls(since)
    prices = ai.view()["prices"]
    models: dict[str, dict] = {}
    for at, job, model, ms, ok, tin, tout in calls:
        m = models.setdefault(model, {"model": model, "jobs": set(), "calls": 0, "errors": 0, "ms": 0, "tokens_in": 0, "tokens_out": 0})
        m["jobs"].add(job)
        m["calls"] += 1
        m["errors"] += 0 if ok else 1
        m["ms"] += ms or 0
        m["tokens_in"] += tin or 0
        m["tokens_out"] += tout or 0
    for m in models.values():
        m["jobs"] = sorted(m["jobs"])
        m["avg_ms"] = round(m.pop("ms") / m["calls"])
        m["cost"] = ai.cost(m["model"], m["tokens_in"], m["tokens_out"], prices)
    ai_day = Counter(time.strftime("%Y-%m-%d", time.gmtime(c[0])) for c in calls)
    costs = [m["cost"] for m in models.values() if m["cost"] is not None]
    return {
        "days": days,
        "totals": {
            "submissions": len(subs), "all_time": len(rows["submissions"]),
            "households": len(members), "people": sum(n for _, n in members),
            "forms_live": sum(1 for (a,) in rows["templates"] if a), "forms": len(rows["templates"]),
            "kb_docs": len(store.kb_sources()), "ai_calls": len(calls),
            "ai_errors": sum(m["errors"] for m in models.values()), "ai_cost": round(sum(costs), 4) if costs else None,
        },
        "per_day": [{"day": d, "submissions": per_day.get(d, 0), "ai_calls": ai_day.get(d, 0)} for d in day_list],
        "by_form": [{"name": titles.get(k, k), "count": n} for k, n in Counter(r[2] for r in subs).most_common()],
        "by_lang": [{"name": k or "?", "count": n} for k, n in Counter(r[1] for r in subs).most_common()],
        "by_channel": [{"name": k or "web", "count": n} for k, n in Counter(r[3] for r in subs).most_common()],
        "whatsapp": [{"name": k, "count": n} for k, n in wa.most_common()],
        "household_sizes": [{"name": f"{k} {'person' if k == 1 else 'people'}", "count": n}
                            for k, n in sorted(Counter(n for _, n in members).items())],
        "ai_models": sorted(models.values(), key=lambda m: -m["calls"]),
    }
