"""Public form-agent API: index the PDF forms in the service folders, match a citizen's problem to a form, and
fill that PDF with the answers. Open like the kiosk endpoints (no sign-in); admins keep their own
template tools under /api/admin."""
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app import config
from app.services import auth, form_agent, store

log = logging.getLogger("cheppu.forms")
router = APIRouter(prefix="/api/forms")


class ProblemIn(BaseModel):
    problem: str = Field(min_length=3)
    lang: str = ""  # BCP-47 like te-IN; labels come back in this language when supported


class SaveIn(BaseModel):
    """The citizen's problem and answers, kept as a JSON record the fill step reads back."""
    form_id: str
    values: dict[str, str] = {}
    lang: str = ""
    problem: str = ""
    confidence: float | None = None
    reason: str = ""


class FillIn(BaseModel):
    form_id: str = ""  # empty when record_id is given: the record carries the form and the values
    values: dict[str, str] = {}
    lang: str = ""
    problem: str = ""
    record_id: str = ""


@router.get("")
def forms():
    return {"forms": form_agent.list_forms(), "folder": str(config.FORMS_DIR)}


@router.post("/scan", dependencies=[Depends(auth.require_admin)])
def scan():
    """Index every new PDF in the forms folder (Gemini reads each file once; re-runs are cheap)."""
    return form_agent.scan_folder()


@router.post("/match")
def match(body: ProblemIn):
    try:
        return form_agent.match_form(body.problem.strip(), body.lang)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    except Exception as e:
        log.warning("match failed: %s", e)
        raise HTTPException(502, f"could not pick a form: {e}") from e


@router.post("/prepare")
def prepare(body: FillIn):
    """Dry run: which values land on which fields, which blanks stay empty."""
    try:
        return form_agent.prepare(body.form_id, body.values, body.lang)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:
        log.warning("prepare failed: %s", e)
        raise HTTPException(502, f"could not map the answers: {e}") from e


@router.post("/save")
def save(body: SaveIn):
    """Store the problem and the answers as a JSON record; returns the mapped values and the
    blanks that will stay empty."""
    try:
        return form_agent.save_record(body.problem.strip(), body.form_id, body.values, body.lang,
                                      body.confidence, body.reason)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:
        log.warning("save failed: %s", e)
        raise HTTPException(502, f"could not save the answers: {e}") from e


@router.get("/records", dependencies=[Depends(auth.require_admin)])  # names, mobiles and answers
def records(limit: int = 30):
    """Saved form-agent requests, newest first."""
    return {"records": form_agent.list_records(max(1, min(limit, 100)))}


@router.get("/records/{rid}/pdf", dependencies=[Depends(auth.require_admin)])
def record_pdf(rid: str):
    """The filled PDF stored with a record (only there once the record has been filled)."""
    pdf = store.submission_pdf(rid)
    if not pdf:
        raise HTTPException(404, "no filled PDF for this record yet")
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{rid}.pdf"'})


@router.post("/fill")
def fill(body: FillIn, inline: bool = False):
    """Apply the saved answers to the matched PDF. With record_id, re-fills that stored record;
    otherwise the answers are saved as a new record first, then filled from it."""
    if not body.record_id and not body.form_id:
        raise HTTPException(422, "record_id or form_id is needed")
    try:
        if body.record_id:
            rid = body.record_id
            pdf, info = form_agent.fill_record(rid, body.values or None)
        else:
            rec = form_agent.save_record(body.problem.strip(), body.form_id, body.values, body.lang)
            rid = rec["id"]
            pdf, info = form_agent.fill_record(rid)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:
        log.warning("fill failed: %s", e)
        raise HTTPException(502, f"could not fill the form: {e}") from e
    title = re.sub(r"[^\w.-]+", "_", info["form"]["title"])[:60] if info.get("form") else (body.form_id or rid)
    disp = "inline" if inline else "attachment"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'{disp}; filename="{title or rid}.pdf"',
                             "X-Record-Id": rid,
                             "X-Reference": store.ref(rid),
                             "X-Filled-Fields": str(len(info["values"])),
                             "X-Missing-Fields": ",".join(info["missing"])[:1800]})
