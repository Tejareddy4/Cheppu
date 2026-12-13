import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from app import config
from app.graph.planner import advance, run_turn
from app.graph.question import confirming, display_prompt
from app.graph.state import Conv
from app.services import conversations, i18n, intents, quality, safety, store, submit, tts, verify
from app.services.privacy import redact


def browser_only(sid: str = "") -> None:
    """Calls and WhatsApp chats have ids made from a phone number, so they can be guessed: no public URL opens them."""
    if sid.startswith(("wa_", "call_")):
        raise HTTPException(404, "session not found")


router = APIRouter(prefix="/api/session", dependencies=[Depends(browser_only)])

_PROGRESS = {"GREET": 0.0, "DESCRIBE": 0.05, "CONFIRM_TYPE": 0.15, "ELIGIBILITY": 0.17, "NOT_ELIGIBLE": 0.17, "NOTIFY": 0.17, "MEMBER": 0.25, "SUMMARY": 0.75, "LETTER_LANG": 0.78, "DRAFT": 0.8, "REVIEW": 0.9, "DONE": 1.0}


class TextIn(BaseModel):
    text: str = ""
    event: str = "text"  # "text" | "silence" | "lang"
    lang: str | None = None  # with event "lang": switch the conversation language
    speak: bool | Literal["later"] = True  # false: Live speaks. "later": reply now, audio from GET /speech
    age_band: str | None = None  # Live's guess from the voice: young | adult | senior


class SessionIn(BaseModel):
    lang: str = i18n.DEFAULT
    speak: bool | Literal["later"] = True
    service: str | None = None  # opened from a service page: skip "what is your problem?"
    answers: dict[str, str | int] = {}  # eligibility answers already given on that page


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


AGE_BANDS = ("young", "adult", "senior")  # still recorded for analytics; never changes the voice
# One voice for everyone: warm, clear and unhurried. Kept SHORT — it prefixes every Live
# message, and a verbose instruction there confuses the model. Never switch tone by age.
PACE = {"senior": "Speak warmly and clearly, at a calm pace.", "adult": "Speak warmly and clearly, at a calm pace.", "young": "Speak warmly and clearly, at a calm pace."}


def pace(c: Conv) -> str:
    return PACE.get(c.age_band or "adult", PACE["adult"])


# Voice made in the background while the reply text is already on screen. ponytail: per process; one container.
_voice_pool = ThreadPoolExecutor(max_workers=8)
_voice: dict = {}  # session id -> Future of base64 WAV (or None: the browser speaks)


def _speak_later(c: Conv, reply: str) -> None:
    _voice.pop(c.id, None)
    if len(_voice) > 500:
        _voice.pop(next(iter(_voice)))
    _voice[c.id] = _voice_pool.submit(tts.speak, reply, c.lang, c.age_band)


def respond(c: Conv, reply: str, choices: list, transcript: str | None = None, deleted: bool = False, error: str | None = None, speak: bool | str = True, action: str | None = None, notice: str = "") -> dict:
    rt = i18n.rtype(c.lang, c.request_type) if c.request_type else None
    done = c.step == "DONE" and c.letter is not None and not deleted
    finish = None
    if done:
        # The Chromium PDF render takes seconds; run it beside TTS instead of before it, and wait for both,
        # so letter_url is ready when the reply arrives.
        def _finish():
            from app.services import pdf

            if pdf.ensure_pdf(c.id, c.letter):  # a repeat at DONE ("print", silence) reuses the PDF and the submission
                submit.submit(c)

        pool = ThreadPoolExecutor(max_workers=1)
        finish = pool.submit(_finish)
        pool.shutdown(wait=False)
    later = speak == "later" and not deleted and config.speech_available() and bool(reply.strip())
    if later:
        _speak_later(c, reply)
    try:
        audio = tts.speak(reply, c.lang, c.age_band) if speak is True else None
    finally:
        if finish is not None:
            finish.result()  # same errors as before: a failed render still fails the request
    return {
        "session_id": c.id,
        "step": c.step,
        "reply": reply,
        "display_prompt": display_prompt(c),
        "notice": notice,  # said before the question: an answer, "could not hear that", ... The screen shows it too
        "confirming": confirming(c),
        "current_field": c.current_field,
        "transcript": transcript,
        "audio": audio,
        "audio_mime": "audio/wav" if audio else None,
        "audio_pending": later,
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
        # the verification gate's state, so the app can reopen the photo sheet after a reload
        "verification": verify.safe_view(c.verification),
    }


def _save(c: Conv) -> None:
    """The session, plus what the office keeps after it is gone: what the person came for, and the redacted conversation."""
    intents.note(c)
    store.save(c.id, c.model_dump_json())
    conversations.keep(c)


def turn(c: Conv, *args, **kw) -> dict:
    channel = i18n.CHANNEL.set(c.channel)
    try:
        return _turn(c, *args, **kw)
    finally:
        i18n.CHANNEL.reset(channel)


def _turn(c: Conv, text: str, event: str = "text", transcript: str | None = None, lang: str | None = None, speak: bool | str = True, age_band: str | None = None) -> dict:
    if age_band in AGE_BANDS:
        c.age_band = age_band
    with quality.capture(text, c.lang, c.channel or "web", conversation_id=c.id, surface="application") as trace:
        out = run_turn(c, redact(text, keep_mobile=c.current_field == "mobile"), event, lang if lang in i18n.LANGS else None)
        c = out["conv"]
        reply = out["reply"]
        if not out.get("deleted") and event == "text" and not c.extras.get("danger") and safety.danger(text):
            c.extras["danger"] = "1"
            reply = f"{safety.line(c.lang)}\n\n{reply}" if reply else safety.line(c.lang)
        quality.mark(answer=reply, outcome=trace["outcome"] if "retrieval_ms" in trace else "workflow",
                     surface="application_question" if "retrieval_ms" in trace else "application",
                     step=out["conv"].step, service=out["conv"].request_type)
    if out.get("deleted"):  # "delete my data" said aloud: the submissions go too
        store.delete(c.id, submissions=True)
        return respond(c, out["reply"], [], transcript, deleted=True)
    _save(c)
    return respond(c, reply, out.get("choices", []), transcript, speak=speak, action=out.get("action"), notice=" ".join(out.get("notes") or []))


@router.post("")
def create_session(body: SessionIn | None = None):
    lang = body.lang if body and body.lang in i18n.LANGS else i18n.DEFAULT
    c = Conv(id=uuid.uuid4().hex, lang=lang)
    if not (body and body.service in config.REQUEST_TYPES):
        return turn(c, "", "start", speak=body.speak if body else True)
    run_turn(c, "", "start")
    out = run_turn(c, body.service)
    for _ in range(len(body.answers)):
        c = out["conv"]
        if c.step != "ELIGIBILITY" or c.current_field not in body.answers:
            break
        out = run_turn(c, redact(str(body.answers[c.current_field]))[:40])
    c = out["conv"]
    _save(c)
    return respond(c, out["reply"], out.get("choices", []), speak=body.speak, notice=" ".join(out.get("notes") or []))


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


# ---- identity verification (see services/verify.py) --------------------------

@router.get("/{sid}/verify")
def get_verify(sid: str):
    return verify.safe_view(load_conv(sid).verification)


@router.post("/{sid}/verify/document")
async def verify_document(sid: str, file: UploadFile = File(...)):
    """A photo of the citizen's ID (camera or upload). Verified, never stored; only the result is kept."""
    c = load_conv(sid)
    raw = await file.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(413, "Image larger than 10 MB")
    if not raw:
        raise HTTPException(400, "No image received")
    c.verification = {**c.verification, "stage": "done", "doc": verify.check_document(c, raw)}
    verify.prefill(c)
    if c.step == "COLLECT" and c.current_field in c.candidates:  # the card answered the question that was waiting
        advance(c)
    store.save(c.id, c.model_dump_json())
    return verify.safe_view(c.verification)


@router.post("/{sid}/verify/skip")
def verify_skip(sid: str):
    """'I'll do it later': the check is passed without verification."""
    c = load_conv(sid)
    out = verify.later(c)
    store.save(c.id, c.model_dump_json())
    return out


@router.post("/{sid}/ask")
def ask(sid: str, body: AskIn):
    """A question about documents, offices or rules in the middle of the form: answer it, then repeat the pending question."""
    from app.services import phone_lookup

    c = load_conv(sid)
    with quality.capture(body.question, c.lang, c.channel or "web", conversation_id=c.id, surface="application_question"):
        try:
            answer = phone_lookup.answer(redact(body.question), c.lang, c.channel or "web") or i18n.ui(c.lang, "rag_unknown")
        except Exception:
            quality.mark(outcome="error")
            answer = i18n.ui(c.lang, "rag_unknown")
        quality.mark(answer=answer)
    return {"say": f"{answer} {c.last_reply}".strip(), "answer": answer, "pace": pace(c)}


@router.get("/{sid}/submission")
def get_submission(sid: str):
    load_conv(sid)
    return {"submissions": store.get_submissions(sid)}


@router.get("/{sid}/transcript")
def get_transcript(sid: str):
    c = load_conv(sid)
    return {"session_id": c.id, "lang": c.lang, "request_type": c.request_type, "fields": c.fields, "turns": c.transcript}


@router.get("/{sid}/speech")
def get_speech(sid: str):
    """The voice for the last reply sent with speak="later". Waits until it is made; audio null means the browser speaks."""
    job = _voice.get(sid)
    if job is None:
        raise HTTPException(404, "no speech pending")
    try:
        audio = job.result(timeout=45)
    except FutureTimeout:
        audio = None
    return {"audio": audio, "audio_mime": "audio/wav" if audio else None}


@router.delete("/{sid}")
def delete_session(sid: str):
    _voice.pop(sid, None)
    store.delete(sid)
    return {"deleted": True}
