"""Idempotent DAM provisioning inside UnoPim: root directory and default thumbnails.

The DAM tables are created by the UnoPim entrypoint migrations. This script only
adds what migrations do not: the seeded root directory and the default images
published to the shared storage volume. Safe to run again.
"""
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


def run(command):
    result = subprocess.run(['docker', 'compose', 'exec', '-T', 'unopim', *command], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(f'{command[0]} {command[1]} failed: ' + (result.stderr or result.stdout)[-300:])


def main():
    for command in STEPS:
        run(command)
    print('UnoPim DAM root directory and default thumbnails provisioned.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
