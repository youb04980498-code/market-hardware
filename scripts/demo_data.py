"""Live demonstration for the jury, data platform part (steps 12 to 18), on the running platform.

Read-only by default: no service is stopped, nothing is written to the lakehouse, the PIM or the shop.
  1. streaming: clicks arrive in the lakehouse while we watch (Kafka -> Spark -> Delta, steps 8 and 14);
  2. storage/compute decoupling: no batch or SQL engine is running; DuckDB answers on the same Delta tables (12);
  3. data contracts: interfaces checked against their contracts, last live guarantees (13);
  4. Kappa replay: the log is complete and kept; a replay onto the live lakehouse is refused (16);
  5. single points of failure: static rules, and with --with-outage Kafka is stopped 20 s while orders are
     still accepted and paid, then the outbox publishes everything (17);
  6. reverse ETL: the best-seller plan computed from the lakehouse (dry run) and what the shop serves (18).

The only optional side effects: --with-outage stops Kafka 20 s and places 3 orders in a TEST warehouse it creates
(the step 6 load-test journeys), exactly like scripts/spof-drill.py.

Usage (repository root, platform running):
    python scripts/demo_data.py                 # pauses before each part
    python scripts/demo_data.py --auto          # no pause (tests/integration/test_demo_data.py)
    python scripts/demo_data.py --with-outage   # adds the Kafka outage of part 5
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8080'
CLICKS = 'SELECT count(*) AS clicks, max(event_time) AS last_click FROM clickstream'


def compose(*args, check=True):
    result = subprocess.run(['docker', 'compose', *args], cwd=ROOT, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', check=False)
    if check and result.returncode != 0:
        raise SystemExit(f'docker compose {args[0]} failed: {result.stderr.strip()[-300:]}')
    return result


def sql(statement):
    """One read-only question to the on-demand DuckDB engine (it starts, answers and exits)."""
    out = compose('--profile', 'sql', 'run', '--rm', 'lakehouse-sql', '--format', 'json', statement).stdout
    return json.loads(next(line for line in reversed(out.splitlines()) if line.startswith('{')))


def graphql(query, variables=None):
    return httpx.post(BASE + '/graphql', json={'query': query, 'variables': variables or {}}, timeout=30,
                      trust_env=False).json()['data']


def load_module(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Demo:
    def __init__(self, auto=False, with_outage=False):
        self.auto, self.with_outage, self.result = auto, with_outage, {}

    def part(self, number, title, say):
        print(f'\n=== {number}. {title}')
        for line in say:
            print(f'   À dire : {line}')
        if not self.auto:
            input('   [Entrée] pour lancer… ')

    def streaming(self):
        self.part(1, 'Les clics arrivent dans le lake en direct (étapes 8 et 14)', [
            'Le générateur de clics publie dans Kafka ; Spark Streaming les écrit en Delta sur MinIO, en continu.',
            'Chaque worker compacte ses propres petits fichiers : cette question prenait 34 s, elle prend 0,25 s.'])
        first = sql(CLICKS)
        time.sleep(0 if self.auto else 20)
        second = sql(CLICKS)
        before, after = first['rows'][0][0], second['rows'][0][0]
        count = lambda value: f'{value:,}'.replace(',', ' ')
        print(f'   {count(before)} clics, puis {count(after)} quelques secondes plus tard '
              f'(dernier : {second["rows"][0][1]}) ; requête {second["query_s"]} s')
        self.result['clicks'] = (before, after)

    def decoupling(self):
        self.part(2, 'Stockage et calcul séparés (étape 12)', [
            'Les données restent dans MinIO ; le calcul ne tourne que quand on en a besoin.',
            'Le recalcul complet est un conteneur qui démarre, publie et disparaît : 0 Mo entre deux passages.'])
        running = compose('ps', '--format', '{{.Service}}').stdout.split()
        idle = [s for s in ('lakehouse-batch', 'lakehouse-sql', 'reverse-etl') if s not in running]
        print(f'   Moteurs à la demande qui ne tournent pas en ce moment : {", ".join(idle)}')
        top = sql('SELECT name, category, sum(units_sold) AS units FROM product_performance GROUP BY ALL '
                  'ORDER BY units DESC LIMIT 3')
        for name, category, units in top['rows']:
            print(f'   {units:>6} unités  {category:<12} {name}')
        print(f'   DuckDB, compte en lecture seule : {top["query_s"]} s de requête, {top["peak_rss_mb"]} Mo')
        self.result['idle_engines'] = idle

    def contracts(self):
        self.part(3, 'Contrats de données (étape 13)', [
            'Chaque produit de données a un propriétaire, des garanties chiffrées et une politique de version.',
            'La CI refuse un champ renommé sans nouvelle version ; la mesure en direct a trouvé 5,91 % de CA classé.'])
        out = subprocess.run([sys.executable, 'scripts/check-data-contracts.py'], cwd=ROOT, capture_output=True,
                             text=True, encoding='utf-8', check=False).stdout.strip().splitlines()[-1]
        print('   ' + out)
        live = json.loads((ROOT / 'docs/evidence/etape13-contrats/live-after.json').read_text(encoding='utf-8'))
        checks = [g for p in live['products'].values() for g in p['guarantees']]
        print(f'   Dernière mesure en direct : {sum(g["status"] == "PASS" for g in checks)}/{len(checks)} garanties tenues')
        self.result['contracts'] = out

    def replay(self):
        self.part(4, 'Rejeu Kafka, architecture Kappa (étape 16)', [
            'Un seul code de traitement : pour recalculer, on relit le journal avec les règles du streaming.',
            'Le rejeu a reconstruit 68 279 événements identiques au lake ; le journal est sur un volume et conservé.'])
        kafka = compose('exec', '-T', 'kafka', 'sh', '-c', 'for t in market.orders.v1 market.payments.v1; do '
                        '/opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:19092 --topic $t --time -2; '
                        '/opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:19092 --topic $t --time -1; done')
        print('   Premier et dernier offset : ' + ' '.join(kafka.stdout.split()))
        refused = compose('--profile', 'batch', 'run', '--rm', '--no-deps', '--entrypoint', 'python', 'lakehouse-batch',
                          '-m', 'market_lakehouse.replay', '--target-bucket', 'market-lakehouse', check=False)
        verdict = next((line for line in refused.stdout.splitlines() if line.startswith('{')), refused.stderr[-200:])
        print(f'   Rejeu vers le lake de production : {verdict}')
        self.result['replay_refused'] = 'REPLAY_TARGET_IS_LIVE' in verdict

    def outage(self):
        self.part(5, 'Points uniques de défaillance (étape 17)', [
            '39 services, chacun en une instance : on a arrêté les 13 principaux un par un, 0 commande perdue.',
            'Seuls la passerelle, le catalogue et le stock bloquent l\'achat ; Kafka peut tomber sans effet client.'])
        static = subprocess.run([sys.executable, 'scripts/check-spof.py'], cwd=ROOT, capture_output=True, text=True,
                                encoding='utf-8', check=False).stdout.strip().splitlines()
        print('   ' + static[-1])
        if not self.with_outage:
            print('   (panne de Kafka en direct : relancer avec --with-outage)')
            return
        lt = load_module('load_test', 'load-test.py')
        config = dotenv_values(ROOT / '.env')
        tokens, wid, _products = lt.prepare(config, argparse.Namespace(label='demo-data'))
        compose('stop', 'kafka')
        print('   Kafka arrêté. Trois commandes pendant la panne :')
        orders = []
        for _ in range(3):
            response = httpx.post(BASE + '/api/orders', timeout=30, trust_env=False,
                                  json={'items': [{'product_id': lt.CHECKOUT_PRODUCT, 'quantity': 1}], 'warehouse_id': wid},
                                  headers={'Authorization': 'Bearer ' + tokens[0], 'Idempotency-Key': str(uuid4())})
            orders.append(response.json().get('order_id'))
            print(f'     HTTP {response.status_code}, commande {orders[-1]}')
        time.sleep(0 if self.auto else 10)
        compose('start', 'kafka')
        print('   Kafka redémarré ; statut des commandes une fois les événements publiés :')
        deadline, statuses = time.monotonic() + 120, {}
        while time.monotonic() < deadline:
            statuses = {o: httpx.get(f'{BASE}/api/orders/{o}', headers={'Authorization': 'Bearer ' + tokens[0]},
                                     timeout=30, trust_env=False).json().get('status') for o in orders}
            if all(s not in (None, 'PENDING', 'STOCK_RESERVED') for s in statuses.values()):
                break
            time.sleep(3)
        print('     ' + ', '.join(f'{o} : {s}' for o, s in statuses.items()))
        self.result['outage_orders'] = statuses

    def reverse_etl(self):
        self.part(6, 'Reverse ETL : du lake à la boutique (étape 18)', [
            'Les meilleures ventes sont calculées dans le lake et renvoyées au PIM, source de vérité du catalogue.',
            'product-sync les publie comme toute révision approuvée : environ 32 s du lake à la boutique.'])
        dry = compose('--profile', 'reverse-etl', 'run', '--rm', 'reverse-etl', '--dry-run', check=False).stdout
        report = json.loads(dry[dry.index('{'):]) if '{' in dry else {}
        if report.get('status') == 'COMPLETE':
            print(f'   Essai sans écriture : {report["best_sellers"]} meilleures ventes, {report["changes"]} changement(s) '
                  f'à écrire, publication de {report["release"]["age_hours"]} h')
        else:
            print(f'   Essai : {report or dry[-200:]}  (une publication de plus de 24 h est refusée : relancer le batch)')
        top = graphql('{products(category:CPU,pageSize:3,sort:BESTSELLERS){items{name salesRank bestseller}}}')
        for item in top['products']['items']:
            print(f'   n°{item["salesRank"]}  {item["name"]}')
        print('   Boutique : http://127.0.0.1:8080/ (accueil) et /shop?sort=bestsellers')
        self.result['bestsellers'] = [i['name'] for i in top['products']['items'] if i['bestseller']]

    def run(self):
        httpx.get(BASE + '/api/orders/health', timeout=10, trust_env=False).raise_for_status()
        for step in (self.streaming, self.decoupling, self.contracts, self.replay, self.outage, self.reverse_etl):
            step()
        print('\nFin du volet données.')
        return self.result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--auto', action='store_true', help='no pause between parts')
    parser.add_argument('--with-outage', action='store_true', help='stop Kafka 20 s in part 5 (orders still paid)')
    args = parser.parse_args()
    Demo(args.auto, args.with_outage).run()
    return 0


if __name__ == '__main__':
    sys.exit(main())
