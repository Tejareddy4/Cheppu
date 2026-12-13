"""Capture the optional ID gate and skip action through a real local pension conversation."""
import requests
from capture import BASE, go, shot
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.add_init_script("localStorage.setItem('site_lang','en-IN')")
    go(page, "/kiosk")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/session")) as response:
        page.get_by_role("button", name="English", exact=True).click()
    sid = response.value.json()["session_id"]
    def say(text):
        page.locator(".type-toggle").click()
        page.locator("#typed-answer").fill(text)
        with page.expect_response(lambda r: r.request.method == "POST" and "/text" in r.url) as response:
            page.locator(".type-panel button[type=submit]").click()
        return response.value.json()
    data = say("My mother has not received her pension for two months")
    assert data["step"] == "CONFIRM_TYPE", data
    data = say("yes")
    for _ in range(15):
        if data["verification"].get("stage") == "asked":
            break
        data = say("yes" if data["step"] == "CONFIRM_VALUE" else {
            "mobile": "9000000006", "applicant_name": "Demo Ravi", "beneficiary_name": "Demo Lakshmi"
        }.get(data.get("current_field"), "new person"))
    assert data["verification"].get("stage") == "asked", data
    expect(page.get_by_role("dialog", name="Verify your identity")).to_be_visible()
    shot(page, "89-id-gate", "Optional ID check during an application", "A real local pension conversation opens the ID gate after confirming the person's name. Eligibility remains unknown with model providers disabled.")
    page.locator(".verify-later").click()
    expect(page.get_by_role("dialog", name="Verify your identity")).to_have_count(0)
    result = requests.get(f"{BASE}/api/session/{sid}/verify", timeout=30).json()
    assert result["stage"] == "skipped", result
    shot(page, "90-id-later", "Continue without an ID photo", "The real skip endpoint records skipped verification and returns to the conversation. No ID photo or live OCR was used.")
    browser.close()
print("Optional identity gate and local skip flow passed.")
