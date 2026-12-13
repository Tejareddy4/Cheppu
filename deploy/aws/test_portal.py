"""Public portal success and recovery checks, with synthetic API responses only."""
import json
import sys
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(args=["--no-sandbox"])
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.add_init_script("localStorage.setItem('site_lang', 'en-IN')")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    state = {"failed": True, "empty": False}
    meeting = {"id": "meeting-demo", "name": "Village water review", "date": "2099-01-12", "time": "10:30",
               "description": "Discuss maintenance requests.", "agenda": [{"name": "Water supply", "description": "Review pending repairs"}]}
    form = {"id": "demo-form", "title": "Demo application", "office": "Demo office", "documents": [], "service": "",
            "fields": [{"key": "name", "label_en": "Your name", "kind": "text", "example": ""}]}

    def api(route):
        path = route.request.url.split("/api/", 1)[1].split("?", 1)[0]
        if state["failed"]:
            route.fulfill(status=503, content_type="application/json", body='{"detail":"Temporarily unavailable"}')
            return
        if path == "meetings":
            body = {"upcoming": [] if state["empty"] else [meeting], "past": []}
        elif path == "notices":
            body = {"notices": [{"id": "demo-notice", "kind": "notification", "date": "2026-12-12",
                                  "title": "Water review notice", "body": "Bring your questions to the meeting.", "source_url": ""}]}
        elif path == "forms":
            body = {"forms": [form]}
        elif path == "forms/prepare":
            body = {"form": form, "labels": {"name": "Your name"}}
        else:
            body = {"services": []}
        route.fulfill(content_type="application/json", body=json.dumps(body))

    page.route("**/api/**", api)
    base = sys.argv[1].rstrip("/")
    page.goto(base + "/meetings")
    expect(page.get_by_role("alert")).to_contain_text("could not be loaded")
    expect(page.get_by_text("No upcoming meeting is listed")).to_have_count(0)
    state["failed"] = False
    page.get_by_role("button", name="Try again").click()
    expect(page.get_by_role("heading", name=meeting["name"])).to_be_visible()
    invitation = page.get_by_role("link", name="Share on WhatsApp").get_attribute("href")
    invitation = parse_qs(urlparse(invitation).query)["text"][0]
    assert "*Cheppu · Meeting invitation*" in invitation and "IST" in invitation
    assert "Water supply" in invitation and "/meetings#meeting-demo" in invitation
    page.get_by_text("What will be discussed", exact=True).click()
    expect(page.get_by_text("Review pending repairs", exact=False)).to_be_visible()
    expect(page.locator('.meeting-hero img, .meeting-prepare img')).to_have_count(2)
    page.wait_for_function("Array.from(document.querySelectorAll('.meeting-hero img, .meeting-prepare img')).every(i => i.complete && i.naturalWidth > 0)")
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Overflow at {width}px"
    page.get_by_role("combobox", name="Language", exact=True).select_option("te-IN")
    expect(page.get_by_role("heading", name="రాబోయే సమావేశాలు")).to_be_visible()
    page.get_by_role("combobox", name="భాష", exact=True).select_option("en-IN")
    state["empty"] = True
    page.reload()
    expect(page.get_by_text("No upcoming meeting is listed")).to_be_visible()
    expect(page.get_by_role("link", name="View notices", exact=True)).to_be_visible()

    for path, ready in (("/notices", "Water review notice"), ("/forms", "Demo application"), ("/forms/demo-form", "Demo application")):
        state["failed"] = True
        page.goto(base + path)
        expect(page.get_by_role("alert")).to_contain_text("could not be loaded")
        state["failed"] = False
        page.get_by_role("button", name="Try again").click()
        expect(page.get_by_text(ready, exact=True).first).to_be_visible()
    state["failed"] = True
    page.goto(base + "/")
    expect(page.get_by_role("alert").filter(has_text="Meeting details")).to_be_visible()
    expect(page.get_by_role("alert").filter(has_text="Notices could not")).to_be_visible()
    assert not errors, errors
    browser.close()
print("Portal images, agenda, mobile layout, Telugu, empty states and recovery checks passed.")
