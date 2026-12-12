"""Letter and filled-form PDF download."""
import re

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from app.api.session import load_conv
from app.config import PDF_DIR
from app.services import pdf

router = APIRouter(prefix="/api/session")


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
