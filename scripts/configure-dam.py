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
PRODUCT_GRID = 'infrastructure/unopim/configure-product-grid.php'


def run(command):
    """Run inside the UnoPim container; return stdout. Errors never echo credentials."""
    result = subprocess.run(['docker', 'compose', 'exec', '-T', 'unopim', *command], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(f'{command[0]} {command[1]} failed: ' + (result.stderr or result.stdout)[-300:])
    return result.stdout


def run_php(script):
    """Copy a tracked PHP helper into the container and return its JSON output."""
    target = '/tmp/' + Path(script).name
    subprocess.run(['docker', 'compose', 'cp', script, 'unopim:' + target], cwd=ROOT,
                   check=True, capture_output=True)
    return json.loads(run(['php', target]))


def configure_product_grid():
    """Grid columns and the shared 'photos' view; view 'missing' until product visuals are imported."""
    return run_php(PRODUCT_GRID)


def main():
    for command in STEPS:
        run(command)
    added = run_php(GRANT)['added']
    grid = configure_product_grid()
    print(f'UnoPim DAM provisioned: root directory, default thumbnails, {added} integration permission(s) added, '
          f"{grid['enabled']} grid column(s) enabled, product view with photos {grid['view']}.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
