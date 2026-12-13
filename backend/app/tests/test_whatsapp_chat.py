"""WhatsApp chat channel (Evolution API): inbound parsing, webhook auth, and a text message driving a turn. No network."""
import pytest

from app import config
from app.services import evolution, store

H = {"x-cheppu-webhook-secret": "s3cret"}


def payload(text="hello", jid="919848012345@s.whatsapp.net", from_me=False, mid="M1", **key):
    return {"event": "messages.upsert", "instance": "cheppu",
            "data": {"key": {"remoteJid": jid, "fromMe": from_me, "id": mid, **key}, "message": {"conversation": text}}}


def test_parse_inbound():
    m = evolution.parse_inbound(payload("నమస్తే"))
    assert (m.phone, m.text, m.has_audio, m.message_id) == ("919848012345", "నమస్తే", False, "M1")
    lid = evolution.parse_inbound(payload(jid="123@lid", remoteJidAlt="919848099999@s.whatsapp.net"))
    assert lid.phone == "919848099999"
    assert evolution.parse_inbound(payload(from_me=True)) is None
    assert evolution.parse_inbound(payload(jid="1203@g.us")) is None
    voice = payload()
    voice["data"]["message"] = {"ephemeralMessage": {"message": {"audioMessage": {}}}}
    assert evolution.parse_inbound(voice).has_audio


@pytest.fixture
def wa(monkeypatch):
    from app.api import whatsapp_chat

    whatsapp_chat._seen.clear()
    store._run("DELETE FROM whatsapp_contacts")
    monkeypatch.setattr(config, "WHATSAPP_WEBHOOK_SECRET", "s3cret")
    sent = []
    monkeypatch.setattr(evolution, "send_text", lambda number, text, **kwargs: sent.append((evolution.whatsapp_history.normalize_phone(number), text)))
    return sent


def test_webhook_rejects_bad_or_missing_secret(client, wa):
    assert client.post("/api/whatsapp/webhook", json=payload(), headers={"x-cheppu-webhook-secret": "nope"}).status_code == 401
    assert client.post("/api/whatsapp/webhook", json=payload()).status_code == 401
    assert wa == []


def test_webhook_unconfigured_is_503(client, monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_WEBHOOK_SECRET", "")
    assert client.post("/api/whatsapp/webhook", json=payload(), headers=H).status_code == 503


def test_connection_returns_current_qr_only_while_pairing(client, monkeypatch):
    from app.services import auth

    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "state", lambda: "connecting")
    monkeypatch.setattr(evolution, "qr", lambda: {"qr": "current-qr", "pairing_code": None})
    assert client.get("/api/whatsapp/connection").status_code in (401, 503)
    client.app.dependency_overrides[auth.require_admin] = lambda: {"email": "test@example.com"}
    try:
        assert client.get("/api/whatsapp/connection").json()["qr"] == "current-qr"
        monkeypatch.setattr(evolution, "state", lambda: "open")
        assert client.get("/api/whatsapp/connection").json()["qr"] is None
    finally:
        client.app.dependency_overrides.pop(auth.require_admin)


def test_link_reports_connecting_after_reopening_a_closed_session(monkeypatch):
    states = iter(["close", "connecting"])
    monkeypatch.setattr(evolution, "state", lambda: next(states))
    monkeypatch.setattr(evolution, "_call", lambda *args: None)
    monkeypatch.setattr(evolution, "_ok", lambda response: {})
    monkeypatch.setattr(evolution, "qr", lambda: {"qr": "fresh-qr", "pairing_code": None})
    assert evolution.link() == {"state": "connecting", "qr": "fresh-qr", "pairing_code": None}


def test_text_message_drives_a_turn_once(client, wa):
    body = payload("మా అమ్మకు పెన్షన్ రావడం లేదు", mid="T1")
    assert client.post("/api/whatsapp/webhook", json=body, headers=H).json() == {"ok": True}
    assert len(wa) == 1 and wa[0][0] == "919848012345" and wa[0][1].strip()
    assert store.load("wa_" + __import__("hashlib").sha256(b"919848012345").hexdigest()[:24])
    client.post("/api/whatsapp/webhook", json=body, headers=H)  # same message id: ignored
    assert len(wa) == 1


def test_batch_replies_to_every_citizen_and_deduplicates_per_sender(client, wa):
    first = payload("hello", mid="shared-id")
    second = payload("hello", jid="919000011111@s.whatsapp.net", mid="shared-id")
    body = {**first, "data": [first["data"], second["data"]]}
    assert client.post("/api/whatsapp/webhook", json=body, headers=H).status_code == 200
    assert {number for number, _ in wa} == {"919848012345", "919000011111"}
    client.post("/api/whatsapp/webhook", json=body, headers=H)
    assert len(wa) == 2


def test_attachment_gets_guidance_without_starting_a_form(client, wa):
    body = payload(mid="photo-guidance", jid="919000022222@s.whatsapp.net")
    body["data"]["message"] = {"imageMessage": {"caption": "My ID"}}
    client.post("/api/whatsapp/webhook", json=body, headers=H)
    assert len(wa) == 1 and wa[0][1].startswith("*Cheppu*")
    sid = "wa_" + __import__("hashlib").sha256(b"919000022222").hexdigest()[:24]
    assert store.load(sid) is None


def test_processing_failure_replies_without_exposing_exception(client, wa, monkeypatch):
    from app.api import whatsapp_chat

    def fail(*args, **kwargs):
        raise RuntimeError("private provider details")

    monkeypatch.setattr(whatsapp_chat, "turn", fail)
    client.post("/api/whatsapp/webhook", json=payload("hello", mid="failed-turn"), headers=H)
    assert len(wa) == 1 and "private provider details" not in wa[0][1]
    assert "help" in wa[0][1] and wa[0][1].startswith("*Cheppu*")


def test_help_preserves_pending_form_and_choices(client, wa):
    import hashlib
    from app.graph.state import Conv

    phone = "919000033333"
    sid = "wa_" + hashlib.sha256(phone.encode()).hexdigest()[:24]
    c = Conv(id=sid, lang="en-IN", channel="whatsapp", step="CONFIRM_TYPE",
             last_reply="Shall I write your letter?", last_choices=[{"label": "Yes", "value": "yes"}, {"label": "No", "value": "no"}])
    store.save(sid, c.model_dump_json())
    before = store.load(sid)
    client.post("/api/whatsapp/webhook", json=payload("help", jid=phone + "@s.whatsapp.net", mid="help-preserve"), headers=H)
    assert store.load(sid) == before
    assert "Shall I write your letter?" in wa[0][1] and "1. Yes\n2. No" in wa[0][1]


def test_voice_note_failure_gets_retry_guidance(client, wa, monkeypatch):
    def fail(*args):
        raise RuntimeError("audio provider unavailable")

    monkeypatch.setattr(evolution, "audio_bytes", fail)
    body = payload(mid="failed-audio", jid="919000044444@s.whatsapp.net")
    body["data"]["message"] = {"audioMessage": {}}
    client.post("/api/whatsapp/webhook", json=body, headers=H)
    assert len(wa) == 1 and "voice note" in wa[0][1] and "provider unavailable" not in wa[0][1]


def test_failed_reply_attempts_recovery_without_reprocessing_turn(client, wa, monkeypatch):
    from app.api import whatsapp_chat

    replies = []

    def fail_turn(*args, **kwargs):
        raise RuntimeError("turn unavailable")

    def fail_send(*args):
        replies.append(args)
        raise RuntimeError("delivery unavailable")

    monkeypatch.setattr(whatsapp_chat, "turn", fail_turn)
    monkeypatch.setattr(evolution, "send_text", fail_send)
    response = client.post("/api/whatsapp/webhook", json=payload("hello", mid="failed-delivery"), headers=H)
    assert response.status_code == 200 and len(replies) == 1


@pytest.mark.parametrize("data", ["bad", 42, {"key": "bad"}, {"key": {}, "message": "bad"}])
def test_malformed_events_do_not_crash_webhook(client, wa, data):
    body = payload(mid="malformed")
    body["data"] = data
    assert client.post("/api/whatsapp/webhook", json=body, headers=H).status_code == 200
    assert not wa


def say(client, wa, phone, *texts):
    """Send the messages one after another; the last reply."""
    for text in texts:
        client.post("/api/whatsapp/webhook", json=payload(text, jid=phone + "@s.whatsapp.net", mid=f"{phone}-{len(wa)}-{text}"), headers=H)
    return wa[-1][1]


def saved(phone):
    import hashlib
    from app.graph.state import Conv

    return Conv.model_validate_json(store.load("wa_" + hashlib.sha256(phone.encode()).hexdigest()[:24]))


def test_english_is_the_default_and_the_language_changes_on_request(client, wa):
    phone = "919000055501"
    first = say(client, wa, phone, "Hello")
    assert "Hello, I am Cheppu" in first and "*language*" in first and saved(phone).lang == "en-IN"
    assert "Telugu" in say(client, wa, phone, "language")
    assert "నమస్తే" in say(client, wa, phone, "change to Telugu please") and saved(phone).lang == "te-IN"
    say(client, wa, phone, "income certificate")  # chosen: Latin letters do not change it back
    assert saved(phone).lang == "te-IN" and saved(phone).step == "CONFIRM_TYPE"
    out = say(client, wa, phone, "English")  # in the middle: the same question, in English
    assert "Shall I write the letter" in out and saved(phone).step == "CONFIRM_TYPE"
    assert saved("919000055501").lang_chosen


def test_writing_in_telugu_script_is_answered_in_telugu(client, wa):
    say(client, wa, "919000055502", "ఆదాయ ధృవీకరణ పత్రం కావాలి")
    assert saved("919000055502").lang == "te-IN"


def test_wording_is_for_a_chat_not_for_the_kiosk(client, wa):
    phone = "919000055503"
    out = say(client, wa, phone, "I need an income certificate", "xyzzy")
    assert "did not understand" in out and "*help*" in out
    for _, text in wa:
        assert not any(w in text.lower() for w in ("could not hear", "press", "the mic", "the screen", "say yes"))


def test_a_new_need_after_a_finished_letter_starts_a_new_form(client, wa):
    phone = "919000055504"
    say(client, wa, phone, "Hello")
    c = saved(phone)
    c.step, c.request_type = "DONE", "pension_stopped"
    store.save(c.id, c.model_dump_json())
    say(client, wa, phone, "new application for income certificate")
    assert saved(phone).step == "CONFIRM_TYPE" and saved(phone).request_type == "income_certificate"


def test_a_question_goes_on_the_profile_and_is_remembered(client, wa):
    from app.services import intents, profiles

    phone = "919000055505"
    out = say(client, wa, phone, "am I eligible for an income certificate")
    assert saved(phone).step == "CONFIRM_TYPE" and "Shall I write the letter" in out
    person = profiles.people("9000055505")[0]
    assert [(i["request_type"], i["outcome"]) for i in person["intents"]] == [("income_certificate", "asked")]
    assert "Documents to bring" in intents.view(person["intents"][0])["guidance"]
    assert "Last time you asked about" in say(client, wa, phone, "restart")


def test_chats_and_calls_cannot_be_opened_by_a_guessed_id(client, wa):
    say(client, wa, "919000055506", "Hello")
    sid = saved("919000055506").id
    assert client.get(f"/api/session/{sid}").status_code == 404
    assert client.get(f"/api/session/{sid}/transcript").status_code == 404
    assert client.get(f"/api/session/{sid}/letter.pdf").status_code == 404
