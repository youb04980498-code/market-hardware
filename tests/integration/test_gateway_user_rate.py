"""Finitions: the gateway limits order writes per customer (Traefik user-rate, counted on the bearer token).

One customer firing 80 cart validations at once is partly refused with 429, while another customer keeps being
served. Cart validation only reads prices and stock: nothing is ordered or reserved.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
BASE = 'http://127.0.0.1:8080'
CONFIG = dotenv_values(ROOT / '.env')
CART = {'items': [{'product_id': 1001, 'quantity': 1}], 'warehouse_id': 1}


def token(name):
    response = httpx.post(BASE + '/api/auth/login', json={'username': CONFIG[f'DEV_{name}_EMAIL'],
                          'password': CONFIG[f'DEV_{name}_PASSWORD']}, timeout=30, trust_env=False)
    response.raise_for_status()
    return response.json()['access_token']


def validate(client, bearer):
    return client.post(BASE + '/api/orders/cart/validate', json=CART,
                       headers={'Authorization': 'Bearer ' + bearer}).status_code


def test_one_customer_is_limited_without_affecting_another():
    spammer, other = token('CUSTOMER'), token('OTHER')
    with httpx.Client(timeout=30, trust_env=False, limits=httpx.Limits(max_connections=80)) as client, \
            ThreadPoolExecutor(max_workers=80) as pool:
        codes = list(pool.map(lambda _: validate(client, spammer), range(80)))
        other_code = validate(client, other)
    admitted = [code for code in codes if code != 429]
    # Measured on 15/12/2026: 58 refused by the gateway, 22 let through (burst of 20 plus the refill during the
    # volley). Of those, Orders itself may answer 503 when 20 validations arrive at the same instant.
    assert codes.count(429) >= 40, codes
    assert len(admitted) <= 30, codes
    assert other_code == 200  # the limit is per customer: another customer is still served
