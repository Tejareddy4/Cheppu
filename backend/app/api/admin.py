"""Admin API: PDF form templates, submissions (backend copies) and households. Every route needs a Neon Auth admin."""
import io
import logging
import time
from collections import Counter

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app import config
from app.services import ai, auth, rag, store, templates

log = logging.getLogger("cheppu.admin")
router = APIRouter(prefix="/api/admin")
public = APIRouter(prefix="/api")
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
    if changed or body.title != old["title"]:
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
    values = {f["key"]: f.get("example") or f["label_en"] for f in t["data"]["fields"]}
    # form_lang "te-IN" here only skips transliteration: examples are shown as written.
    return Response(templates.fill(tid, values, pdf=t["pdf"], data={**t["data"], "form_lang": "te-IN"}), media_type="application/pdf")


@router.get("/submissions")
def submissions(mobile: str | None = None, _: dict = Depends(auth.require_admin)):
    from app.services.profiles import documents

    rows = store.list_submissions(mobile.strip() if mobile else None)
    titles = {k: v.get("title_en", k) for k, v in config.REQUEST_TYPES.items()}
    for r in rows:
        r["title"] = titles.get(r["request_type"], r["request_type"])
        r["documents"] = documents("en-IN", r["request_type"])  # the checklist to tick missing documents from
    return rows


@router.get("/submissions/{key}/pdf")
def submission_pdf(key: str, _: dict = Depends(auth.require_admin)):
    pdf = store.submission_pdf(key)
    if not pdf:
        raise HTTPException(404, "no PDF saved for this submission")
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{key.replace(":", "-")}.pdf"'})


class StatusIn(BaseModel):
    status: str
    note: str = ""
    reason: str | None = None  # for "rejected": one of store.REASONS
    missing_docs: list[str] = []  # for "rejected": checklist lines the citizen did not have


@router.put("/submissions/{key}/status")
def submission_status(key: str, body: StatusIn, _: dict = Depends(auth.require_admin)):
    if body.status not in store.STATUSES:
        raise HTTPException(400, f"status must be one of {', '.join(store.STATUSES)}")
    if body.reason and body.reason not in store.REASONS:
        raise HTTPException(400, f"reason must be one of {', '.join(store.REASONS)}")
    docs = [d.strip()[:200] for d in body.missing_docs if d.strip()][:20]
    if not store.set_status(key, body.status, body.note.strip()[:300] or None, body.reason, docs):
        raise HTTPException(404, "submission not found")
    return {"status": body.status, "note": body.note.strip()[:300], "reason": body.reason if body.status == "rejected" else None}


@public.get("/track")
def track(mobile: str, ref: str):
    """Public: a citizen checks a request with their mobile and its CH- reference. Only status and form, no personal details."""
    digits = "".join(ch for ch in mobile if ch.isdigit())[-10:]
    ref = ref.strip().upper()
    if len(digits) != 10 or not ref:
        raise HTTPException(400, "mobile (10 digits) and reference are required")
    hit = next((r for r in store.list_submissions(digits) if r["ref"] == ref), None)
    if not hit:
        raise HTTPException(404, "no request found for this mobile and reference")
    title = config.REQUEST_TYPES.get(hit["request_type"], {}).get("title_en", hit["request_type"])
    return {"ref": ref, "title": title, "office": hit["office"], "submitted_at": hit["created_at"], "status": hit["status"],
            "note": hit["status_note"], "updated_at": hit["status_at"], "lang": hit["lang"]}


@router.get("/households/{mobile}")
def household(mobile: str, _: dict = Depends(auth.require_admin)):
    """The household with each person's profile: saved details (autofill), applications, and per-service eligibility."""
    from app.services.profiles import profile

    return {"mobile": mobile, "max_members": store.MAX_MEMBERS, "members": [profile(m) for m in store.members(mobile)]}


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


def read_upload(file: UploadFile | None, name: str, text: str) -> tuple[str, str]:
    """(name, text) from an uploaded .pdf / .md / .txt, or the pasted text."""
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
    return name.strip(), text.strip()


@router.post("/kb")
def kb_upload(file: UploadFile | None = File(None), name: str = Form(""), text: str = Form(""), _: dict = Depends(auth.require_admin)):
    """Add or replace a document: a .pdf / .md / .txt file, or pasted text with a name."""
    _need_kb()
    name, text = read_upload(file, name, text)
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


def _norm(q: str) -> str:
    """Group the same question asked in different words loosely: lower case, no punctuation, single spaces."""
    return " ".join("".join(ch if ch.isalnum() or ch.isspace() else " " for ch in q.lower()).split())


@router.get("/calls")
def calls(days: int = 30, _: dict = Depends(auth.require_admin)):
    """Inbound (phone agent) and outbound (campaign) calls, plus what citizens asked and whether Cheppu could answer."""
    days = max(1, min(days, 365))
    since = time.time() - days * 86400
    day = lambda t: time.strftime("%Y-%m-%d", time.gmtime(t))
    day_list = [day(since + 86400 * (i + 1)) for i in range(days)]
    rows = store.calls_since(since)
    inbound, outbound = rows["inbound"], rows["outbound"]
    qs = store.questions_since(since)
    titles = {k: v.get("title_en", k) for k, v in config.REQUEST_TYPES.items()}
    durs = [r[2] for r in inbound if r[2]]
    groups: dict[str, dict] = {}
    for at, channel, lang, q, ok, *_, answer in qs:  # newest first, so `question` is the latest wording
        g = groups.setdefault(_norm(q), {"question": q, "count": 0, "answered": 0, "resolved": 0, "channels": set(), "last_at": at})
        g["count"] += 1
        g["answered"] += ok
        g["resolved"] += 1 if answer and not ok else 0
        g["channels"].add(channel or "web")
    top = sorted(groups.values(), key=lambda g: (-g["count"], -g["last_at"]))[:25]
    for g in top:
        g["channels"] = sorted(g["channels"])
    per = lambda items: Counter(day(t) for t in items)
    in_day, out_day, q_day = per(r[0] for r in inbound), per(r[0] for r in outbound), per(r[0] for r in qs)
    count = lambda c: [{"name": k or "?", "count": n} for k, n in c.most_common()]
    return {
        "days": days,
        "totals": {
            "inbound": len(inbound), "inbound_submitted": sum(1 for r in inbound if r[5]),
            "handoff": sum(1 for r in inbound if r[3] == "handoff"), "avg_duration": round(sum(durs) / len(durs)) if durs else None,
            "outbound": len(outbound), "outbound_reached": sum(1 for r in outbound if r[1] == "completed"),
            "questions": len(qs), "answered": sum(r[4] for r in qs),
        },
        "per_day": [{"day": d, "inbound": in_day.get(d, 0), "outbound": out_day.get(d, 0), "questions": q_day.get(d, 0)} for d in day_list],
        "inbound_outcomes": count(Counter(r[3] for r in inbound)),
        "inbound_requests": count(Counter(titles.get(r[4], r[4]) for r in inbound if r[4])),
        "inbound_langs": count(Counter(r[1] for r in inbound)),
        "outbound_status": count(Counter(r[1] for r in outbound)),
        "outbound_outcomes": count(Counter(r[2] for r in outbound if r[2])),
        "top_questions": top,
        "unanswered": [{"at": at, "channel": ch or "web", "lang": lang, "question": q, "campaign_id": camp, "call_id": call}
                       for at, ch, lang, q, ok, camp, call, answer in qs if not ok and not answer][:50],
    }


class AnswerIn(BaseModel):
    question: str
    answer: str
    call_back: bool = False


@router.post("/questions/answer")
def answer_question(body: AnswerIn, _: dict = Depends(auth.require_admin)):
    """An admin answers a question Cheppu could not: it goes into the knowledge base (and the FAQ of any campaign it was asked in),
    so the agents answer it from now on; with call_back, the citizens who asked on a campaign call are called again with the answer."""
    from app.services import campaigns

    q, a = body.question.strip()[:300], body.answer.strip()[:1000]
    if not q or not a:
        raise HTTPException(400, "question and answer are required")
    if store.PG and config.GEMINI_API_KEY:
        try:
            rag.ingest(f"faq: {q[:80]}", f"Question: {q}\n\nAnswer: {a}")
        except Exception as e:
            raise HTTPException(502, f"Could not add it to the knowledge base: {e}") from e
    asked = store.resolve_question(q, a)
    called = 0
    for camp_id in {c for c, _ in asked if c}:
        c = campaigns.get(camp_id, calls=False)
        if c and not any(_norm(x["q"]) == _norm(q) for x in c["faq"]):
            campaigns.save_faq(camp_id, c["details"], [*c["faq"], {"q": q, "a": a}])
    if body.call_back:
        called = sum(campaigns.follow_up(call, q, a) for _, call in asked if call)
    return {"resolved": len(asked), "called_back": called}
