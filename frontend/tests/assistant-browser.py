"""Assistant UI contract checks. Default: fixtures. --live: disposable flow_review server APIs.
No real microphone, provider delivery or production records are used.
"""
import json
from pathlib import Path
import sys
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

BASE = next((arg for arg in sys.argv[1:] if arg.startswith("http")), "http://127.0.0.1:8765")
LIVE = "--live" in sys.argv
OUT = Path(__file__).resolve().parents[2] / "docs/assistant-review"
if not LIVE:
    OUT /= "fixtures"
OUT.mkdir(parents=True, exist_ok=True)

def service(key, title):
    return {"key": key, "title": title, "about": "Published eligibility information for this service.", "office": "Demo office", "limits": [], "questions": ["Lives in this mandal"], "sources": [{"url": "https://example.gov.in/test", "title": "Demo office source"}], "verified_on": None,
            "form": {"fields": [{"key": "name", "label": "Name", "kind": "name", "question": "Your name?", "example": "", "fixed": True}], "office": "Demo office", "documents": ["Demo proof"], "changed": False}}

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors, sent = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
      localStorage.setItem('site_lang','en-IN'); localStorage.setItem('dictate_lang','en-IN');
      window.spoken=[]; window.denyMic=false;
      Object.defineProperty(window,'speechSynthesis',{value:{cancel(){},getVoices(){return []},speak(u){window.spoken.push({text:u.text,lang:u.lang});setTimeout(()=>u.onend?.(),0)}}});
      window.SpeechRecognition=class {
        start(){window.recognitionLang=this.lang;setTimeout(()=>{if(window.denyMic)this.onerror?.({error:'not-allowed'});else this.onresult?.({results:[[{transcript:window.nextHeard||'income certificate eligibility'}]]});this.onend?.();},0)}
        stop(){this.onend?.()} abort(){this.onend?.()}
      };
    """)
    page.route("**/api/health", lambda r: r.fulfill(json={"speech_listen": False, "speech_speak": False}))
    page.route("https://auth.example.test/**", lambda r: r.fulfill(json={"session": {"token": "review-local"}, "user": {"email": "reviewer@example.test", "emailVerified": True}}))
    page.route("**/api/admin/config", lambda r: r.fulfill(json={"auth_url": "https://auth.example.test/auth"}))
    page.route("**/api/admin/me", lambda r: r.fulfill(json={"email": "reviewer@example.test"}))
    if not LIVE:
        page.route("**/api/admin/services", lambda r: r.fulfill(json={"services": [service("pension_new", "New pension application"), service("income_certificate", "Income certificate")]}))
        def answer(route):
            body = route.request.post_data_json
            key = "pension_new" if "pension" in body["question"].lower() else "income_certificate"
            focus = "documents" if "documents" in body["question"].lower() else "eligibility"
            action = {"id": f"service:{key}:{focus}", "kind": "navigate", "label": "Open this information", "href": f"/admin/services?s={key}#service-{focus}"}
            reply = {"en-IN": "See the published eligibility information.", "te-IN": "ఆదాయ ధృవీకరణ అర్హత వివరాలు చూడండి.", "hi-IN": "आय प्रमाणपत्र की पात्रता देखें।"}.get(body["lang"], "See the service page.")
            route.fulfill(json={"answer": reply, "lang": body["lang"], "actions": [action], "navigation": action["id"] if body["question"].startswith("Show") else None})
        page.route("**/api/admin/assistant/chat", answer)
    page.on("request", lambda request: sent.append(request.post_data_json) if request.url.endswith("/api/admin/assistant/chat") else None)
    def shot(name):
        page.evaluate("document.fonts.ready")
        page.screenshot(path=str(OUT / (name + ".jpg")), type="jpeg", quality=85, animations="disabled")
    def open_chat():
        page.locator(".adm-assistant-launch").click()
        expect(page.locator(".office-assistant")).to_be_visible()
    def send(question):
        page.locator("#office-question").fill(question)
        with page.expect_response(lambda r: r.url.endswith("/api/admin/assistant/chat")) as response:
            page.locator(".office-assistant button[type=submit]").click()
        assert response.value.ok, response.value.text()
        return response.value.json()
    page.goto(BASE + "/admin/services?s=income_certificate")
    expect(page.locator('.svc-detail[data-service-key="income_certificate"]')).to_be_visible()
    open_chat()
    expect(page.locator("#office-question")).to_be_focused()
    shot("01-office-assistant")
    send("What are the income certificate eligibility rules?")
    expect(page.locator(".office-answer")).to_have_count(1)
    send("Which documents do I need?")
    expect(page.locator(".office-answer")).to_have_count(2)
    assert sent[-1]["lang"] == "en-IN" and len(sent[-1]["history"]) == 1
    assert "income_certificate" in sent[-1]["page"]
    shot("02-conversation-actions")
    page.locator(".office-answer").last.locator(".assistant-actions a").first.click()
    expect(page).to_have_url(BASE + "/admin/services?s=income_certificate#service-documents")
    expect(page.locator("#service-documents")).to_have_class("adm-stack assistant-focus")
    expect(page.locator("#service-documents")).to_be_focused()
    shot("03-documents-highlight")

    # Navigation must not discard an unsaved service edit, including automatic redirects.
    docs = page.get_by_label("Documents to bring, one per line")
    original = docs.input_value()
    docs.fill(original + "\nDEMO unsaved edit")
    open_chat()
    send("Show pension eligibility")
    expect(page.get_by_role("dialog", name="Not saved yet")).to_be_visible()
    shot("04-unsaved-protection")
    page.get_by_role("dialog", name="Not saved yet").get_by_role("button", name="Cancel", exact=True).click()
    assert "income_certificate" in page.url
    expect(docs).to_have_value(original + "\nDEMO unsaved edit")
    docs.fill(original)
    open_chat()
    send("Show pension eligibility")
    expect(page).to_have_url(BASE + "/admin/services?s=pension_new#service-eligibility")
    expect(page.locator('#service-eligibility')).to_have_class("adm-stack assistant-focus")
    expect(page.locator('#service-eligibility')).to_be_focused()
    shot("05-eligibility-highlight")

    # Reopening the exact URL still restores the target after the staff member changes tabs.
    page.get_by_role("button", name="Office and documents", exact=True).click()
    open_chat()
    send("Show pension eligibility")
    expect(page.locator('#service-eligibility')).to_be_focused()

    open_chat()
    selector = page.locator(".office-assistant-settings select")
    selector.select_option("te-IN")
    data = send("ఆదాయ ధృవీకరణ అర్హత")
    assert data["lang"] == "te-IN" and sent[-1]["lang"] == "te-IN"
    expect(page.locator(".office-assistant-head h2")).to_contain_text("కార్యాలయ")
    expect(page.locator(".office-answer").last).to_contain_text("ఆదాయ")
    page.locator(".office-answer").last.locator(".vo").click()
    page.wait_for_function("window.spoken.some(s=>s.lang==='te-IN')")
    shot("06-telugu-voice-reply")
    selector.select_option("hi-IN")
    page.evaluate("window.nextHeard='आय प्रमाणपत्र की पात्रता'")
    page.locator(".office-assistant .mic").click()
    expect(page.locator("#office-question")).to_have_value("आय प्रमाणपत्र की पात्रता")
    assert page.evaluate("window.recognitionLang") == "hi-IN"
    send("आय प्रमाणपत्र की पात्रता")
    expect(page.locator(".office-answer").last).to_contain_text("आय")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.querySelector('.office-assistant').scrollWidth <= innerWidth")
    page.locator(".office-answer").last.scroll_into_view_if_needed()
    shot("07-hindi-mobile-voice")
    page.evaluate("window.denyMic=true")
    page.locator(".office-assistant .mic").click()
    expect(page.locator(".office-assistant [role=alert]")).to_be_visible()
    expect(page.locator("#office-question")).to_be_enabled()
    shot("08-microphone-recovery")
    for code in ["en-IN", "te-IN", "hi-IN", "ta-IN", "kn-IN", "ml-IN", "mr-IN", "gu-IN", "bn-IN", "od-IN", "pa-IN"]:
        selector.select_option(code)
        assert page.evaluate("document.querySelector('.office-assistant').scrollWidth <= innerWidth"), code
    selector.select_option("en-IN")
    page.route("**/api/admin/assistant/chat", lambda r: r.fulfill(status=502, json={"detail": "Temporary outage"}))
    page.locator("#office-question").fill("Keep my question")
    page.locator(".office-assistant button[type=submit]").click()
    expect(page.locator(".office-assistant [role=alert]")).to_be_visible()
    expect(page.locator("#office-question")).to_have_value("Keep my question")
    pending = []
    page.route("**/api/admin/assistant/chat", lambda route: pending.append(route))
    page.locator("#office-question").fill("Delayed navigation")
    page.locator(".office-assistant button[type=submit]").click()
    for _ in range(30):
        if pending:
            break
        page.wait_for_timeout(100)
    assert pending
    before = page.url
    page.keyboard.press("Escape")
    expect(page.locator(".office-assistant")).not_to_be_visible()
    pending[0].fulfill(json={"answer": "LATE ANSWER", "actions": [{"kind": "navigate", "id": "page:forms", "label": "Open", "href": "/admin/forms"}], "navigation": "page:forms"})
    open_chat()
    expect(page.get_by_text("LATE ANSWER", exact=True)).to_have_count(0)
    assert page.url == before
    page.keyboard.press("Escape")

    # The public client uses the public API and gets only public destinations.
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
      localStorage.setItem('site_lang','en-IN');
      const closeDialog = HTMLDialogElement.prototype.close;
      HTMLDialogElement.prototype.close = function(...args) {
        if (this.open) setTimeout(() => closeDialog.apply(this, args), 80);
        else closeDialog.apply(this, args);
      };
    """)
    page.goto(BASE + "/services/income_certificate")
    def citizen(question):
        page.get_by_role("button", name="Chat or speak", exact=True).click()
        page.locator("#citizen-question").fill(question)
        with page.expect_response(lambda r: r.url.endswith("/api/ask")) as response:
            page.get_by_role("button", name="Send", exact=True).click()
        assert response.value.ok, response.value.text()
        assert all(not a["href"].startswith("/admin") for a in response.value.json()["actions"])
    citizen("Show income certificate documents")
    expect(page).to_have_url(BASE + "/services/income_certificate#service-documents")
    expect(page.locator("#service-documents")).to_have_class("assistant-focus")
    expect(page.locator("#service-documents")).to_be_focused()
    shot("09-citizen-documents")
    citizen("Open its sources")
    expect(page).to_have_url(BASE + "/services/income_certificate#service-sources")
    expect(page.locator("#service-sources")).to_have_class("assistant-focus")
    shot("10-citizen-sources")
    citizen("Show income tax eligibility")
    expect(page.locator(".citizen-chat")).to_be_visible()
    expect(page.locator(".chat-answer").last).to_contain_text("different")
    shot("11-income-tax-clarification")
    assert page.request.post(BASE + "/api/admin/assistant/chat", data={"question": "Show requests"}).status in (401, 403, 503)
    assert not errors, errors
    browser.close()
print(json.dumps({"result": "pass", "mode": "local API + synthetic speech" if LIVE else "admin API and speech fixtures; real public API", "checks": "history, language, voice transcript/playback, actions, highlight, unsaved guard, same-page navigation, mobile, 11 locales, denial, error draft, cancellation, public navigation, tax clarification, staff auth, Escape", "screenshots": str(OUT)}))
