"""Idempotent DAM provisioning inside UnoPim.

The DAM tables are created by the UnoPim entrypoint migrations. This script only
adds what migrations do not: the seeded root directory, the default images
published to the shared storage volume, and the DAM REST permissions of the
catalogue integration (run after scripts/configure-catalog.py). Safe to run again.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STEPS = [
    ['php', 'artisan', 'db:seed', '--class=Webkul\\DAM\\Database\\Seeders\\DirectoryTableSeeder',
     '--force', '--no-interaction'],
    ['php', 'artisan', 'vendor:publish', '--tag=dam-defaults', '--force', '--no-interaction'],
    ['chown', '-R', 'www-data:www-data', 'storage/app'],
]
GRANT = 'infrastructure/unopim/grant-dam-api.php'


def run(command):
    """Run inside the UnoPim container; return stdout. Errors never echo credentials."""
    result = subprocess.run(['docker', 'compose', 'exec', '-T', 'unopim', *command], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(f'{command[0]} {command[1]} failed: ' + (result.stderr or result.stdout)[-300:])
    return result.stdout


def main():
    for command in STEPS:
        run(command)
    subprocess.run(['docker', 'compose', 'cp', GRANT, 'unopim:/tmp/grant-dam-api.php'], cwd=ROOT,
                   check=True, capture_output=True)
    added = json.loads(run(['php', '/tmp/grant-dam-api.php']))['added']
    print(f'UnoPim DAM provisioned: root directory, default thumbnails, {added} integration permission(s) added.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
