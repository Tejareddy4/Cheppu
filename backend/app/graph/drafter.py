"""Drafter agent: formal Telugu letter from confirmed facts only."""
import logging
import re
from collections import defaultdict
from datetime import date

from pydantic import BaseModel

from app import config
from app.config import REQUEST_TYPES
from app.graph.state import Conv, Letter, TurnState
from app.services import llm

log = logging.getLogger("cheppu.drafter")
_SAMPLE = re.compile(r"\s*\(SAMPLE - verify before use\)")


def _vars(c: Conv) -> dict:
    v = defaultdict(str, c.fields)
    rel = c.extras.get("relation")
    v["relation_phrase"] = f"నా {rel} " if rel and c.fields.get("beneficiary_name") != c.fields.get("applicant_name") else ""
    v["issue_phrase"] = c.extras.get("issue_phrase", "సమస్య")
    return v


def _frame(c: Conv) -> dict:
    rt = REQUEST_TYPES[c.request_type]
    f = c.fields
    office = _SAMPLE.sub("", rt["office_te"])
    where = f"{f.get('village', '')} గ్రామం" if c.request_type == "water_or_streetlight_complaint" else f"{f.get('mandal', '')} మండలం"
    return {
        "date": date.today().strftime("%d-%m-%Y"),
        "from_lines": [f.get("applicant_name", ""), f"{f.get('village', '')} గ్రామం, {f.get('mandal', '')} మండలం,", f"{f.get('district', '')} జిల్లా."],
        "to": f"{office}, {where}, {f.get('district', '')} జిల్లా.",
        "enclosures": [_SAMPLE.sub("", d) for d in rt["documents"]],
        "signer": f.get("applicant_name", ""),
    }


def _readback(c: Conv, subject: str) -> str:
    f = c.fields
    office = _SAMPLE.sub("", REQUEST_TYPES[c.request_type]["office_te"]).split(",")[0]
    return (
        f"ఈ లేఖ {office.replace('గారు', 'గారికి')}. రాసేది {f.get('applicant_name', '')}. విషయం: {subject}. "
        f"ఇందులో మీరు చెప్పినవి: {f.get('since_when', '')}, {f.get('description', '')}. "
        "చివరగా సమస్యను పరిష్కరించమని వినయంగా కోరాము."
    )


def draft_template(c: Conv) -> Letter:
    rt = REQUEST_TYPES[c.request_type]
    v = _vars(c)
    subject = rt["subject_te"].format_map(v)
    body = rt["body_te"].format_map(v)
    return Letter(subject=subject, body=body, readback=_readback(c, subject), **_frame(c))


class LLMDraft(BaseModel):
    subject: str
    body: str
    readback: str


def _digits(s: str) -> set[str]:
    return set(re.findall(r"\d+", s))


def draft_llm(c: Conv) -> Letter:
    rt = REQUEST_TYPES[c.request_type]
    tmpl = draft_template(c)
    facts = dict(c.fields)
    if c.extras.get("relation"):
        facts["relation_of_beneficiary_to_applicant"] = c.extras["relation"]
    if c.extras.get("issue_phrase"):
        facts["issue"] = c.extras["issue_phrase"]
    system = (
        "You draft formal Telugu application letters to Indian government offices for rural citizens. "
        "Use ONLY the confirmed facts given. Never invent names, dates, amounts, numbers, scheme names, rules or laws. "
        "Write the subject (one line) and the body (2-4 short formal paragraphs, no salutation, no signature, no From/To). "
        "Also write 'readback': a short, very simple spoken Telugu summary of the letter for someone who cannot read."
    )
    user = (
        f"Letter type: {rt['title_en']}\nAddressed to: {tmpl.to}\nConfirmed facts (JSON): {facts}\n"
        f"Reference body you may improve but must stay faithful to:\n{tmpl.body}"
    )
    d = llm.json_call(system, user, LLMDraft, max_tokens=1500)
    allowed = _digits(" ".join(c.fields.values()))
    if _digits(d.subject + d.body + d.readback) - allowed:
        raise ValueError("draft introduced numbers not in the confirmed facts")
    if c.fields.get("applicant_name") and c.fields["applicant_name"] not in d.body:
        raise ValueError("draft lost the applicant name")
    return tmpl.model_copy(update={"subject": d.subject, "body": d.body, "readback": d.readback})


def draft(c: Conv) -> Letter:
    if config.USE_LLM:
        try:
            return draft_llm(c)
        except Exception as e:
            log.warning("drafter LLM failed, using template: %s", e)
    return draft_template(c)


def drafter_node(s: TurnState) -> dict:
    c = s["conv"]
    c.letter = draft(c)
    return {"last": "drafter"}
