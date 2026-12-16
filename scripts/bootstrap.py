"""One-command start of the whole platform, first installation or restart (called by demarrer.ps1 / demarrer.sh).

First run on a fresh clone: generates local secrets, starts the stores and UnoPim, loads the tracked seed,
configures the PIM, commerce, Kafka topics and analytics, then starts every profile and imports the product
photos. Each initialization
stage records a marker under .local/bootstrap/ once it succeeds, so a rerun after a failure resumes at the
failed stage and a later run only restarts the platform. Never deletes containers, volumes or data, and
never prints a secret.

    python scripts/bootstrap.py [--ia]
"""
import argparse
import base64
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / '.env'
PIM_ENV = ROOT / 'infrastructure' / 'unopim' / '.env'
STATE = ROOT / '.local' / 'bootstrap'
PROJECT = 'market-hardware'
PROFILES = ['catalog', 'commerce', 'streaming', 'analytics', 'frontend', 'monitoring']
PORTS = [3000, 5432, 6379, 7474, 7687, 8000, 8025, 8080, 9000, 9001, 9090, 9092, 9093, 16686, 27017]
ROOT_SECRETS = ['POSTGRES_PASSWORD', 'MONGO_ROOT_PASSWORD', 'MINIO_ROOT_PASSWORD', 'GRAFANA_ADMIN_PASSWORD',
                'NEO4J_PASSWORD']
TOPICS = ['market.auth.v1', 'market.orders.v1', 'market.inventory.v1', 'market.payments.v1']
# Keys written by the last initialization stages: an .env holding them belongs to a finished installation.
INSTALLED_KEYS = ['JWT_SECRET', 'UNOPIM_CLIENT_ID', 'LAKEHOUSE_BATCH_SECRET_KEY', 'PG_MONITOR_PASSWORD']


class StageError(Exception):
    pass


def run(*cmd, check=True):
    print('  > ' + ' '.join(cmd), flush=True)
    result = subprocess.run(cmd, cwd=ROOT, check=False)
    if check and result.returncode:
        raise StageError(f'command failed (exit {result.returncode}): ' + ' '.join(cmd))
    return result.returncode


def compose(*args):
    return run('docker', 'compose', *args)


def python(script, *args):
    return run(sys.executable, script, *args)


def read_env(path):
    values = {}
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip().strip('\'"')
    return values


def docker_lines(*args):
    out = subprocess.run(['docker', *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line.strip()]


def existing_volumes():
    labelled = docker_lines('volume', 'ls', '-q', '--filter', 'label=com.docker.compose.project=' + PROJECT)
    named = [v for v in docker_lines('volume', 'ls', '--format', '{{.Name}}') if v.startswith(PROJECT + '_')]
    return sorted(set(labelled + named))


def prepare_environment():
    """Create .env and the UnoPim .env with generated secrets, only before any volume exists."""
    placeholders = [key for key in ROOT_SECRETS if read_env(ENV).get(key, '').startswith('REPLACE_')]
    if ENV.exists() and PIM_ENV.exists() and not placeholders:
        return
    if existing_volumes():
        sys.exit('Market Hardware volumes already exist but .env or infrastructure/unopim/.env is missing or '
                 'incomplete.\nRestore the original files: new passwords would not match the existing databases.')
    if not ENV.exists():
        ENV.write_text((ROOT / '.env.example').read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
    text = ENV.read_text(encoding='utf-8')
    for key in ROOT_SECRETS:
        text = text.replace(key + '=REPLACE_' + key, key + '=' + secrets.token_urlsafe(36))
    ENV.write_text(text, encoding='utf-8', newline='\n')
    if not PIM_ENV.exists():
        pim = (PIM_ENV.parent / '.env.example').read_text(encoding='utf-8')
        pim = pim.replace('REPLACE_UNOPIM_DB_PASSWORD', secrets.token_urlsafe(36))
        pim = pim.replace('APP_KEY=\n', 'APP_KEY=base64:' + base64.b64encode(secrets.token_bytes(32)).decode() + '\n')
        PIM_ENV.write_text(pim, encoding='utf-8', newline='\n')
    print('Local secrets generated in .env and infrastructure/unopim/.env (never committed, never displayed).')


def check_ports():
    if docker_lines('ps', '-q', '--filter', 'label=com.docker.compose.project=' + PROJECT):
        return  # the platform is already running and owns these ports
    busy = []
    for port in PORTS:
        with socket.socket() as sock:
            sock.settimeout(0.3)
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                busy.append(port)
    if busy:
        sys.exit('Ports already in use on this machine: {}.\nStop the program using them (another database, '
                 'another Docker project...) then rerun.'.format(', '.join(map(str, busy))))


def set_env(key, value):
    from dotenv import set_key
    set_key(str(ENV), key, value)


def stage_seed():
    python('data/scripts/validate_dataset.py')
    python('data/seeds/phase2.py', 'all')


def stage_pim_admin():
    """Human UnoPim administrator for the PIM screens; optional, so a failure only prints a warning."""
    env = read_env(ENV)
    email = env.get('PIM_ADMIN_EMAIL') or 'pim.admin@example.test'
    password = env.get('PIM_ADMIN_PASSWORD') or secrets.token_urlsafe(16) + 'Aa1!'
    set_env('PIM_ADMIN_EMAIL', email)
    set_env('PIM_ADMIN_PASSWORD', password)
    print('  > docker compose exec unopim php artisan unopim:user:create --admin (password not shown)', flush=True)
    result = subprocess.run(['docker', 'compose', 'exec', '-T', 'unopim', 'php', 'artisan', 'unopim:user:create',
                             '--no-interaction', '--admin', '--name=Market Hardware Admin', '--email=' + email,
                             '--password=' + password, '--ui_locale=en_US', '--timezone=Europe/Paris'],
                            cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode:
        print('  WARNING: UnoPim administrator not created; create it later with\n'
              '  docker compose exec unopim php artisan unopim:user:create --admin', flush=True)


def stage_catalog():
    python('scripts/configure-catalog.py')
    python('scripts/configure-dam.py')
    python('scripts/configure-media.py')
    python('scripts/configure-invoices.py')
    compose('--profile', 'catalog', 'up', '-d', '--build', '--wait', '--wait-timeout', '600',
            'catalog-graphql', 'traefik', 'product-sync')


def stage_commerce():
    python('scripts/configure-commerce.py')
    set_env('KAFKA_ENABLED', '1')
    compose('--profile', 'catalog', '--profile', 'commerce', 'up', '-d', '--build', '--wait', '--wait-timeout',
            '600', 'auth', 'inventory', 'orders', 'payments', 'checkout-saga', 'outbox-publisher', 'traefik',
            'product-sync')


def stage_topics():
    for topic in TOPICS:
        compose('exec', '-T', 'kafka', '/opt/kafka/bin/kafka-topics.sh', '--bootstrap-server', 'localhost:19092',
                '--create', '--if-not-exists', '--topic', topic, '--partitions', '1', '--replication-factor', '1')
    python('scripts/configure-kafka-retention.py')


def stage_analytics():
    python('scripts/configure-analytics.py')
    python('scripts/configure-lakehouse-access.py')
    compose('--profile', 'analytics', 'up', '-d', '--build', '--no-deps', '--wait', '--wait-timeout', '900',
            'analytics-worker')
    # The analytics API answers 503 until this on-demand job has published the first serving release.
    compose('--profile', 'batch', 'run', '--rm', 'lakehouse-batch')


STAGES = [('seed', stage_seed), ('pim-admin', stage_pim_admin), ('catalog', stage_catalog),
          ('commerce', stage_commerce), ('kafka-topics', stage_topics), ('analytics', stage_analytics)]


def start_platform(with_ai):
    python('scripts/configure-operations.py')
    python('scripts/configure-analytics.py')
    profiles = [arg for p in PROFILES for arg in ('--profile', p)]
    compose(*profiles, 'up', '-d', '--build', '--wait', '--wait-timeout', '900')
    # Bind-mounted configuration files are not always reloaded on Windows: restart their readers once.
    compose('restart', 'traefik', 'prometheus', 'grafana')
    if with_ai:
        model = read_env(ENV).get('OLLAMA_MODEL') or 'qwen2.5:1.5b'
        compose('--profile', 'ai', 'up', '-d', '--wait', '--wait-timeout', '300', 'ollama')
        compose('exec', '-T', 'ollama', 'ollama', 'pull', model)


def product_photos():
    """Route the tracked photo library to the products through the PIM (data/seeds/product_photos.py).

    Runs once per machine, also on an installation older than this step; products already showing their
    photo are skipped, so it is safe on a machine that has them. Photos are optional: a failure only warns."""
    marker = STATE / 'photos.ok'
    if marker.exists():
        return
    print('\n[photos] Product photos (first time: about 10 minutes)', flush=True)
    try:
        python('data/seeds/product_photos.py', 'stage')
        python('data/seeds/product_photos.py', 'ingest')
    except StageError as error:
        print(f'  WARNING: product photos not imported ({error}); rerun the start script to retry.', flush=True)
        return
    marker.touch()


def wait_http(url, seconds=180):
    import http.client
    import urllib.request
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return True
        except (OSError, http.client.HTTPException):
            time.sleep(3)
    return False


def summary():
    env = read_env(ENV)
    shop = wait_http('http://localhost:8080/')
    print('\n=== Market Hardware is running%s ===' % ('' if shop else ' (storefront still starting)'))
    for name, url in [('Storefront', 'http://localhost:8080/'), ('Administration', 'http://localhost:8080/admin'),
                      ('UnoPim (PIM)', 'http://localhost:8000/admin'), ('Grafana', 'http://localhost:3000'),
                      ('Prometheus', 'http://localhost:9090'), ('Jaeger', 'http://localhost:16686'),
                      ('Mailpit', 'http://localhost:8025'), ('MinIO', 'http://localhost:9001'),
                      ('Neo4j', 'http://localhost:7474')]:
        print(f'  {name:<15} {url}')
    print('\nAccounts (passwords are in .env, keys shown in brackets):')
    print('  Shop admin     {} [DEV_ADMIN_PASSWORD]'.format(env.get('DEV_ADMIN_EMAIL', '')))
    print('  Shop customer  {} [DEV_CUSTOMER_PASSWORD]'.format(env.get('DEV_CUSTOMER_EMAIL', '')))
    print('  UnoPim admin   {} [PIM_ADMIN_PASSWORD]'.format(env.get('PIM_ADMIN_EMAIL', '')))
    print('  Grafana        admin [GRAFANA_ADMIN_PASSWORD]')


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--ia', action='store_true', help='also start Ollama and download the assistant model')
    args = parser.parse_args()

    prepare_environment()
    check_ports()
    STATE.mkdir(parents=True, exist_ok=True)
    (ROOT / 'data' / 'volume' / 'generated' / 'neo4j').mkdir(parents=True, exist_ok=True)
    env = read_env(ENV)
    if not any(STATE.iterdir()) and all(env.get(key) for key in INSTALLED_KEYS):
        for name, _ in STAGES:  # installation completed before these markers existed
            (STATE / (name + '.ok')).touch()

    try:
        print('\n[1/3] Stores, Kafka and UnoPim (the first build and PIM boot take a while)', flush=True)
        python('scripts/migrate-kafka-log-dir.py')  # no-op unless an old Kafka container must be migrated
        compose('--profile', 'kafka', 'up', '-d', '--build', '--wait', '--wait-timeout', '900')
        python('scripts/verify-infrastructure.py')
        print('\n[2/3] One-time initialization', flush=True)
        for name, stage in STAGES:
            marker = STATE / (name + '.ok')
            if marker.exists():
                print(f'  {name}: already done')
                continue
            print(f'  {name}: running', flush=True)
            stage()
            marker.touch()
        print('\n[3/3] Whole platform', flush=True)
        start_platform(args.ia)
        product_photos()
    except StageError as error:
        sys.exit(f'\nFAILED: {error}\nFix the cause (see `docker compose ps -a` and `docker compose logs <service>`), '
                 'then rerun: finished stages are skipped.')
    summary()


if __name__ == '__main__':
    main()
