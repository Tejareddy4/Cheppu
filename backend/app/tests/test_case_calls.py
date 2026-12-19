"""Cheppu phones and messages the citizen when a request is received and when it is rejected. Nothing is dialled or sent."""
from datetime import datetime, timedelta

import pytest

from app import config
from app.services import campaigns, case_calls, cases, evolution, i18n, store

NOON = datetime.now(campaigns.IST).replace(hour=12) + timedelta(days=1)
KIND = "pension_new"


def clean():
    for table in ("campaign_calls", "campaigns", "call_optout"):
        store._run(f"DELETE FROM {table}")


@pytest.fixture
def calls(client, monkeypatch):
    clean()
    said, sent = [], []
    monkeypatch.setattr(campaigns, "configured", lambda: True)
    monkeypatch.setattr(campaigns, "place_call", lambda call, camp: said.append((call, camp)) or f"att-{len(said)}")
    monkeypatch.setattr(config, "SARVAM_MAX_CONCURRENT", 4)
    monkeypatch.setattr(config, "APP_URL", "https://cheppu.example")
    monkeypatch.setattr(config, "OFFICE_HELPLINE", "")
    monkeypatch.setattr(config, "PUBLIC_SUPPORT_PHONE", "+917965863004")
    monkeypatch.setattr(config, "LIVE_AGENT_NUMBER", "+919999999999")
    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "state", lambda: "open")
    monkeypatch.setattr(cases, "_send", lambda mobile, text: sent.append(text))
    yield said, sent
    clean()


def apply(key, mobile="9848012345", channel="web", lang="te-IN"):
    store.add_submission(key, lang, KIND, mobile, {"applicant_name": "Ramulu"}, {}, "MPDO", channel)
    cases.open_case(key, KIND, {}, channel)
    return store.ref(key)


def test_received_call_names_the_office_and_is_logged_on_the_case(calls):
    said, _ = calls
    ref = apply("cc-received:" + KIND)
    assert campaigns.list_all() == []  # not one of the admin's campaigns
    assert campaigns.tick(NOON) == 1
    call, camp = said[0]
    assert call["mobile"] == "9848012345" and camp["lang"] == "te-IN"
    assert "received" in camp["purpose"] and ref in camp["purpose"] and "+917965863004" in camp["purpose"]
    assert "9999999999" not in camp["purpose"] and "SAMPLE" not in camp["purpose"]
    campaigns.apply_result(campaigns.call_by_token(call["token"]), {"status": "connected"})
    log = [e["detail"]["status"] for e in store.events("cc-received:" + KIND) if e["kind"] == "call"]
    assert log == ["queued", "completed"]


def test_rejection_calls_and_messages_the_documents_contact_and_form_link(calls):
    said, sent = calls
    key = "cc-rejected:" + KIND
    apply(key)
    docs = i18n.rtype("en-IN", KIND)["documents"]
    for _ in range(2):  # saved twice: still one call
        cases.set_status(key, "rejected", "Bring the original", "officer@example.com", "missing_documents", [docs[0]])
    assert campaigns.tick(NOON) == 1  # the "received" call is out of date by now and is dropped
    text = said[0][1]["purpose"]
    assert "not accepted" in text and cases._plain(docs[0]) in text and "Bring the original" in text and "WhatsApp" in text
    assert cases._plain(docs[1]) not in text  # only what the officer ticked
    local = cases._plain(i18n.rtype("te-IN", KIND)["documents"][0])
    assert local in sent[0] and f"https://cheppu.example/services/{KIND}" in sent[0] and "+917965863004" in sent[0]


def test_no_documents_ticked_gives_the_whole_list_and_a_duplicate_gives_no_link(calls):
    _, sent = calls
    key = "cc-list:" + KIND
    apply(key, lang="en-IN")
    cases.set_status(key, "rejected", None, "", "missing_documents")
    assert all(cases._plain(d) in sent[-1] for d in i18n.rtype("en-IN", KIND)["documents"])
    cases.set_status(key, "rejected", None, "", "duplicate")
    assert "/services/" not in sent[-1]


def test_a_changed_decision_is_not_announced(calls):
    said, _ = calls
    key = "cc-changed:" + KIND
    apply(key)
    cases.set_status(key, "rejected", None, "", "wrong_details")
    cases.set_status(key, "approved", None, "")
    assert campaigns.tick(NOON) == 0 and not said


def test_who_is_not_called(calls, monkeypatch):
    queued = lambda: store._run("SELECT COUNT(*) FROM campaign_calls", fetch=True)[0][0]
    campaigns.add_optout("9848011101")
    apply("cc-optout:" + KIND, "9848011101")
    apply("cc-nomobile:" + KIND, None)
    assert queued() == 0
    for n in range(5):  # somebody else's number typed again and again
        apply(f"cc-flood{n}:" + KIND, "9848011102")
    assert queued() == case_calls.A_HOUR
    monkeypatch.setattr(campaigns, "configured", lambda: False)
    apply("cc-off:" + KIND, "9848011103")
    assert queued() == case_calls.A_HOUR


def test_who_applied_by_phone_is_called_after_that_call(calls):
    apply("cc-phone:" + KIND, channel="phone")
    assert campaigns.tick(NOON - timedelta(days=2)) == 0
    assert campaigns.tick(NOON) == 1


def test_messages_are_complete_in_every_language(calls):
    key = "cc-lang:" + KIND
    apply(key)
    cases.set_status(key, "rejected", None, "", "missing_documents")
    for lang in i18n.LANGS:
        text = cases.status_message({**store.get_submission(key), "lang": lang})
        assert "{" not in text and "SAMPLE" not in text
        assert all(cases._plain(d) in text for d in i18n.rtype(lang, KIND)["documents"])
