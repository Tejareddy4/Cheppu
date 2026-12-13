"""Hands-free assistant turns against local APIs; synthetic speech, no microphone/provider calls."""
import json
import os
from pathlib import Path
import sys
from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
OUT = Path(os.environ.get('CHEPPU_REVIEW_OUTPUT', Path(__file__).resolve().parents[2] / "docs/live-conversation"))
OUT.mkdir(parents=True, exist_ok=True)
SCRIPT = """localStorage.setItem('site_lang','en-IN'); localStorage.setItem('dictate_lang','en-IN');
window.listens=0; window.spoken=[]; window.playing=false; window.echo=false;
window.SpeechRecognition=class {
  start(){if(window.playing)window.echo=true; window.listens++;window.rec=this;}
  abort(){if(window.rec===this)window.rec=null;this.onend?.();} stop(){this.abort();}
};
window.hear=(text)=>{const r=window.rec;window.rec=null;r.onresult({results:[[{transcript:text}]]});r.onend();};
window.finishSpeech=()=>{window.playing=false;window.utterance?.onend();};
Object.defineProperty(window,'speechSynthesis',{value:{getVoices(){return[]},cancel(){window.playing=false},speak(u){window.playing=true;window.utterance=u;window.spoken.push({text:u.text,lang:u.lang});}}});
"""

with sync_playwright() as p:
    browser = p.chromium.launch()
    for role in ["citizen", "admin"]:
        page = browser.new_page(viewport={"width": 1440, "height": 1050})
        errors, sent = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.add_init_script(SCRIPT)
        page.route('**/api/health', lambda r: r.fulfill(json={'speech_listen': False, 'speech_speak': False}))
        endpoint = '/api/ask' if role == 'citizen' else '/api/admin/assistant/chat'
        page.on('request', lambda r: sent.append(r.post_data_json) if r.url.endswith(endpoint) else None)
        if role == 'admin':
            page.route('https://auth.example.test/**', lambda r: r.fulfill(json={'session': {'token': 'review-local'}, 'user': {'email': 'reviewer@example.test', 'emailVerified': True}}))
            page.route('**/api/admin/config', lambda r: r.fulfill(json={'auth_url': 'https://auth.example.test/auth'}))
            page.route('**/api/admin/me', lambda r: r.fulfill(json={'email': 'reviewer@example.test'}))
            # CI uses a packaged mock API; return a deterministic staff answer and retain actual request history assertions.
            page.route('**' + endpoint, lambda r: r.fulfill(json={'answer': 'Published service information.', 'lang': r.request.post_data_json['lang'], 'actions': [], 'navigation': None}))
        page.goto(BASE + ('/admin/services?s=income_certificate' if role == 'admin' else '/services/income_certificate'))
        if role == 'admin':
            page.locator('.adm-assistant-launch').click()
            page.get_by_role('button', name='Live conversation', exact=True).click()
        else:
            page.locator('.live-launch').click()
        page.wait_for_function('window.listens===1')
        page.evaluate("window.hear('Income certificate eligibility')")
        page.wait_for_function('window.spoken.length===1')
        assert page.evaluate('window.listens') == 1
        expect(page.get_by_role('button', name='Send', exact=True)).not_to_be_visible()
        page.screenshot(path=str(OUT / f'{role}-speaking.jpg'), type='jpeg', quality=85)
        page.set_viewport_size({'width': 390, 'height': 844})
        expect(page.get_by_role('button', name='Stop conversation', exact=True)).to_be_in_viewport()
        assert page.evaluate("document.querySelector('dialog[open]').scrollWidth <= innerWidth")
        page.screenshot(path=str(OUT / f'{role}-mobile.jpg'), type='jpeg', quality=85)
        page.set_viewport_size({'width': 1440, 'height': 1050})
        page.evaluate('window.finishSpeech()')
        page.wait_for_function('window.listens===2')
        page.evaluate("window.hear('Which documents do I need?')")
        page.wait_for_function('window.spoken.length===2')
        assert len(sent) == 2 and sent[1]['history'][0]['question'] == 'Income certificate eligibility'
        if role == 'citizen': assert sent[1]['input_mode'] == 'voice'
        # Speak now interrupts the reply and immediately begins a new listen.
        page.get_by_role('button', name='Speak now', exact=True).click()
        page.wait_for_function('window.listens===3')
        assert not page.evaluate('window.playing')
        # Stop while the API is pending: its late response cannot speak or reopen listening.
        pending = []
        page.route('**' + endpoint, lambda r: pending.append(r))
        page.evaluate("window.hear('Another question')")
        for _ in range(40):
            if pending: break
            page.wait_for_timeout(50)
        assert pending
        page.get_by_role('button', name='Stop conversation', exact=True).click()
        pending[0].fulfill(json={'answer': 'LATE VOICE ANSWER', 'actions': [], 'navigation': None})
        expect(page.locator('.live-toggle')).to_have_attribute('aria-pressed', 'false')
        expect(page.locator('#citizen-question' if role == 'citizen' else '#office-question')).to_have_value('Another question')
        page.wait_for_timeout(100)
        assert page.evaluate('window.spoken.length') == 2 and page.evaluate('window.listens') == 3
        assert not page.evaluate('window.echo')
        # Closing while listening releases the active recognition and keeps manual chat available.
        page.locator('.live-toggle').click()
        page.wait_for_function('window.listens===4')
        page.keyboard.press('Escape')
        page.wait_for_function('window.rec===null')
        if role == 'admin':
            page.locator('.adm-assistant-launch').click()
            page.locator('.office-assistant-settings select').select_option('te-IN')
            page.locator('.live-toggle').click()
            page.wait_for_function("window.rec?.lang==='te-IN'")
            page.evaluate("window.rec.onerror({error:'not-allowed'});window.rec.onend()")
            expect(page.locator('.live-toggle')).to_have_attribute('aria-pressed', 'false')
            expect(page.locator('.office-assistant [role=alert]')).to_be_visible()
            page.locator('.live-toggle').click()
            page.wait_for_function("window.rec?.lang==='te-IN'")
            page.locator('.office-assistant-settings select').select_option('hi-IN')
            page.wait_for_function('window.rec===null')
            expect(page.locator('.live-toggle')).to_have_attribute('aria-pressed', 'false')
        assert not errors, errors
        page.close()
    browser.close()
print(json.dumps({'result': 'pass', 'checks': 'two hands-free turns, context, voice input mode, echo prevention, interruption, pending API cancellation, close cleanup, citizen and staff isolation', 'screenshots': str(OUT)}))
