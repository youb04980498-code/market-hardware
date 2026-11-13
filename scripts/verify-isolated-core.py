"""Fresh core volumes only; never runs production Compose or edits its environment."""
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from data.seeds import phase2
    project = 'market-core-check-' + secrets.token_hex(4)
    work = ROOT / '.local' / project
    work.mkdir(parents=True)
    config = json.loads(subprocess.check_output(['docker', 'compose', 'config', '--format', 'json'], cwd=ROOT))
    secret = secrets.token_hex(24)
    definitions = {
        'postgres': (5432, {'POSTGRES_USER': 'market_admin', 'POSTGRES_PASSWORD': secret}, '/var/lib/postgresql/data'),
        'mongo': (27017, {'MONGO_INITDB_ROOT_USERNAME': 'market_admin', 'MONGO_INITDB_ROOT_PASSWORD': secret}, '/data/db'),
        'neo4j': (7474, {'NEO4J_AUTH': 'neo4j/' + secret, 'NEO4J_server_memory_heap_initial__size': '256m', 'NEO4J_server_memory_heap_max__size': '256m', 'NEO4J_server_memory_pagecache_size': '128m'}, '/data'),
    }
    services = {name: {'image': config['services'][name]['image'], 'environment': env,
                       'ports': [f'127.0.0.1::{port}'], 'volumes': [f'{name}data:{mount}']}
                for name, (port, env, mount) in definitions.items()}
    path = work / 'compose.json'
    path.write_text(json.dumps({'services': services, 'volumes': {name + 'data': {} for name in services}}))
    command = ['docker', 'compose', '-p', project, '-f', str(path)]
    # Unique project, new named volumes, random loopback ports; no includes or explicit production names.
    try:
        subprocess.run(command + ['up', '-d'], check=True)
        ports = {name: subprocess.check_output(command + ['port', name, str(port)], text=True).strip().rsplit(':', 1)[1]
                 for name, (port, _, _) in definitions.items()}
        (work / '.env').write_text(f'POSTGRES_DB=market_db\nPOSTGRES_USER=market_admin\nPOSTGRES_PASSWORD={secret}\nPOSTGRES_PORT={ports["postgres"]}\nMONGO_ROOT_USER=market_admin\nMONGO_ROOT_PASSWORD={secret}\nMONGO_PORT={ports["mongo"]}\nNEO4J_PASSWORD={secret}\nNEO4J_HTTP_URL=http://127.0.0.1:{ports["neo4j"]}\n')
        phase2.ROOT = work  # Generated service logins stay in the isolated environment; DATA stays tracked source.
        for attempt in range(90):
            try:
                with phase2.pg('postgres') as conn:
                    conn.execute('SELECT 1')
                with phase2.mongo() as client:
                    client.admin.command('ping')
                phase2.query('RETURN 1 AS ready')
                break
            except Exception:  # noqa: BLE001 -- bounded readiness probe across three drivers
                if attempt == 89:
                    raise RuntimeError('Isolated core readiness timed out') from None
                time.sleep(2)
        sys.argv = ['phase2.py', 'all']
        phase2.main()
        def counts():
            with phase2.pg() as conn:
                tables = ['orders.customers', 'orders.orders', 'orders.order_items', 'inventory.stock', 'payments.payments']
                sql = {table: conn.execute('SELECT count(*) AS n FROM ' + table).fetchone()['n'] for table in tables}
            with phase2.mongo() as client:
                sql['products'] = client.market_catalog.products.count_documents({})
            sql['edges'] = phase2.query('MATCH ()-[r]->() RETURN count(r) AS n')[0]['n']
            return sql
        first = counts()
        phase2.main()
        if counts() != first or first['products'] != 42 or first['edges'] != 163:
            raise RuntimeError('Seed baseline or repeat-import counts differ')
        (work / 'result.json').write_text(json.dumps({'status': 'PASS', 'scope': 'fresh core databases, migrations, seed twice', 'counts': first}, indent=2))
        print('PASS isolated core bootstrap and repeat import:', first)
    finally:
        subprocess.run(command + ['stop'], check=False)
        print('Isolated containers stopped; volumes and private diagnostics retained under', work)


if __name__ == '__main__':
    main()
