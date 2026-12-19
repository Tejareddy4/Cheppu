"""Callback UI checks against an isolated preview. Never opens a telephone link or places a call."""
import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5743'
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'docs/portal-review'
OUT.mkdir(parents=True, exist_ok=True)
COPY = json.loads((ROOT / 'frontend/src/siteTranslations.json').read_text(encoding='utf-8'))
PHONE = '900' + str(time.time_ns() % 10000000).zfill(7)

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 1440, 'height': 1000})
    page.set_default_timeout(10000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.add_init_script("if (!localStorage.getItem('site_lang')) localStorage.setItem('site_lang', 'en-IN')")
    page.goto(BASE, wait_until='domcontentloaded')
    print('Checking homepage call section', flush=True)
    phone = page.locator('.support-number')
    expect(phone).to_have_attribute('href', 'tel:+917965863004')
    expect(phone).to_contain_text('+91 79658 63004')
    page.locator('.phone-help').scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('.phone-help img').naturalWidth > 0")
    page.screenshot(path=str(OUT / 'phone-home-desktop.png'))
    page.locator('.phone-help .btn').click()
    expect(page.locator('#callback-title')).to_be_in_viewport()
    page.locator('#callback-name').fill('Example Citizen')
    page.locator('#callback-mobile').fill(PHONE)
    page.locator('#callback-issue').fill('Help with my water supply request')
    send = page.locator('#callback button:not([type])')
    expect(send).to_be_disabled()
    page.locator('.callback-consent input').check()
    expect(send).to_be_enabled()
    attempts = []
    def fail(route):
        attempts.append(route.request.post_data_json)
        route.fulfill(status=503, json={'detail': 'Temporary outage'})
    page.route('**/api/callbacks', fail)
    send.click()
    expect(page.get_by_role('alert')).to_contain_text('We could not confirm your request')
    expect(page.locator('#callback-mobile')).to_have_value(PHONE)
    assert len(attempts) == 2 and attempts[0]['request_id'] == attempts[1]['request_id']
    page.unroute('**/api/callbacks', fail)
    with page.expect_response(lambda response: response.url.endswith('/api/callbacks') and response.status == 201) as response:
        send.click()
    receipt = response.value.json()
    expect(page.locator('.callback-receipt')).to_contain_text(receipt['reference'])
    expect(page.locator('.callback-receipt')).to_be_focused()
    expect(page.locator('#callback-mobile')).to_have_count(0)
    page.screenshot(path=str(OUT / 'callback-receipt.png'))
    print('Receipt and retry checks passed; checking mobile languages', flush=True)
    page.reload()
    for code in ['en-IN', 'te-IN', 'hi-IN', 'ta-IN', 'kn-IN']:
        page.locator('.topbar select').select_option(code)
        for width in [390, 320]:
            page.set_viewport_size({'width': width, 'height': 844})
            page.evaluate('document.fonts.ready')
            for size in ['2', '3']:
                page.evaluate('(size) => document.documentElement.dataset.size = size', size)
                if not page.evaluate('document.documentElement.scrollWidth <= innerWidth'):
                    page.screenshot(path=str(OUT / 'callback-overflow.png'), full_page=True)
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (code, width, size)
            page.evaluate("document.documentElement.dataset.size = '2'")
        if code == 'ta-IN':
            page.screenshot(path=str(OUT / 'callback-tamil-mobile.png'), full_page=True)
            page.locator('.callback-section').screenshot(path=str(OUT / 'callback-form-mobile.png'))
    page.locator('.topbar select').select_option('en-IN')
    page.set_viewport_size({'width': 1440, 'height': 1000})
    page.locator('.phone-help').scroll_into_view_if_needed()
    page.screenshot(path=str(OUT / 'contact-desktop.png'), full_page=True)

    # A missing or unavailable public number must not expose another configured number.
    page.route('**/api/contact', lambda route: route.fulfill(json={'phone': '', 'hours': ''}))
    page.reload()
    expect(page.locator('.support-number')).to_have_count(0)
    expect(page.locator('#callback-mobile')).to_be_visible()
    page.unroute('**/api/contact')
    page.route('**/api/contact', lambda route: route.fulfill(status=503, json={'detail': 'Unavailable'}))
    page.reload()
    expect(page.get_by_text('The phone number could not be loaded.', exact=False)).to_be_visible()
    expect(page.locator('#callback-mobile')).to_be_visible()

    # Mock only authentication and private staff API responses for the admin UI review.
    now = time.time()
    record = {**attempts[0], 'id': attempts[0]['request_id'], 'reference': receipt['reference'],
              'mobile': PHONE, 'created': now, 'updated': now, 'status': 'pending', 'note': '', 'by_email': ''}
    page.route('**/api/admin/config', lambda route: route.fulfill(json={'auth_url': BASE + '/test-auth'}))
    page.route('**/test-auth/**', lambda route: route.fulfill(json={'session': {'id': 'preview', 'token': 'preview-only', 'expiresAt': '2099-01-01T00:00:00Z', 'userId': 'preview'}, 'user': {'id': 'preview', 'email': 'preview@example.com', 'name': 'Preview'}}))
    page.route('**/api/admin/me', lambda route: route.fulfill(json={'email': 'preview@example.com', 'name': 'Preview'}))
    analytics = {'totals': dict.fromkeys(['inbound', 'inbound_submitted', 'avg_duration', 'handoff', 'outbound', 'outbound_reached', 'questions', 'answered'], 0),
                 **{key: [] for key in ['unanswered', 'per_day', 'inbound_outcomes', 'inbound_requests', 'inbound_langs', 'outbound_status', 'outbound_outcomes', 'top_questions']}}
    analytics['per_day'] = [{'day': '2026-12-13', 'inbound': 0, 'outbound': 0, 'questions': 0}]
    page.route('**/api/admin/calls?*', lambda route: route.fulfill(json=analytics))
    updates = []
    def queue(route):
        if route.request.method == 'PUT':
            updates.append(route.request.post_data_json)
            record.update(updates[-1], updated=time.time(), by_email='preview@example.com')
            route.fulfill(json={'ok': True})
        else:
            from urllib.parse import parse_qs, urlsplit
            selected = parse_qs(urlsplit(route.request.url).query).get('status', [''])[0]
            items = [record] if not selected or selected == record['status'] else []
            route.fulfill(json={'items': items, 'total': len(items), 'page': 1, 'size': 20})
    page.route(re.compile(r'/api/admin/callbacks(?:[/?].*)?$'), queue)
    page.goto(BASE + '/admin/calls')
    try:
        page.get_by_role('button', name='Callback requests', exact=True).click()
    except Exception:
        print({'errors': errors, 'screen': page.locator('body').inner_text()[:2000]}, flush=True)
        page.screenshot(path=str(OUT / 'callback-admin-error.png'))
        raise
    expect(page.get_by_text('Example Citizen', exact=False)).to_be_visible()
    expect(page.get_by_role('link', name='Call +91 ' + PHONE)).to_have_attribute('href', 'tel:+91' + PHONE)
    page.locator('article select').select_option('resolved')
    page.locator('article textarea').fill('Explained which office to visit and the documents to carry.')
    page.get_by_role('button', name='Save callback update').click()
    expect(page.get_by_text('No callback requests here')).to_be_visible()
    page.locator('.adm-toolbar select').select_option('resolved')
    expect(page.locator('article textarea')).to_have_value('Explained which office to visit and the documents to carry.')
    assert updates[-1]['status'] == 'resolved'
    page.screenshot(path=str(OUT / 'callback-admin.png'), full_page=True)
    assert not errors, errors
    browser.close()
print('Callback phone link, consent, retry identity, durable receipt, 11-language mobile layout, missing contact and staff resolution UI passed')
