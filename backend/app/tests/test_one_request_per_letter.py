"""Every finished letter reaches the office once: a correction updates its request, a new letter never replaces or loses one."""
import pytest

from app.services import pdf, store
from app.tests.conftest import say
from app.tests.test_flow import fill_to_summary, new_mobile, start

PROBLEM = "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు"


@pytest.fixture(autouse=True)
def no_chromium(monkeypatch):
    monkeypatch.setattr(pdf, "make_pdf", lambda sid, letter: (pdf.PDF_DIR.mkdir(parents=True, exist_ok=True), (pdf.PDF_DIR / f"{sid}.pdf").write_bytes(letter.to.encode()))[1])


def finish(client, sid, mobile, name="రాము"):
    say(client, sid, PROBLEM)
    fill_to_summary(client, sid, first_name=name, mobile=mobile)
    say(client, sid, "అవును")
    assert store.list_submissions(mobile) == []  # nothing is filed before the citizen approves the letter
    assert say(client, sid, "అవును")["step"] == "DONE"


def listed(client, sid):
    return client.get(f"/api/session/{sid}/submission").json()["submissions"]


def change_village(client, sid, village):
    for t in ("వెనక్కి", "ఊరు పేరు మార్చాలి", village, "అవును", "అవును", "అవును"):
        r = say(client, sid, t)
    assert r["step"] == "DONE"


def test_a_correction_updates_the_same_request(client):
    sid, mobile = start(client)["session_id"], new_mobile()
    finish(client, sid, mobile)
    before = store.list_submissions(mobile)[0]
    change_village(client, sid, "సీతారాంపురం")
    rows = store.list_submissions(mobile)
    assert [r["id"] for r in rows] == [before["id"]] == [r["id"] for r in listed(client, sid)]
    assert rows[0]["fields"]["village"] == "సీతారాంపురం" and rows[0]["created_at"] == before["created_at"]
    assert [e["kind"] for e in store.events(before["id"])] == ["received", "corrected"]
    pdf._rendered.clear()  # the server restarted: the same letter is still the same request
    say(client, sid, "ప్రింట్ చేయి")
    assert len(store.list_submissions(mobile)) == 1 and len(store.events(before["id"])) == 2


def test_a_correction_after_the_office_answered_is_a_new_request(client):
    sid, mobile = start(client)["session_id"], new_mobile()
    finish(client, sid, mobile)
    first = store.list_submissions(mobile)[0]["id"]
    store.set_status(first, "closed", "Done")
    change_village(client, sid, "సీతారాంపురం")
    assert store.get_submission(first)["fields"]["village"] == "రామాపురం" and len(store.list_submissions(mobile)) == 2


def test_a_new_letter_in_the_same_session_is_not_lost(client):
    sid, one, two = start(client)["session_id"], new_mobile(), new_mobile()
    finish(client, sid, one)
    assert say(client, sid, "__restart__")["step"] == "DESCRIBE"
    finish(client, sid, two, "సోము")
    assert store.list_submissions(one)[0]["fields"]["applicant_name"] == "రాము"
    assert store.list_submissions(two)[0]["fields"]["applicant_name"] == "సోము"
    assert [r["mobile"] for r in listed(client, sid)] == [one, two]  # every request of the session, oldest first
