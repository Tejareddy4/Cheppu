from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from app import config
from app.main import app
from app.services import auth, callbacks, office, seal, store


@pytest.fixture(autouse=True)
def isolated_callbacks(monkeypatch):
    store._run('DELETE FROM callbacks')
    monkeypatch.setattr(config, 'DATA_KEY', Fernet.generate_key().decode())


@pytest.fixture
def admin(client):
    app.dependency_overrides[auth.require_admin] = lambda: {'email': 'staff@example.com'}
    yield client
    app.dependency_overrides.pop(auth.require_admin, None)


def payload(**changes):
    return {'request_id': str(uuid4()), 'name': 'Example Citizen', 'mobile': '+91 90000 12345',
            'issue': 'Help with a water supply request', 'lang': 'ta-IN', 'consent': True, **changes}


def test_public_contact_exposes_only_explicit_support_number(client, monkeypatch):
    monkeypatch.setattr(config, 'PUBLIC_SUPPORT_PHONE', '+91 79658 63004')
    monkeypatch.setattr(config, 'PUBLIC_SUPPORT_HOURS', 'Monday to Friday')
    monkeypatch.setattr(config, 'LIVE_AGENT_NUMBER', '+919999999999')
    assert client.get('/api/contact').json() == {'phone': '+917965863004', 'hours': 'Monday to Friday'}
    monkeypatch.setattr(config, 'PUBLIC_SUPPORT_PHONE', '')
    assert client.get('/api/contact').json() == {'phone': '', 'hours': ''}
    monkeypatch.setattr(config, 'PUBLIC_SUPPORT_PHONE', 'javascript:alert(1)')
    assert client.get('/api/contact').json()['phone'] == ''


def test_request_is_durable_private_idempotent_and_does_not_dial(admin, monkeypatch):
    from app.services import campaigns
    monkeypatch.setattr(campaigns, 'start_worker', lambda: pytest.fail('A callback request must not dial'))
    monkeypatch.setattr(campaigns, 'configured', lambda: False)  # calling is not set up, so the request waits for staff
    body = payload()
    first = admin.post('/api/callbacks', json=body)
    assert first.status_code == 201
    assert first.json() == {'received': True, 'reference': 'CB-' + body['request_id'][:8].upper()}
    assert admin.post('/api/callbacks', json=body).json() == first.json()
    result = admin.get('/api/admin/callbacks?status=pending').json()
    assert result['total'] == 1
    saved = result['items'][0]
    assert saved['mobile'] == '9000012345' and saved['lang'] == 'ta-IN' and saved['consent'] is True
    assert saved['issue'] == body['issue'] and saved['name'] == body['name']
    raw = store._run('SELECT detail FROM callbacks', fetch=True)[0][0]
    assert 'water supply' not in raw and 'Example Citizen' not in raw
    assert store._run('SELECT COUNT(*) FROM campaign_calls', fetch=True)[0][0] == 0


@pytest.mark.parametrize('changes', [
    {'consent': False}, {'consent': 'true'}, {'consent': 1}, {'mobile': '12345'},
    {'mobile': 'call 9000012345'}, {'mobile': '+449000012345'}, {'issue': '     '},
    {'issue': 'x' * 601}, {'lang': 'unknown'}, {'request_id': 'bad'},
])
def test_rejects_invalid_or_unconsented_requests(client, changes):
    assert client.post('/api/callbacks', json=payload(**changes)).status_code in (400, 422)
    assert callbacks.list_requests('', 1, 20)['total'] == 0


def test_normalizes_native_digits_and_limits_repeated_requests(client, monkeypatch):
    from app.services import campaigns
    monkeypatch.setattr(campaigns, 'configured', lambda: False)  # calling is not set up
    body = payload(mobile='౯౦౦౦౦౧౨౩౪౫')
    assert client.post('/api/callbacks', json=body).status_code == 201
    for _ in range(2):
        assert client.post('/api/callbacks', json=payload()).status_code == 201
    assert client.post('/api/callbacks', json=payload()).status_code == 429
    assert client.post('/api/callbacks', json=body).status_code == 201  # retries still work at the limit


def test_queue_and_updates_require_admin(client):
    assert client.get('/api/admin/callbacks').status_code in (401, 503)
    assert client.put(f'/api/admin/callbacks/{uuid4()}', json={'status': 'resolved'}).status_code in (401, 503)
    assert client.get('/api/callbacks').status_code in (404, 405)


def test_admin_updates_resolution_and_filters_queue(admin, monkeypatch):
    from app.services import campaigns
    monkeypatch.setattr(campaigns, 'configured', lambda: False)  # calling is not set up
    body = payload()
    admin.post('/api/callbacks', json=body)
    path = '/api/admin/callbacks/' + body['request_id']
    assert admin.put(path, json={'status': 'in_progress', 'note': 'Called, checking the document list'}).status_code == 200
    assert admin.get('/api/admin/callbacks?status=pending').json()['total'] == 0
    assert admin.put(path, json={'status': 'resolved', 'note': 'Explained the next step'}).status_code == 200
    row = admin.get('/api/admin/callbacks?status=resolved').json()['items'][0]
    assert row['note'] == 'Explained the next step' and row['by_email'] == 'staff@example.com'
    assert admin.put(path, json={'status': 'bogus'}).status_code == 422
    assert admin.put(f'/api/admin/callbacks/{uuid4()}', json={'status': 'resolved'}).status_code == 404
    assert admin.get('/api/admin/callbacks?size=101').status_code == 422


def test_database_failure_never_confirms_receipt(client, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(callbacks, 'request', lambda *args: (_ for _ in ()).throw(RuntimeError('database unavailable')))
    with TestClient(app, raise_server_exceptions=False) as unavailable:
        response = unavailable.post('/api/callbacks', json=payload())
    assert response.status_code == 500 and 'received' not in response.text


def test_admin_contact_settings_validate_and_update_immediately(admin, monkeypatch):
    for attr in office.ATTRS:
        monkeypatch.setattr(config, attr, getattr(config, attr))
    assert admin.put('/api/admin/settings', json={'values': {'PUBLIC_SUPPORT_PHONE': 'javascript:alert(1)'}}).status_code == 400
    assert admin.put('/api/admin/settings', json={'values': {'PUBLIC_SUPPORT_PHONE': '+91 79658 63004', 'PUBLIC_SUPPORT_HOURS': 'Weekdays, 10 am to 5 pm IST'}}).status_code == 200
    assert admin.get('/api/contact').json() == {'phone': '+917965863004', 'hours': 'Weekdays, 10 am to 5 pm IST'}


def test_call_now_uses_the_call_queue_and_keeps_the_request_sealed(admin, monkeypatch):
    from datetime import datetime, timezone
    from app.services import campaigns
    for table in ('campaign_calls', 'campaigns', 'call_optout'):
        store._run(f'DELETE FROM {table}')
    noon, sent = datetime(2026, 12, 14, 6, 30, tzinfo=timezone.utc), []
    monkeypatch.setattr(campaigns, 'place_call', lambda call, camp: sent.append((call, camp)) or 'att-1')
    body = payload()
    path = f"/api/admin/callbacks/{body['request_id']}/call"
    monkeypatch.setattr(campaigns, 'configured', lambda: False)  # it arrived while calling was not set up, so it waits for staff
    admin.post('/api/callbacks', json=body)
    assert admin.post(path).status_code == 503
    monkeypatch.setattr(campaigns, 'configured', lambda: True)
    assert admin.post(f'/api/admin/callbacks/{uuid4()}/call').status_code == 404
    assert admin.post(path).status_code == 200
    assert admin.post(path).status_code == 409  # already waiting
    assert 'water supply' not in str(store._run('SELECT * FROM campaigns', fetch=True))
    assert admin.get('/api/admin/campaigns').json()['campaigns'] == []
    assert campaigns.tick(noon) == 1
    call, camp = sent[0]
    assert call['mobile'] == '9000012345' and call['name'] == body['name'] and body['issue'] in camp['purpose'] and camp['lang'] == 'ta-IN'
    row = admin.get('/api/admin/callbacks').json()['items'][0]
    assert row['status'] == 'in_progress' and row['call']['status'] == 'calling'
    token = store._run('SELECT token FROM campaign_calls', fetch=True)[0][0]
    admin.post(f'/api/campaigns/webhook/{token}', json={'status': 'connected', 'attempt_id': 'att-1'})
    assert admin.post(path).status_code == 200  # can be called again
    campaigns.add_optout('9000012345')
    store._run("UPDATE campaign_calls SET status='completed'")
    assert admin.post(path).status_code == 409


def test_new_request_is_queued_for_a_call_without_an_admin(admin, monkeypatch):
    """Nobody presses "Call now": the request is queued as it arrives and the worker phones the citizen on its next pass."""
    from datetime import datetime, timezone
    from app.services import campaigns
    for table in ('campaign_calls', 'campaigns', 'call_optout'):
        store._run(f'DELETE FROM {table}')
    night, noon, sent = datetime(2026, 12, 13, 19, 30, tzinfo=timezone.utc), datetime(2026, 12, 14, 6, 30, tzinfo=timezone.utc), []
    monkeypatch.setattr(campaigns, 'configured', lambda: True)
    monkeypatch.setattr(campaigns, 'start_worker', lambda: pytest.fail('A callback request must not dial by itself'))
    monkeypatch.setattr(campaigns, 'place_call', lambda call, camp: sent.append((call, camp)) or 'att-1')
    body = payload()
    first = admin.post('/api/callbacks', json=body)
    assert first.status_code == 201 and first.json() == {'received': True, 'reference': 'CB-' + body['request_id'][:8].upper()}
    row = admin.get('/api/admin/callbacks').json()['items'][0]
    assert row['status'] == 'in_progress' and row['by_email'] == 'automatic' and row['call'] == {'status': 'queued', 'attempts': 0, 'outcome': None}
    assert not sent  # queued at once; the worker places the call on its next pass, inside calling hours
    assert admin.post('/api/callbacks', json=body).status_code == 201  # a network retry never queues a second call
    assert store._run('SELECT COUNT(*) FROM campaign_calls', fetch=True)[0][0] == 1
    assert 'water supply' not in str(store._run('SELECT * FROM campaigns', fetch=True))
    assert campaigns.tick(night) == 0 and not sent  # 1 am in India: the call waits for 9 am
    assert campaigns.tick(noon) == 1
    call, camp = sent[0]
    assert call['mobile'] == '9000012345' and call['name'] == body['name'] and body['issue'] in camp['purpose'] and camp['lang'] == 'ta-IN'
    assert admin.get('/api/admin/callbacks').json()['items'][0]['call']['status'] == 'calling'
    assert admin.post(f"/api/admin/callbacks/{body['request_id']}/call").status_code == 409  # already waiting, so staff need not press Call now


def test_request_waits_for_staff_when_it_cannot_be_queued(admin, monkeypatch):
    """Still received, never dialled: the person asked not to be called, the queue failed, or calling is not set up."""
    from app.services import campaigns
    for table in ('campaign_calls', 'campaigns', 'call_optout'):
        store._run(f'DELETE FROM {table}')
    monkeypatch.setattr(campaigns, 'configured', lambda: True)
    monkeypatch.setattr(campaigns, 'place_call', lambda call, camp: pytest.fail('A request left for staff must not be dialled'))
    campaigns.add_optout('9000012345')

    def unavailable(cid, actor):
        raise RuntimeError('database unavailable')

    assert admin.post('/api/callbacks', json=payload()).status_code == 201  # this person asked not to be called
    monkeypatch.setattr(callbacks, 'call_now', unavailable)
    assert admin.post('/api/callbacks', json=payload(mobile='9000054321')).status_code == 201  # the queue failed
    monkeypatch.setattr(campaigns, 'configured', lambda: False)
    assert admin.post('/api/callbacks', json=payload(mobile='9000054322')).status_code == 201  # calling is not set up
    waiting = admin.get('/api/admin/callbacks?status=pending').json()
    assert waiting['total'] == 3 and all(not r['call'] and not r['by_email'] for r in waiting['items'])
    assert store._run('SELECT COUNT(*) FROM campaign_calls', fetch=True)[0][0] == 0


def test_call_now_requires_admin(client):
    assert client.post(f'/api/admin/callbacks/{uuid4()}/call').status_code in (401, 503)
