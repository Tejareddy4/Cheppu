"""Citizen profiles: rejection reason + missing documents, per-service eligibility, and the advice given on re-application."""
import pytest

from app.main import app
from app.services import auth, i18n, profiles, store
from app.tests.conftest import say
from app.tests.test_flow import new_mobile, start


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def _rejected_pension(mobile: str) -> tuple[str, str, str]:
    mid = store.save_member(mobile, None, "రాము", {"village": "Kondapur"})
    key = f"prof-{mobile}:pension_stopped"
    store.add_submission(key, "te-IN", "pension_stopped", mobile, {}, {}, "MPDO", "web", member_id=mid)
    doc = profiles.documents("en-IN", "pension_stopped")[0]
    return mid, key, doc


def test_reject_with_reason_builds_the_profile(admin):
    mobile = new_mobile()
    mid, key, doc = _rejected_pension(mobile)
    assert admin.put(f"/api/admin/submissions/{key}/status", json={"status": "rejected", "reason": "bogus"}).status_code == 400
    r = admin.put(f"/api/admin/submissions/{key}/status", json={"status": "rejected", "reason": "missing_documents", "missing_docs": [doc], "note": "Bring the bank passbook"})
    assert r.status_code == 200

    sub = next(s for s in admin.get(f"/api/admin/submissions?mobile={mobile}").json() if s["id"] == key)
    assert sub["reason"] == "missing_documents" and sub["missing_docs"] == [doc] and doc in sub["documents"]

    person = admin.get(f"/api/admin/households/{mobile}").json()["members"][0]
    assert person["details"] == {"village": "Kondapur"} and len(person["history"]) == 1
    e = person["eligibility"][0]
    assert e["standing"] == "rejected" and e["reason"] == "missing_documents" and e["missing_docs"] == [doc] and e["tries"] == 1

    store.set_status(key, "approved", None)  # any other status clears the reason
    e = admin.get(f"/api/admin/households/{mobile}").json()["members"][0]["eligibility"][0]
    assert e["standing"] == "eligible" and e["reason"] is None and e["missing_docs"] == []


def test_reapplying_after_rejection_says_what_to_bring(client):
    mobile = new_mobile()
    mid, key, doc = _rejected_pension(mobile)
    store.set_status(key, "rejected", None, "missing_documents", [doc])
    te_doc = profiles.local_docs("te-IN", "pension_stopped", [doc])[0]
    assert te_doc == i18n.rtype("te-IN", "pension_stopped")["documents"][0]

    sid = start(client)["session_id"]
    for t in ("మా అమ్మకు పెన్షన్ రావడం లేదు", "అవును", "రెండు నెలల నుంచి", mobile, "అవును"):
        r = say(client, sid, t)
    assert "గతసారి" not in r["reply"]  # not told to someone who only knows the number
    r = say(client, sid, "రాము")
    assert "గతసారి" in r["reply"] and te_doc in r["reply"]


def test_no_advice_without_a_rejection():
    assert profiles.reapply_note("te-IN", None, "pension_stopped") is None
    assert profiles.reapply_note("te-IN", "nobody", "pension_stopped") is None
