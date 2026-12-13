"""Capture the signed-out staff entry and check the real local API rejects anonymous access."""
from capture import BASE, go, shot
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.route("https://auth.example.test/**", lambda route: route.fulfill(json={"session": None, "user": None}))
    go(page, "/admin")
    expect(page.locator('input[type="email"]')).to_be_visible()
    response = page.request.get(BASE + "/api/admin/me")
    assert response.status == 401, response.status
    shot(page, "91-staff-sign-in", "Staff sign-in entry", "The local API rejects anonymous staff requests with HTTP 401. The signed-out auth response is simulated; real Neon sign-in and sign-out need staging validation.",
         mode="Local protected API; simulated signed-out authentication response")
    browser.close()
print("Signed-out screen and anonymous staff rejection passed.")
