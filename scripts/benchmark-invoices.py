"""Step 20 measurement: delay from payment.succeeded to invoice.ready, and recovery after a worker stop.

Through the real gateway, on a TEST warehouse created by the run (load-test journeys, never the V3 demo data):
  1. `--orders N` paid orders one after the other; the delay is read from the database clocks of the two outbox
     events (payment.succeeded -> invoice.ready), so the HTTP polling of the script does not count;
  2. `--recovery K`: invoice-worker stopped, K orders paid meanwhile (no invoice may appear), worker started
     again: every payment gets exactly one invoice, from the Kafka offsets it had not committed.
Writes the JSON result to --out (docs/evidence/etape20-factures/).

    python scripts/benchmark-invoices.py --orders 20 --recovery 5 --out docs/evidence/etape20-factures/run.json
"""
import argparse
import importlib.util
import json
import statistics
import subprocess
import sys
import time
from argparse import Namespace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db

BASE = 'http://127.0.0.1:8080'


def load_test():
    spec = importlib.util.spec_from_file_location('load_test', ROOT / 'scripts/load-test.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compose(*args):
    subprocess.run(['docker', 'compose', '--profile', 'commerce', *args], cwd=ROOT, check=True,
                   capture_output=True, text=True)


def place(lt, token, wid):
    response = httpx.post(BASE + '/api/orders', timeout=30, trust_env=False,
                          headers={'Authorization': 'Bearer ' + token, 'Idempotency-Key': str(uuid4())},
                          json={'items': [{'product_id': lt.CHECKOUT_PRODUCT, 'quantity': 1}], 'warehouse_id': wid})
    response.raise_for_status()
    return response.json()['order_id']


def state(order_ids):
    """Per order: payment, number of invoices, invoice status and the two event times."""
    with db.pg() as conn:
        rows = conn.execute('''SELECT p.order_id, p.payment_id,
              (SELECT count(*) FROM payments.invoices i WHERE i.payment_id=p.payment_id) AS invoices,
              (SELECT status FROM payments.invoices i WHERE i.payment_id=p.payment_id) AS invoice_status,
              (SELECT min(occurred_at) FROM payments.outbox_events e WHERE e.event_type='payment.succeeded'
                 AND e.aggregate_id=p.payment_id::text) AS paid_at,
              (SELECT min(e.occurred_at) FROM payments.outbox_events e JOIN payments.invoices i
                 ON e.aggregate_id=i.invoice_id::text WHERE e.event_type='invoice.ready' AND i.payment_id=p.payment_id)
                 AS ready_at
            FROM payments.payments p WHERE p.order_id = ANY(%s) AND p.status='SUCCEEDED' ''', (order_ids,)).fetchall()
    return {row['order_id']: row for row in rows}


def wait_issued(order_ids, seconds=180):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        current = state(order_ids)
        if len(current) == len(order_ids) and all(r['invoice_status'] == 'ISSUED' for r in current.values()):
            return current
        time.sleep(1)
    raise SystemExit('Invoices not issued in time: ' + json.dumps({k: v['invoice_status'] for k, v in state(order_ids).items()}))


def summary(values):
    values = sorted(values)
    return {'n': len(values), 'min_s': round(values[0], 3), 'median_s': round(statistics.median(values), 3),
            'p95_s': round(values[max(0, int(len(values) * 0.95) - 1)], 3), 'max_s': round(values[-1], 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--orders', type=int, default=20)
    parser.add_argument('--recovery', type=int, default=5)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    lt = load_test()
    (token, _), wid, _ = lt.prepare(dotenv_values(ROOT / '.env'), Namespace(label='invoices'))
    result = {'measured_at': datetime.now(UTC).isoformat(timespec='seconds'), 'warehouse_id': wid}

    orders = [place(lt, token, wid) for _ in range(args.orders)]
    rows = wait_issued(orders)
    delays = [(r['ready_at'] - r['paid_at']).total_seconds() for r in rows.values()]
    result['steady'] = {'orders': len(orders), 'one_invoice_each': all(r['invoices'] == 1 for r in rows.values()),
                        'payment_to_invoice_ready': summary(delays)}

    if args.recovery:
        compose('stop', 'invoice-worker')
        stopped_at = time.monotonic()
        try:
            pending = [place(lt, token, wid) for _ in range(args.recovery)]
            time.sleep(10)
            during = state(pending)
            invoiced_while_stopped = sum(r['invoices'] for r in during.values())
        finally:
            compose('start', 'invoice-worker')
        restarted = time.monotonic()
        rows = wait_issued(pending)
        result['recovery'] = {
            'orders_paid_while_stopped': len(pending), 'paid': len(during),
            'invoices_while_stopped': invoiced_while_stopped,
            'one_invoice_each_after_restart': all(r['invoices'] == 1 for r in rows.values()),
            'seconds_stopped': round(restarted - stopped_at, 1),
            'seconds_to_catch_up_after_restart': round(time.monotonic() - restarted, 1)}

    text = json.dumps(result, indent=2, default=str)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + '\n', encoding='utf-8', newline='\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
