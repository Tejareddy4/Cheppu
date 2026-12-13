"""Phone line guardrails and transfer, kept conversations, meeting questions, the WhatsApp text fallback, form descriptions, details read from an ID."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import config
from app.main import app
from app.services import auth, evolution, form_agent, meetings, store, submit, verify
from app.tests.test_phone_agent import H, cid, tool


@pytest.fixture
def admin(client, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")
    monkeypatch.setattr(config, "OFFICE_HELPLINE", "040 1234 5678")
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


@pytest.fixture
def meeting():
    for m in store.list_meetings():
        store.delete_meeting(m["id"])
    day = (datetime.now(meetings.IST) + timedelta(days=3)).strftime("%Y-%m-%d")
    mid = store.save_meeting("Ramapuram Gram Sabha", "", day, "10:00", [])
    yield mid, day
    store.delete_meeting(mid)


def test_third_off_topic_request_ends_the_call(admin):
    states = [tool(admin, "off_topic", {"call_id": "ot1", "lang": "en"}).json()["state"] for _ in range(3)]
    assert states == ["WARNED", "WARNED", "END_CALL"]
    assert tool(admin, "off_topic", {"call_id": "ot2", "lang": "en"}).json()["state"] == "WARNED"  # counted per call


def test_handoff_gives_the_live_number_and_unknown_callers_start_in_english(admin, monkeypatch):
    monkeypatch.setattr(config, "LIVE_AGENT_NUMBER", "+914012345678")
    r = tool(admin, "handoff", {"call_id": "lv", "lang": "en"}).json()
    assert r["state"] == "TRANSFER" and r["transfer_number"] == "+914012345678" and "4012345678" not in r["speech"]
    r = tool(admin, "handoff", {"call_id": "lv2", "lang": "en", "_authed": True}, headers={"X-Agent-Token": "wrong"})
    assert r.json()["state"] == "HANDOFF" and "4012345678" not in r.text  # without the token the number stays private
    assert admin.post("/api/agent/start", json={}, headers=H).json()["language"] == "en-IN"


def test_call_transcript_is_kept_without_numbers(admin):
    admin.post("/api/agent/call-end", headers=H, json={"final_agent_variables": {"call_id": "tr1"}, "interaction_transcript": [
        {"role": "agent", "en_text": "Hello"}, {"role": "user", "indic_text": "My number is 9848012345, pension stopped"}]})
    c = next(c for c in admin.get("/api/admin/conversations?channel=phone").json()["items"] if c["id"] == cid("tr1"))
    assert [t["who"] for t in c["turns"]] == ["cheppu", "citizen"] and "98480" not in str([t["text"] for t in c["turns"]]) and "pension stopped" in c["turns"][1]["text"]
    assert admin.get("/api/admin/conversations?channel=nope").status_code == 422


def test_questions_for_a_meeting_are_grouped_by_how_many_asked(admin, meeting):
    mid, day = meeting
    ask = lambda q, name="": admin.post(f"/api/meetings/{mid}/questions", json={"question": q, "name": name})
    assert ask("When will the village road be repaired?", "Sita").status_code == 200
    assert ask("Will the village road be repaired").status_code == 200
    assert ask("Why is there no water in ward 4?").status_code == 200
    r = tool(admin, "meeting_question", {"call_id": "mq", "question": "road repaired in village?", "lang": "en"}).json()
    assert r["state"] == "SAVED" and r["date"] == day
    top = admin.get(f"/api/admin/meetings/{mid}/questions").json()["questions"]
    assert [q["count"] for q in top] == [3, 1] and top[0]["names"] == ["Sita"] and top[0]["channels"] == ["phone", "web"]
    assert ask("?").status_code == 400 and admin.post("/api/meetings/none/questions", json={"question": "Is it open to all?"}).status_code == 400
    other = store.save_meeting("Kothapalli Gram Sabha", "", day, "11:00", [])
    try:
        assert tool(admin, "meeting_question", {"question": "Is there tea?", "lang": "en"}).json()["state"] == "NEED_MEETING"
        assert tool(admin, "meeting_question", {"question": "Is there tea?", "meeting": "kothapalli", "lang": "en"}).json()["meeting"] == "Kothapalli Gram Sabha"
    finally:
        store.delete_meeting(other)


def test_letter_link_is_sent_when_the_document_fails(client, tmp_path, monkeypatch):
    pdf, key, texts = tmp_path / "l.pdf", "wafb:pension_new", []
    pdf.write_bytes(b"%PDF-1.4 x")
    store.add_submission(key, "en-IN", "pension_new", "9300000001", {}, {}, "o", "web", pdf=pdf.read_bytes())

    def no_document(*a):
        raise RuntimeError("HTTP 500")

    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "send_document", no_document)
    monkeypatch.setattr(evolution, "send_text", lambda to, text: texts.append(text))
    monkeypatch.setattr(config, "WHATSAPP_OFFICE_TO", "")
    monkeypatch.setattr(config, "APP_URL", "https://x.test")
    submit._send(key, "9300000001", pdf, "Pension CH-ABC123", "en-IN")
    s = store.get_submission(key)
    assert s["whatsapp_status"] == "sent" and "link" in s["whatsapp_error"]
    path = texts[0].split("https://x.test")[1]
    assert client.get(path).content == pdf.read_bytes()
    until, sig = path.split("/")[3:5]
    assert client.get(path.replace(until, str(int(until) + 1))).status_code == 404  # the date cannot be changed
    assert client.get(path.replace("wafb", "other")).status_code == 404  # nor the letter
    assert not submit.link_ok(key, 1, submit._sign(key, 1))  # expired


def test_form_description_finds_the_form():
    form = lambda i, title, description: {"id": i, "title": title, "data": {"fields": [], "description": description}}
    rows = [form("a", "Form 12-B", "Help to repair a damaged house"), form("b", "Form 9", "Scholarship for college students")]
    assert form_agent._fallback_match("my son needs a scholarship", rows).form_id == "b"


def test_age_is_read_from_an_accepted_card_only():
    fields = lambda: [{"key": "age", "kind": "number"}, {"key": "date_of_birth", "kind": "free"}]
    conv = lambda **doc: SimpleNamespace(verification={"doc": {"age": 61, "dob": "01/02/1965", "name_match": True, **doc}}, fields={"date_of_birth": "given"}, candidates={}, field_defs=fields)
    ok, bad, other = conv(verdict="pass"), conv(verdict="fail"), conv(verdict="concern", name_match=False)
    for c in (ok, bad, other):
        verify.prefill(c)
    assert ok.candidates == {"age": "61"} and not bad.candidates and not other.candidates
