"""Exercise staff-to-citizen updates only against the disposable loopback server."""
import re
from capture import BASE, authenticate, go, shot
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.add_init_script("localStorage.setItem('site_lang','en-IN')")
    authenticate(page)
    go(page, "/admin/notices")
    page.get_by_label("Title in English", exact=True).fill("DEMO: Walkthrough publication")
    page.get_by_label("Text in English", exact=True).fill("This is a synthetic notice used to verify the publishing flow.")
    page.get_by_label("Date", exact=True).fill("2026-12-13")
    page.get_by_label("Link to the order or government page", exact=True).fill("https://example.gov.in/demo")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/notices")) as response:
        page.get_by_role("button", name="Publish notice", exact=True).click()
    assert response.value.ok, response.value.text()
    shot(page, "73-notice-published", "Publish a notice", "The staff form saves an explicitly synthetic notice to the disposable database.")
    go(page, "/notices")
    expect(page.get_by_text("DEMO: Walkthrough publication", exact=True)).to_be_visible()
    shot(page, "74-notice-public", "Citizen sees the published notice", "The same notice appears through the real public endpoint after staff publication.")
    go(page, "/admin/notices")
    row = page.get_by_role("row").filter(has_text="DEMO: Walkthrough publication")
    row.get_by_role("button", name="Edit", exact=True).click()
    page.get_by_label("Text in English").fill("DEMO: Updated publication text.")
    with page.expect_response(lambda r: r.request.method == "PUT" and "/notices/" in r.url) as response:
        page.get_by_role("button", name="Save changes", exact=True).click()
    assert response.value.ok
    shot(page, "75-notice-edited", "Edit a published notice", "An existing notice is updated through the staff interface.")
    row.get_by_role("button", name="Remove", exact=True).click()
    expect(page.get_by_role("dialog")).to_be_visible()
    shot(page, "76-notice-remove", "Confirm notice removal", "Removal requires a confirmation. This walkthrough removes only its own disposable DEMO notice.")
    page.get_by_role("dialog").get_by_role("button", name="Remove", exact=True).click()
    expect(row).to_have_count(0)

    go(page, "/admin/meetings")
    for label, value in [("Meeting name", "DEMO: Walkthrough meeting"), ("Meeting date", "2027-01-14"), ("Meeting time", "11:00"),
                         ("Meeting description", "Synthetic meeting used to check local publication."), ("Agenda item 1", "Water repair"), ("Agenda item 1 description", "Review demo requests.")]:
        page.get_by_label(label, exact=True).fill(value)
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/meetings")) as response:
        page.get_by_role("button", name="Add meeting", exact=True).click()
    assert response.value.ok, response.value.text()
    shot(page, "77-meeting-created", "Create a meeting and agenda", "Meeting storage succeeds locally; vector indexing is unavailable without Neon and a model key.")
    go(page, "/meetings")
    expect(page.get_by_text("DEMO: Walkthrough meeting", exact=True)).to_be_visible()
    shot(page, "78-meeting-public", "Public meeting listing", "The newly created meeting is visible to citizens. No invitations were sent.")

    go(page, "/admin/submissions")
    page.get_by_label("Find by mobile, reference or name").fill("9000000001")
    row = page.get_by_role("row").filter(has_text="Demo Lakshmi").first
    button = row.get_by_role("button", name=re.compile("^Open CH-"))
    ref = button.get_attribute("aria-label").replace("Open ", "")
    button.click()
    page.get_by_label("Officer handling it", exact=True).fill("Demo Officer")
    page.get_by_label("Acknowledgement number from the office or portal (the citizen sees it)").fill("DEMO-ACK-001")
    with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/case")) as response:
        page.get_by_role("button", name="Save handling", exact=True).click()
    assert response.value.ok
    shot(page, "79-case-handling", "Assign a case and record acknowledgement", "A synthetic officer and acknowledgement are saved in case history. The office-only note remains separate from the citizen note.")
    page.get_by_label("Status").select_option("closed")
    page.get_by_label("What was done (the citizen sees this)", exact=True).fill("DEMO: Repair recorded by the office; citizen confirmation is still needed.")
    with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/status")) as response:
        page.get_by_role("button", name="Save decision", exact=True).click()
    assert response.value.ok
    shot(page, "80-case-closed", "Record the office decision", "Closure requires a citizen-facing note. Provider credentials are disabled, so no WhatsApp notification is delivered.")
    go(page, "/track?ref=" + ref)
    page.locator("#mobile").fill("9000000001")
    page.get_by_role("button", name="Check", exact=True).click()
    expect(page.get_by_role("button", name="No, not fixed", exact=True)).to_be_visible()
    page.locator(".fixed-ask").scroll_into_view_if_needed()
    shot(page, "81-track-office-answer", "Citizen checks the office response", "The full reference and mobile reveal status and acknowledgement. Office closure is kept separate from the citizen's assessment.")
    page.get_by_role("button", name="No, not fixed", exact=True).click()
    expect(page.get_by_text("You said it is not fixed: the office has been told", exact=False)).to_be_visible()
    shot(page, "82-track-not-fixed", "Citizen reports the problem remains", "The real tracking endpoint records the citizen's negative confirmation so staff can follow up.")

    go(page, "/admin/campaigns")
    page.get_by_role("button", name="New campaign", exact=True).click()
    page.get_by_label("Name", exact=True).fill("DEMO: Review-only draft")
    page.get_by_label("What the caller should say", exact=True).fill("Synthetic campaign for UI review. Do not call anyone.")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/campaigns")) as response:
        page.get_by_role("button", name="Create campaign, choose people later", exact=True).click()
    assert response.value.ok, response.value.text()
    shot(page, "83-campaign-draft", "Create a campaign draft", "A draft is saved without recipients. Start is not invoked and no telephone calls are placed.")
    browser.close()
print("Notice publish/edit/remove, meeting publication, case handling, citizen feedback and campaign draft passed.")
