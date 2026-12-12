"""Public portal API: services with their eligibility check, meetings, notices and free questions. No sign-in."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import config
from app.services import eligibility, form_agent, i18n, meetings, store
from app.services.privacy import redact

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
def services(lang: str = i18n.DEFAULT) -> dict:
    """What each service page shows: who can apply, where, which papers, and the official forms that can be filled."""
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


@router.post("/services/{key}/eligibility")
def check(key: str, body: CheckIn) -> dict:
    """One step of the eligibility check. Nothing is stored: the page sends back the answers it was given."""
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


class ChatTurn(BaseModel):
    question: str = Field(min_length=2, max_length=600)
    answer: str = Field(max_length=4000)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=600)
    lang: str = i18n.DEFAULT
    history: list[ChatTurn] = Field(default_factory=list, max_length=4)


@router.post("/ask")
def ask(body: AskIn) -> dict:
    """A free question from the homepage, typed or spoken, answered from the knowledge base."""
    lang = _lang(body.lang)
    from app.services import phone_lookup

    history = "\n".join(f"Citizen: {redact(turn.question)}\nAssistant: {redact(turn.answer)}" for turn in body.history)
    return {"answer": phone_lookup.answer(redact(body.question), lang, "web", history=history)}
