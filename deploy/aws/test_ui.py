"""Check the built WhatsApp admin page with fake auth/API responses; no messages sent."""
import json
import sys

from playwright.sync_api import sync_playwright, expect


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(args=['--no-sandbox'])
    page = browser.new_page()
    page.clock.install()
    state = {'linked': False, 'fail': False, 'qr': None}
    qr = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='

    def api(route):
        path = route.request.url.split('/api/', 1)[1]
        status = 200
        if path == 'admin/config':
            body = {'auth_url': 'https://auth.example.test/auth'}
        elif path == 'admin/me':
            body = {'email': 'demo@example.test'}
        elif path == 'whatsapp/connection/link':
            assert route.request.method == 'POST'
            if state['fail']:
                status, body = 502, {'detail': 'Evolution is unavailable'}
            else:
                state['qr'] = qr
                body = {'state': 'connecting', 'qr': qr}
        elif path == 'whatsapp/connection':
            body = {'state': 'open' if state['linked'] else 'connecting' if state['qr'] else 'missing',
                    'qr': None if state['linked'] else state['qr']}
        else:
            body = {}
        route.fulfill(status=status, content_type='application/json', body=json.dumps(body))

    page.route('**/api/**', api)
    page.route('https://auth.example.test/**', lambda route: route.fulfill(
        content_type='application/json', body=json.dumps({
            'session': {'token': 'test-only', 'id': 'test'},
            'user': {'id': 'test', 'email': 'demo@example.test', 'emailVerified': True},
        })))
    page.goto(sys.argv[1].rstrip('/') + '/admin/whatsapp')
    expect(page.get_by_role('heading', name='WhatsApp connection')).to_be_visible()
    page.get_by_role('button', name='Show QR code').click()
    expect(page.get_by_alt_text('WhatsApp device linking QR code')).to_have_attribute('src', qr)
    state['qr'] = qr + '#refreshed'
    page.clock.fast_forward(10000)
    expect(page.get_by_alt_text('WhatsApp device linking QR code')).to_have_attribute('src', state['qr'])
    state['fail'] = True
    page.get_by_role('button', name='Show QR code').click()
    expect(page.get_by_role('alert').filter(has_text='Evolution is unavailable').first).to_be_visible()
    state['linked'] = True
    page.clock.fast_forward(10000)
    expect(page.get_by_role('status').filter(has_text='Connected')).to_be_visible()
    expect(page.get_by_role('button', name='Show QR code')).to_have_count(0)
    expect(page.get_by_alt_text('WhatsApp device linking QR code')).to_have_count(0)
    browser.close()
print('WhatsApp QR rendering, error recovery and connected state passed.')
