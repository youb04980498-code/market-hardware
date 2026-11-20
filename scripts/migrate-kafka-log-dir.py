"""Step 16 (ADR 0023): move an existing Kafka log from the container layer to the kafkadata volume.

Before step 16 the broker wrote to the image default /tmp/kafka-logs, inside the container: the kafkadata
volume stayed empty and recreating the container lost the whole log. docker-compose.yml now sets
KAFKA_LOG_DIRS=/var/lib/kafka/data, so the next `up` recreates the container on the volume. Run this first
(the start scripts do): it copies the existing log to the volume, so that nothing is lost.

    python scripts/migrate-kafka-log-dir.py

Does nothing when there is no Kafka container, when the container already uses the volume, or when its
old log directory is absent. Otherwise: stops the broker cleanly, saves the log to a tar backup, extracts
it into the (empty) volume, verifies every file by MD5 against the backup, and only then recreates the
container. On a mismatch it stops before recreating and restarts the old container, whose log is intact.
"""
import hashlib
import subprocess
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTAINER = 'market-hardware-kafka-1'
VOLUME = 'market-hardware_kafkadata'
IMAGE = 'apache/kafka:4.1.2'
OLD_DIR = '/tmp/kafka-logs'
DATA = '/var/lib/kafka/data'
BACKUPS = ROOT / '.local' / 'kafka-backups'


def docker(*args, check=True, **kwargs):
    result = subprocess.run(['docker', *args], cwd=ROOT, capture_output=True, check=False, **kwargs)
    if check and result.returncode != 0:
        raise SystemExit(f'docker {args[0]} failed: {result.stderr.decode(errors="replace").strip()[:300]}')
    return result


def helper(script, stdin=None):
    """Run a shell script in a throw-away container with the kafkadata volume mounted."""
    return docker('run', '--rm', '-i', '-v', f'{VOLUME}:{DATA}', '--entrypoint', 'sh', IMAGE, '-c', script,
                  stdin=stdin).stdout.decode()


def needs_migration():
    inspected = docker('inspect', '-f', '{{range .Config.Env}}{{println .}}{{end}}', CONTAINER, check=False)
    if inspected.returncode != 0:
        print('No Kafka container: nothing to migrate.')
        return False
    if f'KAFKA_LOG_DIRS={DATA}' in inspected.stdout.decode():
        print('Kafka already writes to the kafkadata volume.')
        return False
    if docker('cp', f'{CONTAINER}:{OLD_DIR}/meta.properties', '-', check=False).returncode != 0:
        print(f'No log in {OLD_DIR}: nothing to migrate.')
        return False
    return True


def backup_digests(path):
    digests = {}
    with tarfile.open(path) as archive:
        for member in archive.getmembers():
            if member.isfile():
                name = member.name.split('/', 1)[1]
                digests[name] = hashlib.md5(archive.extractfile(member).read()).hexdigest()
    return digests


def volume_digests():
    digests = {}
    for line in helper(f'cd {DATA} && find . -type f -exec md5sum {{}} +').splitlines():
        digest, name = line.split(maxsplit=1)
        digests[name.removeprefix('./')] = digest
    return digests


def main():
    if not needs_migration():
        return 0
    if helper(f'ls -A {DATA}').strip():
        raise SystemExit(f'{VOLUME} is not empty: refusing to mix two logs. Inspect it before migrating.')
    print('Stopping Kafka cleanly...')
    docker('compose', 'stop', 'kafka')
    BACKUPS.mkdir(parents=True, exist_ok=True)
    backup = BACKUPS / f'kafka-logs-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.tar'
    with backup.open('wb') as handle:
        subprocess.run(['docker', 'cp', f'{CONTAINER}:{OLD_DIR}', '-'], cwd=ROOT, stdout=handle, check=True)
    print(f'Backup: {backup} ({backup.stat().st_size / 2**20:.0f} MiB)')
    with backup.open('rb') as handle:
        helper(f'tar -x -C {DATA} --strip-components=1', stdin=handle)
    expected, copied = backup_digests(backup), volume_digests()
    if expected != copied:
        docker('compose', 'start', 'kafka')
        raise SystemExit(f'Copy differs from the backup ({len(expected)} vs {len(copied)} files): old container '
                         'restarted unchanged; the volume content must be inspected before retrying.')
    print(f'{len(copied)} files copied and verified (MD5). Recreating Kafka on the volume...')
    docker('compose', '--profile', 'streaming', 'up', '-d', '--no-deps', '--wait', '--wait-timeout', '180', 'kafka')
    print('Kafka now writes to the kafkadata volume. The backup can be deleted once the platform is verified.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
