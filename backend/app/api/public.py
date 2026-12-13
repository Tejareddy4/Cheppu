"""Public portal API: services with their eligibility check, meetings, notices and free questions. No sign-in."""
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app import config
from app.services import eligibility, form_agent, i18n, meetings, phone_lookup, quality, store
from app.services.privacy import redact
from app.services import assistant_navigation

router = APIRouter(prefix="/api")


@router.get("/meetings")
def meetings_portal() -> dict:
    """Upcoming and past meetings for the public homepage — soonest first, then most recent first."""
    upcoming, past = meetings.split()
    return {"upcoming": upcoming, "past": past}


class MeetingQuestionIn(BaseModel):
    question: str = Field(max_length=500)
    name: str = Field(default="", max_length=80)
    lang: str = i18n.DEFAULT


@router.post("/meetings/{mid}/questions")
def meeting_question(mid: str, body: MeetingQuestionIn) -> dict:
    """A citizen's question for an upcoming meeting. Only the office sees the list."""
    try:
        meetings.ask(mid, body.question, body.name, "web", _lang(body.lang))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True}


@router.get("/notices")
def notices_portal() -> dict:
    return {"notices": store.list_notices()}


def _lang(lang: str) -> str:
    return lang if lang in i18n.LANGS else i18n.DEFAULT


@router.get("/services")
def services(response: Response, lang: str = i18n.DEFAULT) -> dict:
    """What each service page shows: who can apply, where, which papers, and the official forms that can be filled."""
    response.headers["Cache-Control"] = "public, max-age=60"  # the same for everyone; an admin's change shows within a minute
    lang, forms = _lang(lang), form_agent.list_forms()
    out = []
    for key, rt in config.offered().items():
        if rt.get("template_id"):  # an uploaded form with no service: listed under /forms
            continue
        t, r = i18n.rtype(lang, key), eligibility.rules(key) or {}
        out.append({"key": key, "title": t["title"], "title_en": rt["title_en"], "about": eligibility.about(key, lang), "office": t["office"],
                    "documents": t["documents"], "asks": [f["label"] for f in t["fields"].values()],
                    "has_check": bool(r.get("questions")), "sources": r.get("sources", []), "verified_on": r.get("verified_on"),
                    "forms": [{"id": f["id"], "title": f["title"]} for f in forms if f["service"] == key]})
    return {"services": out}


class CheckIn(BaseModel):
    answers: dict[str, str | int] = {}
    text: str = Field(default="", max_length=600)  # the answer to the pending question: tapped, typed or spoken
    lang: str = i18n.DEFAULT
    conversation_id: UUID | None = None


def _check(key: str, body: CheckIn) -> dict:
    """One step of the eligibility check; the page sends back the answers it was given."""
    r, lang = eligibility.rules(key), _lang(body.lang)
    if not r or eligibility.service_of(key) != key:
        raise HTTPException(404, "this service has no eligibility check")
    answers = {q["key"]: v for q in r["questions"] if q["key"] in body.answers and (v := eligibility.clean(q, body.answers[q["key"]])) is not None}
    q, unclear = eligibility.pending(key, answers), False
    if q and body.text.strip():
        val = eligibility.parse(q, redact(body.text), lang)
        if val is None:
            unclear = True
        else:
            answers[q["key"]] = val
            q = eligibility.pending(key, answers)
    reason = eligibility.failed(key, answers, lang)
    return {"answers": answers, "status": "not_eligible" if reason else "ask" if q else "eligible", "reason": reason, "unclear": unclear,
            "question": eligibility.view(key, q, lang) if q and not reason else None, "total": len(r["questions"])}


@router.post("/services/{key}/eligibility")
def check(key: str, body: CheckIn) -> dict:
    cid = body.conversation_id or uuid4()
    with quality.capture(body.text, _lang(body.lang), conversation_id=f"portal_{cid.hex}", surface="eligibility"):
        result = _check(key, body)
        question = result.get("question") or {}
        quality.mark(answer=result.get("reason") or question.get("question") or result["status"],
                     outcome="workflow", service=key, step=result["status"], unclear=result["unclear"])
    return {**result, "conversation_id": str(cid)}


class ChatTurn(BaseModel):
    question: str = Field(min_length=2, max_length=600)
    answer: str = Field(max_length=4000)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=600)
    lang: str = i18n.DEFAULT
    history: list[ChatTurn] = Field(default_factory=list, max_length=4)
    conversation_id: UUID | None = None
    input_mode: Literal["text", "voice"] = "text"
    page: str = Field(default="", max_length=240)


@router.get("/assistant")
def assistant_capabilities():
    return {"audience": "citizen", "version": 1, "actions": assistant_navigation.catalog()}


@router.post("/ask")
@router.post("/assistant/chat")
def ask(body: AskIn) -> dict:
    """A free question from the homepage, typed or spoken, answered from the knowledge base."""
    lang = _lang(body.lang)
    history = "\n".join(f"Citizen: {redact(turn.question)}\nAssistant: {redact(turn.answer)}" for turn in body.history)
    cid = body.conversation_id or uuid4()
    route = assistant_navigation.resolve(body.question, lang, history=[t.model_dump() for t in body.history], page=body.page)
    with quality.capture(body.question, lang, conversation_id=f"portal_{cid.hex}", surface="citizen_chat", input_mode=body.input_mode, history=history) as trace:
        answer = route.get("answer") or (route["actions"][0]["label"] if route.get("navigation") else phone_lookup.answer(redact(body.question), lang, "web", history=history))
        quality.mark(answer=answer)
    return {"answer": answer, "lang": lang, "actions": route["actions"], "navigation": route["navigation"], "conversation_id": str(cid), "turn_id": trace["id"], "recorded": trace.get("saved", False)}


@router.delete("/ask/{conversation_id}")
def delete_chat(conversation_id: UUID) -> dict:
    """The unguessable chat ID is its deletion capability; no public transcript read endpoint."""
    store.quality_delete(f"portal_{conversation_id.hex}")
    return {"deleted": True}
