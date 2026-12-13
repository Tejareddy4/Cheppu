"""Letter and filled-form PDF download."""
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response

from app.api.session import browser_only, load_conv
from app.config import PDF_DIR
from app.services import pdf, store, submit

router = APIRouter(prefix="/api/session", dependencies=[Depends(browser_only)])
shared = APIRouter(prefix="/api/letters")


@shared.get("/{until}/{signature}/{key:path}")
def shared_letter(until: int, signature: str, key: str):
    """The link sent by WhatsApp text when the PDF itself could not be delivered. Signed for one letter, and it expires."""
    data = store.submission_pdf(key) if submit.link_ok(key, until, signature) else None
    if not data:
        raise HTTPException(404, "This link has expired. Ask the office with your CH reference.")
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="cheppu-letter.pdf"', "Cache-Control": "private, no-store"})


@router.get("/{sid}/letter.pdf")
def get_letter(sid: str, download: int = Query(default=0)):
    c = load_conv(sid)
    if not c.letter:
        raise HTTPException(409, "letter not drafted yet")
    path = PDF_DIR / f"{c.id}.pdf"
    if not path.exists():
        path = pdf.make_pdf(c.id, c.letter)
    # A template letter IS the filled government form: name the file after it, so the citizen
    # can tell the filled form apart from a plain letter.
    name = re.sub(r"[^\w.-]+", "_", c.letter.subject)[:60].strip("_") if c.letter.template_id else ""
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"{name or 'cheppu-letter'}.pdf",
        content_disposition_type="attachment" if download == 1 else "inline",
    )
