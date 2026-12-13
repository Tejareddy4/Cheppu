"""Admin API: PDF form templates, submissions (backend copies) and households. Every route needs a Neon Auth admin."""
import io
import logging
import time
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app import config
from app.api import quality as quality_api
from app.services import admin_chat, ai, auth, cases, eligibility, intents, notices, office, rag, service_forms, store, templates
from app.services import assistant_navigation
from app.services.assistant_contract import AssistantIn

log = logging.getLogger("cheppu.admin")
router = APIRouter(prefix="/api/admin")
router.include_router(quality_api.router)
public = APIRouter(prefix="/api")
MAX_PDF = 10 * 1024 * 1024


@router.get("/config")
def admin_config():
    """Public: what the admin page needs to show its sign-in form."""
    demo = {"email": config.DEMO_ADMIN_EMAIL, "password": config.DEMO_ADMIN_PASSWORD}  # public on purpose: a read-only account
    return {"auth_url": config.NEON_AUTH_URL or None, "demo": demo if all(demo.values()) else None}


@router.get("/me")
def me(user: dict = Depends(auth.require_admin)):
    return {"email": user.get("email"), "name": user.get("name")}


def _summary(t: dict) -> dict:
    d = t["data"]
    return {"id": t["id"], "title": t["title"], "active": t["active"], "office": d.get("office", ""), "documents": d.get("documents", []),
            "description": d.get("description", ""), "form_lang": d.get("form_lang"), "fields": d["fields"], "service": d.get("service", ""), "request_type": templates.rkey(t["id"])}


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
    description: str = Field(default="", max_length=500)  # what it is for; helps find the form from a spoken problem
    service: str = ""  # the service this form belongs to; it then asks that service's eligibility questions


@router.put("/templates/{tid}")
def update_template(tid: str, body: TemplateIn, _: dict = Depends(auth.require_admin)):
    t = store.get_template(tid)
    if not t:
        raise HTTPException(404, "template not found")
    if body.service and body.service not in config.REQUEST_TYPES:
        raise HTTPException(400, "unknown service")
    old = t["data"]
    data = {**old, "service": body.service, "description": body.description.strip(), "title": body.title, "office": body.office, "documents": body.documents, "form_lang": body.form_lang,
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
        rag.sync_later()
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
    from app.services.profiles import documents

    """The newest requests, and every one still open however old it is (those are the overdue ones)."""
    mobile = (mobile or "").strip() or None
    rows = {r["id"]: r for r in [*store.list_submissions(mobile), *store.list_submissions(mobile, limit=1000, open_only=True)]}
    rows = cases.view(sorted(rows.values(), key=lambda r: r["created_at"], reverse=True))
    for r in rows:
        r["documents"] = documents("en-IN", r["request_type"])  # the checklist to tick missing documents from
    return rows


ChatIn = AssistantIn


@router.get("/assistant")
def assistant_capabilities(_: dict = Depends(auth.require_admin)):
    return {"audience": "admin", "version": 1, "actions": assistant_navigation.catalog(audience="admin")}


@router.post("/chat")
@router.post("/assistant/chat")
def chat(body: ChatIn, _: dict = Depends(auth.require_admin)):
    """The assistant in the admin panel: RAG over this office's own records (submissions, WhatsApp
    chats, calls) plus published service facts, with counts from SQL. See services/admin_chat.py."""
    try:
        return admin_chat.ask(body.question.strip(), body.lang, [t.model_dump() for t in body.history], body.page)
    except Exception as e:
        log.warning("admin chat failed: %s", e)
        raise HTTPException(502, "the assistant could not answer just now; try again") from e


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
def submission_status(key: str, body: StatusIn, user: dict = Depends(auth.require_admin)):
    if body.status not in store.STATUSES:
        raise HTTPException(400, f"status must be one of {', '.join(store.STATUSES)}")
    if body.reason and body.reason not in store.REASONS:
        raise HTTPException(400, f"reason must be one of {', '.join(store.REASONS)}")
    if body.status == "rejected" and not body.reason:
        raise HTTPException(400, "Choose why it is rejected: the citizen is told the reason")
    if body.status == "closed" and not body.note.strip():
        raise HTTPException(400, "Write what was done before closing: the citizen sees this note")
    docs = [d.strip()[:200] for d in body.missing_docs if d.strip()][:20]
    if not cases.set_status(key, body.status, body.note.strip()[:300] or None, user.get("email") or "", body.reason, docs):
        raise HTTPException(404, "submission not found")
    return {"status": body.status, "note": body.note.strip()[:300], "reason": body.reason if body.status == "rejected" else None}


@public.get("/track")
def track(mobile: str, ref: str = ""):
    """Public: with mobile and CH- reference, the progress of that request. With the mobile alone, only how many requests there
    are, when they were given and their status: anyone can type a number, so it never says what was asked for."""
    digits, want = store.mobile10(mobile), cases.clean_ref(ref)
    if not digits:
        raise HTTPException(400, "Enter a 10-digit mobile number")
    rows = store.list_submissions(digits)
    if not want:
        if not rows:
            raise HTTPException(404, "no request found for this mobile")
        return {"requests": [{"submitted_at": r["created_at"], "status": r["status"], "updated_at": r["status_at"]} for r in rows[:20]]}
    hit = next((r for r in rows if r["ref"] == want), None)
    if not hit:
        raise HTTPException(404, "no request found for this mobile and reference")
    return cases.public_status(hit)


class FixedIn(BaseModel):
    mobile: str = Field(max_length=20)
    ref: str = Field(max_length=20)
    fixed: bool


@public.post("/track/fixed")
def track_fixed(body: FixedIn):
    """Public: once the office has answered, the citizen says whether the problem is really fixed. Needs mobile and reference,
    like the full status. Kept apart from the office's own status: an office closing a case is not the problem being fixed."""
    digits, want = store.mobile10(body.mobile), cases.clean_ref(body.ref)
    hit = next((r for r in store.list_submissions(digits) if r["ref"] == want), None) if digits and want else None
    if not hit:
        raise HTTPException(404, "no request found for this mobile and reference")
    if hit["status"] not in cases.DONE:
        raise HTTPException(409, "The office has not answered this request yet")
    cases.citizen_says(hit, body.fixed)
    return cases.public_status(store.get_submission(hit["id"]))


# ---- grievance office: cases, departments, settings ---------------------------

class CaseIn(BaseModel):
    department: str | None = None
    assignee: str | None = None
    priority: str | None = None
    due_at: float | None = Field(default=None, gt=0, lt=4102444800, allow_inf_nan=False)  # Unix seconds, before 2100
    note: str = Field(default="", max_length=500)  # office only: the citizen never sees it
    office_ref: str | None = Field(default=None, max_length=60)  # the acknowledgement number the receiving office or portal gave


@router.put("/submissions/{key}/case")
def submission_case(key: str, body: CaseIn, user: dict = Depends(auth.require_admin)):
    try:
        cases.update(key, user.get("email") or "", **body.model_dump())
    except KeyError as e:
        raise HTTPException(404, "submission not found") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return cases.view([store.get_submission(key)])[0]


@router.get("/submissions/{key}/events")
def submission_events(key: str, _: dict = Depends(auth.require_admin)):
    return {"events": store.events(key)}


class DepartmentIn(BaseModel):
    key: str = Field(default="", max_length=60)
    name: str = Field(max_length=120)
    officer: str = Field(default="", max_length=120)
    mobile: str = Field(default="", max_length=20)
    days: int = Field(ge=1, le=365)
    keywords: list[str] = Field(default=[], max_length=60)


class DepartmentsIn(BaseModel):
    departments: list[DepartmentIn] = Field(max_length=60)


@router.get("/departments")
def departments_list(_: dict = Depends(auth.require_admin)):
    return {"departments": cases.departments()}


@router.put("/departments")
def departments_save(body: DepartmentsIn, _: dict = Depends(auth.require_admin)):
    try:
        return {"departments": cases.save_departments([d.model_dump() for d in body.departments])}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class SettingsIn(BaseModel):
    values: dict[str, str] = {}
    key: str = Field(default="", max_length=300)


@router.get("/settings")
def settings_view(_: dict = Depends(auth.require_admin)):
    return office.view()


@router.put("/settings")
def settings_save(body: SettingsIn, _: dict = Depends(auth.require_admin)):
    try:
        office.update(body.values, body.key)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return office.view()


@router.get("/households/{mobile}")
def household(mobile: str, _: dict = Depends(auth.require_admin)):
    """The household with each person's profile: saved details (autofill), applications, and per-service eligibility."""
    from app.services.profiles import profile

    return {"mobile": mobile, "max_members": store.MAX_MEMBERS, "members": [profile(m) for m in store.members(mobile)]}


# ---- citizens: everyone who is saved or has applied ---------------------------

@router.get("/citizens")
def citizens_list(q: str = Query("", max_length=100), standing: str = Query("", pattern="^(pending|eligible|rejected|closed|none)?$"),
                  page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100), _: dict = Depends(auth.require_admin)):
    """One page of citizens (search by name, number, village or mandal; filter by standing) with the counts for each filter."""
    from app.services import profiles

    return profiles.citizens(q, standing, page, size)


@router.get("/citizens/{cid:path}")
def citizen_detail(cid: str, _: dict = Depends(auth.require_admin)):
    """A citizen's profile, as in households, plus the other people on the same number."""
    from app.services import profiles

    if not (c := profiles.citizen(cid)):
        raise HTTPException(404, "citizen not found")
    return c


class CitizenIn(BaseModel):
    name: str = Field(max_length=120)
    details: dict[str, str] = {}  # strings only: forms read them back as text


@router.put("/citizens/{mid}")
def citizen_fix(mid: str, body: CitizenIn, _: dict = Depends(auth.require_admin)):
    """Staff correct a saved person's name and details (what the next form fills in). Only saved people can be edited."""
    from app.services import profiles

    member, name = store.get_member(mid), body.name.strip()
    if not member:
        raise HTTPException(404, "citizen not found")
    if not name:
        raise HTTPException(400, "The name cannot be empty")
    details = {k.strip()[:40]: v.strip()[:300] for k, v in body.details.items() if k.strip() and v.strip()}
    details["applicant_name"] = name  # the next form prefills details, not the member's display name
    store.save_member(member["mobile"], mid, name, details)
    return profiles.citizen(mid)


# ---- knowledge base -------------------------------------------------------

def _need_kb() -> None:
    if not (store.PG and config.GEMINI_API_KEY):
        raise HTTPException(503, "The knowledge base needs DATABASE_URL (Neon) and a Gemini key")


@router.get("/kb")
def kb_list(_: dict = Depends(auth.require_admin)):
    docs = store.kb_sources()
    titles = {notices.source(n["id"]): n["title"] for n in store.list_notices()} if docs else {}
    return {"enabled": _kb_ready(), "docs": [{**d, "title": titles.get(d["source"])} for d in docs]}  # a notice's source is only its id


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
    return name.strip(), text.replace("\0", "").strip()  # some PDFs carry NULs, which Postgres refuses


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
    """Cut and embed every document again: built-in checklists, app/data/policies/, notices and everything that was added."""
    _need_kb()
    return rag.reindex_all()


class SearchIn(BaseModel):
    query: str
    k: int = 4
    lang: str = "en-IN"
    answer: bool = False


def kb_search(body: SearchIn) -> dict:
    _need_kb()
    try:
        out = {"hits": rag.search(body.query, max(1, min(body.k, 20)))}
    except Exception as e:
        raise HTTPException(502, f"Search failed: {e}") from e
    if body.answer:
        out["answer"] = rag.answer_from(body.query, body.lang, out["hits"][:4])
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


def _meeting_doc(m: dict) -> str:
    return rag.meeting_doc(m)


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
    """Use the stable meeting ID so duplicate titles and renamed meetings never share a document."""
    if store.PG:
        for name in {m["name"], old_name} - {None}:
            store.kb_delete(f"Meeting: {name}")  # legacy documents were keyed by title
    if not _kb_ready():
        return "not indexed: the knowledge base needs a Neon database and a Gemini key"
    try:
        source = f"Meeting: {m['id']}"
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
    if store.PG:
        store.kb_delete(f"Meeting: {mid}")
        store.kb_delete(f"Meeting: {m['name']}")
    return {"deleted": True}


@router.get("/meetings/{mid}/questions")
def meeting_questions(mid: str, _: dict = Depends(auth.require_admin)):
    """What citizens want answered at this meeting, most asked first."""
    from app.services import meetings

    return {"questions": meetings.ranked(mid)}


@router.get("/conversations")
def conversations_list(channel: str = Query("", pattern="^(web|phone|outbound)?$"), page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                       _: dict = Depends(auth.require_admin)):
    """What was said, newest first, with numbers taken out. WhatsApp chats are under WhatsApp history."""
    out = store.list_conversations(channel, size, (page - 1) * size)
    for c in out["items"]:
        c["title"] = config.REQUEST_TYPES.get(c["request_type"], {}).get("title_en")
    return {**out, "page": page, "size": size}


# ---- services: who can apply -------------------------------------------------

@router.get("/services")
def services_list(_: dict = Depends(auth.require_admin)):
    """Every built-in service with its eligibility limits, the questions asked, and the order they come from."""
    out = []
    for key, rt in config.offered().items():
        if rt.get("template_id"):
            continue
        r = eligibility.rules(key) or {}
        out.append({"key": key, "title": rt["title_en"], "office": rt["office_en"], "about": eligibility.about(key, "en-IN"),
                    "limits": [{"key": k, "label": r["limit_labels"].get(k, k), "value": v} for k, v in eligibility.limits(key).items()],
                    "form": service_forms.view(key),
                    "questions": [eligibility.view(key, q, "en-IN")["question"] for q in r.get("questions", [])],
                    "sources": r.get("sources", []), "verified_on": r.get("verified_on")})
    return {"services": out}


class LimitsIn(BaseModel):
    limits: dict[str, float]


@router.put("/services/{key}/limits")
def service_limits(key: str, body: LimitsIn, _: dict = Depends(auth.require_admin)):
    known = eligibility.limits(key) if key in config.REQUEST_TYPES else {}
    if not body.limits or set(body.limits) - set(known):
        raise HTTPException(400, "unknown limit for this service")
    if any(not 0 <= v <= 100_000_000 for v in body.limits.values()):  # also rejects NaN
        raise HTTPException(400, "a limit must be a number from 0 up")
    out = eligibility.set_limits(key, body.limits)
    rag.sync_later()  # answers to free questions follow the new limits
    intents.sweep_later()  # people turned away by the old limit
    return {"limits": out}


@router.post("/services/limits/from-document")
def limits_from_document(file: UploadFile | None = File(None), text: str = Form(""), _: dict = Depends(auth.require_admin)):
    """New eligibility limits that a notice or order states. Nothing changes until the admin applies one with PUT /services/{key}/limits."""
    _name, text = read_upload(file, "", text)
    if not text:
        raise HTTPException(400, "No text found. Scanned PDFs need a text layer; paste the text instead.")
    if not config.USE_LLM:
        return {"changes": [], "ai": False}
    try:
        return {"changes": eligibility.changes_in(text), "ai": True}
    except Exception as e:
        raise HTTPException(502, f"Could not read the document: {e}") from e


class ServiceFieldIn(BaseModel):
    key: str = Field(default="", max_length=60)  # empty for a new question
    label: str = Field(max_length=120)
    question: str = Field(max_length=300)
    kind: str = "free"
    example: str = Field(default="", max_length=200)


class ServiceFormIn(BaseModel):
    fields: list[ServiceFieldIn] = Field(max_length=50)
    office: str = Field(max_length=300)
    documents: list[str] = Field(default=[], max_length=30)


def _service(key: str) -> str:
    if key not in config.REQUEST_TYPES or config.REQUEST_TYPES[key].get("template_id"):
        raise HTTPException(404, "unknown service")
    return key


@router.put("/services/{key}/form")
def service_form(key: str, body: ServiceFormIn, _: dict = Depends(auth.require_admin)):
    """The questions a service asks, in order, with its office and documents."""
    try:
        return service_forms.save(_service(key), [f.model_dump() for f in body.fields], body.office, body.documents)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e


@router.delete("/services/{key}/form")
def service_form_reset(key: str, _: dict = Depends(auth.require_admin)):
    return service_forms.reset(_service(key))


# ---- notices: notifications, orders, eligibility, grievance routes -----------

class NoticeIn(BaseModel):
    kind: str
    title: str
    body: str
    title_te: str = ""
    body_te: str = ""
    date: str  # YYYY-MM-DD
    source_url: str = ""


def _notice(body: NoticeIn) -> dict:
    d = {k: v.strip() for k, v in body.model_dump().items()}
    if d["kind"] not in notices.KINDS:
        raise HTTPException(400, f"kind must be one of {', '.join(notices.KINDS)}")
    if not d["title"] or not d["body"]:
        raise HTTPException(400, "The notice needs a title and text")
    if len(d["title"]) > 200 or len(d["body"]) > 5000 or len(d["title_te"]) > 200 or len(d["body_te"]) > 5000:
        raise HTTPException(400, "Title up to 200 and text up to 5000 characters")
    try:
        datetime.strptime(d["date"], "%Y-%m-%d")
    except ValueError as e:
        raise HTTPException(400, "Check the date; it should look like 2026-12-31") from e
    if d["source_url"] and not d["source_url"].startswith(("https://", "http://")):
        raise HTTPException(400, "The source link must start with https://")
    return d


@router.get("/notices")
def notices_list(_: dict = Depends(auth.require_admin)):
    return {"enabled": _kb_ready(), "kinds": notices.KINDS, "notices": store.list_notices()}


@router.post("/notices")
def notice_add(body: NoticeIn, _: dict = Depends(auth.require_admin)):
    d = _notice(body)
    nid = store.save_notice(d)
    return {**d, "id": nid, "kb": notices.index({**d, "id": nid})}


@router.put("/notices/{nid}")
def notice_update(nid: str, body: NoticeIn, _: dict = Depends(auth.require_admin)):
    if not any(n["id"] == nid for n in store.list_notices()):
        raise HTTPException(404, "notice not found")
    d = _notice(body)
    store.save_notice(d, nid)
    return {**d, "id": nid, "kb": notices.index({**d, "id": nid})}


@router.delete("/notices/{nid}")
def notice_remove(nid: str, _: dict = Depends(auth.require_admin)):
    if not store.delete_notice(nid):
        raise HTTPException(404, "notice not found")
    store.kb_delete(notices.source(nid))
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
    # Where requests really stand: sent is not acknowledged, and the office closing a case is not the citizen saying it is fixed.
    stand, cases_now = Counter(), []
    try:  # The overview must still load if one old row is odd, so these two charts are best effort.
        cases_now = cases.view([r for r in store.list_submissions(None, limit=5000) if str(r.get("created_at") or "")[:10] >= start])
        for r in cases_now:
            st = {x["key"]: x for x in cases.stages(r)}
            stand["Sent to the office"] += 1
            stand["Acknowledged by the office"] += bool(st.get("acknowledged", {}).get("done"))
            stand["Answered by the office"] += bool(st.get("office_done", {}).get("done"))
            stand["Citizen confirmed fixed"] += r.get("citizen_fixed") == "yes"
            stand["Citizen says not fixed"] += r.get("citizen_fixed") == "no"
    except Exception:
        log.exception("case stages for the overview failed")
        stand, cases_now = Counter(), []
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
        "stages": [{"name": k, "count": stand[k]} for k in ("Sent to the office", "Acknowledged by the office", "Answered by the office",
                                                           "Citizen confirmed fixed", "Citizen says not fixed")],
        "by_department": [{"name": k, "count": n} for k, n in Counter(r.get("department_name") or "Unassigned" for r in cases_now).most_common()],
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
