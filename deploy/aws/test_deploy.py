"""Exercise failed-release rollback without Docker, AWS access, or production paths."""
import os
from pathlib import Path
import subprocess
import tempfile


def test_failed_release_restores_previous_files():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        commands = root / 'bin'
        commands.mkdir()
        original = {
            'release.env': 'APP_IMAGE=old-image\nAPP_URL=https://old.example\n',
            'compose.yaml': 'old-compose\n',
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


if __name__ == '__main__':
    test_failed_release_restores_previous_files()
    print('Failed-release rollback preserved the previous release and credentials.')
