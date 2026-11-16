"""Virtual waiting room of the checkout (step 6b, ADR 0015).

A checkout drives the Saga inline (reservation, payment, confirmation): it is the heaviest request of the
platform. Each Orders process admits at most ORDERS_CHECKOUT_CONCURRENCY checkouts at once (default 8); a
checkout waits up to ORDERS_CHECKOUT_WAIT_SECONDS (default 1) for a slot, then gets 429 CHECKOUT_QUEUE with a
jittered Retry-After so that waiting buyers come back spread out. The storefront retries the same attempt
(same Idempotency-Key) on its own: a buyer in the queue never creates a second order. Browsing, carts and
the other routes are not affected, so the catalogue stays responsive while checkouts queue.
"""
import random
import threading
from contextlib import contextmanager

from fastapi import HTTPException

from ..core.config import checkout_concurrency, checkout_wait_seconds

_slots = {'size': None, 'semaphore': None}
_lock = threading.Lock()


def slots():
    size = checkout_concurrency()
    with _lock:
        if _slots['size'] != size:
            _slots.update(size=size, semaphore=threading.BoundedSemaphore(size))
        return _slots['semaphore']


def retry_after() -> int:
    return random.randint(2, 5)


@contextmanager
def admitted():
    semaphore = slots()
    if not semaphore.acquire(timeout=checkout_wait_seconds()):
        raise HTTPException(status_code=429, headers={'Retry-After': str(retry_after())}, detail={
            'code': 'CHECKOUT_QUEUE', 'message': 'High demand: the checkout will be retried shortly'})
    try:
        yield
    finally:
        semaphore.release()
