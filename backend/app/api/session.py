import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import config
from app.graph.planner import run_turn
from app.graph.question import display_prompt
from app.graph.state import Conv
from app.services import i18n, store, submit, tts
from app.services.privacy import redact

router = APIRouter(prefix="/api/session")

_PROGRESS = {"GREET": 0.0, "DESCRIBE": 0.05, "CONFIRM_TYPE": 0.15, "MEMBER": 0.25, "SUMMARY": 0.75, "LETTER_LANG": 0.78, "DRAFT": 0.8, "REVIEW": 0.9, "DONE": 1.0}


class TextIn(BaseModel):
    text: str = ""
    event: str = "text"  # "text" | "silence" | "lang"
    lang: str | None = None  # with event "lang": switch the conversation language
    speak: bool = True  # false for Gemini Live turns: Live speaks, so skip server TTS
    age_band: str | None = None  # Live's guess from the voice: young | adult | senior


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


AGE_BANDS = ("young", "adult", "senior")
PACE = {
    "senior": "Speak slowly and clearly, with a short pause after each sentence. Say numbers and names one part at a time.",
    "adult": "Speak at a calm, moderate pace.",
    "young": "Speak at a natural, slightly brisk pace.",
}


def pace(c: Conv) -> str:
    return PACE.get(c.age_band or "adult", PACE["adult"])


def respond(c: Conv, reply: str, choices: list, transcript: str | None = None, deleted: bool = False, error: str | None = None, speak: bool = True, action: str | None = None) -> dict:
    rt = i18n.rtype(c.lang, c.request_type) if c.request_type else None
    done = c.step == "DONE" and c.letter is not None and not deleted
    finish = None
    if done:
        # The Chromium PDF render takes seconds; run it beside TTS instead of before it, and wait for both,
        # so letter_url is ready when the reply arrives.
        from concurrent.futures import ThreadPoolExecutor

        def _finish():
            from app.services import pdf

            if pdf.ensure_pdf(c.id, c.letter):  # a repeat at DONE ("print", silence) reuses the PDF and the submission
                submit.submit(c)

        pool = ThreadPoolExecutor(max_workers=1)
        finish = pool.submit(_finish)
        pool.shutdown(wait=False)
    try:
        audio = tts.speak(reply, c.lang, c.age_band) if speak else None
    finally:
        if finish is not None:
            finish.result()  # same errors as before: a failed render still fails the request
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
        "action": action,
        "pace": pace(c),
        "age_band": c.age_band,
    }


def turn(c: Conv, text: str, event: str = "text", transcript: str | None = None, lang: str | None = None, speak: bool = True, age_band: str | None = None) -> dict:
    if age_band in AGE_BANDS:
        c.age_band = age_band
    out = run_turn(c, redact(text, keep_mobile=c.current_field == "mobile"), event, lang if lang in i18n.LANGS else None)
    c = out["conv"]
    if out.get("deleted"):  # "delete my data" said aloud: the submissions go too
        store.delete(c.id, submissions=True)
        return respond(c, out["reply"], [], transcript, deleted=True)
    store.save(c.id, c.model_dump_json())
    return respond(c, out["reply"], out.get("choices", []), transcript, speak=speak, action=out.get("action"))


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
    c = load_conv(sid)
    shown = redact(body.text, keep_mobile=c.current_field == "mobile") if event == "text" else None
    return turn(c, body.text, event, transcript=shown, lang=lang, speak=body.speak, age_band=body.age_band)


class AskIn(BaseModel):
    question: str


@router.post("/{sid}/ask")
def ask(sid: str, body: AskIn):
    """A question about documents, offices or rules in the middle of the form: answer it, then repeat the pending question."""
    from app.services import rag

    c = load_conv(sid)
    answer = rag.answer(redact(body.question), c.lang)
    return {"say": f"{answer} {c.last_reply}".strip(), "answer": answer, "pace": pace(c)}


@router.get("/{sid}/submission")
def get_submission(sid: str):
    load_conv(sid)
    return {"submissions": store.get_submissions(sid)}


@router.get("/{sid}/transcript")
def get_transcript(sid: str):
    c = load_conv(sid)
    return {"session_id": c.id, "lang": c.lang, "request_type": c.request_type, "fields": c.fields, "turns": c.transcript}


@router.delete("/{sid}")
def delete_session(sid: str):
    store.delete(sid)
    return {"deleted": True}
