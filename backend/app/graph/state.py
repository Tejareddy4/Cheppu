"""Conversation state (persisted) and per-turn graph state."""
from typing import Any, TypedDict

from pydantic import BaseModel, Field

from app.config import REQUEST_TYPES

STEPS = ["GREET", "DESCRIBE", "CONFIRM_TYPE", "ELIGIBILITY", "NOT_ELIGIBLE", "NOTIFY", "COLLECT", "CONFIRM_VALUE", "MEMBER", "SUMMARY", "LETTER_LANG", "DRAFT", "REVIEW", "DONE"]
CONFIRM_KINDS = {"number", "phone"}  # digits are repeated back at once; village, mandal and district are read back together as one question; the rest is read back in the summary
_ABOUT_PERSON = ("mobile", "applicant_name", "beneficiary_name", "village", "mandal", "district")


class Letter(BaseModel):
    date: str
    from_lines: list[str]
    to: str
    subject: str
    body: str
    enclosures: list[str]
    signer: str
    readback: str
    lang: str = "te-IN"  # language the letter is written in
    template_id: str | None = None  # set for an admin-uploaded PDF form: the PDF is that form, filled with values
    values: dict[str, str] = Field(default_factory=dict)


class Conv(BaseModel):
    id: str
    step: str = "GREET"
    lang: str = "te-IN"  # language the user speaks; replies follow it
    lang_chosen: bool = False  # WhatsApp: they asked for this language or wrote in its script
    letter_lang: str | None = None  # language of the letter PDF (office language)
    request_type: str | None = None
    pending_types: list[str] = Field(default_factory=list)  # second problem, offered after the first is done
    fields: dict[str, str] = Field(default_factory=dict)  # confirmed values only
    candidates: dict[str, str] = Field(default_factory=dict)  # heard but not yet confirmed
    extras: dict[str, str] = Field(default_factory=dict)  # relation, issue_kind (water|light), original description
    eligibility: dict = Field(default_factory=dict)  # answers given before applying, and "result": ok | override
    current_field: str | None = None  # the field, or the eligibility question, being asked
    letter: Letter | None = None
    letter_key: str = ""  # hash of the facts the letter was drafted from: the same facts never call the LLM again
    last_reply: str = ""
    last_choices: list[dict] = Field(default_factory=list)
    fails: int = 0
    silences: int = 0
    paused: bool = False
    channel: str = "web"  # "web" | "phone" | "whatsapp"
    own_mobile: str | None = None  # the number this call or chat comes from; only then are the names saved on it read out
    members: list[dict] = Field(default_factory=list)  # people saved on this mobile number: [{"id", "name", "details"}]
    member_id: str | None = None  # the saved person this form is for; None = a new person
    intent_id: str | None = None  # this form's row in `intents` (services/intents.py)
    case_keys: dict[str, str] = Field(default_factory=dict)  # service -> this form's submission, so a corrected letter updates it
    age_band: str | None = None  # "young" | "adult" | "senior", guessed from the voice; sets speaking pace
    # Identity verification gate (see services/verify.py): {"stage": "asked"|"done"|"skipped",
    # "eligible": bool, "reason", "required_doc", "doc": {verdict, doc_type, name, dob, age, id_last4, ...}}
    verification: dict = Field(default_factory=dict)
    history: list[dict] = Field(default_factory=list)
    # Saved conversation: [{"role": "user"|"cheppu", "text", "step", "lang", "at"}]
    transcript: list[dict] = Field(default_factory=list)

    def field_defs(self) -> list[dict]:
        return REQUEST_TYPES[self.request_type]["fields"] if self.request_type else []

    def missing(self) -> list[str]:
        """Still to be asked, in order: the problem first, then who and where. An uploaded form keeps the order it is printed in."""
        keys = [f["key"] for f in self.field_defs() if f["key"] not in self.fields]
        return keys if REQUEST_TYPES.get(self.request_type or "", {}).get("template_id") else sorted(keys, key=lambda k: k in _ABOUT_PERSON)

    def heard_places(self) -> list[str]:
        return [f["key"] for f in self.field_defs() if f["kind"] == "place" and f["key"] in self.candidates]

    def unheard_places(self) -> list[str]:
        return [f["key"] for f in self.field_defs() if f["kind"] == "place" and f["key"] not in self.candidates and f["key"] not in self.fields]

    def snapshot(self) -> dict:
        return self.model_dump(exclude={"history", "transcript"})


class TurnState(TypedDict, total=False):
    conv: Conv
    text: str
    event: str  # "text" | "silence" | "start" | "resume" | "lang"
    lang: str | None  # explicit language (switcher tap or STT-detected)
    last: str | None  # which agent just ran
    next: str  # where the planner routes next
    # agent inputs / outputs
    extract_mode: str  # "all" | "field"
    classification: dict[str, Any]
    extraction: dict[str, Any]
    decision: dict[str, Any]
    notes: list[str]  # short Telugu prefixes for the reply, e.g. "సరిగ్గా వినపడలేదు"
    ask_example: bool
    greet: bool
    say_only: bool  # reply is just the notes (stop, delete, pause)
    no_history: bool  # do not push an undo snapshot for this turn
    reply: str
    choices: list[dict]
    deleted: bool
    action: str  # client action for this turn, e.g. "print"
