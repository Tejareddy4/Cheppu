"""Mobile-first flow, households, backend copies, voice print, uploaded PDF forms, admin auth and phone-agent webhooks.

Mock mode, SQLite. Each test uses its own mobile number so saved households never leak between tests.
"""
import io
import time

import jwt
import pytest

from app import config
from app.services import auth, store, templates
from app.tests.conftest import say
from app.tests.test_flow import fill_to_summary, new_mobile, start, value


def _done(client, sid):
    r = say(client, sid, "అవును")  # summary ok
    assert r["step"] == "REVIEW"
    r = say(client, sid, "బాగుంది")
    assert r["step"] == "DONE" and r["letter_ready"]
    return r


def _chromium_ok() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:
        return False


def test_submission_is_kept_once_with_pdf_copy_and_print_by_voice(client):
    mobile = new_mobile()
    sid = start(client)["session_id"]
    say(client, sid, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు")
    r = fill_to_summary(client, sid, mobile=mobile)
    assert value(r, "mobile") == mobile
    _done(client, sid)
    subs = store.get_submissions(sid)
    assert len(subs) == 1 and subs[0]["mobile"] == mobile and subs[0]["member_id"]
    assert subs[0]["whatsapp_status"] == "skipped"  # no WhatsApp credentials in tests
    r = say(client, sid, "ప్రింట్ చేయి")
    assert r["action"] == "print" and r["step"] == "DONE"
    assert len(store.get_submissions(sid)) == 1  # idempotent
    assert len(store.members(mobile)) == 1  # repeats and "print" never add the person twice
    client.delete(f"/api/session/{sid}")  # kiosk reset: the backend copy stays
    assert len(store.get_submissions(sid)) == 1


def test_delete_my_data_removes_submissions(client):
    sid = start(client)["session_id"]
    say(client, sid, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు")
    fill_to_summary(client, sid)
    _done(client, sid)
    assert store.get_submissions(sid)
    r = say(client, sid, "నా డేటా తొలగించు")
    assert r["deleted"] and store.get_submissions(sid) == []


def test_print_is_ignored_before_done(client):
    sid = start(client)["session_id"]
    assert say(client, sid, "print")["action"] is None


def test_saying_no_to_mobile_skips_it(client):
    sid = start(client)["session_id"]
    for t in ("మా అమ్మకు పెన్షన్ రావడం లేదు", "అవును", "రెండు నెలల నుంచి"):
        r = say(client, sid, t)
    assert r["step"] == "COLLECT" and r["current_field"] == "mobile"
    r = say(client, sid, "వద్దు")
    assert r["step"] == "COLLECT" and value(r, "mobile") == "-"


def test_household_member_is_saved_and_prefills_next_form(client):
    mobile = new_mobile()
    sid = start(client)["session_id"]
    say(client, sid, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు")
    fill_to_summary(client, sid, first_name="రాము", mobile=mobile)
    _done(client, sid)
    saved = store.members(mobile)
    assert [m["name"] for m in saved] == ["రాము"] and saved[0]["details"]["village"]

    sid = start(client)["session_id"]
    for t in ("మా వీధిలో నల్లా నీళ్లు రావడం లేదు", "అవును", "గుడి దగ్గర", "రెండు నెలల నుంచి", mobile, "అవును"):
        r = say(client, sid, t)
    # Anyone can type a number at a kiosk: nothing saved on it is shown until the name is given too.
    assert r["step"] == "COLLECT" and "రాము" not in str(r) and not value(r, "village")
    r = say(client, sid, "రాము")
    assert value(r, "applicant_name") == "రాము" and value(r, "village") and value(r, "district")
    assert r["step"] == "SUMMARY"


def test_another_name_on_a_saved_number_learns_nothing(client):
    mobile = new_mobile()
    store.save_member(mobile, None, "Lakshmi", {"village": "Secretpur"})
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    for t in ("my mother has not got her pension", "yes", "for two months", mobile, "yes", "Suresh"):
        r = say(client, sid, t)
        assert "Lakshmi" not in str(r) and "Secretpur" not in str(r)
    assert r["step"] == "COLLECT" and not value(r, "village")


def _from_own_number(client, mobile: str, sid: str) -> dict:
    """A WhatsApp chat: the number is the sender's own, so the people saved on it may be read out."""
    from app.api.session import turn
    from app.graph.state import Conv

    c = Conv(id=sid, lang="te-IN", channel="whatsapp", own_mobile=mobile, candidates={"mobile": mobile})
    turn(c, "", "start", speak=False)
    for t in ("మా అమ్మకు పెన్షన్ రావడం లేదు", "అవును", "రెండు నెలల నుంచి"):
        r = say(client, sid, t)
    assert r["step"] == "CONFIRM_VALUE"
    return say(client, sid, "అవును")


def test_household_is_capped_at_four(client):
    mobile = new_mobile()
    ids = [store.save_member(mobile, None, f"P{i}", {}) for i in range(5)]
    assert all(ids[:4]) and ids[4] is None
    sid = "wa-capped"
    r = _from_own_number(client, mobile, sid)
    assert r["step"] == "MEMBER" and len(r["choices"]) == 4  # no "new person" once four are saved
    r = say(client, sid, "2")  # picked by number
    assert r["step"] == "COLLECT"


def _blank_pdf() -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def _template_data() -> dict:
    fields = [
        {"key": "applicant_name", "kind": "name", "label_en": "Name", "question_en": "Your name?", "example": "Ramu", "personal": True, "page": 0, "box": [100, 100, 200, 20]},
        {"key": "father_or_husband_name", "kind": "name", "label_en": "Father's name", "question_en": "Father's name?", "example": "Somu", "personal": True, "page": 0, "box": [100, 140, 200, 20]},
    ]
    data = {"title": "Income certificate", "office": "Tahsildar", "documents": ["Ration card"], "form_lang": "te-IN", "fields": fields}
    templates.normalize(data)
    tr = {"title": "ఆదాయ ధృవీకరణ పత్రం", "keywords": ["ఆదాయ", "income certificate"],
          "fields": {f["key"]: {"label": f["label_en"], "question": f["question_en"]} for f in data["fields"]}}
    data["i18n"] = {code: tr for code in ("te-IN", "en-IN")}
    return data


def test_uploaded_template_runs_as_voice_form(client):
    data = _template_data()
    assert data["fields"][0]["key"] == "mobile"  # added and asked first
    tid = store.save_template(None, data["title"], data, pdf=_blank_pdf())
    templates.register(tid, data)
    try:
        sid = start(client)["session_id"]
        r = say(client, sid, "నాకు ఆదాయ ధృవీకరణ పత్రం కావాలి")
        assert r["request_type"] == templates.rkey(tid) and r["step"] == "CONFIRM_TYPE"
        for t in ["అవును", new_mobile(), "అవును", "రాము", "సోము"]:
            r = say(client, sid, t)
        assert r["step"] == "SUMMARY", r
        r = say(client, sid, "అవును")
        assert r["step"] == "REVIEW" and "ఆదాయ ధృవీకరణ పత్రం" in r["reply"]
        if not _chromium_ok():
            pytest.skip("Playwright Chromium cannot launch")
        r = say(client, sid, "బాగుంది")
        assert r["letter_ready"]
        sub = store.get_submissions(sid)[0]
        assert store.submission_pdf(sub["id"]).startswith(b"%PDF")  # the filled form is the backend copy
    finally:
        templates.unregister(tid)
        store.delete_template(tid)


def test_layout_places_values_in_their_boxes():
    pages = templates.layout(_template_data(), {"applicant_name": "Ramu", "mobile": "9000000001"}, 1)
    # mobile has no box on this form; the name fills its single blank (center=False: left-aligned like handwriting)
    assert pages == [[{"x": 101, "y": 100, "w": 200, "h": 20, "size": 11.0, "text": "Ramu", "center": False}]]


def test_admin_needs_a_verified_allowlisted_neon_auth_user(client, monkeypatch):
    assert client.get("/api/admin/me").status_code == 503  # not configured
    monkeypatch.setattr(config, "NEON_AUTH_URL", "https://ep-x.neonauth.example.tech/neondb/auth")
    monkeypatch.setattr(config, "ADMIN_EMAILS", {"admin@example.com"})
    assert client.get("/api/admin/me").status_code == 401

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(auth, "_key", lambda kid: key.public_key())
    origin = "https://ep-x.neonauth.example.tech"

    def token(email, verified=True):
        claims = {"email": email, "emailVerified": verified, "iss": origin, "aud": origin, "exp": int(time.time()) + 60}
        return {"Authorization": "Bearer " + jwt.encode(claims, key, algorithm="EdDSA", headers={"kid": "k1"})}

    assert client.get("/api/admin/me", headers=token("admin@example.com")).json()["email"] == "admin@example.com"
    assert client.get("/api/admin/me", headers=token("admin@example.com", verified=False)).status_code == 403
    assert client.get("/api/admin/me", headers=token("someone@example.com")).status_code == 403
    other = Ed25519PrivateKey.generate()
    forged = jwt.encode({"email": "admin@example.com", "emailVerified": True, "iss": origin, "aud": origin}, other, algorithm="EdDSA")
    assert client.get("/api/admin/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    assert client.get("/api/admin/templates", headers=token("admin@example.com")).status_code == 200


def test_age_band_is_kept_and_pace_returned(client):
    sid = start(client)["session_id"]
    r = client.post(f"/api/session/{sid}/text", json={"text": "మా అమ్మకు పెన్షన్ రావడం లేదు", "speak": False, "age_band": "senior"}).json()
    assert r["age_band"] == "senior" and "warmly" in r["pace"]  # one warm voice for every citizen, never switched by age


def test_ask_without_documents_says_unknown(client):
    sid = start(client)["session_id"]
    r = client.post(f"/api/session/{sid}/ask", json={"question": "ఏ పత్రాలు కావాలి?"}).json()
    assert r["say"].startswith("ఆ సమాచారం నా దగ్గర లేదు")


def test_agent_webhook_needs_token(client, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "")
    assert client.post("/api/agent/turn", json={"call_id": "c1"}).status_code == 503
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")
    assert client.post("/api/agent/turn", json={"call_id": "c1"}, headers={"X-Agent-Token": "wrong"}).status_code == 401
    h = {"X-Agent-Token": "secret"}
    r = client.post("/api/agent/turn", json={"call_id": "c1", "lang": "te-IN", "caller": "+91 98480 12345"}, headers=h).json()
    assert r["step"] == "DESCRIBE" and r["say"]
    r = client.post("/api/agent/turn", json={"call_id": "c1", "text": "మా అమ్మకు పెన్షన్ రావడం లేదు"}, headers=h).json()
    assert r["step"] == "CONFIRM_TYPE"
    r = client.post("/api/agent/turn", json={"call_id": "c1", "text": "అవును"}, headers=h).json()
    r = client.post("/api/agent/turn", json={"call_id": "c1", "text": "రెండు నెలల నుంచి"}, headers=h).json()
    assert r["step"] == "CONFIRM_VALUE" and "9 8 4 8 0, 1 2 3 4 5" in r["say"]  # caller's number offered first
