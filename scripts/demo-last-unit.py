"""Live jury demonstration: two customers buy the very last unit at the same instant.

The operator creates an isolated TEST warehouse holding exactly one unit of a product, then the
two development customers (DEV_CUSTOMER_* and DEV_OTHER_*) submit their checkout simultaneously
through the gateway. PostgreSQL reserves stock with one atomic conditional UPDATE
(``quantity - reserved_quantity >= requested``), so exactly one checkout wins the unit and pays;
the other is rejected before any payment is attempted (Saga failure INVENTORY_REJECTED).
Finally the script proves that no unit was oversold and that the loser was never charged.

Only public APIs are used; the TEST warehouse keeps the demonstration out of operational KPIs.
No credential is printed.
"""
import argparse
import sys
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def login(http, username, password):
    response = http.post('/api/auth/login', json={'username': username, 'password': password})
    response.raise_for_status()
    return {'Authorization': 'Bearer ' + response.json()['access_token']}


def wait_complete(http, headers, order_id, timeout=60):
    deadline = time.monotonic() + timeout
    while True:
        order = http.get(f'/api/orders/{order_id}', headers=headers).raise_for_status().json()
        if order['complete'] or time.monotonic() > deadline:
            return order
        time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--base-url', default='http://localhost:8080')
    parser.add_argument('--product-id', type=int, default=1001)
    args = parser.parse_args()
    env = dotenv_values(ROOT / '.env')
    missing = [k for k in ('DEV_ADMIN_EMAIL', 'DEV_ADMIN_PASSWORD', 'DEV_CUSTOMER_EMAIL', 'DEV_CUSTOMER_PASSWORD',
                           'DEV_OTHER_EMAIL', 'DEV_OTHER_PASSWORD') if not env.get(k)]
    if missing:
        sys.exit('Missing in .env: ' + ', '.join(missing) + ' (run scripts/start-commerce.ps1).')
    http = httpx.Client(base_url=args.base_url, timeout=60)
    admin = login(http, env['DEV_ADMIN_EMAIL'], env['DEV_ADMIN_PASSWORD'])
    customers = {'Client A': login(http, env['DEV_CUSTOMER_EMAIL'], env['DEV_CUSTOMER_PASSWORD']),
                 'Client B': login(http, env['DEV_OTHER_EMAIL'], env['DEV_OTHER_PASSWORD'])}

    stamp = datetime.now(UTC).strftime('%H:%M:%S')
    warehouse = http.post('/api/inventory/warehouses', headers=admin, json={
        'name': f'Demo derniere unite {stamp}', 'city': 'Demo', 'capacity_units': 10, 'classification': 'TEST'}
    ).raise_for_status().json()['warehouse_id']
    http.post('/api/inventory/adjustments', headers={**admin, 'Idempotency-Key': str(uuid.uuid4())}, json={
        'product_id': args.product_id, 'warehouse_id': warehouse, 'delta': 1, 'reason': 'Demo: one last unit'}
    ).raise_for_status()
    print(f'1. Entrepot de demo {warehouse} : 1 seule unite du produit {args.product_id}.')

    barrier = threading.Barrier(len(customers))
    results = {}

    def buy(name):
        headers = {**customers[name], 'Idempotency-Key': 'demo-' + uuid.uuid4().hex}
        barrier.wait()  # Both requests leave at the same instant.
        sent = time.perf_counter()
        response = http.post('/api/orders', headers=headers, json={
            'items': [{'product_id': args.product_id, 'quantity': 1}], 'warehouse_id': warehouse})
        results[name] = (response, time.perf_counter() - sent)

    threads = [threading.Thread(target=buy, args=(name,)) for name in customers]
    print('2. Les deux clients valident leur panier exactement au meme moment...')
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    outcome = {}
    for name, (response, elapsed) in results.items():
        response.raise_for_status()
        order = wait_complete(http, customers[name], response.json()['order_id'])
        outcome[name] = order
        saga = order.get('saga') or {}
        verdict = ('GAGNE : unite reservee et payee' if order['status'] == 'PAID'
                   else 'REFUSE : rupture de stock, aucun paiement' if saga.get('failure_code') == 'INVENTORY_REJECTED'
                   else 'statut ' + order['status'])
        print(f'   {name} -> commande {order["order_id"]} : {order["status"]} '
              f'({saga.get("failure_code") or "ok"}) en {elapsed * 1000:.0f} ms -> {verdict}')

    stock = http.get(f'/api/inventory/products/{args.product_id}/warehouses', headers=admin).raise_for_status().json()
    rows = stock['items'] if isinstance(stock, dict) else stock
    row = next((r for r in rows if r['warehouse_id'] == warehouse), {})
    statuses = sorted(o['status'] for o in outcome.values())
    loser = next((o for o in outcome.values() if o['status'] != 'PAID'), None)
    loser_payment = (loser or {}).get('saga', {}).get('payment_id') if loser else None
    print(f'3. Stock final : quantite {row.get("quantity")}, reservee {row.get("reserved_quantity")} (jamais negatif).')
    print(f'   Paiement du perdant : {"aucun" if loser and not loser_payment else loser_payment}.')
    ok = statuses == ['PAID', 'PAYMENT_FAILED'] and row.get('quantity') == 0 and row.get('reserved_quantity') == 0 \
        and loser is not None and not loser_payment
    print('RESULTAT :', 'PASS - un seul gagnant, pas de survente, perdant non debite' if ok else 'ECHEC - verifier ci-dessus')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
