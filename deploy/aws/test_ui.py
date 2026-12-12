"""Check the built WhatsApp admin page with fake auth/API responses; no messages sent."""
import json
import sys
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright, expect


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(args=['--no-sandbox'])
    page = browser.new_page()
    page.clock.install()
    state = {'linked': False, 'fail': False, 'qr': None, 'history': [], 'history_fail': False}
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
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
        elif path.startswith('admin/whatsapp/history?'):
            if state['history_fail']:
                status, body = 503, {'detail': 'History database unavailable'}
            else:
                query = parse_qs(urlparse(route.request.url).query)
                rows = state['history']
                for key in ('status', 'direction'):
                    if query.get(key):
                        rows = [row for row in rows if row[key] == query[key][0]]
                limit, offset = int(query.get('limit', ['25'])[0]), int(query.get('offset', ['0'])[0])
                body = {'items': rows[offset:offset + limit], 'total': len(rows), 'limit': limit, 'offset': offset}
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
    expect(page.get_by_role('heading', name='WhatsApp message history')).to_be_visible()
    expect(page.get_by_text('No message history yet', exact=True)).to_be_visible()
    state['history'] = [
        {'id': 'failure', 'at': 1797076800, 'phone': '******2345', 'direction': 'outbound', 'status': 'failed', 'body': 'A reply that failed', 'error': 'timeout'},
        {'id': 'incoming', 'at': 1797076700, 'phone': '******2345', 'direction': 'inbound', 'status': 'received', 'body': 'Where should I apply?', 'error': ''},
        {'id': 'sent', 'at': 1797076600, 'phone': '******2345', 'direction': 'outbound', 'status': 'sent', 'body': 'Your request is ready', 'error': ''},
    ]
    page.get_by_role('button', name='Refresh history', exact=True).click()
    expect(page.get_by_role('table')).to_contain_text('Where should I apply?')
    expect(page.get_by_role('table')).to_contain_text('Accepted by provider')
    expect(page.get_by_role('table')).to_contain_text('******2345')
    page.get_by_label('Message status', exact=True).select_option('failed')
    expect(page.get_by_role('row')).to_have_count(2)
    expect(page.get_by_role('table')).to_contain_text('The provider did not respond in time.')
    page.get_by_label('Message direction', exact=True).select_option('inbound')
    expect(page.get_by_text('No messages match these filters', exact=True)).to_be_visible()
    page.get_by_label('Message direction', exact=True).select_option('outbound')
    expect(page.get_by_role('table')).to_contain_text('A reply that failed')
    state['history_fail'] = True
    page.get_by_role('button', name='Refresh history', exact=True).click()
    expect(page.get_by_role('alert').filter(has_text='History could not be loaded')).to_be_visible()
    state['history_fail'] = False
    page.get_by_role('button', name='Try history again', exact=True).click()
    expect(page.get_by_role('table')).to_contain_text('A reply that failed')
    state['history'] = [dict(state['history'][0], id=f'event-{i}', body=f'Message {i}') for i in range(27)]
    page.get_by_role('button', name='Refresh history', exact=True).click()
    expect(page.get_by_text('Page 1 of 2', exact=True)).to_be_visible()
    page.get_by_role('button', name='Next', exact=True).click()
    expect(page.get_by_text('Page 2 of 2', exact=True)).to_be_visible()
    expect(page.get_by_role('row')).to_have_count(3)
    state['history'] = state['history'][:2]
    page.get_by_role('button', name='Refresh history', exact=True).click()
    expect(page.get_by_role('table')).to_contain_text('Message 0')
    expect(page.get_by_role('row')).to_have_count(3)
    expect(page.get_by_text('No messages match these filters', exact=True)).to_have_count(0)
    assert not errors, errors
    browser.close()
print('WhatsApp connection, message history, filters, pagination and failure recovery passed.')
