"""Deterministic historical commerce volume (customers, orders, lines, payments) for past dates.

Live activity must come from the APIs (scripts/simulate-traffic.py) because public endpoints always
timestamp "now". Past months can only be represented as imported history, exactly like the tracked
Phase 2 fixtures: the importer runs as the database owner with ``market.seed_snapshot=on``, so the
SQL business rules still apply (deferred order/line total checks, status and payment constraints)
while initial-status and outbox triggers treat the rows as a historical snapshot. No Kafka event is
fabricated for the past: Spark obtains history through its restricted snapshot export, and Kafka
keeps carrying only genuine live events.

The dataset is fully determined by --seed, --start and --end. Identifiers use reserved ranges
(customers >= 100001, orders >= 1000001, lines >= 2000001, payments >= 3000001) far above live
sequences. Re-running with the same arguments is a no-op; a different existing history aborts.

Demand model: gradual growth, weekend uplift, summer dip, January sales, Christmas peak and a
Black Friday / Cyber Monday surge. Prices are the current published catalogue prices.
"""
import argparse
import math
import random
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phase2 import mongo, pg

CUSTOMER_BASE, ORDER_BASE, LINE_BASE, PAYMENT_BASE = 100_000, 1_000_000, 2_000_000, 3_000_000
FIRST = ['Lea', 'Hugo', 'Ines', 'Lucas', 'Chloe', 'Nathan', 'Sarah', 'Yanis', 'Manon', 'Adam', 'Camille',
         'Rayan', 'Jade', 'Louis', 'Lina', 'Noah', 'Emma', 'Malik', 'Zoe', 'Theo', 'Amine', 'Sofia', 'Karim', 'Alice']
LAST = ['Martin', 'Bernard', 'Dubois', 'Thomas', 'Robert', 'Richard', 'Petit', 'Durand', 'Leroy', 'Moreau',
        'Simon', 'Laurent', 'Lefebvre', 'Michel', 'Garcia', 'David', 'Bertrand', 'Roux', 'Benali', 'Nguyen']
CATEGORY_WEIGHT = {'RAM': 5, 'SSD': 5, 'PERIPHERAL': 6, 'CPU': 3, 'GPU': 2, 'PSU': 3,
                   'MOTHERBOARD': 2, 'CASE': 2, 'COOLER': 3}
# Relative order intensity per UTC hour: lunch and evening peaks, quiet nights.
HOURS = [1, 0.6, 0.4, 0.3, 0.3, 0.4, 0.8, 1.5, 2.5, 3, 3.5, 4, 5, 5, 4, 3.5, 3.5, 4, 5, 6, 6.5, 6, 4, 2]


def black_friday(year):
    november_last = date(year, 11, 30)
    thursday = november_last - timedelta(days=(november_last.weekday() - 3) % 7)
    return thursday + timedelta(days=1)


def daily_rate(day, start, end, base, growth):
    progress = (day - start).days / max(1, (end - start).days)
    rate = base * (1 + growth * progress)
    rate *= {5: 1.25, 6: 1.3, 0: 0.9}.get(day.weekday(), 1.0)
    rate *= {1: 1.15, 7: 0.8, 8: 0.75}.get(day.month, 1.0)
    if day.month == 12 and day.day <= 22:
        rate *= 1.5
    bf = black_friday(day.year)
    if day == bf:
        rate *= 6
    elif day == bf + timedelta(days=3):  # Cyber Monday
        rate *= 3
    elif 0 < abs((day - bf).days) <= 4:
        rate *= 2
    return rate


def poisson(rng, lam):
    if lam > 50:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    threshold, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= threshold:
            return k
        k += 1


def generate(args, products):
    rng = random.Random(args.seed)
    weights = [CATEGORY_WEIGHT.get(p['category'], 1) for p in products]
    loyalty = [rng.paretovariate(1.3) for _ in range(args.customers)]
    orders, lines, payments = [], [], []
    first_order = {}
    day, order_id, line_id, payment_id = args.start, ORDER_BASE, LINE_BASE, PAYMENT_BASE
    while day <= args.end:
        for _ in range(poisson(rng, daily_rate(day, args.start, args.end, args.base, args.growth))):
            order_id += 1
            hour = rng.choices(range(24), weights=HOURS)[0]
            created = datetime(day.year, day.month, day.day, hour, rng.randrange(60), rng.randrange(60), tzinfo=UTC)
            customer = CUSTOMER_BASE + 1 + rng.choices(range(args.customers), weights=loyalty)[0]
            first_order[customer] = min(first_order.get(customer, created), created)
            size = rng.choices([1, 2, 3, 4], weights=[45, 30, 17, 8])[0]
            basket = {}
            while len(basket) < size:
                product = rng.choices(products, weights=weights)[0]
                basket[product['product_id']] = (product, rng.choices([1, 2], weights=[85, 15])[0])
            warehouse = rng.choice(args.warehouses)
            total = 0
            for product, quantity in basket.values():
                line_id += 1
                total += product['price_cents'] * quantity
                lines.append({'order_item_id': line_id, 'order_id': order_id, 'product_id': product['product_id'],
                              'quantity': quantity, 'unit_price_cents': product['price_cents'], 'sku': product['sku'],
                              'product_name': product['name'], 'currency': product['currency'],
                              'publication_version': product['publication_version'], 'warehouse_id': warehouse})
            outcome = rng.choices(['PAID', 'PAYMENT_FAILED', 'CANCELLED', 'REFUNDED'], weights=[90, 4, 3, 3])[0]
            age = (args.end - day).days
            status = outcome
            if outcome == 'PAID':
                status = 'DELIVERED' if age > 7 else 'SHIPPED' if age > 2 else 'PAID'
            updated = created + timedelta(minutes=5) if outcome != 'PAID' else created + timedelta(days=min(age, 5))
            orders.append({'order_id': order_id, 'customer_id': customer, 'status': status, 'total_cents': total,
                           'currency': 'EUR', 'created_at': created, 'updated_at': updated})
            if outcome != 'CANCELLED':
                payment_id += 1
                payments.append({'payment_id': payment_id, 'order_id': order_id, 'amount_cents': total, 'currency': 'EUR',
                                 'status': {'PAID': 'SUCCEEDED', 'PAYMENT_FAILED': 'FAILED', 'REFUNDED': 'REFUNDED'}[outcome],
                                 'method': 'SIMULATED_CARD', 'idempotency_key': f'history-payment-{order_id}',
                                 'created_at': created + timedelta(seconds=rng.randint(2, 40)), 'simulation': 'success',
                                 'attempts': 1})
        day += timedelta(days=1)
    customers = []
    for index in range(args.customers):
        customer_id = CUSTOMER_BASE + 1 + index
        first = first_order.get(customer_id)
        if first is None:
            continue  # Customers without any historical order are not invented.
        signup = first - timedelta(days=rng.randint(0, 45), minutes=rng.randint(1, 600))
        customers.append({'customer_id': customer_id, 'first_name': rng.choice(FIRST), 'last_name': rng.choice(LAST),
                          'email': f'history.{customer_id}@example.test', 'created_at': signup})
    return customers, orders, lines, payments


def insert(conn, table, rows):
    if not rows:
        return
    columns = list(rows[0])
    statement = f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(['%s'] * len(columns))})"
    with conn.cursor() as cursor:
        cursor.executemany(statement, [[row[c] for c in columns] for row in rows])


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--start', type=date.fromisoformat, default=date(2025, 1, 1))
    parser.add_argument('--end', type=date.fromisoformat, default=date(2026, 11, 12))
    parser.add_argument('--base', type=float, default=7.0, help='Orders per day at --start before seasonality')
    parser.add_argument('--growth', type=float, default=0.8, help='Relative demand growth reached at --end')
    parser.add_argument('--customers', type=int, default=1500)
    parser.add_argument('--warehouses', type=lambda s: [int(x) for x in s.split(',')], default=[1, 2, 3])
    parser.add_argument('--seed', type=int, default=2025)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.end >= datetime.now(UTC).date():
        sys.exit('--end must be in the past: today belongs to live API traffic.')

    with mongo() as client:
        products = list(client.market_catalog.products.find(
            {'active': True, 'sync_state': 'READY'},
            {'_id': 0, 'product_id': 1, 'sku': 1, 'name': 1, 'category': 1, 'price_cents': 1, 'currency': 1,
             'publication_version': 1}).sort('product_id'))
    if not products:
        sys.exit('No published products: run the catalogue setup first.')
    for product in products:
        product['product_id'], product['price_cents'] = int(product['product_id']), int(product['price_cents'])
    customers, orders, lines, payments = generate(args, products)
    gross = sum(p['amount_cents'] for p in payments if p['status'] in ('SUCCEEDED', 'REFUNDED'))
    print(f'{len(customers)} customers, {len(orders)} orders, {len(lines)} lines, {len(payments)} payments, '
          f'captured {gross / 100:,.2f} EUR between {args.start} and {args.end}')
    if args.dry_run:
        return

    with pg() as conn:
        existing = conn.execute('SELECT count(*) AS n, coalesce(max(order_id),0) AS last, coalesce(sum(total_cents),0) AS total '
                                'FROM orders.orders WHERE order_id > %s AND order_id < %s', (ORDER_BASE, LINE_BASE)).fetchone()
        if existing['n']:
            same = (existing['n'] == len(orders) and existing['last'] == orders[-1]['order_id']
                    and existing['total'] == sum(o['total_cents'] for o in orders))
            if same:
                print('History already imported with identical parameters; nothing to do.')
                return
            sys.exit('A different history already exists in the reserved ranges; refusing to mix datasets.')
        with conn.transaction():
            conn.execute("SELECT set_config('market.seed_snapshot','on',true)")
            insert(conn, 'orders.customers', customers)
            insert(conn, 'orders.orders', orders)
            insert(conn, 'orders.order_items', lines)
            insert(conn, 'payments.payments', payments)
        conn.execute('ANALYZE orders.customers, orders.orders, orders.order_items, payments.payments')
    print('Historical commerce volume imported.')


if __name__ == '__main__':
    main()
