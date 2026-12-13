"""What people came for, the follow-up campaign when a rule changes or a birthday passes, conversations, and encryption at rest."""
import time

import pytest
from cryptography.fernet import Fernet

from app import config
from app.main import app
from app.services import auth, campaigns, eligibility, evolution, intents, profiles, seal, store


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    for t in ("campaign_calls", "campaigns", "call_optout", "intents", "submissions"):
        store._run(f"DELETE FROM {t}")
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)
    eligibility.set_limits("pension_new", {"age_old_age": 57, "income": 150000})


def turned_away(client, say, mobile, name, answers=("old_age", "50"), notify="yes"):
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    say(client, sid, "pension_new")
    for a in (*answers, "no"):
        r = say(client, sid, a)
    assert r["step"] == "NOTIFY", r
    for a in (notify, *((mobile, "yes", name) if notify == "yes" else ())):
        r = say(client, sid, a)
    assert r["step"] == "DESCRIBE", r
    return sid, r


def test_a_person_who_could_not_apply_is_remembered_with_the_reason(admin, say_fn):
    sid, r = turned_away(admin, say_fn, "9200000001", "Lakshmi")
    assert "We will call you" in r["reply"]
    [i] = store.list_intents("9200000001")
    assert i["name"] == "Lakshmi" and i["outcome"] == "not_eligible" and "57" in i["reason"] and i["answers"] == {"pension_type": "old_age", "age": 50}
    row = admin.get("/api/admin/citizens?q=9200000001").json()["items"][0]  # never submitted anything, still a citizen on the list
    assert row["came_for"]["outcome"] == "not_eligible"
    seen = admin.get(f"/api/admin/citizens/{row['id']}").json()["intents"][0]
    assert "57" in seen["reason"] and seen["missing"] and seen["notify"]
    store.delete(sid, submissions=True)  # "delete my data"
    assert not store.list_intents("9200000001") and not store.get_conversation(sid)


def test_a_lower_age_limit_makes_one_draft_campaign_once(admin, say_fn):
    turned_away(admin, say_fn, "9200000002", "Lakshmi")
    turned_away(admin, say_fn, "9200000002", "Ramulu", ("old_age", "52"))  # two people, one phone
    turned_away(admin, say_fn, "9200000003", "Sita", ("old_age", "30"))  # still too young
    turned_away(admin, say_fn, "", "", notify="no")
    assert intents.sweep() == {}
    eligibility.set_limits("pension_new", {"age_old_age": 50})
    [(cid, n)] = intents.sweep().items()
    c = admin.get(f"/api/admin/campaigns/{cid}").json()
    assert n == 2 and c["auto"] and c["status"] == "draft" and c["counts"] == {"queued": 1} and c["lang"] == "en-IN"
    text = c["calls"][0]["followup"]
    assert "Lakshmi:" in text and "Ramulu:" in text and "57" in text and "Village" in text and "Income within the limit" in text
    assert intents.sweep() == {}  # nobody is put in twice


def test_the_changed_rule_is_told_on_the_call_and_on_whatsapp_once(admin, say_fn, monkeypatch):
    sent, up = [], ["close"]
    monkeypatch.setattr(config, "APP_URL", "https://portal.test")
    monkeypatch.setattr(config, "VOICE_CALL_TO_OVERRIDE", "")
    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "state", lambda: up[0])
    monkeypatch.setattr(evolution, "send_text", lambda number, text: sent.append((number, text)))
    monkeypatch.setattr(campaigns, "place_call", lambda call, camp: "att")
    monkeypatch.setattr(campaigns, "in_window", lambda now: True)
    for mobile, name in (("9200000010", "Lakshmi"), ("9200000010", "Ramulu"), ("9200000011", "Sita"), ("9200000012", "Gita")):
        turned_away(admin, say_fn, mobile, name)
    store._run("UPDATE intents SET lang='te-IN' WHERE mobile='9200000012'")
    eligibility.set_limits("pension_new", {"age_old_age": 50})
    drafts = {c["lang"]: c for c in (admin.get(f"/api/admin/campaigns/{cid}").json() for cid in intents.sweep())}
    call = next(c for c in drafts["en-IN"]["calls"] if "Lakshmi" in c["followup"])
    for text in (call["followup"], call["whatsapp_text"]):
        assert "government has changed" in text and "at least 50 years" in text and "Earlier the limit was 57" in text
        assert "https://portal.test" in text and "Copy of Aadhaar card" in text
    assert call["whatsapp"] == "queued" and "*Lakshmi*" in call["whatsapp_text"] and "*Ramulu*" in call["whatsapp_text"]
    telugu = drafts["te-IN"]["calls"][0]["whatsapp_text"]
    assert "ప్రభుత్వం" in telugu and "50" in telugu and "57" in telugu and "government" not in telugu

    campaigns.tick()
    assert not sent  # a draft sends nothing
    cid = drafts["en-IN"]["id"]
    admin.post(f"/api/admin/campaigns/{cid}/start")
    campaigns.tick()
    assert not sent  # the line is not linked: the message waits
    up[0] = "open"
    campaigns.add_optout("9200000011")
    store._run("UPDATE campaign_calls SET status='completed' WHERE campaign_id=?", (cid,))  # only the message is left
    admin.post(f"/api/admin/campaigns/{cid}/pause")
    assert admin.post(f"/api/admin/campaigns/{cid}/start").status_code == 200
    monkeypatch.setattr(config, "VOICE_CALL_TO_OVERRIDE", "7000000000")  # test mode: never the citizen
    for _ in range(4):
        campaigns.tick()
    assert [n for n, _ in sent] == ["+917000000000"] and sent[0][1].startswith("*Cheppu*")
    assert [c["whatsapp"] for c in admin.get(f"/api/admin/campaigns/{cid}").json()["calls"]] == ["opted_out", "sent"]


def test_a_failed_whatsapp_message_is_not_sent_again(admin, monkeypatch):
    tries = []

    def boom(number, text):
        tries.append(number)
        raise TimeoutError

    monkeypatch.setattr(evolution, "enabled", lambda: True)
    monkeypatch.setattr(evolution, "state", lambda: "open")
    monkeypatch.setattr(evolution, "send_text", boom)
    cid = campaigns.create("x", "y", "en-IN", None)
    campaigns.add_people(cid, [("Sita", "9200000013", None, "hello"), ("Gita", "9200000014", None)])
    campaigns.set_status(cid, "running")
    assert not campaigns.send_whatsapp() and not campaigns.send_whatsapp() and len(tries) == 1
    assert [c["whatsapp"] for c in campaigns.get(cid)["calls"]] == ["failed", None]


def test_a_rule_change_is_claimed_only_when_a_limit_moved_in_their_favour(admin, say_fn):
    turned_away(admin, say_fn, "9200000015", "Lakshmi", ("old_age", "55"))
    [p] = intents.candidates(time.time() + 2.1 * intents.YEAR)  # a birthday, no new rule
    assert "has changed" not in p["text"] + p["whatsapp"] and "You can apply now" in p["whatsapp"]
    eligibility.set_limits("pension_new", {"income": 200000})
    then = {"age_old_age": 57, "income": 150000}
    rule, old = eligibility.loosened("pension_new", {"pension_type": "old_age", "age": 60, "income_ok": "no"}, then, "en-IN")
    assert "2 lakh" in rule and old == "1.5 lakh"
    assert eligibility.loosened("pension_new", {"pension_type": "old_age", "age": 55}, then, "en-IN") is None


def test_a_birthday_is_enough_and_someone_who_applied_since_is_left_alone(admin, say_fn):
    turned_away(admin, say_fn, "9200000004", "Lakshmi", ("old_age", "55"))
    assert not intents.candidates()
    later = time.time() + 2.1 * intents.YEAR
    assert [p["mobile"] for p in intents.candidates(later)] == ["9200000004"]
    time.sleep(2.1)  # created_at has whole seconds
    store.add_submission("int1:pension_new", "en-IN", "pension_new", "9200000004", {"applicant_name": "Lakshmi"}, {}, "o", "web")
    assert not intents.candidates(later)


def test_a_raised_income_limit_asks_the_income_question_again(admin, say_fn):
    turned_away(admin, say_fn, "9200000005", "Lakshmi", ("old_age", "60", "no"))
    eligibility.set_limits("pension_new", {"income": 100000})
    assert not intents.candidates()  # stricter: still no
    eligibility.set_limits("pension_new", {"income": 200000})
    [p] = intents.candidates()
    assert "Income within the limit" in p["text"]


def test_a_document_no_longer_needed_brings_back_those_it_stopped(admin):
    docs = profiles.documents("en-IN", "pension_new")
    for key, missing in (("doc1", docs[:1]), ("doc2", docs[:2])):
        store.add_submission(f"{key}:pension_new", "te-IN", "pension_new", "9200000006" if key == "doc1" else "9200000007", {"applicant_name": key}, {}, "o", "web")
        store.set_status(f"{key}:pension_new", "rejected", None, "missing_documents", missing)
    intents.documents_changed("pension_new", docs, docs[1:])
    try:
        assert [p["name"] for p in intents.candidates()] == ["doc1"]
        intents.documents_changed("pension_new", docs[1:], docs)  # put back on the list
        assert not intents.candidates()
    finally:
        store.set_setting("dropped_docs:pension_new", [])


def test_limits_read_from_an_order_need_its_own_words(admin, monkeypatch):
    from app.services import llm

    order, url = "The income limit for Aasara pensions is now Rs. 2 lakh a year.", "/api/admin/services/limits/from-document"
    assert admin.post(url, data={"text": order}).json() == {"changes": [], "ai": False}
    monkeypatch.setattr(config, "USE_LLM", True)
    change = {"service": "pension_new", "limit": "income", "value": 200000}
    monkeypatch.setattr(llm, "json_call", lambda system, user, schema, **kw: schema(changes=[
        {**change, "quote": order}, {**change, "quote": "Not in the order"}, {**change, "limit": "made_up", "quote": order}, {**change, "value": 150000, "quote": order}]))
    [c] = admin.post(url, data={"text": order}).json()["changes"]
    assert (c["now"], c["value"]) == (150000, 200000)
    assert eligibility.limits("pension_new")["income"] == 150000  # only a proposal


def test_answers_letters_and_sessions_are_encrypted_with_a_key(client, say_fn, monkeypatch):
    store.add_submission("plain:pension_new", "en-IN", "pension_new", "9200000008", {"village": "Oldpur"}, {"body": "x"}, "o", "web", pdf=b"%PDF old")
    monkeypatch.setattr(config, "DATA_KEY", Fernet.generate_key().decode())
    store.add_submission("sealed:pension_new", "en-IN", "pension_new", "9200000008", {"village": "Secretpur"}, {"body": "y"}, "o", "web", pdf=b"%PDF new")
    store.save_member("9200000008", None, "Lakshmi", {"village": "Secretpur"})
    try:
        raw = str(store._run("SELECT fields, letter FROM submissions WHERE session_id='sealed:pension_new'", fetch=True)) + str(
            store._run("SELECT details FROM members WHERE mobile='9200000008'", fetch=True))
        assert "Secretpur" not in raw and "enc:" in raw
        assert store.get_submission("sealed:pension_new")["fields"] == {"village": "Secretpur"} and store.get_submission("sealed:pension_new")["letter"] == {"body": "y"}
        assert store.get_submission("plain:pension_new")["fields"] == {"village": "Oldpur"}  # written before the key
        stored = lambda: bytes(store._run("SELECT pdf FROM submissions WHERE session_id='sealed:pension_new'", fetch=True)[0][0])
        assert stored().startswith(b"enc:") and store.submission_pdf("sealed:pension_new") == b"%PDF new"
        store.set_submission_result("sealed:pension_new", {"body": "z"}, b"%PDF newer")
        assert stored().startswith(b"enc:") and store.submission_pdf("sealed:pension_new") == b"%PDF newer"
        assert store.submission_pdf("plain:pension_new") == b"%PDF old"
        assert "Secretpur" in [p["details"].get("village") for p in profiles.people("9200000008")]
        sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
        say_fn(client, sid, "my pension stopped, call 9848012345")
        assert store._run("SELECT data FROM sessions WHERE id=?", (sid,), fetch=True)[0][0].startswith("enc:")
        assert client.get(f"/api/session/{sid}").status_code == 200
        said = [t["text"] for t in store.get_conversation(sid) if t["who"] == "citizen"]
        assert "my pension stopped" in said[0] and "98480" not in said[0]
        assert seal.loads({"a": 1}) == {"a": 1} and seal.loads(None, []) == []  # JSONB arrives parsed
    finally:  # the other tests run without the key and could not read these rows
        for table, where in (("submissions", "mobile='9200000008'"), ("members", "mobile='9200000008'"), ("sessions", "data LIKE 'enc:%'"),
                             ("conversations", "turns LIKE '%enc:%'"), ("intents", "answers LIKE '%enc:%'")):
            store._run(f"DELETE FROM {table} WHERE {where}")
