from app import config
from app.graph import drafter
from app.graph.state import Conv
from app.services import llm


def test_llm_letter_spells_district_correctly(monkeypatch):
    c = Conv(id="spell", request_type="pension_stopped", fields={"applicant_name": "జిలానీ", "beneficiary_name": "జిలానీ", "village": "రామాపురం", "mandal": "శంకర్‌పల్లి", "district": "రంగారెడ్డి"})
    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(llm, "json_call", lambda *a, **k: drafter.LLMDraft(
        subject="రంగారెడ్డి జిలా", body="జిలాలో పెన్షన్ రాలేదు. జిల్లా అధికారి గారు.", readback="జిలా.", from_lines=["జిలానీ", "రామాపురం", "రంగారెడ్డి జిలా."], signer="జిలానీ"))
    d = drafter.draft(c)
    assert (d.subject, d.body, d.readback) == ("రంగారెడ్డి జిల్లా", "జిల్లాలో పెన్షన్ రాలేదు. జిల్లా అధికారి గారు.", "జిల్లా.")
    assert d.from_lines == ["జిలానీ", "రామాపురం", "రంగారెడ్డి జిల్లా."]


def test_services_can_be_cached_briefly(client):
    r = client.get("/api/services?lang=te-IN")
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=60"
