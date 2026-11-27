"""Step 21 measurement: delay from payment to confirmation e-mail, and recovery after a Mailpit outage.

Through the real gateway, on a TEST warehouse created by the run (load-test journeys, never the V3 demo data):
  1. `--orders N` paid orders; delays read from database clocks: payment.succeeded -> invoice.ready -> SENT;
     each message is then looked up in Mailpit (exactly one per invoice, with the PDF attached);
  2. `--outage-seconds S --recovery K`: Mailpit paused (docker pause keeps its messages), K orders paid,
     Mailpit resumed after S seconds: every invoice is sent exactly once, after its retries.
Recipient addresses are never written to the result. Mailpit relays nothing: no e-mail leaves the machine.

    python scripts/benchmark-notifications.py --orders 20 --recovery 5 --outage-seconds 60 \
        --out docs/evidence/etape21-e-mails/run.json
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

BASE, MAILPIT, CONTAINER = 'http://127.0.0.1:8080', 'http://127.0.0.1:8025/api/v1', 'market-hardware-unopim-mailpit-1'


def load_test():
    spec = importlib.util.spec_from_file_location('load_test', ROOT / 'scripts/load-test.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def place(lt, token, wid):
    response = httpx.post(BASE + '/api/orders', timeout=30, trust_env=False,
                          headers={'Authorization': 'Bearer ' + token, 'Idempotency-Key': str(uuid4())},
                          json={'items': [{'product_id': lt.CHECKOUT_PRODUCT, 'quantity': 1}], 'warehouse_id': wid})
    response.raise_for_status()
    return response.json()['order_id']


def state(order_ids):
    with db.pg() as conn:
        rows = conn.execute('''SELECT p.order_id, i.invoice_id, i.invoice_number, d.status, d.attempts, d.sent_at,
              (SELECT min(occurred_at) FROM payments.outbox_events e WHERE e.event_type='payment.succeeded'
                 AND e.aggregate_id=p.payment_id::text) AS paid_at,
              (SELECT min(occurred_at) FROM payments.outbox_events e WHERE e.event_type='invoice.ready'
                 AND e.aggregate_id=i.invoice_id::text) AS ready_at,
              (SELECT count(*) FROM payments.notification_deliveries x WHERE x.invoice_id=i.invoice_id) AS deliveries
            FROM payments.payments p LEFT JOIN payments.invoices i USING(payment_id)
            LEFT JOIN payments.notification_deliveries d ON d.invoice_id=i.invoice_id
            WHERE p.order_id = ANY(%s) AND p.status='SUCCEEDED' ''', (order_ids,)).fetchall()
    return {row['order_id']: row for row in rows}


def wait_sent(order_ids, seconds=300):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        current = state(order_ids)
        if len(current) == len(order_ids) and all(r['status'] == 'SENT' for r in current.values()):
            return current
        time.sleep(1)
    raise SystemExit('E-mails not sent in time: ' + json.dumps({k: v['status'] for k, v in state(order_ids).items()}))


def mailpit_check(rows):
    """Per invoice: number of messages in Mailpit and whether the PDF is attached."""
    counts, attached = [], []
    for row in rows.values():
        found = httpx.get(MAILPIT + '/search', params={'query': f'subject:"{row["invoice_number"]}"'}, timeout=10,
                          trust_env=False).json()['messages']
        counts.append(len(found))
        if found:
            detail = httpx.get(f'{MAILPIT}/message/{found[0]["ID"]}', timeout=10, trust_env=False).json()
            attached.append([a['FileName'] for a in detail['Attachments']] == [row['invoice_number'] + '.pdf'])
    return {'one_message_each': all(c == 1 for c in counts), 'pdf_attached_each': all(attached) and len(attached) == len(counts)}


def summary(values):
    values = sorted(values)
    return {'n': len(values), 'min_s': round(values[0], 3), 'median_s': round(statistics.median(values), 3),
            'p95_s': round(values[max(0, int(len(values) * 0.95) - 1)], 3), 'max_s': round(values[-1], 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--orders', type=int, default=20)
    parser.add_argument('--recovery', type=int, default=5)
    parser.add_argument('--outage-seconds', type=int, default=60)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    lt = load_test()
    (token, _), wid, _ = lt.prepare(dotenv_values(ROOT / '.env'), Namespace(label='notifications'))
    result = {'measured_at': datetime.now(UTC).isoformat(timespec='seconds'), 'warehouse_id': wid,
              'smtp_server': 'Mailpit (captures, relays nothing)'}

    orders = [place(lt, token, wid) for _ in range(args.orders)]
    rows = wait_sent(orders)
    result['steady'] = {
        'orders': len(orders), 'one_delivery_each': all(r['deliveries'] == 1 for r in rows.values()),
        'first_attempt_each': all(r['attempts'] == 1 for r in rows.values()),
        'payment_to_email_sent': summary([(r['sent_at'] - r['paid_at']).total_seconds() for r in rows.values()]),
        'invoice_ready_to_email_sent': summary([(r['sent_at'] - r['ready_at']).total_seconds() for r in rows.values()]),
        **mailpit_check(rows)}

    if args.recovery:
        subprocess.run(['docker', 'pause', CONTAINER], check=True, capture_output=True)
        paused = time.monotonic()
        try:
            pending = [place(lt, token, wid) for _ in range(args.recovery)]
            time.sleep(max(0, args.outage_seconds - (time.monotonic() - paused)))
            during = state(pending)
        finally:
            subprocess.run(['docker', 'unpause', CONTAINER], check=True, capture_output=True)
        resumed = time.monotonic()
        rows = wait_sent(pending)
        result['smtp_outage'] = {
            'orders_paid_during_outage': len(pending), 'outage_seconds': round(resumed - paused, 1),
            'sent_during_outage': sum(r['status'] == 'SENT' for r in during.values()),
            'failed_attempts_recorded': sum((r['attempts'] or 0) for r in during.values()),
            'seconds_to_send_all_after_resume': round(time.monotonic() - resumed, 1),
            'one_delivery_each': all(r['deliveries'] == 1 for r in rows.values()),
            'attempts_after_recovery': sorted(r['attempts'] for r in rows.values()), **mailpit_check(rows)}

    text = json.dumps(result, indent=2, default=str)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + '\n', encoding='utf-8', newline='\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
