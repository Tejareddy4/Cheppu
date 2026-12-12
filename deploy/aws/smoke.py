"""Read-only checks for the packaged frontend, API, and admin access boundary."""
import json
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


def check(base):
    base = base.rstrip('/')
    last_error = None
    for _ in range(60):
        try:
            with urlopen(base + '/api/health', timeout=10) as response:
                assert json.load(response)['ok'] is True
            break
        except (URLError, TimeoutError, ConnectionError) as exc:
            last_error = exc
            time.sleep(2)
    else:
        raise RuntimeError('API did not become healthy') from last_error
    for path in ['/', '/kiosk', '/admin']:
        with urlopen(base + path, timeout=10) as response:
            assert 'text/html' in response.headers['Content-Type'], path
            assert b'<div id="root"' in response.read(), path
    try:
        urlopen(base + '/api/admin/me', timeout=10)
    except HTTPError as exc:
        assert exc.code in (401, 503), exc.code
    else:
        raise AssertionError('Admin API accepted an anonymous request')
    print('Frontend, kiosk, admin page, health endpoint and admin access boundary passed.')


if __name__ == '__main__':
    check(sys.argv[1])
