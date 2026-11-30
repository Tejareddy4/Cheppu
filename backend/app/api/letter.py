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
    return FileResponse(
        path,
        media_type="application/pdf",
        filename="cheppu-letter.pdf",
        content_disposition_type="attachment" if download == 1 else "inline",
    )
