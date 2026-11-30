import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import config
from app.config import REQUEST_TYPES
from app.graph.planner import run_turn
from app.graph.state import Conv
from app.services import store, tts
from app.services.privacy import redact

router = APIRouter(prefix="/api/session")

_PROGRESS = {"GREET": 0.0, "DESCRIBE": 0.05, "CONFIRM_TYPE": 0.15, "SUMMARY": 0.75, "DRAFT": 0.8, "REVIEW": 0.9, "DONE": 1.0}


class TextIn(BaseModel):
    text: str = ""
    event: str = "text"  # "text" | "silence"


def load_conv(sid: str) -> Conv:
    raw = store.load(sid)
    if not raw:
        raise HTTPException(404, "session not found")
    return Conv.model_validate_json(raw)


def _progress(c: Conv) -> float:
    if c.step in ("COLLECT", "CONFIRM_VALUE"):
        total = len(c.field_defs()) or 1
        return round(0.2 + 0.5 * len(c.fields) / total, 2)
    return _PROGRESS.get(c.step, 0.0)


def respond(c: Conv, reply: str, choices: list, transcript: str | None = None, deleted: bool = False, error: str | None = None) -> dict:
    rt = REQUEST_TYPES.get(c.request_type) if c.request_type else None
    done = c.step == "DONE" and c.letter is not None and not deleted
    if done:
        from app.services import pdf

        pdf.make_pdf(c.id, c.letter)
    audio = tts.speak(reply)
    return {
        "session_id": c.id,
        "step": c.step,
        "reply": reply,
        "transcript": transcript,
        "audio": audio,
        "audio_mime": "audio/wav" if audio else None,
        "progress": _progress(c),
        "fields": [
            {"key": f["key"], "label_te": f["label_te"], "label_en": f["label_en"], "value": c.fields.get(f["key"]) or c.candidates.get(f["key"]), "confirmed": f["key"] in c.fields}
            for f in c.field_defs()
        ],
        "choices": choices,
        "request_type": c.request_type,
        "request_title": rt["title_te"] if rt else None,
        "mock": config.MOCK_MODE,
        "paused": c.paused,
        "deleted": deleted,
        "letter_ready": done,
        "letter_url": f"/api/session/{c.id}/letter.pdf" if done else None,
        "checklist": rt["documents"] if rt and done else [],
        "office": rt["office_te"] if rt and done else None,
        "error": error,
    }


def turn(c: Conv, text: str, event: str = "text", transcript: str | None = None) -> dict:
    out = run_turn(c, redact(text), event)
    c = out["conv"]
    if out.get("deleted"):
        store.delete(c.id)
        return respond(c, out["reply"], [], transcript, deleted=True)
    store.save(c.id, c.model_dump_json())
    return respond(c, out["reply"], out.get("choices", []), transcript)


@router.post("")
def create_session():
    c = Conv(id=uuid.uuid4().hex)
    return turn(c, "", "start")


@router.get("/{sid}")
def get_session(sid: str):
    return turn(load_conv(sid), "", "resume")


@router.post("/{sid}/text")
def post_text(sid: str, body: TextIn):
    event = body.event if body.event in ("text", "silence") else "text"
    return turn(load_conv(sid), body.text, event, transcript=redact(body.text) if event == "text" else None)


@router.delete("/{sid}")
def delete_session(sid: str):
    store.delete(sid)
    return {"deleted": True}
