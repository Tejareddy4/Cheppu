"""Built WhatsApp inbox with fake auth/provider responses. No real messages sent."""
import json
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright, expect


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(args=['--no-sandbox'])
    page = browser.new_page(viewport={'width': 1280, 'height': 1000})
    page.clock.install()
    state = {'linked': False, 'fail': False, 'qr': None, 'citizens': [], 'inbox_fail': False,
             'send_fail': False, 'reserved': {}, 'sends': [], 'requests': [], 'checks': [], 'modes': [], 'hold': False, 'held': None, 'hold_older': False, 'held_older': None, 'deleted': False, 'preflight_fail': False}
    messages = {
        'lakshmi': [{'id': str(i), 'at': 1797076000 + i, 'direction': 'inbound' if i % 2 else 'outbound',
                     'status': 'received' if i % 2 else 'sent', 'actor': 'citizen' if i % 2 else 'bot',
                     'body': f'Lakshmi history {i}'} for i in range(60)],
        'ravi': [{'id': 'r1', 'at': 1797076700, 'direction': 'inbound', 'status': 'received', 'actor': 'citizen', 'body': 'Ravi asks about the village meeting.'}],
    }
    messages['lakshmi'][58].update(status='failed', error='timeout')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    qr = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='

    def summary(cid):
        return dict(next(c for c in state['citizens'] if c['id'] == cid), last_message=messages[cid][-1])

    def fulfill(route, body, status=200):
        route.fulfill(status=status, content_type='application/json', body=json.dumps(body))

    def wait_for_held(key):
        deadline = time.monotonic() + 5
        while state[key] is None and time.monotonic() < deadline:
            page.wait_for_timeout(10)
        assert state[key], f'Expected intercepted request: {key}'

    def api(route):
        url = urlparse(route.request.url)
        path, query = url.path.split('/api/', 1)[1], parse_qs(url.query)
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
            body = {'state': 'open' if state['linked'] else 'connecting' if state['qr'] else 'missing', 'qr': None if state['linked'] else state['qr']}
        elif path == 'admin/whatsapp/conversations':
            if state['inbox_fail']:
                status, body = 503, {'detail': 'Inbox unavailable'}
            else:
                search = query.get('search', [''])[0].lower()
                rows = [summary(c['id']) for c in state['citizens'] if search in (c['name'] + c['phone']).lower()]
                limit, offset = int(query.get('limit', ['25'])[0]), int(query.get('offset', ['0'])[0])
                body = {'items': rows[offset:offset + limit], 'total': len(rows), 'limit': limit, 'offset': offset}
        elif path.startswith('admin/whatsapp/conversations/'):
            if state['deleted'] and '/lakshmi/' in path:
                fulfill(route, {'detail': 'Conversation not found'}, 404)
                return
            if '/requests/' in path:
                cid, _, request_id = path.split('/')[-3:]
                state['checks'].append((cid, request_id))
                fulfill(route, {'message': state['reserved'].get((cid, request_id)), 'mode': summary(cid)['mode']})
                return
            cid, operation = path.split('/')[-2:]
            assert cid in messages
            if operation == 'mode':
                change = route.request.post_data_json['mode']
                state['modes'].append((cid, change))
                next(c for c in state['citizens'] if c['id'] == cid)['mode'] = change
                body = {'mode': change}
            elif route.request.method == 'POST':
                request = route.request.post_data_json
                state['requests'].append((cid, request))
                if state['preflight_fail']:
                    fulfill(route, {'detail': 'WhatsApp not connected'}, 503)
                    return
                key = (cid, request['request_id'])
                if key not in state['reserved']:
                    message = {'id': f'staff-{len(state["sends"])}', 'at': 1797079000 + len(state['sends']), 'body': request['text'], 'direction': 'outbound', 'status': 'sent', 'actor': 'demo@example.test'}
                    state['reserved'][key] = message
                    state['sends'].append((cid, request['text']))
                    messages[cid].append(message)
                    next(c for c in state['citizens'] if c['id'] == cid)['mode'] = 'team'
                if state['send_fail']:
                    status, body = 502, {'detail': 'Send outcome could not be confirmed'}
                else:
                    body = {'message': state['reserved'][key], 'mode': 'team'}
            else:
                rows = messages[cid]
                if query.get('before'):
                    rows = rows[:next(i for i, m in enumerate(rows) if m['id'] == query['before'][0])]
                body = {'conversation': summary(cid), 'items': rows[-50:], 'has_more': len(rows) > 50}
                if state['hold_older'] and query.get('before'):
                    state['held_older'] = (route, body)
                    state['hold_older'] = False
                    return
                if state['hold'] and cid == 'lakshmi':
                    state['hold'] = False
                    state['held'] = (route, body)
                    return
        else:
            body = {}
        fulfill(route, body, status)

    page.route('**/api/**', api)
    page.route('https://auth.example.test/**', lambda route: fulfill(route, {
        'session': {'token': 'test-only', 'id': 'test'}, 'user': {'id': 'test', 'email': 'demo@example.test', 'emailVerified': True},
    }))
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
    expect(page.get_by_text('No conversations yet', exact=True)).to_be_visible()
    state['citizens'] = [
        {'id': 'lakshmi', 'name': 'Lakshmi', 'phone': '******2345', 'mode': 'bot', 'can_reply': True},
        {'id': 'ravi', 'name': 'Ravi', 'phone': '******7788', 'mode': 'bot', 'can_reply': True},
    ]
    page.get_by_role('button', name='Refresh inbox', exact=True).click()
    expect(page.locator('.wa-contact')).to_have_count(2)
    page.get_by_label('Find a citizen').fill('Ravi')
    expect(page.locator('.wa-contact')).to_have_count(1)
    page.locator('.wa-contact').click()
    expect(page.get_by_role('log')).to_contain_text('Ravi asks about the village meeting.')
    page.get_by_label('Find a citizen').fill('')
    expect(page.locator('.wa-contact')).to_have_count(2)
    state['hold'] = True
    page.locator('.wa-contact').filter(has_text='Lakshmi').click()
    page.locator('.wa-contact').filter(has_text='Ravi').click()
    expect(page.get_by_role('log')).to_contain_text('Ravi asks about the village meeting.')
    wait_for_held('held')
    fulfill(*state['held'])
    expect(page.get_by_role('heading', name='Ravi', exact=True)).to_be_visible()
    expect(page.get_by_role('log')).not_to_contain_text('Lakshmi history')

    reply = page.get_by_label('Reply to citizen', exact=True)
    page.get_by_label('Reply template', exact=True).select_option('welcome')
    page.get_by_role('button', name='Insert template').click()
    expect(page.locator('.wa-preview strong')).to_have_text('Cheppu · Welcome')
    expect(page.locator('.wa-preview li')).to_have_count(2)
    page.get_by_label('Template language').select_option('te-IN')
    reply.fill('')
    page.get_by_role('button', name='Insert template').click()
    assert 'స్వాగతం' in reply.input_value()
    reply.fill('Office guidance')
    reply.evaluate('(e) => e.setSelectionRange(0, 15)')
    page.get_by_role('button', name='Bold', exact=True).click()
    expect(reply).to_have_value('*Office guidance*')
    expect(page.locator('.wa-preview strong')).to_have_text('Office guidance')
    page.get_by_role('button', name='Send reply', exact=True).click()
    expect(reply).to_have_value('')
    assert state['sends'] == [('ravi', '*Office guidance*')]
    expect(page.get_by_role('log')).to_contain_text('Accepted by WhatsApp')
    expect(page.get_by_role('button', name='Resume assistant')).to_be_visible()
    page.get_by_role('button', name='Resume assistant').click()
    expect(page.get_by_role('button', name='Take over')).to_be_visible()
    assert state['modes'][-1] == ('ravi', 'bot')

    reply.fill('Keep this draft after a network failure')
    state['send_fail'] = True
    page.get_by_role('button', name='Send reply', exact=True).click()
    expect(page.get_by_role('alert').filter(has_text='Your draft is kept')).to_be_visible()
    expect(reply).to_have_value('Keep this draft after a network failure')
    first_id = state['requests'][-1][1]['request_id']
    page.locator('.wa-contact').filter(has_text='Lakshmi').click()
    expect(page.get_by_role('log')).to_contain_text('Lakshmi history 59')
    page.locator('.wa-contact').filter(has_text='Ravi').click()
    expect(reply).to_have_value('Keep this draft after a network failure')
    state['send_fail'] = False
    page.get_by_role('button', name='Check send status').click()
    expect(reply).to_have_value('')
    assert state['checks'][-1] == ('ravi', first_id)
    assert len(state['requests']) == 2
    assert len(state['sends']) == 2, state['sends']
    assert page.locator('.wa-out .wa-sender').all_text_contents() == ['Team', 'Team']
    state['preflight_fail'] = True
    reply.fill('A new intentional message')
    page.get_by_role('button', name='Send reply', exact=True).click()
    expect(page.get_by_role('button', name='Check send status')).to_be_visible()
    page.get_by_role('button', name='Check send status').click()
    expect(page.get_by_role('alert').filter(has_text='No send attempt recorded')).to_be_visible()
    assert len(state['sends']) == 2
    expect(page.get_by_role('button', name='Send reply', exact=True)).to_be_visible()
    state['preflight_fail'] = False

    page.locator('.wa-contact').filter(has_text='Lakshmi').click()
    expect(page.get_by_role('log')).to_contain_text('Lakshmi history 59')
    page.get_by_role('button', name='Load earlier messages').click()
    expect(page.get_by_role('log')).to_contain_text('Lakshmi history 0')
    expect(page.locator('.wa-bubble')).to_have_count(60)
    expect(page.get_by_role('log')).to_contain_text('The provider did not respond in time.')
    reply.fill('Draft survives a refresh')
    page.locator('.wa-messages').evaluate('(e) => e.scrollTop = 100')
    page.clock.fast_forward(10000)
    expect(reply).to_have_value('Draft survives a refresh')
    expect(page.locator('.wa-bubble')).to_have_count(60)
    assert page.locator('.wa-messages').evaluate('(e) => e.scrollTop') < 250
    state['inbox_fail'] = True
    page.get_by_role('button', name='Refresh inbox', exact=True).click()
    expect(page.get_by_role('alert').filter(has_text='Inbox could not be loaded')).to_be_visible()
    state['inbox_fail'] = False
    page.get_by_role('button', name='Try inbox again').click()
    expect(page.get_by_role('alert').filter(has_text='Inbox could not be loaded')).to_have_count(0)
    page.screenshot(path=str(Path(tempfile.gettempdir()) / 'cheppu-inbox-desktop.png'), full_page=True)
    page.set_viewport_size({'width': 390, 'height': 844})
    expect(page.get_by_role('button', name='← Citizens', exact=True)).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile horizontal overflow'
    page.screenshot(path=str(Path(tempfile.gettempdir()) / 'cheppu-inbox-mobile.png'), full_page=True)
    page.get_by_role('button', name='← Citizens', exact=True).click()
    expect(page.get_by_label('Find a citizen')).to_be_visible()
    page.locator('.wa-contact').filter(has_text='Lakshmi').click()
    expect(reply).to_have_value('Draft survives a refresh')
    state['hold_older'] = True
    page.get_by_role('button', name='Load earlier messages').click()
    expect(page.get_by_role('button', name='Loading earlier…')).to_be_visible()
    wait_for_held('held_older')
    state['deleted'] = True
    page.get_by_role('button', name='Refresh conversation').click()
    expect(page.get_by_role('heading', name='Conversation unavailable')).to_be_visible()
    expect(page.locator('.wa-bubble')).to_have_count(0)
    expect(reply).to_be_disabled()
    fulfill(*state['held_older'])
    page.clock.run_for(100)
    expect(page.locator('.wa-bubble')).to_have_count(0)
    expect(reply).to_have_value('')
    expect(reply).to_be_disabled()
    expect(page.get_by_role('button', name='Resume assistant')).to_be_disabled()
    page.set_viewport_size({'width': 1280, 'height': 900})
    page.get_by_role('button', name='← Citizens', exact=True).click()
    expect(page.get_by_label('Find a citizen')).to_be_visible()
    expect(page.get_by_role('heading', name='Conversation unavailable')).to_have_count(0)
    assert not errors, errors
    browser.close()
print('WhatsApp connection, citizen inbox, recipient isolation, safe retries, templates, history, modes and mobile checks passed.')
