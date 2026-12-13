"""Phone agent tool webhooks (Sarvam): auth, documents, form turns, handoff, call-end record. No network."""
import hashlib

import pytest

from app import config
from app.services import i18n, store

H = {"X-Agent-Token": "secret"}


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "secret")
    monkeypatch.setattr(config, "OFFICE_HELPLINE", "")


def tool(client, name, body, headers=H):
    return client.post(f"/api/agent/tools/{name}", json=body, headers=headers)


def cid(call_id):
    return "call_" + hashlib.sha256(call_id.encode()).hexdigest()[:24]


def test_bad_token_never_silences_the_call_but_protects_personal_data(client):
    # public answers (the website shows them to anyone) still work, so a mis-set token never leaves the caller in silence
    r = tool(client, "documents_required", {"service": "pension_stopped", "lang": "en"}, headers={})
    assert r.status_code == 200 and r.json()["state"] == "ANSWERED"
    assert tool(client, "handoff", {"lang": "en"}, headers={"X-Agent-Token": "wrong"}).json()["state"] == "HANDOFF"
    # a caller's own data does not: it answers 200 with a line to say, and no data
    r = tool(client, "application_status", {"caller_number": "9876543210", "lang": "en"}, headers={})
    assert r.status_code == 200 and r.json()["state"] == "NO_ACCESS" and r.json()["speech"] and "ref" not in r.json()
    r = tool(client, "start_request", {"call_id": "x"}, headers={"X-Agent-Token": "wrong"})
    assert r.status_code == 200 and r.json()["state"] == "FALLBACK" and r.json()["speech"]
    r = tool(client, "identify_caller", {"caller_number": "9876543210"}, headers={}).json()
    assert r["known"] == "no" and "members" in r and r["members"] == []
    # the on-start hook always hands out a call id (an error here meant silence on the phone), but nothing about the caller
    r = client.post("/api/agent/start", json={"caller_number": "9876543210"}, headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 200 and r.json()["call_id"] and r.json()["known"] == "no"
    assert client.post("/api/agent/call-end", json={}).status_code == 401
    assert tool(client, "documents_required", {}, headers={"Authorization": "Bearer secret"}).status_code == 200  # reference-style header
    assert tool(client, "documents_required", {}, headers={}, ).status_code == 200
    assert client.post("/api/agent/tools/start_request?key=secret", json={"call_id": "k"}).json()["state"] == "COLLECT"  # ?key= works too
    assert tool(client, "nope", {}).status_code == 404


def test_slow_or_failing_tool_returns_a_fallback_line(client, monkeypatch):
    from app.api import agent

    def boom(a, lang):
        raise RuntimeError("database down")

    def slow(a, lang):
        import time
        time.sleep(2)
        return agent._out("late", "ANSWERED", "")

    monkeypatch.setitem(agent._TOOLS, "lookup", boom)
    r = tool(client, "lookup", {"question": "anything", "lang": "te-IN"})
    assert r.status_code == 200 and r.json()["state"] == "FALLBACK" and r.json()["speech"] == agent._say("fallback", "te-IN")
    monkeypatch.setitem(agent._TOOLS, "lookup", slow)
    monkeypatch.setattr(config, "PHONE_TOOL_TIMEOUT", 0.3)
    r = tool(client, "lookup", {"question": "anything", "lang": "en"})
    assert r.status_code == 200 and r.json()["state"] == "FALLBACK"


def test_lookup_answers_services_meetings_notices_and_forms(client, request):
    r = tool(client, "lookup", {"question": "my pension has stopped, what papers?", "lang": "en"}).json()
    assert r["state"] == "ANSWERED" and r["source"] == "services" and r["request_type"] == "pension_stopped"
    assert "SAMPLE" not in r["speech"]
    mid = store.save_meeting("Gram Sabha", "Roads and water.", "2999-01-05", "10:00", [])
    request.addfinalizer(lambda: store.delete_meeting(mid))
    r = tool(client, "lookup", {"question": "when is the next gram sabha meeting", "lang": "en"}).json()
    assert r["state"] == "ANSWERED" and r["source"] == "meetings" and "Gram Sabha" in r["speech"] and "5 January" in r["speech"]
    r = tool(client, "lookup", {"question": "సమావేశం ఎప్పుడు", "lang": "te-IN"}).json()
    assert r["source"] == "meetings"
    store.save_notice({"kind": "order", "title": "Ration card renewal deadline extended", "date": "2026-12-01",
                       "body": "Renewal of ration cards is extended to 31 January. Apply at the ward office."}, "n-test")
    request.addfinalizer(lambda: store.delete_notice("n-test"))
    r = tool(client, "lookup", {"question": "is there any order about ration card renewal", "lang": "en"}).json()
    assert r["state"] == "ANSWERED" and r["source"] == "notices" and "Ration card renewal" in r["speech"]
    r = tool(client, "lookup", {"question": "", "lang": "en"}).json()
    assert r["state"] == "NOT_FOUND" and r["speech"]


def test_lookup_unknown_question_never_empty(client):
    r = tool(client, "lookup", {"question": "who won the cricket match yesterday", "lang": "hi"}).json()
    assert r["state"] == "NOT_FOUND" and r["speech"]


def test_application_status_by_caller_number_and_reference(client):
    store.add_submission("phone-status-1:pension_stopped", "en-IN", "pension_stopped", "9123456780", {}, {}, "MPDO office", "phone")
    store.set_status("phone-status-1:pension_stopped", "in_progress", "Sent to the MPDO for verification")
    ref = store.ref("phone-status-1:pension_stopped")
    r = tool(client, "application_status", {"caller_number": "+91 91234 56780", "lang": "en"}).json()
    assert r["state"] == "ANSWERED" and r["ref"] == ref and r["status"] == "in_progress"
    assert "being processed" in r["speech"] and "verification" in r["speech"] and "9123456780" not in r["speech"]
    r = tool(client, "grievance_status", {"caller_number": "9123456780", "ref": ref.lower().replace("-", " "), "lang": "en"}).json()
    assert r["state"] == "ANSWERED" and r["ref"] == ref
    # a caller with no application anywhere: a number no other test's submissions use
    r = tool(client, "application_status", {"caller_number": "9700000001", "lang": "te-IN"}).json()
    assert r["state"] == "NEED_REF" and r["speech"]
    # a status question asked through lookup goes to the status lookup
    r = tool(client, "lookup", {"question": "what is the status of my application", "caller_number": "9123456780", "lang": "en"}).json()
    assert r["state"] == "ANSWERED" and r["ref"] == ref


def test_lookup_never_gives_a_status_without_the_token(client):
    store.add_submission("phone-status-2:pension_stopped", "en-IN", "pension_stopped", "9123456781", {}, {}, "MPDO office", "phone")
    body = {"question": "what is the status of my application", "caller_number": "9123456781", "lang": "en", "_authed": True}
    r = tool(client, "lookup", body, headers={}).json()
    assert r["state"] == "NO_ACCESS" and r["speech"] and "ref" not in r
    assert tool(client, "lookup", body).json()["ref"] == store.ref("phone-status-2:pension_stopped")


@pytest.mark.parametrize("lang, question", [("en-IN", "What is on the agenda of the gram sabha?"), ("te-IN", "గ్రామ సభలో ఏం చర్చిస్తారు?"), ("hi-IN", "ग्राम सभा का एजेंडा क्या है?")])
def test_agenda_questions_are_answered_from_the_meeting(request, monkeypatch, lang, question):
    from app.services import phone_lookup, rag
    monkeypatch.setattr(rag, "answer", lambda *a: pytest.fail("needed the slow knowledge base"))
    mid = store.save_meeting("Gram Sabha", "Yearly meeting.", "2999-01-05", "10:00",
                             [{"name": "Drinking water", "description": "The new tank and its cost."}, {"name": "Roads", "description": "Repairs."}])
    request.addfinalizer(lambda: store.delete_meeting(mid))
    r = phone_lookup.search(question, lang)
    assert r["source"] == "meetings" and "Drinking water, Roads" in r["speech"]
    assert "new tank" in phone_lookup.agenda("what will you discuss about drinking water", "en-IN")


@pytest.mark.parametrize("question", ["Who is eligible for the old age pension?", "who can get a pension", "పెన్షన్ ఎవరికి వస్తుంది?", "पेंशन के लिए कौन आवेदन कर सकता है?"])
def test_who_can_get_a_pension_is_the_new_pension_rules(question):
    from app.services import phone_lookup
    r = phone_lookup.search(question, "en-IN")
    assert r["service"] == "pension_new" and "57" in r["speech"]


def test_questions_from_real_calls_are_answered_without_a_model(client, request, monkeypatch):
    """Asked on the help line on 12 Dec 2026 and not answered."""
    from app.services import phone_lookup, rag
    monkeypatch.setattr(rag, "answer", lambda *a: pytest.fail("needed the slow knowledge base"))
    mid = store.save_meeting("Gram Sabha", "Roads and water.", "2999-01-05", "10:00", [])
    request.addfinalizer(lambda: store.delete_meeting(mid))

    def ask(q):
        return phone_lookup.search(q, "te-IN")

    assert ask("నేను ఒక అప్లికేషన్ పెట్టా గానీ అది ఏమైంది?")["state"] == "NEED_STATUS"
    assert ask("అప్లికేషన్ స్టేటస్ గురించి తెలుసుకోవాలనుకుంటున్నాను")["state"] == "NEED_STATUS"
    assert ask("రేపు ఏదో మీటింగ్ ఉంది అన్నారు కదా, దాని స్టేటస్ ఏంటో చెప్పారా?")["source"] == "meetings"
    assert ask("ఇన్కమ్ సర్టిఫికెట్ ఉంది కదా ఎక్కడ అప్లై చేయాలి?")["service"] == "income_certificate"
    assert ask("ఆదాయం సర్టిఫికెట్ కి ఏ పత్రాలు కావాలి")["service"] == "income_certificate"
    r = ask("పెన్షన్ అప్లై చేద్దాం అనుకుంటున్నాను. నాకు ఎలిజిబిలిటీ ఉందా లేదా?")
    assert r["service"] == "pension_new" and "57" in r["speech"]


def test_request_without_call_id_uses_the_caller_number(client):
    r = tool(client, "start_request", {"caller_number": "9988776655", "lang": "en"}).json()
    assert r["state"] == "COLLECT" and r["speech"]


def test_documents_required_checklist_in_telugu(client):
    r = tool(client, "documents_required", {"service": "pension_stopped", "lang": "te-IN"}).json()
    t = i18n.rtype("te-IN", "pension_stopped")
    assert r["ok"] and r["state"] == "ANSWERED" and r["request_type"] == "pension_stopped"
    assert r["office"].startswith("మండల పరిషత్") and len(r["documents"]) == len(t["documents"])
    assert t["title"] in r["speech"] and all(d in r["speech"] for d in r["documents"]) and "SAMPLE" not in r["speech"]
    # no lang sent: the Telugu script of the caller's words picks the language
    r = tool(client, "documents_required", {"text": "మా అమ్మకు పెన్షన్ రావడం లేదు"}).json()
    assert r["request_type"] == "pension_stopped" and r["title"] == t["title"]


def test_documents_required_unknown_service_lists_services(client):
    r = tool(client, "documents_required", {"service": "passport", "lang": "en"}).json()
    assert r["state"] == "NEED_SERVICE" and "documents" not in r
    assert [s["key"] for s in r["services"]] == list(config.REQUEST_TYPES)
    assert "Pension stopped" in r["speech"]


def test_turn_wrapper_asks_first_question_and_continues(client):
    r = tool(client, "start_request", {"call_id": "t1", "lang": "te-IN", "caller_number": "+91 98480 12345"}).json()
    assert r["state"] == "COLLECT" and r["step"] == "DESCRIBE" and r["speech"] == r["say"] and r["pace"]
    r = tool(client, "continue_request", {"call_id": "t1", "text": "మా అమ్మకు పెన్షన్ రావడం లేదు"}).json()
    assert r["step"] == "CONFIRM_TYPE"
    c = store.get_call(cid("t1"))
    assert c["lang"] == "te-IN" and not c["submitted"]
    assert tool(client, "continue_request", {"text": "x"}).status_code == 400  # no call_id


def test_handoff_helpline_or_callback(client, monkeypatch):
    r = tool(client, "handoff", {"call_id": "h1", "lang": "en"}).json()
    assert r["state"] == "HANDOFF" and not r["helpline"] and "call you back" in r["speech"]
    monkeypatch.setattr(config, "OFFICE_HELPLINE", "040 1234 5678, 10 to 5")
    r = tool(client, "handoff", {"call_id": "h2", "lang": "en"}).json()
    assert r["helpline"] and "040 1234 5678" in r["speech"]
    assert store.get_call(cid("h2"))["outcome"] == "handoff"
    client.post("/api/agent/call-end", json={"final_agent_variables": {"call_id": "h2", "disposition": "answered"}}, headers=H)
    assert store.get_call(cid("h2"))["outcome"] == "handoff"  # call-end does not overwrite a handoff


def test_identify_caller_returns_names_not_numbers(client):
    store.save_member("9000011122", None, "Lakshmi", {})
    r = tool(client, "identify_caller", {"caller_number": "+919000011122"}).json()
    assert r["known"] == "yes" and r["members"] == ["Lakshmi"] and "9000011122" not in str(r)
    assert tool(client, "identify_caller", {}).json()["known"] == "no"
    s = client.post("/api/agent/start", json={"caller_number": "9000011122"}, headers=H).json()
    assert s["call_id"] and s["caller_name"] == "Lakshmi"


def test_call_end_stores_a_minimal_record(client):
    tool(client, "documents_required", {"call_id": "e1", "service": "land_record_correction", "lang": "hi-IN"})
    r = client.post("/api/agent/call-end", headers=H, json={
        "duration": 71.4, "final_agent_variables": {"call_id": "e1", "language": "hi"},
        "interaction_transcript": [{"role": "user", "indic_text": "मेरा नंबर 98480 12345 है"}]})
    assert r.json() == {"ok": True}
    c = store.get_call(cid("e1"))
    assert c["lang"] == "hi-IN" and c["duration"] == 71 and c["outcome"] == "answered"
    assert c["request_type"] == "land_record_correction" and not c["submitted"]
    assert "98480" not in str({**c, "at": 0})  # a timestamp can hold these digits by chance
    # webhook that cannot set headers: ?key=
    assert client.post("/api/agent/call-end?key=secret", json={"call_id": "e2"}).json() == {"ok": True}
    assert store.get_call(cid("e2"))["outcome"] == "answered"


def test_the_form_works_without_the_token_for_a_call_that_start_opened(client):
    from app.graph.state import Conv
    from app.services import profiles

    store.save_member("9000066601", None, "Lakshmi Devi", {"village": "Rampur"})
    call = client.post("/api/agent/start", json={"user_information": {"phone_number": "+919000066601"}}).json()["call_id"]
    tool(client, "documents_required", {"call_id": call, "service": "income_certificate", "lang": "en"}, headers={})
    r = tool(client, "start_request", {"call_id": call, "lang": "en", "text": "", "caller_number": "9000066601"}, headers={}).json()
    c = Conv.model_validate_json(store.load(cid(call)))
    assert r["state"] == "COLLECT" and c.request_type == "income_certificate"  # not "what is your problem?" again
    assert c.own_mobile is None and c.candidates["mobile"] == "9000066601"  # not proven: nothing saved on it is read out
    assert tool(client, "continue_request", {"call_id": call, "text": "yes"}, headers={}).json()["state"] == "COLLECT"
    assert any(i["request_type"] == "income_certificate" for p in profiles.people("9000066601") for i in p["intents"])
    # a made-up or guessable call id opens nothing, and a number alone gives no status
    assert tool(client, "start_request", {"call_id": "f" * 32}, headers={}).json()["state"] == "FALLBACK"
    assert tool(client, "continue_request", {"call_id": "num:9000066601:2026-12-13", "text": "yes"}, headers={}).json()["state"] == "FALLBACK"
    assert tool(client, "application_status", {"call_id": call, "lang": "en"}, headers={}).json()["state"] == "NEED_REF"


def test_status_by_the_calling_number_asks_which_of_several(client):
    from app.services import phone_lookup

    number = "9000066777"
    start = lambda **kw: client.post("/api/agent/start", json={"user_information": {"phone_number": f"+91{number}"}}, **kw).json()["call_id"]
    trusted, untrusted = start(headers={"X-Agent-Token": "secret"}), start()
    ask = lambda call=trusted, **kw: tool(client, "application_status", {"call_id": call, "lang": "en", **kw}, headers={}).json()
    add = lambda n, kind: store.add_submission(f"by-number-{n}:{kind}", "en-IN", kind, number, {}, {}, "MPDO office", "phone")

    assert ask()["state"] == "NEED_REF"  # nothing on this number
    add(1, "pension_new")
    assert ask()["state"] == "ANSWERED" and ask()["ref"] == store.ref("by-number-1:pension_new")  # one: said at once
    assert tool(client, "lookup", {"call_id": trusted, "question": "what is the status of my application", "lang": "en"}, headers={}).json()["state"] == "ANSWERED"
    assert "ref" not in ask(untrusted) and ask(untrusted)["state"] == "NEED_REF"  # anyone can type a number into /start
    for lang in ("en-IN", "te-IN", "hi-IN"):  # a general line: not "nothing on this number", which was never checked
        assert ask(untrusted, lang=lang)["speech"] == phone_lookup.say("need_ref", lang)

    add(2, "income_certificate")
    store._run("UPDATE submissions SET created_at=? WHERE session_id=?", ("2026-12-02 20:00:00", "by-number-2:income_certificate"))
    add(3, "income_certificate")
    r = ask()
    assert r["state"] == "CHOOSE" and "You have 3 applications" in r["speech"] and "2 Income" in r["speech"] and "1 " in r["speech"]
    assert ask(service="pension")["ref"] == store.ref("by-number-1:pension_new")
    for said in ("income_certificate", "income certificate", "ఆదాయం సర్టిఫికెట్"):
        r = ask(service=said)
        assert r["state"] == "CHOOSE" and "2. 3 December" in r["speech"]  # 20:00 UTC is the next day in India
    assert ask(service="income_certificate", number=1)["ref"] == store.ref("by-number-3:income_certificate")
    assert ask(service="income_certificate", number="2")["ref"] == store.ref("by-number-2:income_certificate")
    assert ask(service="income_certificate", number=9)["state"] == "CHOOSE" and ask(service="ration card")["state"] == "CHOOSE"
    for lang in ("te", "hi"):
        assert ask(lang=lang)["state"] == "CHOOSE"


@pytest.mark.parametrize("lang, sent, undecided", [("en-IN", "sent on 3 December", "No decision"), ("te-IN", "3 డిసెంబర్", "నిర్ణయం"), ("hi-IN", "3 दिसंबर", "फ़ैसला")])
def test_status_says_the_day_sent_the_office_and_that_nothing_is_decided(lang, sent, undecided):
    from app.services import phone_lookup

    number, key = "9000066888", f"full-status-{lang}:income_certificate"
    store.add_submission(key, "en-IN", "income_certificate", number, {}, {}, i18n.rtype("en-IN", "income_certificate")["office"], "phone")
    store._run("UPDATE submissions SET created_at=? WHERE session_id=?", ("2026-12-02 20:00:00", key))
    say = lambda: phone_lookup.status(number, store.ref(key), lang)["speech"]
    office = phone_lookup._plain(i18n.rtype(lang, "income_certificate")["office"]).rstrip(" .।")
    assert sent in say() and undecided in say() and office in say()  # the office in the caller's language, not the form's
    store.set_status(key, "approved", None)
    assert sent in say() and undecided not in say() and office in say()


def test_a_start_without_a_valid_token_leaves_a_warning(client, caplog):
    start = lambda **h: client.post("/api/agent/start", json={"caller_number": "9876543210"}, headers=h)
    start(Authorization="Bearer secret")
    assert "valid token" not in caplog.text
    start()
    assert "no token sent" in caplog.text
    start(Authorization="Bearer not-the-one")
    assert "wrong token" in caplog.text and "not-the-one" not in caplog.text and "9876543210" not in caplog.text


def test_form_link_goes_to_whatsapp_at_most_three_times_a_day(client, monkeypatch):
    from app.services import evolution

    sent = []
    monkeypatch.setattr(config, "APP_URL", "https://cheppu.example")
    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "send_text", lambda n, text, **kw: sent.append((n, text)))
    call = client.post("/api/agent/start", json={}).json()["call_id"]
    assert tool(client, "send_form_link", {"call_id": call, "lang": "en"}, headers={}).json()["state"] == "NEED_NUMBER"
    body = {"call_id": call, "lang": "en", "mobile": "90000 66602", "service": "income_certificate"}
    states = [tool(client, "send_form_link", body, headers={}).json()["state"] for _ in range(4)]
    assert states == ["SENT", "SENT", "SENT", "FAILED"]
    assert sent[0][0] == "9000066602" and "https://cheppu.example/services/income_certificate" in sent[0][1]
    assert tool(client, "send_form_link", {**body, "call_id": ""}, headers={}).json()["state"] == "FALLBACK"


def test_guidance_says_when_someone_turned_away_can_apply():
    import time

    from app.services import intents

    i = {"request_type": "pension_new", "outcome": "not_eligible", "answers": {"pension_type": "old_age", "age": 40}, "limits": {}, "at": time.time()}
    answers = intents.eligibility.rules("pension_new")["questions"]
    i["answers"] = {answers[0]["key"]: answers[0]["options"][0]["value"], "age": 40}
    assert intents.guidance(i).startswith("Not yet:") and "around 20" in intents.guidance(i)
    assert intents.guidance(i, time.time() + 40 * intents.YEAR).startswith("They can apply now.")


def test_filing_on_a_call_ends_by_saying_the_reference(client, monkeypatch):
    from app.api.session import load_conv
    from app.services import pdf

    monkeypatch.setattr(pdf, "make_pdf", lambda sid, letter: (pdf.PDF_DIR.mkdir(parents=True, exist_ok=True), (pdf.PDF_DIR / f"{sid}.pdf").write_bytes(b"%PDF-1.4"))[1])
    answers = {"applicant_name": "రాము", "village": "రామాపురం", "mandal": "శంకర్‌పల్లి", "district": "రంగారెడ్డి",
               "since_when": "రెండు నెలల నుంచి", "location_detail": "ప్రధాన వీధి", "description": "దీపం వెలగడం లేదు"}
    tool(client, "start_request", {"call_id": "ref1", "lang": "te-IN", "caller_number": "+91 90000 31313"})
    r = tool(client, "continue_request", {"call_id": "ref1", "text": "మా వీధిలో వీధి దీపం వెలగడం లేదు"}).json()
    for _ in range(40):
        if r["state"] == "DONE":
            break
        c = load_conv(cid("ref1"))
        text = answers.get(c.current_field, "అవును") if c.step == "COLLECT" and c.current_field != "mobile" else ("బాగుంది" if c.step == "REVIEW" else "అవును")
        r = tool(client, "continue_request", {"call_id": "ref1", "text": text}).json()
    assert r["state"] == "DONE", r
    spoken = " ".join(store.ref(f"{cid('ref1')}:{load_conv(cid('ref1')).request_type}").replace("-", ""))
    assert f"మీ రిఫరెన్స్ నంబరు {spoken}." in r["speech"]
