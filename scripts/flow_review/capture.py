"""Capture real local UI flows. Requires serve.py; all data stays in its disposable SQLite database."""
import json
from pathlib import Path
import sys
import traceback

sys.stdout.reconfigure(encoding="utf-8")

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/user-flows"
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "screenshots").mkdir(exist_ok=True)
BASE = "http://127.0.0.1:8765"
MODE = "Real local frontend + API; synthetic data; external services disabled"
manifest = json.loads((OUT / "manifest.json").read_text(encoding="utf-8")) if (OUT / "manifest.json").exists() else {}


def shot(page, key, title, detail, mode=MODE):
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(250)
    path = OUT / "screenshots" / f"{key}.jpg"
    page.screenshot(path=str(path), type="jpeg", quality=82, animations="disabled")
    if (OUT / "manifest.json").exists():
        manifest.update(json.loads((OUT / "manifest.json").read_text(encoding="utf-8")))
    manifest[key] = {"id": key, "title": title, "detail": detail, "mode": mode, "url": page.url.replace(BASE, ""),
                     "viewport": page.viewport_size, "image": "screenshots/" + path.name}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Captured", key, title, flush=True)


def go(page, path):
    page.goto(BASE + path)
    page.wait_for_load_state("networkidle")


def authenticate(page):
    page.route("https://auth.example.test/**", lambda route: route.fulfill(content_type="application/json", body=json.dumps({
        "session": {"token": "review-local", "id": "review"}, "user": {"id": "review", "email": "reviewer@example.test", "emailVerified": True}})))


def public(page):
    go(page, "/")
    expect(page.locator(".chat-tip")).to_be_visible()
    shot(page, "01-welcome", "First visit: where to start", "The site opens in English. The corner guide points to the chat; the language list is at the top.")
    page.locator(".chat-tip-close").click()
    for key, path, title in [("02", "/", "Citizen home"), ("03", "/guide", "How it works"), ("04", "/services", "Service catalogue"),
                             ("05", "/services/pension_new", "Service details and evidence"), ("06", "/meetings", "Meetings and agenda"),
                             ("07", "/notices", "Notices and orders"), ("08", "/forms", "Published forms"), ("09", "/contact", "Call and support")]:
        go(page, path)
        expect(page.locator("h1")).to_be_visible()
        shot(page, key + "-page", title, "Page loaded through the real local API. DEMO content is synthetic; built-in service rules still require office review.")
    page.locator("#callback").scroll_into_view_if_needed()
    for selector, value in [("#callback-name", "Demo Citizen"), ("#callback-mobile", "9000000003"), ("#callback-issue", "DEMO: I need help tracking my water request")]:
        page.locator(selector).fill(value)
    page.locator(".callback-consent input").check()
    shot(page, "10-callback-ready", "Request a callback", "Enter a number, describe the issue and give consent. The form does not promise a callback time.")
    page.get_by_role("button", name="Request a call", exact=True).click()
    expect(page.get_by_role("heading", name="Your call request is received")).to_be_visible()
    shot(page, "11-callback-receipt", "Callback request received", "A CB reference is returned and a real record is saved in the local staff queue. No phone call is placed.")
    go(page, "/services/pension_new")
    page.get_by_role("button", name="Start the check", exact=True).click()
    expect(page.get_by_role("button", name="Old age", exact=True)).to_be_visible()
    page.locator(".check").scroll_into_view_if_needed()
    shot(page, "12-eligibility", "Eligibility: choose the pension type", "The type determines which age and supporting rules apply. Not sure keeps uncertainty for the office.")
    page.get_by_role("button", name="Old age", exact=True).click()
    page.locator(".check textarea, .check input:not([type=checkbox])").first.fill("30")
    page.locator(".check").get_by_role("button", name="Next", exact=True).click()
    expect(page.get_by_role("heading", name="You may not be eligible")).to_be_visible()
    shot(page, "13-not-eligible", "Eligibility: negative result and alternatives", "A low age for the selected pension type is explained. The citizen can check again or apply anyway; the office makes the decision.")
    page.get_by_role("button", name="Delete saved check", exact=True).click()
    expect(page.get_by_role("button", name="Start the check", exact=True)).to_be_visible()
    go(page, "/")
    page.get_by_role("button", name="Ask Cheppu", exact=True).click()
    page.get_by_label("Your question", exact=True).fill("Which documents are needed for an income certificate?")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.locator(".chat-answer")).to_have_count(1)
    shot(page, "14-chat-answer", "Citizen chat: published-record answer", "With model services disabled, the real fallback uses configured service records. The recording disclosure and deletion action are visible.")
    page.get_by_label("Your question", exact=True).fill("Who won the cricket match?")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.locator(".chat-answer")).to_have_count(2)
    shot(page, "15-chat-unknown", "Citizen chat: unsupported question", "The knowledge flow declines a question it cannot support. It does not turn the conversation into new knowledge automatically.")
    page.get_by_role("button", name="Delete saved chat", exact=True).click()
    expect(page.locator(".chat-answer")).to_have_count(0)
    shot(page, "16-chat-delete", "Delete the saved conversation", "The visible chat clears after the real deletion endpoint succeeds.")
    go(page, "/missing-walkthrough-page")
    shot(page, "17-not-found", "Unknown route recovery", "The citizen receives a usable not-found page with navigation back to the site.")
    page.set_viewport_size({"width": 390, "height": 844})
    go(page, "/")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Home mobile overflow"
    shot(page, "18-mobile-home", "Mobile citizen home", "390 px viewport. No horizontal overflow was observed.")
    page.get_by_role("combobox", name="Language", exact=True).select_option("te-IN")
    shot(page, "19-mobile-telugu", "Mobile Telugu interface", "The language selector changes the public interface. Speech recognition quality is not established by this screenshot.")


def kiosk(page):
    page.add_init_script("localStorage.setItem('site_lang','en-IN'); localStorage.removeItem('cheppu_session_id')")
    go(page, "/kiosk")
    shot(page, "20-kiosk-language", "Guided application: language", "The kiosk opens with eleven language choices and a route back home.")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/session")) as res:
        page.get_by_role("button", name="English", exact=True).click()
    current = res.value.json()
    def say(text):
        page.locator(".type-toggle").click()
        page.locator("#typed-answer").fill(text)
        with page.expect_response(lambda r: r.request.method == "POST" and "/text" in r.url) as response:
            page.locator(".type-panel button[type=submit]").click()
        data = response.value.json()
        page.wait_for_timeout(300)
        return data
    current = say("Water pipe is leaking near the school")
    shot(page, "21-kiosk-confirm", "Confirm the requested service", "The citizen's problem is classified and read back before collecting personal details.")
    current = say("yes")
    values = {"mobile": "9000000002", "applicant_name": "Demo Ravi", "beneficiary_name": "Demo Ravi", "village": "Ramapuram, Shankarpally, Rangareddy",
              "mandal": "Shankarpally", "district": "Rangareddy", "description": "Water pipe is leaking near the school", "location_detail": "Near the school", "since_when": "Two days"}
    captured = set()
    for _ in range(30):
        step = current["step"]
        if step == "SUMMARY":
            break
        if step not in captured:
            shot(page, "22-kiosk-" + step.lower(), "Guided application: " + step.lower().replace("_", " "), "Real workflow response. Typed answers exercise the same application state transitions without a physical microphone.")
            captured.add(step)
        text = "yes" if step == "CONFIRM_VALUE" else "new person" if step == "MEMBER" else values.get(current.get("current_field"), "Near the school")
        current = say(text)
    assert current["step"] == "SUMMARY", current
    shot(page, "23-kiosk-summary", "Review collected details", "The summary offers individual corrections before the letter is generated. Complaint flows do not require an ID-photo check.")
    current = say("yes")
    assert current["step"] == "REVIEW", current
    shot(page, "24-kiosk-letter-review", "Review the draft letter", "The local mock drafting path creates a letter for review. This validates workflow, not live model writing quality.")
    current = say("no")
    assert current["step"] == "DONE", current
    expect(page.get_by_role("link", name="Open letter PDF")).to_be_visible()
    shot(page, "25-kiosk-done", "Letter ready and next actions", "The completed application offers PDF, checklist and deletion controls. A locally generated application is not proof of government acceptance.")
    link = page.get_by_role("link", name="Open letter PDF").get_attribute("href")
    pdf = page.request.get(BASE + link if link.startswith("/") else link)
    assert pdf.ok and pdf.body().startswith(b"%PDF"), "Letter PDF download failed"
    (OUT / "demo-letter.pdf").write_bytes(pdf.body())
    (OUT / "kiosk-result.json").write_text(json.dumps({"session_id": current["session_id"], "step": current["step"], "pdf_bytes": len(pdf.body())}, indent=2))


def admin(page):
    page.add_init_script("localStorage.setItem('site_lang','en-IN')")
    authenticate(page)
    pages = [("overview", "Overview"), ("desk", "Front desk"), ("submissions", "Grievances"), ("citizens", "Citizens"),
             ("services", "Services"), ("forms", "Forms"), ("notices", "Notices and orders"), ("meetings", "Meetings"),
             ("knowledge", "Knowledge base"), ("whatsapp", "WhatsApp"), ("calls", "Calls"), ("quality", "Conversation quality"),
             ("campaigns", "Campaigns"), ("ai", "AI models"), ("settings", "Settings")]
    for i, (path, title) in enumerate(pages):
        go(page, "/admin/" + path)
        expect(page.locator(".adm-side")).to_be_visible()
        shot(page, f"{30+i:02d}-admin-{path}", "Staff: " + title, "Real local API with a local-only test identity. Empty or unavailable provider states are intentional; this is not live Neon sign-in.")
    page.set_viewport_size({"width": 390, "height": 844})
    go(page, "/admin/quality")
    shot(page, "45-admin-mobile", "Staff review on mobile", "The staff quality page at a narrow viewport. Detailed review and evaluation flows are captured separately.")


if __name__ == "__main__":
    selected = sys.argv[1: ] or ["public", "kiosk", "admin"]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        failures = []
        for group in selected:
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="en-US")
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                globals()[group](page)
                assert not errors, errors
                manifest.pop("failure-" + group, None)
                (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception as exc:
                shot(page, "failure-" + group, "Needs attention: " + group, str(exc)[:1500])
                print(page.locator("body").inner_text()[:2500], flush=True)
                traceback.print_exc()
                failures.append(group)
            finally:
                page.close()
        browser.close()
    raise SystemExit(bool(failures))
