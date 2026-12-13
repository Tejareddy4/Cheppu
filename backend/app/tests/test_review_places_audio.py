"""A yes ends the review, an unchanged letter is not drafted twice, places are read back, and speech is sent as MP3."""
import base64

import pytest

from app.graph import drafter
from app.services import i18n, pdf, tts
from app.tests.conftest import say
from app.tests.test_flow import fill_to_summary, new_mobile, start, value

PROBLEM = "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు"


@pytest.fixture
def drafts(monkeypatch):
    calls, real = [], drafter.draft
    monkeypatch.setattr(drafter, "draft", lambda c: (calls.append(1), real(c))[1])
    monkeypatch.setattr(pdf, "ensure_pdf", lambda *a: False)
    return calls


def review(client):
    sid = start(client)["session_id"]
    say(client, sid, PROBLEM)
    fill_to_summary(client, sid)
    assert say(client, sid, "అవును")["step"] == "REVIEW"
    return sid


@pytest.mark.parametrize("word", ["అవును", "సరే పండి", "ఇది చాలు", "ఏవీ లేదు", "ఇంకేమీ లేదు"])
def test_approval_finishes_the_review(client, drafts, word):
    assert say(client, review(client), word)["step"] == "DONE"


def test_all_wrong_is_not_approval(client, drafts):
    assert say(client, review(client), "no, that's all wrong")["step"] != "DONE"


def test_no_asks_what_to_change_and_the_same_letter_is_not_drafted_again(client, drafts):
    sid = review(client)
    r = say(client, sid, "కాదు")
    assert r["step"] == "SUMMARY" and i18n.ui("te-IN", "which_change") in r["reply"]
    assert say(client, sid, "అవును")["step"] == "REVIEW" and len(drafts) == 1
    say(client, sid, "ఊరు పేరు మార్చాలి")
    say(client, sid, "సీతారాంపురం")
    say(client, sid, "అవును")
    assert say(client, sid, "అవును")["step"] == "REVIEW" and len(drafts) == 2  # a changed fact is drafted again


def test_unlisted_places_are_read_back_together_and_a_name_is_not_a_place(client):
    sid = start(client)["session_id"]
    for t in (PROBLEM, "అవును", new_mobile(), "అవును", "టెస్ట్ రాములు", "లక్ష్మమ్మ"):
        r = say(client, sid, t)
    assert r["current_field"] == "village"
    r = say(client, sid, "టెస్ట్ రాములు")
    assert r["step"] == "COLLECT" and r["current_field"] == "village" and value(r, "village") is None
    for t, nxt in (("చింతలపాడు", "mandal"), ("నందిగామ", "district")):
        r = say(client, sid, t)
        assert r["step"] == "COLLECT" and r["current_field"] == nxt, r
    r = say(client, sid, "ఎన్టీఆర్")
    assert r["step"] == "CONFIRM_VALUE" and r["confirming"] == "చింతలపాడు, నందిగామ, ఎన్టీఆర్"
    assert say(client, sid, "అవును")["step"] == "SUMMARY"


def test_mp3_parts_join_and_are_labelled(monkeypatch):
    b64 = lambda b: base64.b64encode(b).decode()
    assert tts._join([b"\xff\xf3a", b"\xff\xf3b"]) == b"\xff\xf3a\xff\xf3b"
    assert tts.mime(b64(b"\xff\xf3\xc0\xc4")) == tts.mime(b64(b"ID3\x04")) == "audio/mpeg"
    assert tts.mime(b64(b"RIFF1234")) == "audio/wav" and tts.mime(None) is None
