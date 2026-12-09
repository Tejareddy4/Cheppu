import pytest

from app.services import store
from app.tests.conftest import say


def start(client):
    response = client.post("/api/session")
    assert response.status_code == 200
    return response.json()


def value(response, key):
    return next(field["value"] for field in response["fields"] if field["key"] == key)


_next_mobile = iter(range(9000000001, 9000099999))


def new_mobile() -> str:
    """A fresh number per test, so households saved by one test never change another test's flow."""
    return str(next(_next_mobile))


def fill_to_summary(client, sid, first_name="రాము", village="రామాపురం", mobile=None):
    r = say(client, sid, "అవును")  # confirm request type
    for _ in range(40):  # guard: a field that is never accepted must fail, not hang
        if r["step"] == "SUMMARY":
            break
        if r["step"] == "MEMBER":
            r = say(client, sid, "కొత్త వ్యక్తి")
            continue
        key = next((f["key"] for f in r["fields"] if not f["confirmed"]), None)
        assert key, r
        answers = {
            "applicant_name": first_name,
            "beneficiary_name": "లక్ష్మమ్మ",
            "village": village,
            "mandal": "శంకర్‌పల్లి",
            "district": "రంగారెడ్డి",
            "since_when": "రెండు నెలల నుంచి",
            "description": "పెన్షన్ రావడం లేదు",
            "location_detail": "ప్రధాన వీధి",
            "survey_number": "123/4",
            "mobile": mobile or new_mobile(),
        }
        r = say(client, sid, answers.get(key, "వివరాలు"))
        if r["step"] == "CONFIRM_VALUE":
            r = say(client, sid, "అవును")
    assert r["step"] == "SUMMARY", r
    return r


def test_pension_flow_correction_edit_and_pdf(client):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు")
    assert r["step"] == "CONFIRM_TYPE"
    assert r["request_type"] == "pension_stopped"
    r = say(client, sid, "అవును")
    # Mobile comes first; it is read back digit by digit.
    assert r["step"] == "COLLECT" and r["fields"][0]["key"] == "mobile", r
    r = say(client, sid, "98480 12345")
    assert r["step"] == "CONFIRM_VALUE" and "9 8 4 8 0, 1 2 3 4 5" in r["reply"]
    r = say(client, sid, "అవును")
    # Complete applicant and beneficiary, then correct the village after its readback.
    r = say(client, sid, "రాము")
    if r["step"] == "CONFIRM_VALUE":
        r = say(client, sid, "అవును")
    if r["step"] == "COLLECT":
        r = say(client, sid, "లక్ష్మమ్మ")
    if r["step"] == "CONFIRM_VALUE":
        r = say(client, sid, "అవును")
    assert r["step"] == "COLLECT" and value(r, "village") is None
    r = say(client, sid, "రామాపురం")
    assert r["step"] == "CONFIRM_VALUE"
    r = say(client, sid, "కాదు, సీతారాంపురం")
    assert r["step"] == "CONFIRM_VALUE"
    assert value(r, "village") == "సీతారాంపురం"
    r = say(client, sid, "అవును")
    # A village match supplies mandal and district; confirm both readbacks.
    for _ in range(2):
        if r["step"] == "CONFIRM_VALUE":
            r = say(client, sid, "అవును")
    assert r["step"] == "SUMMARY", r
    r = say(client, sid, "ఊరు పేరు మార్చాలి")
    assert r["step"] == "COLLECT"
    r = say(client, sid, "సీతారాంపురం")
    if r["step"] == "CONFIRM_VALUE":
        r = say(client, sid, "అవును")
    assert r["step"] == "SUMMARY"
    r = say(client, sid, "అవును")
    assert r["step"] == "REVIEW"
    r = say(client, sid, "బాగుంది")
    assert r["step"] == "DONE" and r["letter_ready"]
    assert value(r, "village") == "సీతారాంపురం"


def test_pdf_endpoint(client):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు")
    r = fill_to_summary(client, sid)
    r = say(client, sid, "అవును")
    assert r["step"] == "REVIEW"
    r = say(client, sid, "బాగుంది")
    assert r["letter_ready"]
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            browser.close()
    except Exception as exc:
        pytest.skip(f"Playwright Chromium cannot launch: {exc}")
    pdf = client.get(f"/api/session/{sid}/letter.pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"].startswith("application/pdf")
    assert pdf.content.startswith(b"%PDF")


@pytest.mark.parametrize(("description", "rtype"), [
    ("మా వీధిలో నల్లా నీళ్లు రావడం లేదు", "water_or_streetlight_complaint"),
    ("భూమి రికార్డులో తప్పు ఉంది", "land_record_correction"),
])
def test_other_flows_reach_summary(client, description, rtype):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, description)
    assert r["request_type"] == rtype
    r = fill_to_summary(client, sid)
    assert r["step"] == "SUMMARY"
    if rtype == "land_record_correction":
        assert value(r, "survey_number") == "123/4"


def test_second_problem_keeps_common_fields(client):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "పెన్షన్ రావట్లేదు, నల్లా నీళ్ళు కూడా రావట్లేదు")
    r = fill_to_summary(client, sid)
    r = say(client, sid, "అవును")
    assert r["step"] == "REVIEW"
    r = say(client, sid, "బాగుంది")
    assert r["step"] == "DONE" and "ఇంకో సమస్య" in r["reply"]
    r = say(client, sid, "అవును")
    assert r["request_type"] == "water_or_streetlight_complaint"
    assert r["step"] != "DESCRIBE"
    for key in ("applicant_name", "village", "mandal", "district"):
        assert value(r, key) is not None


def test_unsupported_empty_and_place_retry(client):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "నాకు ఉద్యోగం కావాలి")
    assert "ఇంకా" in r["reply"] and r["step"] == "DESCRIBE"
    r = say(client, sid, "ఉద్యోగం కావాలి")
    assert len(r["choices"]) >= 3
    assert {x["value"] for x in r["choices"]} >= {"pension_stopped", "water_or_streetlight_complaint", "land_record_correction"}
    r = say(client, sid, "")
    assert "సరిగ్గా వినపడలేదు" in r["reply"] and r["step"] == "DESCRIBE"

    r = say(client, sid, "మా వీధిలో నీళ్లు రావడం లేదు")
    r = say(client, sid, "అవును")
    r = say(client, sid, new_mobile())
    r = say(client, sid, "అవును")
    r = say(client, sid, "రాము")
    r = say(client, sid, "అవును")
    r = say(client, sid, "తెలియని ఊరు")
    assert r["step"] == "CONFIRM_VALUE"
    r = say(client, sid, "కాదు")
    # Mandal is now the active place field; two failed answers offer choices.
    r = say(client, sid, "?")
    r = say(client, sid, "?")
    assert r["choices"]


def test_silence_and_voice_commands(client):
    r = start(client)
    sid = r["session_id"]
    first = r["reply"]
    r = say(client, sid, "మళ్ళీ చెప్పు")
    assert r["reply"] == first
    r = say(client, sid, "మా అమ్మకు పెన్షన్ రావడం లేదు")
    prior_step = r["step"]
    r = say(client, sid, "వెనక్కి")
    assert r["step"] == "DESCRIBE"
    assert prior_step != r["step"]
    r = say(client, sid, "మా అమ్మకు పెన్షన్ రావడం లేదు")
    r = say(client, sid, "మొదటి నుంచి")
    assert r["step"] == "DESCRIBE" and all(f["value"] is None for f in r["fields"])
    r = say(client, sid, "ఆపు")
    assert r["paused"]

    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "", "silence")
    assert "ఉదాహరణకు" in r["reply"]
    r = say(client, sid, "", "silence")
    assert r["paused"]


def test_delete_command_and_delete_endpoint(client):
    sid = start(client)["session_id"]
    r = say(client, sid, "నా డేటా తొలగించు")
    assert r["deleted"]
    assert client.get(f"/api/session/{sid}").status_code == 404
    sid = start(client)["session_id"]
    assert client.delete(f"/api/session/{sid}").json() == {"deleted": True}
    assert client.get(f"/api/session/{sid}").status_code == 404


def test_self_correction_and_privacy(client):
    r = start(client)
    sid = r["session_id"]
    r = say(client, sid, "మా అమ్మకు పెన్షన్ రావడం లేదు")
    r = say(client, sid, "అవును")
    r = say(client, sid, new_mobile())
    r = say(client, sid, "అవును")
    r = say(client, sid, "రాము కాదు సోము")
    assert value(r, "applicant_name") == "సోము"

    sid = start(client)["session_id"]
    r = say(client, sid, "మా అమ్మకు పెన్షన్ లేదు, ఆధార్ 1234 5678 9012 OTP 445566")
    assert "1234" not in r["transcript"] and "445566" not in r["transcript"]
    saved = store.load(sid)
    assert "1234" not in saved and "445566" not in saved


def test_village_change_refreshes_mandal_and_district(client):
    sid = start(client)["session_id"]
    for t in ["మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు", "అవును", new_mobile(), "అవును", "రాములు", "అవును", "లక్ష్మమ్మ", "అవును",
              "రామాపురం", "అవును", "అవును", "అవును", "ఊరు పేరు మార్చాలి", "గూడూరు", "అవును"]:
        r = say(client, sid, t)
    assert r["step"] == "CONFIRM_VALUE" and "గూడూరు" in r["reply"]  # new mandal proposed
    r = say(client, sid, "అవును")
    r = say(client, sid, "అవును")
    assert r["step"] == "SUMMARY"
    vals = {f["key"]: f["value"] for f in r["fields"]}
    assert (vals["village"], vals["mandal"], vals["district"]) == ("గూడూరు", "గూడూరు", "తిరుపతి")


def test_letter_is_in_chosen_language(client):
    sid = start(client)["session_id"]
    for t in ["మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు", "అవును", new_mobile(), "అవును", "రాములు", "అవును", "లక్ష్మమ్మ", "అవును",
              "రామాపురం", "అవును", "అవును", "అవును", "అవును"]:
        r = say(client, sid, t)
    assert r["step"] == "REVIEW" and r["letter_lang"] == "te-IN"


def test_language_never_switches_by_itself(client):
    sid = start(client)["session_id"]  # Telugu session
    r = say(client, sid, "my mother has not got her pension for two months")
    assert r["lang"] == "te-IN" and r["step"] == "CONFIRM_TYPE"
    assert "పెన్షన్" in r["reply"]  # still answered in Telugu


def test_english_session_stays_english(client):
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    r = say(client, sid, "మా అమ్మకు పెన్షన్ రావడం లేదు")
    assert r["lang"] == "en-IN" and "Pension" in r["reply"]


def test_precision_rules_from_real_session(client):
    sid = client.post("/api/session", json={"lang": "en-IN"}).json()["session_id"]
    r = say(client, sid, "Hello hello")
    assert r["step"] == "DESCRIBE" and "Sorry" not in r["reply"]  # a greeting is not an "unsupported request"
    say(client, sid, "my mother has not got her pension")
    say(client, sid, "yes")
    say(client, sid, new_mobile())
    say(client, sid, "yes")
    r = say(client, sid, "Teja Swaroop Reddy")
    assert r["step"] == "CONFIRM_VALUE"
    r = say(client, sid, "the weather is nice today")  # unclear: re-ask, never store it as the name
    assert r["step"] == "CONFIRM_VALUE" and "Teja Swaroop Reddy" in r["reply"]
    r = say(client, sid, "అవునండి కరెక్టే")  # Telugu yes inside an English session
    assert r["step"] == "COLLECT" and value(r, "applicant_name") == "Teja Swaroop Reddy"
