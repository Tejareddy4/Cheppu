"""Identity verification: the early gate after 'who the problem is', age bars from the ID's
date of birth, the document photo check, and 'later' always passing."""
import io

import pytest

from app import config
from app.services import verify as v
from app.tests.conftest import say
from app.tests.test_flow import fill_to_summary, new_mobile, start


@pytest.fixture(autouse=True)
def _gate_on(monkeypatch):
    """conftest disables the gate for the flow tests; these tests exercise it, so it stays on."""
    monkeypatch.setattr(config, "VERIFY_DOCS", True)


def _png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "#ffffff").save(buf, format="JPEG")
    return buf.getvalue()


def _say(client, sid, text):
    r = client.post(f"/api/session/{sid}/text", json={"text": text, "speak": False})
    assert r.status_code == 200, r.text
    return r.json()


def _problem(client):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు")
    assert r["step"] == "CONFIRM_TYPE"
    return sid, r


def test_gate_fires_right_after_who_the_problem_is(client):
    """The eligibility check runs the instant the beneficiary is confirmed — not at the end."""
    sid, r = _problem(client)
    r = _say(client, sid, "అవును")  # confirm the pension problem
    seen = None
    for _ in range(8):  # mobile, then the names
        if r["verification"].get("stage"):
            seen = r
            break
        key = next((f["key"] for f in r["fields"] if not f["confirmed"]), None)
        r = _say(client, sid, {"mobile": new_mobile(), "applicant_name": "రాము", "beneficiary_name": "లక్ష్మి"}.get(key, "వివరాలు"))
        if r["step"] == "CONFIRM_VALUE":
            r = _say(client, sid, "అవును")
    assert seen, "the gate never fired"
    assert seen["step"] in ("COLLECT", "CONFIRM_VALUE")  # mid-conversation, not at the summary
    assert seen["action"] == "verify" and seen["verification"]["stage"] == "asked"  # mock: unknown eligibility
    assert seen["verification"]["min_age"] == 57  # pension bar
    assert seen["reply"]  # the verdict is spoken with the next question


def test_summary_still_reached_and_later_passes(client):
    sid, _ = _problem(client)
    fill_to_summary(client, sid)  # the gate fires along the way; the conversation continues
    r = _say(client, sid, "అవును")
    assert r["action"] == "verify" and r["verification"]["stage"] == "asked"  # sheet still pending at the summary
    r = _say(client, sid, "తర్వాత")  # "I'll do it later": pass the check, write the letter
    assert r["step"] in ("DRAFT", "REVIEW"), r
    assert r["verification"]["stage"] == "skipped"


def test_later_button_word_too(client):
    sid, _ = _problem(client)
    fill_to_summary(client, sid)
    _say(client, sid, "అవును")
    r = _say(client, sid, "__later__")  # the sheet's tapped button arrives as text
    assert r["verification"]["stage"] == "skipped", r


def test_document_photo_check_and_continue(client):
    sid, _ = _problem(client)
    fill_to_summary(client, sid)
    r = c_doc = client.post(f"/api/session/{sid}/verify/document", files={"file": ("id.jpg", _png(), "image/jpeg")})
    assert r.status_code == 200, r.text
    v1 = r.json()
    assert v1["stage"] == "done" and v1["doc"]["verdict"] in ("pass", "concern", "fail")
    out = _say(client, sid, "అవును")  # the confirm proceeds: the gate is done
    assert out["step"] in ("DRAFT", "REVIEW"), out
    assert out["verification"]["doc"]["verdict"] == v1["doc"]["verdict"]


def test_skip_endpoint_and_status(client):
    sid, _ = _problem(client)
    fill_to_summary(client, sid)
    r = client.post(f"/api/session/{sid}/verify/skip")
    assert r.status_code == 200 and r.json()["stage"] == "skipped"
    got = client.get(f"/api/session/{sid}/verify").json()
    assert got["stage"] == "skipped" and "doc" not in got


def test_age_bar_from_the_cards_date_of_birth():
    class C:  # a stand-in conv: pension request, the name already collected
        fields = {"applicant_name": "Kavitha"}
        request_type = "pension_stopped"
        lang = "en-IN"

    card = {"doc_type": "aadhaar", "name": "Kavitha", "dob": "01/01/2009", "id_last4": "0123", "readable": True}
    got = v._verdict_from(card, C)  # 17 years old on the card: below the pension bar
    assert got["verdict"] == "fail" and got["age_ok"] is False and got["age"] == 17 and got["min_age"] == 57
    assert "needs 57+" in got["reason"]

    card2 = {**card, "dob": "15/06/1965"}  # 60ish: above the bar, name matches
    got2 = v._verdict_from(card2, C)
    assert got2["verdict"] == "pass" and got2["age_ok"] is True


def test_stated_age_below_the_bar_skips_the_document_step(client):
    """A form that collects the age: below the bar, the pre-check says not eligible and skips."""
    from app.graph.state import Conv

    c = Conv(id="t1", lang="en-IN", request_type="voter_id_correction")
    c.fields = {"applicant_name": "Young", "age": "17"}
    out = v.eligibility(c)  # voter services need 18+
    assert out["eligible"] is False and out["min_age"] == 18 and "18+" in out["reason"]
    reply = v.gate(c)
    assert c.verification["stage"] == "done"  # shown, and the document step is skipped
    assert "may not be eligible" in reply.lower() and "skipped" in reply.lower()


def test_min_age_rules():
    assert v.min_age_for("pension_stopped", "Pension stopped") == 57
    assert v.min_age_for("tpl_1", "Cheyutha Pension Application") == 57
    assert v.min_age_for("voter_id", "Voter correction") == 18
    assert v.min_age_for("water_or_streetlight_complaint", "Water") is None


def test_matching_rules():
    assert v._name_match("Srinivas Reddy", "Srinivas Reddy") is True
    assert v._name_match("Ramulu", "Ramulu G") is True          # printed suffix still matches
    assert v._name_match("Kavitha", "Ramanamma") is False
    assert v._name_match("", "Kavitha") is None                 # unknown, never False
    assert v._age_from_dob("15/06/1965") is not None and v._age_from_dob("bad") is None
    assert v._compare_age("58", 57) is True                     # +-2 years of slack
    assert v._compare_age("58", 30) is False
    assert v._compare_age(None, 58) is None
    assert v.is_later("__later__") and v.is_later("I will do it later") and not v.is_later("yes")


def test_name_and_age_crosscheck_build_the_verdict():
    class C:
        fields = {"applicant_name": "Kavitha", "age": "34"}
        request_type = "water_or_streetlight_complaint"  # no age bar: only the cross-check matters
        lang = "en-IN"

    doc = {"doc_type": "aadhaar", "name": "Kavitha", "dob": "01/01/1992", "id_last4": "4321", "readable": True}
    got = v._verdict_from(doc, C)
    assert got["verdict"] == "pass" and got["name_match"] is True and got["age_match"] is True
    doc2 = {**doc, "name": "Ramanamma", "dob": "01/01/1970"}
    got2 = v._verdict_from(doc2, C)
    assert got2["verdict"] == "fail" and got2["name_match"] is False and got2["age_match"] is False


def test_phone_call_never_asks_for_a_photo(client, monkeypatch):
    """A phone call has no verification screen: no 'screen is open' line mid-call, and yes at the summary
    writes the letter with the check skipped (the office verifies)."""
    from app.api import agent
    from app.graph import planner
    from app.services import store

    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")
    asked = []
    real_gate = v.gate
    monkeypatch.setattr(v, "gate", lambda c: asked.append(c.channel) or real_gate(c))
    call = "verify-phone-1"
    agent._drive(call, "", "te-IN", "9123400001")
    sid = agent._sid(call)
    from app.api.session import load_conv

    c = load_conv(sid)
    c.channel = "phone"
    store.save(sid, c.model_dump_json())
    r = agent._drive(call, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు", "te-IN")
    seen = []
    for _ in range(25):
        seen.append(r["say"])
        c = load_conv(sid)
        if c.step in ("DRAFT", "REVIEW", "DONE"):
            break
        key = c.current_field
        if c.step in ("CONFIRM_TYPE", "CONFIRM_VALUE", "SUMMARY"):
            text = "అవును"
        else:
            text = {"mobile": "9123400001", "applicant_name": "రాము", "beneficiary_name": "లక్ష్మి"}.get(key, "వివరాలు")
        r = agent._drive(call, text, "te-IN")
    c = load_conv(sid)
    assert c.step in ("DRAFT", "REVIEW", "DONE"), (c.step, seen[-3:])
    assert not asked and c.verification.get("stage") in (None, "skipped")
    assert not any("స్క్రీన్" in s for s in seen)
    assert planner.NO_CAMERA == ("phone", "whatsapp")


def test_complaint_reaches_the_letter_without_an_id_photo(client):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "మా వీధిలో నల్లా నీళ్లు రావడం లేదు")
    assert r["request_type"] == "water_or_streetlight_complaint"
    r = fill_to_summary(client, sid)
    r = _say(client, sid, "అవును")
    assert r["step"] in ("DRAFT", "REVIEW") and r["action"] != "verify" and not r["verification"].get("stage")


def test_eligibility_uses_the_quick_models_and_survives_an_outage(monkeypatch):
    from app.graph.state import Conv
    from app.services import llm

    monkeypatch.setattr(config, "USE_LLM", True)
    c = Conv(id="quick", lang="en-IN", request_type="land_record_correction", fields={"applicant_name": "Lakshmi"})  # no official rules
    seen = {}
    monkeypatch.setattr(llm, "json_call", lambda system, user, schema, **kw: seen.update(kw) or schema(eligible=True, required_doc="aadhaar"))
    assert v.eligibility(c)["required_doc"] == "aadhaar" and "models" not in seen  # no models given: the quick text chain
    monkeypatch.setattr(llm, "json_call", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("all down")))
    assert v.eligibility(c)["eligible"] is None and v.eligibility(c)["required_doc"] == "any"


def test_official_rules_set_the_age_bar_without_a_model(monkeypatch):
    """A widow's pension starts at 18 and a weaver's at 50: neither may be told, or failed for, the old age bar of 57."""
    from datetime import date

    from app.graph.state import Conv
    from app.services import llm

    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(llm, "json_call", lambda *a, **kw: pytest.fail("the rules decide, no model call"))
    rest = {"income_ok": "yes", "land_over": "no", "vehicle": "no", "job_or_pension": "no"}
    for kind, age, bar in (("widow", 40, 18), ("weaver", 52, 50), ("old_age", 60, 57), ("disabled", None, None)):
        c = Conv(id="bar", lang="en-IN", request_type="pension_new", fields={"applicant_name": "Sarojini"},
                 eligibility={"answers": {"pension_type": kind, **({"age": age} if age else {}), **rest}})
        line = v.gate(c)
        assert c.verification["min_age"] == bar, kind
        assert ("57" in line) == (kind == "old_age"), line
        card = {"doc_type": "aadhaar", "name": "Sarojini", "dob": f"01/01/{date.today().year - (age or 30) - 1}", "readable": True}
        assert v._verdict_from(card, c)["verdict"] == "pass", kind
    c = Conv(id="unsure", lang="en-IN", request_type="pension_new", eligibility={"answers": {"pension_type": "widow", "age": 40, **rest, "income_ok": "unsure"}})
    assert v.eligibility(c)["eligible"] is None  # not sure: never "you appear eligible"
    c.eligibility = {}  # nothing answered yet
    assert v.eligibility(c)["min_age"] is None
