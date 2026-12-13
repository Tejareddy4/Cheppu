"""Run against an isolated local preview: python frontend/tests/portal-browser.py [base_url]."""
import json
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5742"
OUT = Path(__file__).resolve().parents[2] / "docs" / "portal-review"
OUT.mkdir(parents=True, exist_ok=True)


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""if (!localStorage.getItem('site_lang')) localStorage.setItem('site_lang', 'en-IN');
    window.SpeechRecognition = class {
      start() { setTimeout(() => { this.onerror({error: 'not-allowed'}); this.onend(); }, 0); }
      abort() {} stop() {}
    };""")
    page.goto(BASE)
    page.evaluate("document.fonts.ready")
    expect(page.get_by_role("heading", name="A helping hand for your office work.")).to_be_visible()
    expect(page.locator(".bill li").first).to_be_visible()
    for image in page.locator("main img").all():
        image.scroll_into_view_if_needed()
        expect(image).to_be_visible()
        page.wait_for_function("[...document.querySelectorAll('main img')].filter(i => i.loading !== 'lazy' || i.getBoundingClientRect().top < innerHeight).every(i => i.complete && i.naturalWidth > 0)")
    page.evaluate("window.scrollTo(0, 0)")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=str(OUT / "home-desktop.png"), full_page=True)

    page.locator(".chat-launch").click()
    expect(page.locator("#citizen-question")).to_be_focused()
    page.keyboard.press("Tab")
    assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle !== 'none'")
    for _ in range(22):
        page.keyboard.press("Tab")
        # Native dialogs permit browser-chrome focus, but never background page controls.
        assert page.evaluate("document.activeElement === document.body || !!document.activeElement.closest('dialog')")
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).not_to_be_visible()
    expect(page.locator(".chat-launch")).to_be_focused()

    page.locator(".chat-launch").click()
    page.get_by_role("button", name="Speak your question", exact=True).click()
    expect(page.get_by_text("The microphone is blocked.", exact=False)).to_be_visible()
    expect(page.locator("#citizen-question")).to_be_enabled()
    sent = []

    def answer(route):
        sent.append(route.request.post_data_json)
        route.fulfill(json={"answer": "Bring your reference to the village office. The office will confirm the details."})

    page.route("**/api/ask", answer)
    page.locator("#citizen-question").fill("How do I check my request?")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.locator(".chat-answer")).to_have_count(1)
    page.locator("#citizen-question").fill("What should I bring?")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.locator(".chat-answer")).to_have_count(2)
    assert sent[1]["history"][0]["question"] == "How do I check my request?"
    page.get_by_label("Slower speech", exact=True).check()
    page.screenshot(path=str(OUT / "chat-desktop.png"))
    page.unroute("**/api/ask", answer)
    page.route("**/api/ask", lambda route: route.fulfill(status=503, json={"detail": "Unavailable"}))
    page.locator("#citizen-question").fill("Keep this question")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.locator("dialog [role=alert]")).to_be_visible()
    expect(page.locator("#citizen-question")).to_have_value("Keep this question")
    page.screenshot(path=str(OUT / "chat-error.png"))
    page.unroute("**/api/ask")
    waiting = []
    page.route("**/api/ask", lambda route: waiting.append(route))
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.get_by_text("Checking the office information…")).to_be_visible()
    page.get_by_role("button", name="Clear chat", exact=True).click()
    for route in waiting:
        route.fulfill(json={"answer": "A cancelled reply must never appear."})
    expect(page.locator(".chat-answer")).to_have_count(0)
    page.unroute("**/api/ask")
    page.get_by_role("button", name="Close chat", exact=True).click()

    page.set_viewport_size({"width": 390, "height": 844})
    page.screenshot(path=str(OUT / "home-mobile.png"), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="Menu", exact=True).click()
    page.locator("#site-nav").get_by_role("link", name="How it works", exact=True).click()
    expect(page.get_by_role("heading", name="A little help, at every step")).to_be_visible()
    expect(page.locator("main")).to_be_focused()
    page.get_by_text("Can I type instead of speaking?", exact=True).click()
    expect(page.get_by_text("Yes. Use the chat box", exact=False)).to_be_visible()
    page.screenshot(path=str(OUT / "guide-mobile.png"), full_page=True)
    page.locator(".chat-launch").click()
    assert page.evaluate("document.querySelector('dialog').scrollWidth <= innerWidth")
    page.screenshot(path=str(OUT / "chat-mobile.png"))
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Larger text", exact=True).click()
    page.get_by_role("button", name="Contrast", exact=True).click()
    page.locator(".topbar .lang").select_option('te-IN')
    assert page.evaluate("document.documentElement.lang === 'te'")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert "???" not in page.locator("main").inner_text()
    page.screenshot(path=str(OUT / "guide-telugu-contrast.png"), full_page=True)
    page.goto(BASE)
    assert "???" not in page.locator("main").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator(".chat-launch").click()
    page.screenshot(path=str(OUT / "chat-telugu-large.png"))
    page.keyboard.press("Escape")
    page.locator(".topbar .lang").select_option('en-IN')
    page.get_by_role("button", name="Normal text", exact=True).click()
    page.get_by_role("button", name="Contrast", exact=True).click()

    held = []
    page.route("**/api/services?*", lambda route: held.append(route))
    page.reload()
    expect(page.get_by_text("Loading services…", exact=True)).to_be_visible()
    page.screenshot(path=str(OUT / "services-loading.png"), full_page=True)
    for route in held:
        route.fulfill(json={"services": []})
    expect(page.get_by_text("No services are listed yet.", exact=False)).to_be_visible()
    page.screenshot(path=str(OUT / "services-empty.png"), full_page=True)
    page.unroute("**/api/services?*")
    page.route("**/api/notices", lambda route: route.fulfill(status=503, json={"detail": "Unavailable"}))
    page.reload()
    expect(page.get_by_text("Notices could not be loaded.", exact=False)).to_be_visible()
    expect(page.locator(".bill li").first).to_be_visible()
    page.screenshot(path=str(OUT / "partial-data.png"), full_page=True)
    page.unroute("**/api/notices")
    page.route("**/api/health", lambda route: route.fulfill(json={"speech_listen": True}))
    page.reload()
    page.evaluate("""() => {
      window.stoppedTracks = 0;
      navigator.mediaDevices.getUserMedia = () => new Promise(resolve => {
        window.allowMicrophone = () => resolve({getTracks: () => [{stop: () => window.stoppedTracks++}]});
      });
    }""")
    page.locator(".chat-launch").click()
    page.get_by_role("button", name="Speak your question", exact=True).click()
    page.wait_for_function("typeof window.allowMicrophone === 'function'")
    page.get_by_role("button", name="Close chat", exact=True).click()
    page.evaluate("window.allowMicrophone()")
    page.wait_for_function("window.stoppedTracks === 1")
    expect(page.locator("dialog")).not_to_be_visible()
    assert not errors, errors
    browser.close()

print(json.dumps({"result": "pass", "viewports": ["1440x900", "390x844"], "artifacts": str(OUT),
                  "checks": "navigation, images, keyboard focus, dialog escape, typed chat/history, cancellation, microphone denial, late microphone permission after close, loading, empty, error, partial, Telugu, large text, contrast, reduced motion"}))
