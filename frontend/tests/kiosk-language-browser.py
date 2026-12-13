"""Run against an isolated local API (no production data, microphone or paid speech)."""
import json
import sys
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5743'
ROOT = Path(__file__).resolve().parents[2]
COPY = json.loads((ROOT / 'frontend/src/siteTranslations.json').read_text(encoding='utf8'))
NAMES = {'te-IN': 'తెలుగు', 'hi-IN': 'हिन्दी', 'ta-IN': 'தமிழ்', 'kn-IN': 'ಕನ್ನಡ', 'ml-IN': 'മലയാളം', 'mr-IN': 'मराठी', 'gu-IN': 'ગુજરાતી', 'bn-IN': 'বাংলা', 'od-IN': 'ଓଡ଼ିଆ', 'pa-IN': 'ਪੰਜਾਬੀ', 'en-IN': 'English'}

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 390, 'height': 844})
    page.add_init_script("""window.SpeechRecognition = window.webkitSpeechRecognition = undefined;
      Object.defineProperty(window, 'speechSynthesis', {value: {cancel(){}, getVoices(){return []}, speak(u){queueMicrotask(()=>u.onend?.())}}});""")
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(BASE + '/kiosk?live=0')
    with page.expect_response(lambda r: r.url.endswith('/api/session') and r.request.method == 'POST') as initial:
        page.get_by_role('button', name='English', exact=True).click()
    data = initial.value.json()
    expect(page.locator('.globe')).to_be_visible()

    def switch(code, check_choices=True):
        page.locator('.globe').click()
        with page.expect_response(lambda r: '/text' in r.url and r.request.method == 'POST') as changed:
            page.locator('.language-switcher').get_by_role('button', name=NAMES[code], exact=True).click()
        result = changed.value.json()
        assert result['lang'] == code
        expect(page.locator('html')).to_have_attribute('lang', 'or' if code == 'od-IN' else code[:2])
        if check_choices:
            expect(page.locator('.choice-card small')).to_have_text([c['label'] for c in result['choices']])
        if code not in ('te-IN', 'en-IN'):
            expect(page.locator('.globe')).to_have_attribute('aria-label', COPY[code]['Change language'])
        return result

    # Built-in service titles, eligibility prompt, all option labels and a11y names.
    for code in NAMES:
        data = switch(code)
        assert data['step'] == 'DESCRIBE'
    index = next(i for i, c in enumerate(data['choices']) if c['value'] == 'pension_new')
    with page.expect_response(lambda r: '/text' in r.url and r.request.method == 'POST') as selected:
        page.locator('.choice-card').nth(index).click()
    data = selected.value.json()
    assert data['step'] == 'ELIGIBILITY', data['step']
    values = [c['value'] for c in data['choices']]
    for code in NAMES:
        data = switch(code)
        assert data['step'] == 'ELIGIBILITY'
        assert [c['value'] for c in data['choices']] == values
        expect(page.locator('.caption')).to_have_text(data['display_prompt'] or data['reply'])
        page.locator('.type-toggle').click()
        page.locator('#typed-answer').fill('Unsent citizen answer')
        if code not in ('te-IN', 'en-IN'):
            expect(page.locator('.type-panel-close')).to_have_attribute('aria-label', COPY[code]['Close typed answer'])
        page.locator('.type-panel-close').click()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), code
    # A failed change leaves the old screen intact, and retry selects the requested language.
    unavailable = [True]
    def fail_once(route):
        if route.request.post_data_json.get('event') == 'lang' and unavailable[0]:
            route.fulfill(status=503, json={'detail': 'Test outage'})
        else:
            route.continue_()
    page.route('**/api/session/*/text', fail_once)
    page.locator('.globe').click()
    page.locator('.language-switcher').get_by_role('button', name=NAMES['ta-IN'], exact=True).click()
    expect(page.locator('.retry')).to_be_visible()
    expect(page.locator('html')).to_have_attribute('lang', 'en')
    unavailable[0] = False
    page.locator('.retry').click()
    expect(page.locator('html')).to_have_attribute('lang', 'ta')
    page.locator('.type-toggle').click()
    expect(page.locator('#typed-answer')).to_have_value('Unsent citizen answer')
    page.locator('.type-panel-close').click()

    # Render verification and completion from a deterministic response, preserving the real hook.
    page.unroute('**/api/session/*/text', fail_once)
    fixture = {'step': 'COLLECT', 'verification': {'stage': 'asked', 'eligible': None, 'required_doc': 'aadhaar', 'min_age': 18}}
    def overlay(route):
        response = route.fetch()
        result = response.json()
        result.update(fixture)
        route.fulfill(response=response, json=result)
    page.route('**/api/session/*/text', overlay)
    for code in list(NAMES):
        switch(code)
        expect(page.locator('.verify-chip')).to_be_visible()
        page.locator('.verify-chip').click()
        expect(page.locator('.verify-sheet')).to_be_visible()
        if code not in ('te-IN', 'en-IN'):
            expect(page.locator('.verify-sheet h2')).to_have_text(COPY[code]['Verify your identity'])
            expect(page.locator('.verify-actions .verify-btn').first).to_contain_text(COPY[code]['Take a photo now'])
            expect(page.locator('.verify-skip')).to_have_text(COPY[code]['Skip the process'])
        page.locator('.verify-sheet .sheet-close').click()
    for verdict, label in [('pass', 'Eligible'), ('fail', 'Not eligible'), ('concern', 'Needs a look')]:
        fixture['verification']['doc'] = {'verdict': verdict, 'doc_type': 'aadhaar', 'name': 'Test citizen'}
        switch('ta-IN')
        page.locator('.verify-chip').click()
        expect(page.locator('.verify-result b')).to_have_text(COPY['ta-IN'][label])
        expect(page.locator('.verify-skip')).to_have_text(COPY['ta-IN']['Skip the process'])
        page.locator('.verify-sheet .sheet-close').click()
    fixture.update(step='DONE', verification={}, letter_ready=True, letter_url='/test-letter.pdf')
    page.route('**/api/session/*/submission', lambda route: route.fulfill(json={'submissions': [{'ref': 'CH-TEST'}]}))
    for code in NAMES:
        switch(code, check_choices=False)
        expect(page.locator('.done-action')).to_have_count(3)
        if code not in ('te-IN', 'en-IN'):
            expect(page.locator('.letter-preview')).to_have_attribute('aria-label', COPY[code]['Open letter PDF'])
            expect(page.locator('.done-note a')).to_have_text(COPY[code]['Track status'])
    assert not errors, errors
    (ROOT / 'docs/portal-review').mkdir(exist_ok=True)
    page.screenshot(path=str(ROOT / 'docs/portal-review/kiosk-language-mobile.png'), full_page=True)
    browser.close()
    print('Kiosk browser checks passed: 11 languages, service/eligibility choices, typed answers, verification controls and failed-switch retry.')
