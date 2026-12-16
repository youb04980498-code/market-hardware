"""Live demonstration for the jury (step 10): order, live delivery, late-delivery alert, product return.

Runs against the running platform through the gateway (http://127.0.0.1:8080), with the development accounts of
.env (never printed). Each run adds 10 units of product 1001 to the demo warehouse (created once, operational, so
its parcels show on the admin Logistique page) and creates a fresh single-use promo code.

  1. the customer orders 2 units with a 10 % promo code; the Saga reserves, pays and confirms;
  2. the staff takes the parcel to the door, one status every few seconds: follow it live on the customer page;
  3. a second parcel leaves, then its carrier's promise is moved into the past: the late-delivery alert appears;
  4. the customer returns 1 unit of the delivered order; the staff accepts, receives (restock) and refunds.

Time is the only thing simulated: two direct SQL updates on the demo parcels stand in for the clock, exactly as the
integration tests do (the parcel is taken out of the simulated carrier's schedule, and the promise is set one hour
ago). Everything else goes through the public API and the database rules.

Usage (repository root, platform running):
    python scripts/demo_jury.py                 # pauses before each part, 4 s between parcel steps
    python scripts/demo_jury.py --auto          # no pause (used by tests/integration/test_demo_jury.py)
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db  # tracked connection helpers

BASE = 'http://127.0.0.1:8080'
PRODUCT = 1001
DEMO_WAREHOUSE = 'Nantes Saint-Herblain'
PARCEL_PATH = ['PICKING', 'PACKED', 'SHIPPED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED']
LABELS = {'PICKING': 'en préparation', 'PACKED': 'emballé', 'SHIPPED': 'remis au transporteur',
          'IN_TRANSIT': 'en transit', 'OUT_FOR_DELIVERY': 'en cours de livraison', 'DELIVERED': 'livré'}


class DemoError(RuntimeError):
    pass


def call(method, path, token=None, body=None, key=None, expected=(200,)):
    headers = {'X-Correlation-ID': str(uuid4())}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if key:
        headers['Idempotency-Key'] = str(key)
    response = httpx.request(method, BASE + path, json=body, headers=headers, timeout=30, trust_env=False)
    if response.status_code not in expected:
        try:
            code = response.json().get('error', {}).get('code', 'UNKNOWN')
        except ValueError:
            code = 'NON_JSON_RESPONSE'
        raise DemoError(f'{method} {path} : HTTP {response.status_code} ({code})')  # never the token
    return response.json() if response.content else {}


class Demo:
    def __init__(self, auto: bool, step_seconds: float):
        self.auto = auto
        self.step_seconds = 0.0 if auto else step_seconds
        config = dotenv_values(ROOT / '.env')
        self.token = {}
        for who in ('ADMIN', 'CUSTOMER'):
            body = {'username': config['DEV_' + who + '_EMAIL'], 'password': config['DEV_' + who + '_PASSWORD']}
            self.token[who.lower()] = call('POST', '/api/auth/login', body=body)['access_token']

    # -- presentation -------------------------------------------------------------------------------
    def part(self, title):
        print('\n' + '=' * 78 + '\n' + title + '\n' + '=' * 78)
        if not self.auto:
            input('Entrée pour lancer... ')

    @staticmethod
    def say(text):
        print('  ' + text, flush=True)

    # -- building blocks ----------------------------------------------------------------------------
    def warehouse(self):
        name = DEMO_WAREHOUSE
        known = call('GET', '/api/inventory/warehouses', self.token['admin'])['items']
        wid = next((w['warehouse_id'] for w in known if w['name'] == name), None)
        if wid is None:
            wid = call('POST', '/api/inventory/warehouses', self.token['admin'],
                       {'name': name, 'city': 'Nantes', 'capacity_units': 1000, 'classification': 'OPERATIONAL'},
                       expected=(201,))['warehouse_id']
        call('POST', '/api/inventory/adjustments', self.token['admin'],
             {'product_id': PRODUCT, 'warehouse_id': wid, 'delta': 10, 'reason': 'Démo jury'}, key=uuid4())
        return wid, name

    def promo(self):
        code = 'JURY' + uuid4().hex[:6].upper()
        now = datetime.now(UTC)
        call('POST', '/api/orders/promo-codes', self.token['admin'],
             {'code': code, 'description': 'Démonstration jury', 'kind': 'PERCENT', 'value': 10,
              'starts_at': (now - timedelta(minutes=1)).isoformat(), 'ends_at': (now + timedelta(days=1)).isoformat(),
              'min_subtotal_cents': 0, 'max_uses': 1, 'once_per_customer': True,
              'targets': {'categories': [], 'product_ids': []}}, expected=(201,))
        return code

    def order(self, wid, quantity, code=None):
        body = {'items': [{'product_id': PRODUCT, 'quantity': quantity}], 'warehouse_id': wid}
        if code:
            body['promo_code'] = code
        oid = call('POST', '/api/orders', self.token['customer'], body, key=uuid4(), expected=(200, 201, 202))['order_id']
        return self.wait_order(oid, 'PAID')

    def wait_order(self, oid, status, timeout=90):
        deadline = time.monotonic() + timeout
        order = {}
        while time.monotonic() < deadline:
            order = call('GET', f'/api/orders/{oid}', self.token['admin'])
            if order['complete'] and order['status'] == status:
                return order
            time.sleep(0.5)
        raise DemoError(f'commande {oid} : statut {order.get("status")} au lieu de {status}')

    def parcel(self, oid):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            shipments = call('GET', f'/api/inventory/shipments/order/{oid}', self.token['customer'])['shipments']
            if shipments:
                sid = shipments[0]['shipment_id']
                with db.pg() as conn:  # the staff drives this parcel: out of the simulated carrier's schedule
                    conn.execute('UPDATE inventory.shipments SET next_step_at=NULL WHERE shipment_id=%s', (sid,))
                return sid
            time.sleep(0.5)
        raise DemoError(f'aucun colis ouvert pour la commande {oid}')

    def move(self, sid, until):
        for status in PARCEL_PATH[:PARCEL_PATH.index(until) + 1]:
            if status == 'PACKED':
                call('POST', f'/api/inventory/shipments/{sid}/pick', self.token['admin'])
                self.say('lignes préparées')
            parcel = call('POST', f'/api/inventory/shipments/{sid}/advance', self.token['admin'], {'status': status})
            extra = f" (n° de suivi {parcel['tracking_number']})" if status == 'SHIPPED' else ''
            self.say(f'colis #{sid} : {LABELS[status]}{extra}')
            time.sleep(self.step_seconds)

    # -- scenario -----------------------------------------------------------------------------------
    def run(self):
        result = {}
        wid, name = self.warehouse()
        code = self.promo()
        print(f'Préparation : entrepôt « {name} » (#{wid}), 10 unités du produit {PRODUCT}, code promo {code}.')

        self.part('1. Le client commande 2 unités avec le code promo')
        order = self.order(wid, 2, code)
        oid = order['order_id']
        self.say(f"commande #{oid} : {order['status']}, total {order['total_cents'] / 100:.2f} € "
                 f"(remise {order.get('discount_cents', 0) / 100:.2f} €)")
        self.say(f'client : {BASE}/account/orders/{oid}')
        self.say(f'staff  : {BASE}/admin/orders/{oid}')
        result['order'] = order

        self.part('2. Livraison en direct : ouvrir la page client et la laisser à l\'écran')
        sid = self.parcel(oid)
        self.move(sid, 'DELIVERED')
        delivered = self.wait_order(oid, 'DELIVERED', timeout=60)
        self.say(f"commande #{oid} : {delivered['status']} (Orders suit le dernier colis)")
        result['delivered'] = delivered

        self.part('3. Alerte « livraison en retard »')
        late_order = self.order(wid, 1)
        late_sid = self.parcel(late_order['order_id'])
        self.move(late_sid, 'SHIPPED')
        with db.pg() as conn:  # the clock: the carrier's promise is now one hour behind us
            conn.execute("UPDATE inventory.shipments SET promised_at=now()-interval '1 hour' WHERE shipment_id=%s",
                         (late_sid,))
        alerts = call('GET', '/api/inventory/logistics/alerts?limit=500', self.token['admin'])
        late = [a for a in alerts['items'] if a['shipment_id'] == late_sid]
        if not late or late[0]['kind'] != 'LATE_DELIVERY':
            raise DemoError(f'colis #{late_sid} absent des alertes de retard')
        self.say(f"colis #{late_sid} : promesse dépassée, alerte {late[0]['kind']} "
                 f"({alerts['counts']['late_delivery']} retard(s) en cours)")
        self.say(f'staff : {BASE}/admin/logistics')
        result['late_shipment_id'] = late_sid

        self.part('4. Retour produit : 1 unité, remise en stock, remboursement')
        before = next(w for w in call('GET', f'/api/inventory/products/{PRODUCT}/warehouses', self.token['admin'])['items']
                      if w['warehouse_id'] == wid)['quantity']
        rid = call('POST', '/api/inventory/returns', self.token['customer'],
                   {'order_id': oid, 'reason': 'Démonstration : ne correspond pas à ma configuration',
                    'items': [{'product_id': PRODUCT, 'quantity': 1}]}, expected=(201,))['returns'][0]['return_id']
        self.say(f'retour #{rid} demandé par le client')
        call('POST', f'/api/inventory/returns/{rid}/decision', self.token['admin'], {'approve': True})
        self.say('accepté par le staff')
        call('POST', f'/api/inventory/returns/{rid}/reception', self.token['admin'],
             {'lines': [{'product_id': PRODUCT, 'disposition': 'RESTOCK'}]})
        after = next(w for w in call('GET', f'/api/inventory/products/{PRODUCT}/warehouses', self.token['admin'])['items']
                     if w['warehouse_id'] == wid)['quantity']
        self.say(f'reçu et remis en stock : {before} → {after} unités')
        refund = call('POST', f'/api/inventory/returns/{rid}/refund', self.token['admin'])
        self.say(f"remboursé : {refund['refund_cents'] / 100:.2f} € (prix payé, remise déduite en proportion)")
        result.update(return_id=rid, refund=refund, stock_before=before, stock_after=after)

        print('\nDémo terminée.')
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--auto', action='store_true', help='no pause (automated check)')
    parser.add_argument('--step-seconds', type=float, default=4.0, help='delay between two parcel steps')
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
        stream.reconfigure(encoding='utf-8', errors='replace')
    try:
        Demo(args.auto, args.step_seconds).run()
    except (DemoError, httpx.HTTPError) as error:
        print(f'\nÉchec de la démo : {error}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
