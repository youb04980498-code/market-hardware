"""Step 17 (ADR 0024): single points of failure, read from the resolved Compose configuration.

Blocking rules (exit code 1), checked in CI:
  STATE_OUTSIDE_VOLUME  a stateful image writes its data to a directory that no volume covers: the data is
                        lost whenever the container is recreated (the Kafka defect found at step 16);
  NO_RESTART_POLICY     a long-running service that is not restarted after a crash.
Reported, not blocking: services without a health check, and the impact matrix -- for each component, the
services that depend on it directly or through another one (its blast radius), all of them single instances.

Usage (repository root):
    python scripts/check-spof.py [--env-file .env.example] [--write docs/evidence/etape17-spof/inventaire.md]
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Run once and exit by design: no restart policy expected.
ON_DEMAND = {'lakehouse-batch', 'lakehouse-sql', 'jaeger-storage-init', 'reverse-etl'}
RESTARTING = {'always', 'unless-stopped', 'on-failure'}


def flag(service, name, default):
    for arg in service.get('command') or []:
        if isinstance(arg, str) and arg.startswith(name + '='):
            return arg.split('=', 1)[1]
    return default


def after(service, word, default):
    command = [a for a in service.get('command') or [] if isinstance(a, str)]
    return command[command.index(word) + 1] if word in command[:-1] else default


def environment(service):
    value = service.get('environment') or {}
    if isinstance(value, list):
        value = dict(item.split('=', 1) if '=' in item else (item, '') for item in value)
    return {k: '' if v is None else str(v) for k, v in value.items()}


# Image name (without registry, tag or digest) -> where that image keeps its state.
DATA_DIRS = {
    'postgres': lambda s: environment(s).get('PGDATA', '/var/lib/postgresql/data'),
    'mongo': lambda s: '/data/db',
    'neo4j': lambda s: '/data',
    'redis': lambda s: '/data',
    'apache/kafka': lambda s: environment(s).get('KAFKA_LOG_DIRS', '/tmp/kafka-logs'),  # the image default
    'minio': lambda s: after(s, 'server', '/data'),
    'elasticsearch': lambda s: '/usr/share/elasticsearch/data',
    'prom/prometheus': lambda s: flag(s, '--storage.tsdb.path', '/prometheus'),
    'prom/alertmanager': lambda s: flag(s, '--storage.path', '/alertmanager'),
    'grafana/grafana': lambda s: '/var/lib/grafana',
    'unopim': lambda s: '/var/www/html/storage',
}


def image_name(service):
    image = str(service.get('image', '')).split('@')[0]
    name = image.rsplit(':', 1)[0] if ':' in image.rsplit('/', 1)[-1] else image
    return name.removeprefix('docker.io/').removeprefix('library/')


def data_dir(service):
    name = image_name(service)
    for key, locate in DATA_DIRS.items():
        if name == key or name.endswith('/' + key) or name.rsplit('/', 1)[-1] == key:
            return locate(service)
    return None


def persisted(service, directory):
    for mount in service.get('volumes') or []:
        target = mount.get('target', '') if isinstance(mount, dict) else str(mount).split(':')[1]
        kind = mount.get('type', 'volume') if isinstance(mount, dict) else 'volume'
        if kind in ('volume', 'bind') and (directory == target or directory.startswith(target.rstrip('/') + '/')):
            return True
    return False


def findings(config):
    found = []
    for name, service in sorted(config['services'].items()):
        directory = None if name in ON_DEMAND else data_dir(service)  # one-shot helpers keep no state
        if directory and not persisted(service, directory):
            detail = (f'{image_name(service)} keeps its state in {directory}, which no volume covers: '
                      'lost when the container is recreated')
            found.append(('STATE_OUTSIDE_VOLUME', name, detail))
        if name not in ON_DEMAND and service.get('restart', 'no') not in RESTARTING:
            found.append(('NO_RESTART_POLICY', name, f'restart: {service.get("restart", "no")}'))
    return found


ADDRESS_KEY = re.compile(r'(HOST|HOSTS|SERVER|SERVERS|ADDR|ADDRESS|ENDPOINT|URL|URI)$')


def addresses(text, other):
    """True when `text` addresses the service `other` as a network host (name:port or //name)."""
    name = re.escape(other)
    return bool(re.search(rf'(?<![\w.-]){name}:\d', text) or re.search(rf'//{name}(?=[:/]|$)', text))


def dependencies(config):
    """service -> the services it calls: depends_on, plus network addresses in its environment and command.

    A declared dependency, not the measured impact of a failure (scripts/spof-drill.py measures that)."""
    names = set(config['services'])
    graph = {}
    for name, service in config['services'].items():
        uses = set(service.get('depends_on') or [])
        variables = environment(service)
        arguments = [str(a) for a in service.get('command') or []]
        for other in names - {name}:
            if (any(addresses(v, other) or (ADDRESS_KEY.search(k) and v.strip() == other) for k, v in variables.items())
                    or any(addresses(a, other) for a in arguments)):
                uses.add(other)
        graph[name] = uses & names
    return graph


def blast_radius(graph):
    """component -> every service that fails or degrades with it (direct and transitive dependents)."""
    dependents = {name: {other for other, uses in graph.items() if name in uses} for name in graph}
    radius = {}
    for name in graph:
        seen, todo = set(), list(dependents[name])
        while todo:
            current = todo.pop()
            if current not in seen:
                seen.add(current)
                todo.extend(dependents[current])
        radius[name] = seen
    return dependents, radius


def matrix(config):
    graph = dependencies(config)
    dependents, radius = blast_radius(graph)
    rows = []
    for name, service in config['services'].items():
        replicas = (service.get('deploy') or {}).get('replicas', 1)
        directory = None if name in ON_DEMAND else data_dir(service)
        rows.append({'service': name, 'replicas': replicas, 'restart': service.get('restart', 'no'),
                     'healthcheck': 'healthcheck' in service and not service['healthcheck'].get('disable'),
                     'state': directory and ('volume' if persisted(service, directory) else 'NOT PERSISTED'),
                     'direct_dependents': sorted(dependents[name]), 'blast_radius': len(radius[name])})
    return sorted(rows, key=lambda r: (-r['blast_radius'], r['service']))


def markdown(rows, problems):
    intro = ('Généré par `python scripts/check-spof.py --write` depuis la configuration Compose résolue. '
             '« Rayon d\'impact » : nombre de services qui en dépendent directement ou par ricochet, d\'après leur '
             'configuration (adresses réseau, `depends_on`). C\'est une dépendance déclarée : l\'impact réel d\'une '
             'panne est mesuré par `scripts/spof-drill.py` (voir le README). Toutes les données des clients passent '
             'par `traefik`, le point d\'entrée unique, qui n\'apparaît pas ici car ses appelants sont hors de Docker.')
    lines = ['# Inventaire des points uniques de défaillance', '', intro, '',
             '| Composant | Instances | Redémarrage | Contrôle de santé | État | Rayon d\'impact | Dépendants directs |',
             '|---|---|---|---|---|---|---|']
    for r in rows:
        lines.append(f"| `{r['service']}` | {r['replicas']} | {r['restart']} | {'oui' if r['healthcheck'] else '**non**'} "
                     f"| {r['state'] or '—'} | {r['blast_radius']} | {', '.join(r['direct_dependents']) or '—'} |")
    lines += ['', f'Règles bloquantes : {len(problems)} écart(s).'] + [f'- `{c}` {s} : {d}' for c, s, d in problems]
    return '\n'.join(lines) + '\n'


def resolved(env_file):
    command = ['docker', 'compose', '--env-file', env_file, '--profile', '*', 'config', '--format', 'json']
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise SystemExit(f'docker compose config failed: {result.stderr.strip()[:300]}')
    return json.loads(result.stdout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--env-file', default='.env' if (ROOT / '.env').exists() else '.env.example')
    parser.add_argument('--write', type=Path)
    args = parser.parse_args(argv)
    config = resolved(args.env_file)
    problems = findings(config)
    rows = matrix(config)
    if args.write:
        (ROOT / args.write).write_text(markdown(rows, problems), encoding='utf-8')
    unchecked = [r['service'] for r in rows if not r['healthcheck'] and r['service'] not in ON_DEMAND]
    print(f'Services: {len(rows)}, all single instance: {all(r["replicas"] == 1 for r in rows)}; '
          f'without health check: {", ".join(unchecked) or "none"}')
    for code, service, detail in problems:
        print(f'FAIL {code} {service}: {detail}')
    print(f'Single points of failure (static): {"PASS" if not problems else "FAIL"}')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
