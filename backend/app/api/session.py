import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import config
from app.graph.planner import run_turn
from app.graph.question import display_prompt
from app.graph.state import Conv
from app.services import i18n, store, tts
from app.services.privacy import redact

router = APIRouter(prefix="/api/session")

_PROGRESS = {"GREET": 0.0, "DESCRIBE": 0.05, "CONFIRM_TYPE": 0.15, "SUMMARY": 0.75, "LETTER_LANG": 0.78, "DRAFT": 0.8, "REVIEW": 0.9, "DONE": 1.0}


class TextIn(BaseModel):
    text: str = ""
    event: str = "text"  # "text" | "silence" | "lang"
    lang: str | None = None  # with event "lang": switch the conversation language
    speak: bool = True  # false for Gemini Live turns: Live speaks, so skip server TTS


class SessionIn(BaseModel):
    lang: str = i18n.DEFAULT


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


def respond(c: Conv, reply: str, choices: list, transcript: str | None = None, deleted: bool = False, error: str | None = None, speak: bool = True) -> dict:
    rt = i18n.rtype(c.lang, c.request_type) if c.request_type else None
    done = c.step == "DONE" and c.letter is not None and not deleted
    if done:
        from app.services import pdf

        pdf.make_pdf(c.id, c.letter)
    audio = tts.speak(reply, c.lang) if speak else None
    return {
        "session_id": c.id,
        "step": c.step,
        "reply": reply,
        "display_prompt": display_prompt(c),
        "transcript": transcript,
        "audio": audio,
        "audio_mime": "audio/wav" if audio else None,
        "progress": _progress(c),
        "fields": [
            {"key": f["key"], "label_te": i18n.field(c.lang, c.request_type, f["key"])["label"], "label": i18n.field(c.lang, c.request_type, f["key"])["label"], "label_en": f["label_en"], "value": c.fields.get(f["key"]) or c.candidates.get(f["key"]), "confirmed": f["key"] in c.fields}
            for f in c.field_defs()
        ],
        "choices": choices,
        "request_type": c.request_type,
        "request_title": rt["title"] if rt else None,
        "lang": c.lang,
        "letter_lang": c.letter_lang,
        "mock": not config.speech_available(),  # browser handles speech while provider quota cools down
        "paused": c.paused,
        "deleted": deleted,
        "letter_ready": done,
        "letter_url": f"/api/session/{c.id}/letter.pdf" if done else None,
        "checklist": rt["documents"] if rt and done else [],
        "office": rt["office"] if rt and done else None,
        "error": error,
    }


def turn(c: Conv, text: str, event: str = "text", transcript: str | None = None, lang: str | None = None, speak: bool = True) -> dict:
    out = run_turn(c, redact(text), event, lang if lang in i18n.LANGS else None)
    c = out["conv"]
    if out.get("deleted"):
        store.delete(c.id)
        return respond(c, out["reply"], [], transcript, deleted=True)
    store.save(c.id, c.model_dump_json())
    return respond(c, out["reply"], out.get("choices", []), transcript, speak=speak)


@router.post("")
def create_session(body: SessionIn | None = None):
    lang = body.lang if body and body.lang in i18n.LANGS else i18n.DEFAULT
    c = Conv(id=uuid.uuid4().hex, lang=lang)
    return turn(c, "", "start")


@router.get("/{sid}")
def get_session(sid: str):
    return turn(load_conv(sid), "", "resume")


@router.post("/{sid}/text")
def post_text(sid: str, body: TextIn):
    event = body.event if body.event in ("text", "silence", "lang") else "text"
    lang = body.lang if event == "lang" else None
    return turn(load_conv(sid), body.text, event, transcript=redact(body.text) if event == "text" else None, lang=lang, speak=body.speak)


@router.get("/{sid}/transcript")
def get_transcript(sid: str):
    c = load_conv(sid)
    return {"session_id": c.id, "lang": c.lang, "request_type": c.request_type, "fields": c.fields, "turns": c.transcript}


@router.delete("/{sid}")
def delete_session(sid: str):
    store.delete(sid)
    return {"deleted": True}
