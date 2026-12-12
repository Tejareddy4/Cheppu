"""Identity verification: the eligibility gate at SUMMARY, the document photo check and 'later'."""
import io

import pytest

from app import config
from app.services import verify as v
from app.tests.conftest import say
from app.tests.test_flow import fill_to_summary, start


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


def _summary_session(client):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు")
    assert r["step"] == "CONFIRM_TYPE"
    r = fill_to_summary(client, sid)
    assert r["step"] == "SUMMARY"
    return sid, r


def test_summary_confirm_gates_on_verification(client):
    sid, _ = _summary_session(client)
    out = _say(client, sid, "అవును")  # the summary confirm now runs the verification gate first
    assert out["step"] == "SUMMARY" and out["action"] == "verify", out
    assert out["verification"]["stage"] == "asked"  # mock mode: eligibility unknown, any photo ID
    assert "verify" in out["reply"].lower() or "ధృవీకరణ" in out["reply"]


def test_later_passes_the_gate_and_drafts(client):
    sid, _ = _summary_session(client)
    _say(client, sid, "అవును")  # verification ask
    out = _say(client, sid, "తర్వాత")  # "later": skip the check, write the letter
    assert out["step"] in ("DRAFT", "REVIEW"), out
    assert out["verification"]["stage"] == "skipped"
    assert out["letter_ready"] is False


def test_later_button_word_and_english_later_too(client):
    sid, _ = _summary_session(client)
    _say(client, sid, "అవును")
    out = _say(client, sid, "__later__")  # the sheet's tapped button arrives as text
    assert out["verification"]["stage"] == "skipped", out


def test_document_photo_check_and_continue(client):
    sid, _ = _summary_session(client)
    _say(client, sid, "అవును")  # the gate opens
    # a tiny white "photo": the model is mocked off, so the verdict is a concern that never blocks
    r = client.post(f"/api/session/{sid}/verify/document", files={"file": ("id.jpg", _png(), "image/jpeg")})
    assert r.status_code == 200, r.text
    v1 = r.json()
    assert v1["stage"] == "done" and v1["doc"]["verdict"] in ("pass", "concern", "fail")
    out = _say(client, sid, "అవును")  # now the confirm proceeds: the gate is done
    assert out["step"] in ("DRAFT", "REVIEW"), out
    assert out["verification"]["doc"]["verdict"] == v1["doc"]["verdict"]


def test_skip_endpoint_and_status(client):
    sid, _ = _summary_session(client)
    _say(client, sid, "అవును")
    r = client.post(f"/api/session/{sid}/verify/skip")
    assert r.status_code == 200 and r.json()["stage"] == "skipped"
    got = client.get(f"/api/session/{sid}/verify").json()
    assert got["stage"] == "skipped" and "doc" not in got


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
    class C:  # a stand-in conv with fields
        fields = {"applicant_name": "Kavitha", "age": "34"}
        verification = {}
    doc = {"doc_type": "aadhaar", "name": "Kavitha", "dob": "01/01/1992", "id_last4": "4321", "readable": True}
    got = v._verdict_from(doc, C)
    assert got["verdict"] == "pass" and got["name_match"] is True and got["age_match"] is True
    doc2 = {**doc, "name": "Ramanamma", "dob": "01/01/1970"}
    got2 = v._verdict_from(doc2, C)
    assert got2["verdict"] == "fail" and got2["name_match"] is False and got2["age_match"] is False
