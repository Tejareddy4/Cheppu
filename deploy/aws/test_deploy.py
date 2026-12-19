"""Exercise failed-release rollback without Docker, AWS access, or production paths."""
import os
import io
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError

import smoke


def test_failed_release_restores_previous_files():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        commands = root / 'bin'
        commands.mkdir()
        original = {
            'release.env': 'APP_IMAGE=old-image\nAPP_URL=https://old.example\nAPP_HOST=old.example\n',
            'compose.yaml': 'old-compose\n',
            'Caddyfile': 'old-caddy\n',
            'app.env': 'old-configuration\n',
            'runtime.env': 'EVOLUTION_API_KEY=test\nWHATSAPP_WEBHOOK_SECRET=test\nPOSTGRES_PASSWORD=test\n',
        }
        for name, content in original.items():
            (root / name).write_text(content)
        stubs = {
            'aws': '#!/bin/sh\nprintf "new-configuration\\n"\n',
            'docker': '''#!/bin/sh
if [ "$1" = run ]; then printf 'new-compose\\n'; exit 0; fi
if [ "${APP_IMAGE:-}" = new-image ]; then exit 1; fi
grep -q APP_IMAGE=old-image release.env
''',
        }
        for name, source in stubs.items():
            path = commands / name
            path.write_text(source)
            path.chmod(0o700)
        script = Path(__file__).with_name('deploy.sh').read_text()
        script = script.replace('/opt/cheppu', str(root)).replace('/var/lock/cheppu-deploy.lock', str(root / 'lock'))
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True, env={
            **os.environ, 'PATH': str(commands) + os.pathsep + os.environ['PATH'],
            'APP_IMAGE': 'new-image', 'APP_URL': 'https://new.example',
            'APP_ENV_PARAMETER': '/test/env', 'AWS_REGION': 'ap-south-2',
        })
        assert result.returncode == 1, result.stdout + result.stderr
        assert 'Restored the previous app release.' in result.stdout, result.stdout + result.stderr
        for name, content in original.items():
            assert (root / name).read_text() == content, name


def test_healthy_release_removes_old_images_but_keeps_previous():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        commands = root / 'bin'
        commands.mkdir()
        files = {
            'release.env': 'APP_IMAGE=old-image\nAPP_URL=https://old.example\nAPP_HOST=old.example\n',
            'compose.yaml': 'old-compose\n',
            'Caddyfile': 'old-caddy\n',
            'app.env': 'old-configuration\n',
            'runtime.env': 'EVOLUTION_API_KEY=test\nWHATSAPP_WEBHOOK_SECRET=test\nPOSTGRES_PASSWORD=test\n',
        }
        for name, content in files.items():
            (root / name).write_text(content)
        log = root / 'docker.log'
        stubs = {
            'aws': '#!/bin/sh\nprintf "new-configuration\\n"\n',
            'curl': '#!/bin/sh\nprintf \'{"ok": true}\'\n',
            'docker': f'''#!/bin/sh
printf '%s\\n' "$*" >> {log}
if [ "$1" = run ]; then printf 'new-compose\\n'; exit 0; fi
exit 0
''',
        }
        for name, source in stubs.items():
            path = commands / name
            path.write_text(source)
            path.chmod(0o700)
        script = Path(__file__).with_name('deploy.sh').read_text()
        script = script.replace('/opt/cheppu', str(root)).replace('/var/lock/cheppu-deploy.lock', str(root / 'lock'))
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True, env={
            **os.environ, 'PATH': str(commands) + os.pathsep + os.environ['PATH'],
            'APP_IMAGE': 'new-image', 'APP_URL': 'https://new.example',
            'APP_ENV_PARAMETER': '/test/env', 'AWS_REGION': 'ap-south-2',
        })
        assert result.returncode == 0, result.stdout + result.stderr
        calls = log.read_text().splitlines()
        assert 'create --name cheppu-rollback-image old-image' in calls, calls
        prune = calls.index('image prune --all --force')
        assert prune > calls.index('create --name cheppu-rollback-image old-image'), calls
        assert any(call.startswith('compose') and ' up ' in f' {call} ' for call in calls[:prune]), calls
        assert 'APP_IMAGE=new-image' in (root / 'release.env').read_text()


def test_smoke_retries_startup_connection_reset():
    def response(body, kind='text/html'):
        result = io.BytesIO(body)
        result.headers = {'Content-Type': kind}
        return result

    replies = [ConnectionResetError('starting'), response(b'{"ok": true}', 'application/json')]
    replies += [response(b'<div id="root"></div>') for _ in range(3)]
    replies += [HTTPError('http://test/api/admin/me', 401, 'sign in required', {}, None)]
    with patch.object(smoke, 'urlopen', side_effect=replies), patch.object(smoke.time, 'sleep') as sleep:
        smoke.check('http://test')
        sleep.assert_called_once_with(2)


if __name__ == '__main__':
    test_failed_release_restores_previous_files()
    test_healthy_release_removes_old_images_but_keeps_previous()
    test_smoke_retries_startup_connection_reset()
    print('Failed-release rollback preserved the previous release and credentials.')
