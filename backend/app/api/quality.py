"""Admin-only review and evaluation. Corrections are drafts until separately published into the KB."""
import time
import uuid
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from app import config
from app.services import auth, evaluation, quality, store

router = APIRouter(prefix="/quality", dependencies=[Depends(auth.require_admin)])


@router.get("")
def overview(days: int = Query(7, ge=1, le=90), conversation_id: str = Query("", max_length=100)):
    return quality.dashboard(days, conversation_id)


@router.get("/turns/{tid}")
def detail(tid: uuid.UUID):
    row = store.quality_get(tid.hex)
    if not row:
        raise HTTPException(404, "Turn not found")
    return {**row, "suggested_sources": quality.source_suggestions(row["question"])}


class ReviewIn(BaseModel):
    status: Literal["pending", "correct", "incorrect", "resolved"]
    note: str = Field(default="", max_length=2000)
    expected_answer: str = Field(default="", max_length=2000)
    source_url: str = Field(default="", max_length=1000)
    evidence: str = Field(default="", max_length=4000)

    @field_validator("source_url")
    @classmethod
    def source(cls, value):
        value = value.strip()
        if value:
            u = urlsplit(value)
            if u.scheme != "https" or not u.hostname or u.username or u.password:
                raise ValueError("Use an HTTPS source link without credentials")
        return value


@router.put("/turns/{tid}/review")
def review(tid: uuid.UUID, body: ReviewIn, admin: dict = Depends(auth.require_admin)):
    if body.status in ("correct", "resolved") and not (body.source_url.strip() and body.evidence.strip()):
        raise HTTPException(422, "A verified review needs a source link and evidence excerpt")
    data = {**body.model_dump(), "note": quality.clean(body.note), "expected_answer": quality.clean(body.expected_answer),
            "evidence": quality.clean(body.evidence), "by": admin["email"], "at": time.time()}
    if not store.quality_review(tid.hex, body.status, data):
        raise HTTPException(404, "Turn not found")
    return {"saved": True, "published": False}


class CaseIn(BaseModel):
    turn_id: uuid.UUID
    facts: list[str] = Field(min_length=1, max_length=12)
    expect_refusal: bool = False

    @field_validator("facts")
    @classmethod
    def facts_valid(cls, values):
        if any(not value.strip() or len(value) > 500 for value in values):
            raise ValueError("Each fact must contain 1 to 500 characters")
        return [quality.clean(v.strip()) for v in values]


@router.get("/cases")
def cases():
    return {"items": store.quality_cases()}


@router.post("/cases")
def add_case(body: CaseIn, admin: dict = Depends(auth.require_admin)):
    row = store.quality_get(body.turn_id.hex)
    if not row:
        raise HTTPException(404, "Turn not found")
    review = row["review"]
    if row["review_status"] not in ("correct", "resolved") or not review.get("evidence") or not review.get("source_url"):
        raise HTTPException(422, "Verify the source and mark the review correct or resolved first")
    if row["surface"] in ("application", "eligibility"):
        raise HTTPException(422, "Workflow turns need workflow tests; this evaluator replays knowledge questions")
    try:
        store.quality_case_put(row["id"], row["conversation_id"], {"question": row["question"], "lang": row["lang"], "history": row["history"],
            "facts": body.facts, "expect_refusal": body.expect_refusal, "source_url": review["source_url"], "evidence": review["evidence"], "approved_by": admin["email"], "approved_at": time.time()})
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"id": row["id"], "published": False}


@router.delete("/cases/{cid}")
def delete_case(cid: uuid.UUID):
    store._run("DELETE FROM quality_cases WHERE id=?", (cid.hex,))
    return {"deleted": True}


class RunIn(BaseModel):
    case_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)


@router.get("/runs")
def runs():
    return {"items": store.quality_runs()}


@router.post("/runs", status_code=202)
def start_run(body: RunIn, background: BackgroundTasks):
    if not config.USE_LLM:
        raise HTTPException(503, "Configure an AI provider before running model evaluations")
    by_id = {c["id"]: c for c in store.quality_cases()}
    ids = list(dict.fromkeys(c.hex for c in body.case_ids))
    if any(cid not in by_id for cid in ids):
        raise HTTPException(404, "Evaluation case not found")
    if not evaluation.running.acquire(blocking=False):
        raise HTTPException(409, "An evaluation is already running")
    rid = uuid.uuid4().hex
    try:
        store.quality_run_save(rid, "running", {"total": len(ids), "target": 90})
        background.add_task(evaluation.run, rid, [by_id[cid] for cid in ids])
    except Exception:
        evaluation.running.release()
        raise
    return {"id": rid, "status": "running"}
