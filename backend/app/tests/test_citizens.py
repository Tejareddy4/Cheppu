"""Admin citizens list: saved people and unsaved applicants once each, search, filters, paging, and fixing saved details."""
import pytest

from app.main import app
from app.services import auth, store
from app.tests.test_flow import new_mobile


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {"email": "admin@example.com"}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def apply(mobile, key, name, member_id=None, status=None, rtype="pension_stopped", **fields):
    store.add_submission(key, "te-IN", rtype, mobile, {"applicant_name": name, **fields}, {}, "MPDO", "web", member_id=member_id)
    if status:
        store.set_status(key, status, None, "other" if status == "rejected" else None)


def find(admin, **params):
    r = admin.get("/api/admin/citizens", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_saved_and_unsaved_people_appear_once_each(admin):
    m = new_mobile()
    mid = store.save_member(m, None, "Zzsaved Person", {"village": "Kondapur"})
    apply(m, f"cit-{m}:a", "Zzsaved Person", member_id=mid)
    apply(m, f"cit-{m}:b", "Zzsaved Person", rtype="ration_card")  # old row with no person linked: same person
    apply(m, f"cit-{m}:c", "Zzwalkin Visitor", village="Rampur")
    apply(m, f"cit-{m}:d", "zzwalkin visitor", rtype="ration_card")  # same unsaved person, written differently

    got = find(admin, q=m)
    assert got["total"] == 2 and got["counts"]["all"] == 2
    saved = next(i for i in got["items"] if i["saved"])
    walkin = next(i for i in got["items"] if not i["saved"])
    assert (saved["id"], saved["name"], saved["village"], saved["applications"], saved["open"]) == (mid, "Zzsaved Person", "Kondapur", 2, 2)
    assert saved["latest"]["ref"].startswith("CH-") and saved["latest"]["status"] == "received" and saved["standing"] == {"pending": 2}
    assert (walkin["name"], walkin["village"], walkin["applications"]) == ("Zzwalkin Visitor", "Rampur", 2)

    d = admin.get(f"/api/admin/citizens/{walkin['id']}").json()  # ':' and spaces in the id
    assert d["saved"] is False and len(d["history"]) == 2 and d["others"] == [{"id": mid, "name": "Zzsaved Person"}]
    d = admin.get(f"/api/admin/citizens/{mid}").json()
    assert d["saved"] and len(d["history"]) == 2 and d["eligibility"][0]["standing"] == "pending" and [o["name"] for o in d["others"]] == ["Zzwalkin Visitor"]
    assert admin.get("/api/admin/citizens/nobody").status_code == 404


def test_search_by_name_number_and_village(admin):
    m = new_mobile()
    mid = store.save_member(m, None, "Zzlakshmi Devi", {"village": "Ramapuram", "mandal": "Zzmandalpur"})
    apply(m, f"cit-{m}:a", "Zzlakshmi Devi", member_id=mid)
    for q in ("zzlakshmi", "ZZLAKSHMI DEVI", "ramapuram", "zzmandal", m, f"+91 {m[:5]} {m[5:]}", f"0{m}", m[:7], m[-4:]):
        assert any(i["id"] == mid for i in find(admin, q=q, size=100)["items"]), q
    assert find(admin, q="zzlakshmi nobody")["total"] == 0
    assert find(admin, q="+91 99999 99999")["total"] == 0


def test_like_wildcards_are_plain_text(admin):
    m = new_mobile()
    mid = store.save_member(m, None, "Zz100% Sure_Name", {})
    assert find(admin, q="zz100%")["total"] == 1
    assert find(admin, q="sure_name")["total"] == 1
    assert find(admin, q="%")["items"][0]["id"] == mid and find(admin, q="%")["total"] == 1  # only names containing a literal %
    assert find(admin, q="zz1_0")["total"] == 0 and find(admin, q="zz%sure")["total"] == 0


def test_filters_counts_and_paging(admin):
    base = find(admin)["counts"]
    people = []
    for i, status in enumerate((None, "approved", "rejected", "closed", None)):
        m = new_mobile()
        mid = store.save_member(m, None, f"Zzpage {i}", {"village": "Zzpageville"})
        if i < 4:
            apply(m, f"cit-{m}:a", f"Zzpage {i}", member_id=mid, status=status)
        people.append(mid)
    got = find(admin, q="zzpageville")
    assert got["counts"] == {"all": 5, "none": 1, "pending": 1, "eligible": 1, "rejected": 1, "closed": 1}
    for standing, n in (("pending", 1), ("eligible", 1), ("rejected", 1), ("closed", 1), ("none", 1)):
        assert find(admin, q="zzpageville", standing=standing)["total"] == n, standing
    assert find(admin, standing="none")["counts"]["all"] == find(admin)["counts"]["all"] >= base["all"] + 5  # counts ignore the filter

    p1, p2, p3 = (find(admin, q="zzpageville", size=2, page=n) for n in (1, 2, 3))
    assert [len(p["items"]) for p in (p1, p2, p3)] == [2, 2, 1] and p1["total"] == 5 and p2["page"] == 2 and p2["size"] == 2
    ids = [i["id"] for p in (p1, p2, p3) for i in p["items"]]
    assert sorted(ids) == sorted(people)  # no one twice, no one missing
    assert find(admin, q="zzpageville", size=2, page=9)["items"] == []


def test_a_new_application_replaces_an_old_rejection(admin):
    m = new_mobile()
    mid = store.save_member(m, None, "Zzagain Person", {})
    apply(m, f"cit-{m}:a", "Zzagain Person", member_id=mid, status="rejected")
    assert find(admin, q=m, standing="rejected")["total"] == 1
    store._run("UPDATE submissions SET created_at=? WHERE session_id=?", ("2020-01-01 00:00:00", f"cit-{m}:a"))  # the rejection is older
    apply(m, f"cit-{m}:b", "Zzagain Person", member_id=mid)  # applies again for the same service
    assert find(admin, q=m, standing="rejected")["total"] == 0 and find(admin, q=m, standing="pending")["total"] == 1


def test_bad_paging_and_filters_are_refused(admin):
    for params in ({"page": 0}, {"size": 0}, {"size": 101}, {"standing": "bogus"}, {"page": "x"}):
        assert admin.get("/api/admin/citizens", params=params).status_code == 422, params
    assert find(admin, size=100)["size"] == 100


def test_staff_can_correct_a_saved_person(admin):
    m = new_mobile()
    mid = store.save_member(m, None, "Zzwrong Name", {"applicant_name": "Zzwrong Name", "village": "Wrongvillage"})
    r = admin.put(f"/api/admin/citizens/{mid}", json={"name": " Zzright Name ", "details": {"applicant_name": "Zzwrong Name", "village": "Rightvillage", "mandal": " M ", "district": ""}})
    assert r.status_code == 200
    details = {"applicant_name": "Zzright Name", "village": "Rightvillage", "mandal": "M"}
    assert (r.json()["name"], r.json()["details"]) == ("Zzright Name", details)
    assert store.members(m)[0]["details"] == details and len(store.members(m)) == 1
    from app.graph.planner import _prefill
    from app.graph.state import Conv
    c = Conv(id="corrected-profile", request_type="pension_stopped", member_id=mid, members=store.members(m))
    _prefill(c)
    assert c.fields["applicant_name"] == "Zzright Name"
    assert admin.put("/api/admin/citizens/nobody", json={"name": "X"}).status_code == 404
    assert admin.put(f"/api/admin/citizens/{mid}", json={"name": "  "}).status_code == 400
    assert admin.put(f"/api/admin/citizens/{mid}", json={"name": "X", "details": {"age": 40}}).status_code == 422


def test_citizens_need_an_admin(client):
    assert client.get("/api/admin/citizens").status_code in (401, 403, 503)  # 503: sign-in not configured
    assert client.put("/api/admin/citizens/x", json={"name": "X"}).status_code in (401, 403, 503)


def test_missing_mobile_does_not_link_unrelated_citizens(admin):
    m = new_mobile()
    store.save_member(m, None, "Zzunrelated Citizen", {})
    apply(None, f"cit-{m}:missing-mobile", "Zzno Mobile")
    apply(None, f"cit-{m}:other-missing-mobile", "Zzanother No Mobile")
    cid = find(admin, q="Zzno Mobile")["items"][0]["id"]
    person = admin.get(f"/api/admin/citizens/{cid}").json()
    assert len(person["history"]) == 1
    assert person["others"] == []


def test_profile_says_what_to_do_next(admin):
    m = new_mobile()
    mid = store.save_member(m, None, "Zznext Person", {})
    get = lambda: admin.get(f"/api/admin/citizens/{mid}").json()["next_steps"]
    assert get() == []
    apply(m, f"cit-{m}:a", "Zznext Person", member_id=mid)
    assert len(get()) == 1 and "send it to the right officer" in get()[0]["text"] and not get()[0]["urgent"]
    store.set_case(f"cit-{m}:a", due_at=1.0)
    assert get()[0]["urgent"] and get()[0]["text"].startswith("Overdue.")
    store.set_status(f"cit-{m}:a", "rejected", None, "missing_documents", ["Bank passbook"])
    assert "bring Bank passbook and apply again" in get()[0]["text"]
    store.set_status(f"cit-{m}:a", "closed", None)
    assert get() == []
    store.set_citizen_fixed(f"cit-{m}:a", False)
    assert get()[0]["urgent"] and "not fixed" in get()[0]["text"]


def test_next_step_for_visits_without_an_application():
    from app.services.profiles import next_steps
    visit = lambda rtype, outcome, **kw: {"request_type": rtype, "outcome": outcome, "missing": [], "guidance": "", "campaign_id": None, **kw}
    got = next_steps([], [visit("pension_new", "incomplete", missing=["Village"]), visit("job_card", "asked"),
                          visit("income_certificate", "not_eligible", guidance="They can apply now. Documents to bring: x."),
                          visit("pension_stopped", "not_eligible", guidance="Not yet: too young.")])
    assert [s["text"].split(".")[0] for s in got] == ["They could not apply before but can now", "Call them to finish the form", "They only asked about this"]
    assert "Still missing: Village." in got[1]["text"]
    done = [{"request_type": "pension_new", "status": "approved", "ref": "CH-1"}]
    assert next_steps(done, [visit("pension_new", "incomplete")]) == []  # they applied: the unfinished visit no longer matters
