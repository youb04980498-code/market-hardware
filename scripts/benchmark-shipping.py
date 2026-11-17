"""Cost of the shipping-fee rules (step 5b): checkout-shaped order inserts, before and after migration 023.

Runs on the isolated volume database market_volume (200 000 orders). Each round inserts an order with 3 lines in
a transaction, forces the deferred checks (SET CONSTRAINTS ALL IMMEDIATE, what COMMIT runs) and rolls back, so
nothing is written. Small carts (below the free-delivery threshold) and large carts alternate. Reports the
latency per order and the time spent in the order trigger functions (pg_stat_user_functions, track_functions).

Usage (repository root, market_volume loaded):
    python scripts/benchmark-shipping.py before     # migrations up to 022
    python scripts/benchmark-shipping.py after      # after applying 023 and 024
"""
from __future__ import annotations

import json
import platform
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db  # tracked connection helpers

EVIDENCE = ROOT / 'docs/evidence/etape5b-frais-de-port'
ROUNDS = 2000
FUNCTIONS = ('check_order_total', 'check_order_shipping', 'check_order_discount', 'guard_item_snapshot',
             'validate_line_snapshot')


def functions(conn):
    rows = conn.execute('''SELECT funcname, calls, total_time, self_time FROM pg_stat_user_functions
        WHERE schemaname='orders' AND funcname = ANY(%s)''', (list(FUNCTIONS),)).fetchall()
    return {r['funcname']: (r['calls'], r['total_time']) for r in rows}


def main(label):
    with db.pg('market_volume', autocommit=True) as conn:
        has_shipping = conn.execute('''SELECT 1 FROM information_schema.columns
            WHERE table_schema='orders' AND table_name='orders' AND column_name='shipping_cents' ''').fetchone() is not None
        customers = [r['customer_id'] for r in conn.execute('SELECT customer_id FROM orders.customers ORDER BY customer_id LIMIT 500')]
        products = [r['product_id'] for r in conn.execute('''SELECT DISTINCT product_id FROM orders.order_items
            WHERE product_id >= 100001 ORDER BY product_id LIMIT 30''')]
        conn.execute("SET track_functions = 'all'")
        start_functions = functions(conn)
        timings = []
        for index in range(ROUNDS):
            prices = (1500, 990, 700) if index % 2 else (25000, 9900, 4500)  # 31,90 EUR or 394 EUR
            subtotal = sum(prices)
            fee = 590 if has_shipping and subtotal < 10000 else 0
            begin = time.perf_counter()
            with conn.transaction(force_rollback=True):
                columns, values = '(customer_id,status,total_cents)', (customers[index % len(customers)], 'PENDING', subtotal + fee)
                if has_shipping:
                    columns, values = '(customer_id,status,total_cents,shipping_cents)', (*values, fee)
                oid = conn.execute(f'INSERT INTO orders.orders{columns} VALUES({",".join(["%s"] * len(values))}) RETURNING order_id',
                                   values).fetchone()['order_id']
                for line, price in enumerate(prices):
                    conn.execute('''INSERT INTO orders.order_items(order_id,product_id,quantity,unit_price_cents,sku,product_name,
                        currency,publication_version,warehouse_id) VALUES(%s,%s,1,%s,'SKU','Produit','EUR',1,101)''',
                                 (oid, products[(index + line) % len(products)], price))
                conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
            timings.append((time.perf_counter() - begin) * 1000)
        time.sleep(0.6)  # function statistics are flushed by the backend
        conn.execute('SELECT pg_stat_clear_snapshot()')
        end_functions = functions(conn)
    timings.sort()
    report = {
        'label': label, 'database': 'market_volume', 'migration_023': has_shipping,
        'started_at': datetime.now(UTC).isoformat(), 'host': platform.platform(), 'rounds': ROUNDS,
        'order_ms_p50': round(statistics.median(timings), 3), 'order_ms_p95': round(timings[int(len(timings) * 0.95)], 3),
        'order_ms_mean': round(statistics.fmean(timings), 3),
        'functions': {name: {'calls': calls - start_functions.get(name, (0, 0))[0],
                             'total_ms': round(total - start_functions.get(name, (0, 0))[1], 1)}
                      for name, (calls, total) in sorted(end_functions.items())},
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / f'{label}.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'before')
