"""Language selection against the isolated preview; no real citizen data or microphone."""
import json
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5742'
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'docs/portal-review'
OUT.mkdir(parents=True, exist_ok=True)
COPY = json.loads((ROOT / 'frontend/src/siteTranslations.json').read_text(encoding='utf-8'))

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 1440, 'height': 900}, locale='en-IN')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(BASE)
    picker = page.locator('.language-welcome')
    expect(picker).to_be_visible()
    expect(picker.locator('[data-language]')).to_have_count(11)
    expect(picker.locator('[data-language="en-IN"]')).to_be_focused()
    assert page.evaluate("localStorage.getItem('site_lang') === null")
    for _ in range(15):
        page.keyboard.press('Tab')
        assert page.evaluate("document.activeElement === document.body || !!document.activeElement.closest('.language-welcome')")
    page.screenshot(path=str(OUT / 'language-desktop.png'))
    page.keyboard.press('Escape')
    expect(picker).to_have_count(0)
    expect(page.locator('.topbar select')).to_be_focused()
    assert page.evaluate("localStorage.getItem('site_lang') === null")
    page.reload()
    expect(picker).to_be_visible()
    picker.locator('[data-language="hi-IN"]').click()
    expect(picker).to_have_count(0)
    expect(page.locator('html')).to_have_attribute('lang', 'hi')
    expect(page.locator('.topbar select')).to_have_value('hi-IN')
    page.reload()
    expect(picker).to_have_count(0)
    expect(page.locator('.topbar select')).to_have_value('hi-IN')
    sent = []
    page.route('**/api/ask', lambda route: (sent.append(route.request.post_data_json), route.fulfill(json={'answer': 'Test response'})))
    for code in COPY:
        page.locator('.topbar select').select_option(code)
        expect(page.locator('html')).to_have_attribute('lang', 'or' if code == 'od-IN' else code[:2])
        expect(page.locator('.site-nav a').first).to_have_text(COPY[code]['Home'])
        page.locator('.chat-launch').click()
        expect(page.locator('#chat-title')).to_have_text(COPY[code]['Ask Cheppu'])
        page.locator('#citizen-question').fill('Test question')
        page.locator('.chat-compose button[type="submit"], .chat-compose button:not([type])').click()
        expect(page.locator('.chat-answer')).to_have_count(1)
        assert sent[-1]['lang'] == code
        assert sent[-1]['history'] == []
        page.keyboard.press('Escape')
        for width in [390, 320]:
            page.set_viewport_size({'width': width, 'height': 844})
            page.evaluate('document.fonts.ready')
            if not page.evaluate('document.documentElement.scrollWidth <= innerWidth'):
                page.screenshot(path=str(OUT / 'language-overflow.png'), full_page=True)
                print(page.evaluate("Array.from(document.querySelectorAll('body *')).filter(e=>e.getBoundingClientRect().right>innerWidth+1).map(e=>({tag:e.tagName,cls:e.className,width:e.getBoundingClientRect().width}))"))
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (code, width)
            page.evaluate("document.documentElement.dataset.size = '3'")
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (code, width, 'large text')
            page.evaluate("document.documentElement.dataset.size = '2'")
        if code in ['ta-IN', 'ml-IN']:
            page.screenshot(path=str(OUT / f'language-{code}-mobile.png'), full_page=True)
    # Switching languages preserves entered answers and discards a delayed old-language form.
    held = []
    def form_response(code):
        return {'form': {'title': 'Example form', 'office': '', 'documents': [], 'service': '',
                         'fields': [{'key': 'name', 'label_en': 'Name', 'kind': 'text', 'example': ''}]},
                'labels': {'name': 'Name ' + code}}
    def prepare(route):
        code = route.request.post_data_json['lang']
        if code == 'hi-IN':
            held.append(route)
        else:
            route.fulfill(json=form_response(code))
    page.route('**/api/forms/prepare', prepare)
    page.locator('.topbar select').select_option('en-IN')
    page.goto(BASE + '/forms/example')
    page.locator('#f-name').fill('Example Citizen')
    page.locator('.topbar select').select_option('hi-IN')
    page.wait_for_function("document.documentElement.lang === 'hi'")
    page.locator('.topbar select').select_option('ta-IN')
    expect(page.locator('label[for="f-name"]')).to_contain_text('Name ta-IN')
    assert held
    for route in held:
        route.fulfill(json=form_response('hi-IN'))
    expect(page.locator('#f-name')).to_have_value('Example Citizen')
    expect(page.locator('label[for="f-name"]')).to_contain_text('Name ta-IN')

    # An eligibility check keeps its answers but ignores a delayed previous-language question.
    service = {'key': 'example', 'title': 'Example service', 'about': '', 'has_check': True,
               'documents': [], 'asks': [], 'forms': [], 'office': '', 'sources': []}
    page.route('**/api/services?*', lambda route: route.fulfill(json={'services': [service]}))
    held.clear()
    eligibility = []
    def check_response(code):
        return {'status': 'ask', 'answers': {'resident': 'yes'}, 'question':
                {'key': 'age', 'kind': 'number', 'question': 'Age ' + code, 'options': []}}
    def check(route):
        payload = route.request.post_data_json
        eligibility.append(payload)
        if payload['lang'] == 'hi-IN':
            held.append(route)
        else:
            route.fulfill(json=check_response(payload['lang']))
    page.route('**/api/services/example/eligibility', check)
    page.locator('.topbar select').select_option('en-IN')
    page.goto(BASE + '/services/example')
    page.get_by_role('button', name='Start the check', exact=True).click()
    expect(page.locator('.check h2')).to_have_text('Age en-IN')
    page.locator('.topbar select').select_option('hi-IN')
    page.locator('.topbar select').select_option('ta-IN')
    expect(page.locator('.check h2')).to_have_text('Age ta-IN')
    assert eligibility[-1]['answers'] == {'resident': 'yes'}
    assert held
    for route in held:
        route.fulfill(json=check_response('hi-IN'))
    expect(page.locator('.check h2')).to_have_text('Age ta-IN')
    page.locator('.topbar select').select_option('od-IN')
    page.goto(BASE + '/meetings')
    expect(page.locator('h1')).to_have_text(COPY['od-IN']['Meetings'])
    page.goto(BASE + '/track')
    expect(page.locator('.topbar select')).to_have_value('od-IN')
    page.evaluate("localStorage.setItem('site_lang', 'unsupported')")
    page.reload()
    expect(picker).to_be_visible()
    page.screenshot(path=str(OUT / 'language-mobile.png'))
    assert page.evaluate("document.querySelector('.language-welcome').scrollWidth <= innerWidth")
    assert not errors, errors
    page.close()

    # Storage can be blocked in private/embedded contexts: selection must still work.
    page = browser.new_page(locale='ta-IN', viewport={'width': 390, 'height': 844})
    page.add_init_script("Storage.prototype.getItem = Storage.prototype.setItem = () => { throw new Error('blocked'); };")
    page.goto(BASE)
    expect(page.locator('.language-welcome')).to_be_visible()
    expect(page.locator('html')).to_have_attribute('lang', 'ta')
    page.locator('[data-language="kn-IN"]').click()
    expect(page.locator('.topbar select')).to_have_value('kn-IN')
    expect(page.locator('.language-welcome')).to_have_count(0)
    browser.close()
print('Language onboarding, persistence, 11 options, translated chat, mobile fit and blocked storage passed')
