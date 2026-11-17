"""Deterministic volume dataset for Market Hardware (catalogue + 12 months of commerce).

The same seed and parameters always produce byte-identical files. Generated files are
written under data/volume/generated/ (ignored by Git); manifest.json records the
parameters, row counts and SHA-256 of every file so a run can be verified.

Usage (repository root):
    python data/volume/generate.py                    # default: 1 500 products, 200 000 orders
    python data/volume/generate.py --scale 0.1        # small dataset for tests / CI
"""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import itertools
import json
import math
import random
import shutil
import sys
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import clickstream_model
import logistics_model
import returns_model
from catalog_model import CATEGORY_DEMAND, Product, build_catalog, build_real_catalog

DEFAULT_SEED = 20261127
DATASET = 'market-hardware-volume-v1'
OUTPUT_FOLDERS = ['catalog', 'pim', 'neo4j', 'postgres', 'scenarios', 'analytics']

# Identifier ranges kept far away from the tracked V3 fixtures (orders 5001+, payments 7001+...).
CUSTOMER_ID_START = 1_000_001
ORDER_ID_START = 10_000_001
ORDER_ITEM_ID_START = 20_000_001
PAYMENT_ID_START = 30_000_001
INVOICE_ID_START = 40_000_001
PROMO_CODE_ID_START = 101
REDEMPTION_ID_START = 50_000_001

# Volume warehouses complement the three fixture warehouses (ids 1-3). Target utilisation
# deliberately leaves one site above the 90 % saturation threshold of the EFREI brief.
WAREHOUSES = [
    (101, 'Lille Lesquin', 'Lille', 0.64),
    (102, 'Lyon Saint-Exupery', 'Lyon', 0.76),
    (103, 'Bordeaux Merignac', 'Bordeaux', 0.83),
    (104, 'Strasbourg Entzheim', 'Strasbourg', 0.915),
]

RULES = {
    'CPU_MOTHERBOARD_COMPATIBLE': ('CPU', 'MOTHERBOARD', 'socket_and_memory_type_match'),
    'CPU_COOLER_COMPATIBLE': ('CPU', 'COOLER', 'socket_and_cooling_capacity'),
    'MOTHERBOARD_RAM_COMPATIBLE': ('MOTHERBOARD', 'RAM', 'memory_generation_and_capacity'),
    'MOTHERBOARD_CASE_COMPATIBLE': ('MOTHERBOARD', 'CASE', 'form_factor'),
    'MOTHERBOARD_STORAGE_COMPATIBLE': ('MOTHERBOARD', 'SSD', 'available_interface'),
    'GPU_CASE_COMPATIBLE': ('GPU', 'CASE', 'gpu_length'),
    'GPU_PSU_CONNECTORS_COMPATIBLE': ('GPU', 'PSU', 'power_connectors'),
    'COOLER_CASE_COMPATIBLE': ('COOLER', 'CASE', 'height_clearance'),
}

WEEKDAY = [0.95, 0.95, 1.0, 1.0, 1.05, 1.05, 1.15]
HOURS_NORMAL = [0.5, 0.3, 0.2, 0.15, 0.1, 0.1, 0.2, 0.5, 1.0, 1.4, 1.6, 1.8,
                2.2, 2.1, 1.8, 1.7, 1.7, 1.9, 2.2, 2.6, 2.9, 2.7, 2.0, 1.1]
# Black Friday / Cyber Monday: midnight launch spike, sustained load, evening peak.
HOURS_PEAK = [3.5, 2.2, 1.2, 0.6, 0.3, 0.3, 0.5, 1.0, 1.8, 2.4, 2.6, 2.8,
              3.2, 3.0, 2.7, 2.6, 2.6, 2.9, 3.4, 3.9, 4.2, 4.0, 3.2, 2.2]
# First day of the official French sales: opening at 08:00.
HOURS_SALES = [0.6, 0.3, 0.2, 0.1, 0.1, 0.1, 0.3, 1.2, 4.0, 3.4, 2.8, 2.5,
               2.6, 2.4, 2.1, 2.0, 2.0, 2.2, 2.5, 2.8, 3.0, 2.7, 2.0, 1.1]

FIRST_NAMES = ['Adam', 'Alice', 'Amine', 'Anais', 'Antoine', 'Camille', 'Chloe', 'Clara', 'David', 'Emma',
               'Enzo', 'Fatima', 'Gabriel', 'Hugo', 'Ines', 'Jade', 'Jules', 'Karim', 'Lea', 'Leo',
               'Lina', 'Louis', 'Lucas', 'Manon', 'Mehdi', 'Nathan', 'Nina', 'Noah', 'Rayan', 'Sarah',
               'Sofia', 'Theo', 'Thomas', 'Yanis', 'Yasmine', 'Zoe', 'Paul', 'Julie', 'Omar', 'Elise']
LAST_NAMES = ['Martin', 'Bernard', 'Dubois', 'Thomas', 'Robert', 'Richard', 'Petit', 'Durand', 'Leroy', 'Moreau',
              'Simon', 'Laurent', 'Lefebvre', 'Michel', 'Garcia', 'David', 'Bertrand', 'Roux', 'Vincent', 'Fournier',
              'Morel', 'Girard', 'Andre', 'Mercier', 'Dupont', 'Lambert', 'Bonnet', 'Francois', 'Martinez', 'Benali',
              'Haddad', 'Nguyen', 'Diallo', 'Rousseau', 'Blanc', 'Guerin', 'Muller', 'Henry', 'Roussel', 'Nicolas']


def iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


# --------------------------------------------------------------------------- calendar

def calendar_events(start: date, end: date) -> dict[date, dict]:
    """Commercial events in the window. Each event: multiplier, label, hours, promotion."""
    events: dict[date, dict] = {}

    def put(day, multiplier, label, hours=HOURS_NORMAL, promo=None):
        if start <= day <= end:
            events[day] = {'multiplier': multiplier, 'label': label, 'hours': hours, 'promo': promo}

    for year in range(start.year, end.year + 1):
        # Black Friday = 4th Friday of November; Cyber Monday 3 days later.
        november = date(year, 11, 1)
        black_friday = november + timedelta(days=(4 - november.weekday()) % 7 + 21)
        bf_promo = {'share': 0.35, 'min': 0.10, 'max': 0.35, 'boost': 2.5, 'name': f'black-friday-{year}'}
        for offset, mult in [(-4, 1.6), (-3, 1.8), (-2, 2.0), (-1, 2.6)]:
            put(black_friday + timedelta(days=offset), mult, 'Semaine Black Friday', promo=bf_promo)
        put(black_friday, 8.0, 'Black Friday', HOURS_PEAK, bf_promo)
        put(black_friday + timedelta(days=1), 4.0, 'Week-end Black Friday', HOURS_PEAK, bf_promo)
        put(black_friday + timedelta(days=2), 3.2, 'Week-end Black Friday', HOURS_PEAK, bf_promo)
        put(black_friday + timedelta(days=3), 5.0, 'Cyber Monday', HOURS_PEAK, bf_promo)
        put(black_friday + timedelta(days=4), 1.8, 'Lendemain Cyber Monday')
        for day in range(5, 21):
            d = black_friday + timedelta(days=day)
            if d.month == 12 and d.day <= 20:
                put(d, 1.4, 'Achats de Noel')
        for day, mult, label in [(21, 1.1, 'Avant Noel'), (22, 1.1, 'Avant Noel'), (23, 1.0, 'Avant Noel'),
                                 (24, 0.7, 'Reveillon'), (25, 0.4, 'Noel'), (26, 0.9, 'Lendemain de Noel')]:
            put(date(year, 12, day), mult, label)
        # French winter sales (2nd Wednesday of January, 4 weeks) and summer sales (last Wednesday of June).
        # Legal rule: 2nd Wednesday of January (1st if the 2nd falls after the 12th);
        # last Wednesday of June (the previous one if it falls after the 28th).
        january = date(year, 1, 1)
        winter = january + timedelta(days=(2 - january.weekday()) % 7 + 7)
        if winter.day > 12:
            winter -= timedelta(days=7)
        summer_base = date(year, 6, 30)
        summer = summer_base - timedelta(days=(summer_base.weekday() - 2) % 7)
        if summer.day > 28:
            summer -= timedelta(days=7)
        for opening, label, peak in [(winter, "Soldes d'hiver", 3.5), (summer, "Soldes d'ete", 3.0)]:
            promo = {'share': 0.25, 'min': 0.10, 'max': 0.30, 'boost': 2.0, 'name': f'soldes-{opening.isoformat()}'}
            for day in range(28):
                mult = 1.15 + (peak - 1.15) * math.exp(-day / 3.0)
                put(opening + timedelta(days=day), round(mult, 3), label, HOURS_SALES if day == 0 else HOURS_NORMAL, promo)
        for day in range(22):
            d = date(year, 8, 25) + timedelta(days=day)
            put(d, 1.25, 'Rentree')
    return events


def day_weight(day: date, start: date, events: dict) -> float:
    trend = 1 + 0.15 * (day - start).days / 365
    season = 0.8 if day.month == 8 else 1.0
    event = events.get(day, {}).get('multiplier', 1.0)
    return WEEKDAY[day.weekday()] * trend * season * event


def distribute(total: int, weights: list[float]) -> list[int]:
    """Largest-remainder allocation of an integer total proportional to weights."""
    scale = total / sum(weights)
    raw = [w * scale for w in weights]
    counts = [int(r) for r in raw]
    for index in sorted(range(len(raw)), key=lambda i: raw[i] - counts[i], reverse=True)[:total - sum(counts)]:
        counts[index] += 1
    return counts


# --------------------------------------------------------------------------- catalogue

def compatibility(products: list[Product], validated_at: str):
    # valid_pair is the single source of truth for the rules.
    from catalog_service.services.compatibility import valid_pair

    by_category = defaultdict(list)
    for product in products:
        by_category[product.category].append(product)
    edges = []
    adjacency: dict[str, dict[int, list[int]]] = {relation: defaultdict(list) for relation in RULES}
    for relation, (left, right, rule) in RULES.items():
        for a in by_category[left]:
            da = {'category': a.category, 'active': a.active, 'attributes': a.attributes}
            for b in by_category[right]:
                db = {'category': b.category, 'active': b.active, 'attributes': b.attributes}
                if valid_pair(relation, da, db):
                    adjacency[relation][a.product_id].append(b.product_id)
                    edges.append({'from_id': a.product_id, 'to_id': b.product_id, 'type': relation, 'rule': rule,
                                  'provenance': 'volume_rule_engine_v1', 'validation_status': 'RULE_VALIDATED',
                                  'rule_version': 'rules-v3-1', 'validated_at': validated_at,
                                  'source_version': 'volume-specs-v1'})
    return edges, adjacency


# --------------------------------------------------------------------------- stock

def build_stock(rng: random.Random, products: list[Product]):
    base = {'GPU': (6, 45), 'CPU': (8, 60), 'MOTHERBOARD': (5, 35), 'RAM': (15, 120), 'SSD': (20, 160),
            'PSU': (6, 50), 'CASE': (3, 25), 'COOLER': (8, 70)}
    rows = []
    for product in products:
        count = 1 + min(3, int(product.popularity * 12 + rng.random() * 2))
        for warehouse_id, *_ in rng.sample(WAREHOUSES, count):
            low, high = base[product.category]
            roll = rng.random()
            if roll < 0.02:
                quantity = 0                         # rupture
            elif roll < 0.08:
                quantity = rng.randint(1, 4)         # low stock -> alert candidates
            else:
                quantity = int(rng.randint(low, high) * (0.6 + product.popularity * 3))
            rows.append({'product_id': product.product_id, 'warehouse_id': warehouse_id,
                         'quantity': quantity, 'reserved_quantity': 0})
    used = Counter()
    for row in rows:
        used[row['warehouse_id']] += row['quantity']
    warehouses = [{'warehouse_id': wid, 'name': name, 'city': city,
                   'capacity_units': math.ceil(used[wid] / target), 'classification': 'OPERATIONAL'}
                  for wid, name, city, target in WAREHOUSES]
    return warehouses, rows



# --------------------------------------------------------------------------- promotion codes

def promo_campaigns(events: dict, start: date, end: date) -> list[dict]:
    """Order-level promotion codes derived from the commercial calendar (step 3, migration 016).

    `rate` is the share of eligible orders that enter the code; the discount follows the same rules as
    the Orders service (percentages round down, amounts are capped by the cart)."""
    windows: dict[str, list[date]] = defaultdict(list)
    for day, event in sorted(events.items()):
        if event.get('promo'):
            windows[event['promo']['name']].append(day)
    codes = []
    for name, days in sorted(windows.items(), key=lambda item: item[1][0]):
        first, last = days[0], days[-1]
        if name.startswith('black-friday'):
            year = first.year
            codes.append({'code': f'BLACKFRIDAY{year}', 'description': f'Black Friday {year} : -10 % des 150 EUR',
                          'kind': 'PERCENT', 'value': 10, 'min_subtotal_cents': 15000, 'max_uses': 6000,
                          'first': first, 'last': last, 'rate': 0.30, 'priority': 2})
            cyber = next((d for d in days if events[d]['label'] == 'Cyber Monday'), None)
            if cyber:
                codes.append({'code': f'CYBERMONDAY{year}', 'description': f'Cyber Monday {year} : -25 EUR des 300 EUR',
                              'kind': 'AMOUNT', 'value': 2500, 'min_subtotal_cents': 30000, 'max_uses': 1500,
                              'first': cyber, 'last': cyber, 'rate': 0.25, 'priority': 1})
        else:
            season = 'HIVER' if first.month == 1 else 'ETE'
            codes.append({'code': f'SOLDES{season}{first.year}', 'description': f'Soldes {season.lower()} {first.year} : -5 % des 100 EUR',
                          'kind': 'PERCENT', 'value': 5, 'min_subtotal_cents': 10000, 'max_uses': 8000,
                          'first': first, 'last': last, 'rate': 0.15, 'priority': 2})
    codes.append({'code': 'BIENVENUE10', 'description': 'Premiere commande : -10 EUR des 100 EUR', 'kind': 'AMOUNT',
                  'value': 1000, 'min_subtotal_cents': 10000, 'max_uses': None, 'first': start, 'last': end,
                  'rate': 0.30, 'priority': 3, 'first_order_only': True})
    for index, code in enumerate(codes):
        code['code_id'] = PROMO_CODE_ID_START + index
        code['starts_at'] = datetime.combine(code['first'], datetime.min.time(), UTC)
        code['ends_at'] = datetime.combine(code['last'] + timedelta(days=1), datetime.min.time(), UTC)
    return codes


def promo_discount(code: dict, subtotal: int) -> int:
    """Same arithmetic as orders_service.services.promotions.discount_for (no targets in the history)."""
    if code['kind'] == 'PERCENT':
        return subtotal * code['value'] // 100
    return min(code['value'], subtotal)


def promo_code_rows(codes: list[dict]) -> list[dict]:
    return [{'code_id': c['code_id'], 'code': c['code'], 'description': c['description'], 'kind': c['kind'],
             'value': c['value'], 'starts_at': iso(c['starts_at']), 'ends_at': iso(c['ends_at']),
             'min_subtotal_cents': c['min_subtotal_cents'], 'max_uses': '' if c['max_uses'] is None else c['max_uses'],
             'once_per_customer': 'true', 'active': 'true', 'created_at': iso(c['starts_at'] - timedelta(days=7))}
            for c in codes]

# --------------------------------------------------------------------------- orders

class Picker:
    """Weighted product sampling with cumulative arrays (fast for 10^5 orders)."""

    def __init__(self, products: list[Product], weight):
        self.items = [p for p in products if weight(p) > 0]
        self.cumulative = list(itertools.accumulate(weight(p) for p in self.items))

    def pick(self, rng: random.Random) -> Product:
        return self.items[bisect.bisect_left(self.cumulative, rng.random() * self.cumulative[-1])]


def generate(args) -> dict:
    rng = random.Random(args.seed)
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    published_at = iso(datetime.combine(start - timedelta(days=20), datetime.min.time(), UTC).replace(hour=8))
    reference = datetime.combine(end, datetime.max.time(), UTC).replace(microsecond=0)

    products = build_real_catalog(rng, args.scale) if args.catalog == 'real' else build_catalog(rng, args.scale)
    by_id = {p.product_id: p for p in products}
    edges, adjacency = compatibility(products, published_at)
    warehouses, stock = build_stock(rng, products)
    stocked_in = defaultdict(list)
    for row in stock:
        stocked_in[row['product_id']].append(row['warehouse_id'])

    events = calendar_events(start, end)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    order_count = int(args.orders * args.scale) if args.orders_scaled else args.orders
    per_day = distribute(order_count, [day_weight(d, start, events) for d in days])

    # Promotion sets per event, decided once so every order of the event sees the same deals.
    promotions: dict[str, dict[int, float]] = {}
    for event in events.values():
        promo = event['promo']
        if promo and promo['name'] not in promotions:
            local = random.Random(f"{args.seed}-{promo['name']}")
            promotions[promo['name']] = {p.product_id: round(local.uniform(promo['min'], promo['max']), 2)
                                         for p in products if local.random() < promo['share']}

    customer_total = max(50, int(args.customers * args.scale))
    customer_weights = list(itertools.accumulate(rng.lognormvariate(0, 1.1) for _ in range(customer_total)))

    def choose_customer() -> int:
        return CUSTOMER_ID_START + bisect.bisect_left(customer_weights, rng.random() * customer_weights[-1])

    by_category = defaultdict(list)
    for product in products:
        by_category[product.category].append(product)
    category_names = list(CATEGORY_DEMAND)
    category_cumulative = list(itertools.accumulate(CATEGORY_DEMAND[c] for c in category_names))
    pickers_cache: dict[tuple, dict[str, Picker]] = {}

    def pickers(promo_name: str | None, allow_inactive: bool) -> dict[str, Picker]:
        key = (promo_name, allow_inactive)
        if key not in pickers_cache:
            deals = promotions.get(promo_name, {}) if promo_name else {}
            boost = 2.5 if promo_name and promo_name.startswith('black') else 2.0
            pickers_cache[key] = {c: Picker(items, lambda p, d=deals, b=boost: 0 if (not p.active and not allow_inactive)
                                            or not stocked_in[p.product_id] else p.popularity * (b if p.product_id in d else 1))
                                  for c, items in by_category.items()}
        return pickers_cache[key]

    def build(pick: dict[str, Picker]) -> list[Product] | None:
        """A complete PC whose parts are pairwise compatible according to the generated graph."""
        for _ in range(12):
            cpu = pick['CPU'].pick(rng)
            boards = adjacency['CPU_MOTHERBOARD_COMPATIBLE'].get(cpu.product_id)
            coolers = adjacency['CPU_COOLER_COMPATIBLE'].get(cpu.product_id)
            if not boards or not coolers:
                continue
            board = by_id[rng.choice(boards)]
            rams = adjacency['MOTHERBOARD_RAM_COMPATIBLE'].get(board.product_id)
            ssds = adjacency['MOTHERBOARD_STORAGE_COMPATIBLE'].get(board.product_id)
            cases = set(adjacency['MOTHERBOARD_CASE_COMPATIBLE'].get(board.product_id, []))
            gpu = pick['GPU'].pick(rng)
            cooler = by_id[rng.choice(coolers)]
            cases &= set(adjacency['GPU_CASE_COMPATIBLE'].get(gpu.product_id, []))
            cases &= set(adjacency['COOLER_CASE_COMPATIBLE'].get(cooler.product_id, []))
            needed = cpu.attributes['tdp_w'] + gpu.attributes['board_power_w'] + 150
            psus = [pid for pid in adjacency['GPU_PSU_CONNECTORS_COMPATIBLE'].get(gpu.product_id, [])
                    if by_id[pid].attributes['wattage_w'] >= needed]
            if not (rams and ssds and cases and psus):
                continue
            parts = [cpu, board, by_id[rng.choice(rams)], by_id[rng.choice(ssds)], gpu,
                     by_id[rng.choice(psus)], by_id[rng.choice(sorted(cases))], cooler]
            if all(stocked_in[p.product_id] for p in parts):
                return parts
        return None

    orders, items, payments, invoices = [], [], [], []
    order_id, item_id, payment_id, invoice_id = ORDER_ID_START, ORDER_ITEM_ID_START, PAYMENT_ID_START, INVOICE_ID_START
    codes = promo_campaigns(events, start, end)
    redemptions: list[dict] = []
    redemption_id = REDEMPTION_ID_START
    active_uses: set[tuple[int, int]] = set()
    active_count: Counter = Counter()
    first_order: dict[int, datetime] = {}
    builds = 0
    for day, count in zip(days, per_day):
        event = events.get(day, {})
        hours = event.get('hours', HOURS_NORMAL)
        promo_name = event['promo']['name'] if event.get('promo') else None
        deals = promotions.get(promo_name, {}) if promo_name else {}
        pick = pickers(promo_name, day < date(2026, 5, 1))
        peak = event.get('multiplier', 1.0) >= 3
        hour_cumulative = list(itertools.accumulate(hours))
        stamps = sorted(datetime.combine(day, datetime.min.time(), UTC)
                        + timedelta(hours=bisect.bisect_left(hour_cumulative, rng.random() * hour_cumulative[-1]),
                                    seconds=rng.randrange(3600))
                        for _ in range(count))
        for created in stamps:
            customer_id = choose_customer()
            first_order.setdefault(customer_id, created)
            roll = rng.random()
            parts = None
            if roll >= 0.95:
                parts = build(pick)
                builds += parts is not None
            if parts is None:
                size = 1 if roll < 0.58 else 2 if roll < 0.83 else 3
                parts, seen = [], set()
                while len(parts) < size:
                    category = category_names[bisect.bisect_left(category_cumulative, rng.random() * category_cumulative[-1])]
                    product = pick[category].pick(rng)
                    if product.product_id not in seen:
                        seen.add(product.product_id)
                        parts.append(product)
            total = 0
            lines = []
            for product in parts:
                quantity = 1
                if product.category in ('RAM', 'SSD', 'CASE', 'COOLER') and rng.random() < 0.08:
                    quantity = 2
                elif rng.random() < 0.01:
                    quantity = 3
                discount = deals.get(product.product_id, 0.0)
                unit = product.price_cents
                if discount:
                    unit = max(100, int(unit * (1 - discount)) // 10 * 10 - 1)
                total += unit * quantity
                lines.append({'order_item_id': item_id, 'order_id': order_id, 'product_id': product.product_id,
                              'quantity': quantity, 'unit_price_cents': unit, 'sku': product.sku,
                              'product_name': product.name, 'currency': 'EUR', 'publication_version': 1,
                              'warehouse_id': rng.choice(stocked_in[product.product_id])})
                item_id += 1
            items.extend(lines)

            fail_rate = 0.07 if peak else 0.035
            status_roll = rng.random()
            age = reference - created
            if status_roll < fail_rate:
                status, updated, pay_status = 'PAYMENT_FAILED', created + timedelta(seconds=rng.randint(20, 180)), 'FAILED'
            elif status_roll < fail_rate + 0.015:
                status, updated, pay_status = 'CANCELLED', created + timedelta(minutes=rng.randint(2, 40)), None
            elif age < timedelta(days=1):
                status, updated, pay_status = 'PAID', created + timedelta(seconds=rng.randint(20, 180)), 'SUCCEEDED'
            elif age < timedelta(days=3):
                status, updated, pay_status = 'SHIPPED', created + timedelta(hours=rng.randint(6, 30)), 'SUCCEEDED'
            else:
                status, updated, pay_status = 'DELIVERED', created + timedelta(hours=rng.randint(36, 120)), 'SUCCEEDED'
                if rng.random() < 0.022:
                    status, pay_status = 'REFUNDED', 'REFUNDED'
                    updated = created + timedelta(days=rng.randint(5, 30))
            updated = min(updated, reference)

            # Order-level promotion code. A dedicated generator per order keeps every other draw unchanged.
            subtotal, discount = total, 0
            local = random.Random(f'{args.seed}-code-{order_id}')
            for code in sorted((c for c in codes if c['starts_at'] <= created < c['ends_at']), key=lambda c: c['priority']):
                if local.random() >= code['rate'] or subtotal < code['min_subtotal_cents']:
                    continue
                if code.get('first_order_only') and first_order[customer_id] != created:
                    continue
                if (code['code_id'], customer_id) in active_uses:
                    continue
                if code['max_uses'] is not None and active_count[code['code_id']] >= code['max_uses']:
                    continue
                discount = promo_discount(code, subtotal)
                kept = status in ('PAID', 'SHIPPED', 'DELIVERED')
                # A failed, cancelled or refunded order gives its use back (trigger orders.release_promo).
                redemptions.append({'redemption_id': redemption_id, 'code_id': code['code_id'], 'order_id': order_id,
                                    'customer_id': customer_id, 'discount_cents': discount,
                                    'status': 'ACTIVE' if kept else 'RELEASED', 'created_at': iso(created),
                                    'released_at': '' if kept else iso(updated)})
                if kept:
                    active_uses.add((code['code_id'], customer_id))
                    active_count[code['code_id']] += 1
                redemption_id += 1
                break
            total = subtotal - discount
            orders.append({'order_id': order_id, 'customer_id': customer_id, 'status': status, 'total_cents': total,
                           'currency': 'EUR', 'created_at': iso(created), 'updated_at': iso(updated),
                           'discount_cents': discount})

            paid_at = created + timedelta(seconds=rng.randint(5, 90))
            if pay_status and pay_status != 'FAILED' and rng.random() < 0.03:
                # A declined first attempt followed by a successful retry.
                payments.append({'payment_id': payment_id, 'order_id': order_id, 'amount_cents': total, 'status': 'FAILED',
                                 'method': 'SIMULATED_CARD', 'idempotency_key': f'volume-payment-{order_id}-retry',
                                 'currency': 'EUR', 'simulation': 'decline', 'attempts': 1, 'created_at': iso(paid_at)})
                payment_id += 1
                paid_at += timedelta(seconds=rng.randint(30, 300))
            if pay_status:
                payments.append({'payment_id': payment_id, 'order_id': order_id, 'amount_cents': total, 'status': pay_status,
                                 'method': 'SIMULATED_CARD', 'idempotency_key': f'volume-payment-{order_id}',
                                 'currency': 'EUR', 'simulation': 'decline' if pay_status == 'FAILED' else 'success',
                                 'attempts': 1, 'created_at': iso(paid_at)})
                if pay_status in ('SUCCEEDED', 'REFUNDED'):
                    issued = paid_at + timedelta(minutes=1)
                    number = f'MHV-{issued.year}-{invoice_id - INVOICE_ID_START + 1:07d}'
                    invoices.append({'invoice_id': invoice_id, 'order_id': order_id, 'payment_id': payment_id,
                                     'invoice_number': number, 'issued_at': iso(issued), 'total_cents': total,
                                     'pdf_object_key': f'invoices/{issued.year}/{number}.pdf', 'status': 'ISSUED'})
                    invoice_id += 1
                payment_id += 1
            order_id += 1

    customers = []
    for index in range(customer_total):
        cid = CUSTOMER_ID_START + index
        first = rng.choice(FIRST_NAMES)
        last = rng.choice(LAST_NAMES)
        anchor = first_order.get(cid, datetime.combine(end, datetime.min.time(), UTC))
        created = max(datetime(2022, 1, 3, tzinfo=UTC), anchor - timedelta(days=rng.randint(0, 900), seconds=rng.randrange(86400)))
        customers.append({'customer_id': cid, 'first_name': first, 'last_name': last,
                          'email': f'{first.lower()}.{last.lower()}.{cid}@volume.market-hardware.test',
                          'created_at': iso(created)})

    data = {
        'products': products, 'edges': edges, 'warehouses': warehouses, 'stock': stock,
        'customers': customers, 'orders': orders, 'order_items': items, 'payments': payments,
        'invoices': invoices, 'events': events, 'promotions': promotions, 'days': days,
        'promo_codes': promo_code_rows(codes), 'promo_redemptions': redemptions,
        'per_day': per_day, 'published_at': published_at, 'builds': builds,
    }
    # Step 5: parcels, picking and tracking of every paid order (own generator per order).
    data.update(logistics_model.build(data, reference, args.seed, iso))
    # Step 9: product returns of the refunded, delivered orders.
    data.update(returns_model.build(data, args.seed, iso))
    return data


# --------------------------------------------------------------------------- outputs

def black_friday_scenario(data: dict, seed: int) -> dict:
    """Load profile for the next Black Friday, derived from the generated history."""
    days, per_day, events = data['days'], data['per_day'], data['events']
    recent = per_day[-28:]
    baseline = sum(recent) / len(recent)
    history = [(d, n) for d, n in zip(days, per_day) if events.get(d, {}).get('label') == 'Black Friday']
    november = date(days[-1].year, 11, 1)
    target_day = november + timedelta(days=(4 - november.weekday()) % 7 + 21)
    if target_day <= days[-1]:
        target_day = date(target_day.year + 1, 11, 1)
        target_day += timedelta(days=(4 - target_day.weekday()) % 7 + 21)
    expected = round(baseline * 8.0 * 1.15)  # x8 event multiplier, +15 % year-on-year growth
    hourly = distribute(expected, HOURS_PEAK)
    stock_by_product = Counter()
    for row in data['stock']:
        stock_by_product[row['product_id']] += row['quantity']
    rng = random.Random(f'{seed}-black-friday-scenario')
    candidates = sorted((p for p in data['products'] if p.active and stock_by_product[p.product_id] > 0),
                        key=lambda p: (-p.popularity, p.product_id))[:25]
    deals = []
    for product in candidates:
        discount = round(rng.uniform(0.15, 0.40), 2)
        deals.append({'product_id': product.product_id, 'sku': product.sku, 'name': product.name,
                      'category': product.category, 'regular_price_cents': product.price_cents,
                      'deal_price_cents': int(product.price_cents * (1 - discount)) // 10 * 10 - 1,
                      'discount': discount, 'available_units': stock_by_product[product.product_id],
                      'per_customer_limit': 2})
    conversion = 0.025
    views = 7
    peak_rps = max(hourly) / conversion * views / 3600
    # Flash deals at launch (00:00) and prime time (20:00): 15 % of the hour's orders in 5 minutes.
    bursts = [{'time': f'{hour:02d}:00', 'orders_in_5_minutes': round(0.15 * hourly[hour]),
               'orders_per_minute': round(0.15 * hourly[hour] / 5, 1),
               'requests_per_second': round(0.15 * hourly[hour] / 5 / conversion * views / 60, 1)} for hour in (0, 20)]
    burst_rps = max(b['requests_per_second'] for b in bursts)
    levels = [{'level': 'nominal', 'description': 'heure de pointe moyenne', 'requests_per_second': round(peak_rps, 1)},
              {'level': 'burst', 'description': 'ouverture des ventes flash', 'requests_per_second': burst_rps},
              {'level': 'stress', 'description': 'marge de securite x5 (campagne virale, robots)', 'requests_per_second': round(burst_rps * 5, 1)}]
    return {
        'scenario': f'black-friday-{target_day.year}', 'date': target_day.isoformat(), 'timezone': 'Europe/Paris',
        'baseline_orders_per_day': round(baseline, 1),
        'history': [{'date': d.isoformat(), 'orders': n, 'ratio_to_baseline': round(n / baseline, 2)} for d, n in history],
        'expected_orders': expected, 'hourly_orders': hourly,
        'peak_orders_per_minute': round(max(hourly) / 60, 1),
        'assumptions': {'conversion_rate': conversion, 'page_views_per_session': views, 'traffic_mix':
                        {'browse_catalogue': 0.80, 'add_to_cart': 0.15, 'checkout': 0.05}},
        'expected_sessions': round(expected / conversion),
        'peak_requests_per_second': round(peak_rps, 1),
        'flash_bursts': bursts, 'load_test_levels': levels,
        'hot_deals': deals,
    }


def write_csv(path: Path, rows: list[dict], header: list[str] | None = None) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = header or list(rows[0])
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=header, lineterminator='\n', extrasaction='ignore')
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in row.items()})
    return len(rows)


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=False) + '\n', encoding='utf-8')


def node_rows(products: list[Product], published_at: str) -> tuple[list[str], list[dict]]:
    with (ROOT / 'data/neo4j/product_nodes.csv').open(encoding='utf-8', newline='') as stream:
        header = next(csv.reader(stream))
    rows = []
    for p in products:
        row = {'product_id': p.product_id, 'sku': p.sku, 'name': p.name, 'category': p.category, 'brand': p.brand,
               'source_version': f'pim-{p.product_id}-v1', 'publication_version': 1, 'validation_status': 'APPROVED',
               'technical_validation_version': 'rules-v3-1', 'published_at': published_at,
               'provenance': 'volume-generator-v1', 'technical_attributes_json': json.dumps(p.attributes)}
        for key, value in p.attributes.items():
            if key in header:
                row[key] = value
        rows.append(row)
    return header, rows



def promo_summary(data: dict) -> dict:
    """Uses and discount per code (ACTIVE uses are those the database counts in used_count)."""
    codes = {row['code_id']: row['code'] for row in data['promo_codes']}
    result = {code: {'active_uses': 0, 'released_uses': 0, 'discount_cents': 0} for code in codes.values()}
    for row in data['promo_redemptions']:
        entry = result[codes[row['code_id']]]
        if row['status'] == 'ACTIVE':
            entry['active_uses'] += 1
            entry['discount_cents'] += row['discount_cents']
        else:
            entry['released_uses'] += 1
    return result


def main(argv=None) -> dict:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument('--scale', type=float, default=1.0, help='scales products, customers and orders (default 1.0)')
    parser.add_argument('--orders', type=int, default=200_000)
    parser.add_argument('--customers', type=int, default=25_000)
    parser.add_argument('--catalog', choices=['real', 'synthetic'], default='real',
                        help='real: curated Kaggle products (catalog_real.csv) + current generation; synthetic: generated')
    parser.add_argument('--start', default='2025-11-01')
    parser.add_argument('--end', default='2026-10-31')
    parser.add_argument('--out', default=str(HERE / 'generated'))
    args = parser.parse_args(argv)
    args.orders_scaled = True

    data = generate(args)
    out = Path(args.out)
    for folder in OUTPUT_FOLDERS:  # never mix files of two different generations
        if (out / folder).exists():
            shutil.rmtree(out / folder)
    counts = {}
    products = data['products']
    write_json(out / 'catalog/products.json', [p.document(data['published_at']) for p in products])
    counts['products'] = len(products)
    pim = [{'product_id': p.product_id, 'sku': p.sku, 'name': p.name, 'brand': p.brand, 'category': p.category,
            'price_eur': f'{p.price_cents / 100:.2f}', 'currency': 'EUR', 'active': p.active,
            'source_version': f'pim-{p.product_id}-v1', 'publication_version': 1, 'published_at': data['published_at'],
            'validation_status': 'APPROVED', 'attributes_json': json.dumps(p.attributes)} for p in products]
    write_csv(out / 'pim/products_import.csv', pim)
    header, nodes = node_rows(products, data['published_at'])
    write_csv(out / 'neo4j/product_nodes.csv', nodes, header)
    counts['compatibility_edges'] = write_csv(out / 'neo4j/compatibility_edges.csv', data['edges'])
    for name in ['warehouses', 'stock', 'customers', 'promo_codes', 'orders', 'order_items', 'payments', 'invoices',
                 'promo_redemptions', 'shipment_items', 'picking_tasks', 'shipment_events']:
        counts[name] = write_csv(out / f'postgres/{name}.csv', data[name])
    counts['shipments'] = write_csv(out / 'postgres/shipments.csv', data['shipments'], logistics_model.SHIPMENT_COLUMNS)
    # Step 8: daily shopping funnel (analytics database).
    clicks = clickstream_model.daily(data, args.seed)
    counts['returns'] = write_csv(out / 'postgres/returns.csv', data['returns'], returns_model.RETURN_COLUMNS)
    counts['return_items'] = write_csv(out / 'postgres/return_items.csv', data['return_items'], returns_model.ITEM_COLUMNS)
    counts['clickstream_daily'] = write_csv(out / 'analytics/clickstream_daily.csv', clicks, clickstream_model.COLUMNS)
    scenario = black_friday_scenario(data, args.seed)
    write_json(out / 'scenarios/black-friday.json', scenario)

    statuses = Counter(o['status'] for o in data['orders'])
    daily = sorted(zip(data['days'], data['per_day']), key=lambda x: -x[1])
    revenue = sum(o['total_cents'] for o in data['orders'] if o['status'] in ('PAID', 'SHIPPED', 'DELIVERED'))
    files = {str(path.relative_to(out)).replace('\\', '/'): hashlib.sha256(path.read_bytes()).hexdigest()
             for folder in OUTPUT_FOLDERS for path in sorted((out / folder).rglob('*')) if path.is_file()}
    manifest = {
        'dataset': DATASET, 'seed': args.seed, 'scale': args.scale, 'catalog': args.catalog,
        'period': {'start': args.start, 'end': args.end},
        'products_by_origin': dict(sorted(Counter(p.origin for p in products).items())),
        'products_by_category': dict(Counter(p.category for p in products)),
        'counts': counts, 'order_status': dict(sorted(statuses.items())), 'complete_pc_builds': data['builds'],
        'recognised_revenue_cents': revenue,
        'promotions': promo_summary(data),
        'logistics': logistics_model.summary(data),
        'clickstream': clickstream_model.summary(clicks),
        'returns': returns_model.summary(data),
        'average_orders_per_day': round(sum(data['per_day']) / len(data['per_day']), 1),
        'busiest_days': [{'date': d.isoformat(), 'orders': n, 'event': data['events'].get(d, {}).get('label')} for d, n in daily[:10]],
        'id_ranges': {'products': [products[0].product_id, products[-1].product_id],
                      'customers': [CUSTOMER_ID_START, CUSTOMER_ID_START + counts['customers'] - 1],
                      'orders': [ORDER_ID_START, ORDER_ID_START + counts['orders'] - 1],
                      'warehouses': [w[0] for w in WAREHOUSES]},
        'black_friday_scenario': {k: scenario[k] for k in ('scenario', 'date', 'expected_orders', 'peak_orders_per_minute', 'load_test_levels')},
        'files': files,
    }
    write_json(out / 'manifest.json', manifest)
    print(json.dumps({k: manifest[k] for k in ('counts', 'order_status', 'complete_pc_builds', 'average_orders_per_day')}, indent=1))
    print('Busiest days:', ', '.join(f"{d['date']} {d['orders']} ({d['event']})" for d in manifest['busiest_days'][:5]))
    return manifest


if __name__ == '__main__':
    main()
