"""Redis availability cache owned by Inventory (step 4). PostgreSQL stays the source of truth.

Writers publish `quantity - reserved_quantity` at the end of the stock transaction, while they still hold the
stock row locks: publications therefore happen in commit order and an older value cannot overwrite a newer
one. If the commit then fails, the keys are deleted. Readers use MGET; a missing key is read from PostgreSQL
and only added if still absent (SET NX), so a reader never overwrites a writer. Keys expire after 60 s to
bound any drift (manual SQL, Redis restart). Any Redis error falls back to PostgreSQL: the cache can make a
refusal faster, never make a sale possible or impossible on its own.
"""
import logging
import time

from market_common.common import env

LOG = logging.getLogger('inventory-cache')
TTL_SECONDS = 60
RETRY_AFTER_SECONDS = 30
_state = {'client': None, 'down_until': 0.0}


def key(product_id, warehouse_id):
    return f'inventory:available:{int(product_id)}:{int(warehouse_id)}'


def client():
    """Lazily created client; None while Redis is disabled or recently failed."""
    url = env().get('REDIS_URL')
    if not url or time.monotonic() < _state['down_until']:
        return None
    if _state['client'] is None:
        import redis
        _state['client'] = redis.Redis.from_url(url, socket_timeout=0.2, socket_connect_timeout=0.2)
    return _state['client']


def failed(error):
    _state['down_until'] = time.monotonic() + RETRY_AFTER_SECONDS
    LOG.warning('Redis unavailable, PostgreSQL only for %ss: %s', RETRY_AFTER_SECONDS, type(error).__name__)


def available_rows(conn, pairs):
    if not pairs:
        return []
    return conn.execute('''SELECT s.product_id,s.warehouse_id,s.quantity-s.reserved_quantity AS available
        FROM inventory.stock s JOIN unnest(%s::bigint[],%s::bigint[]) AS p(product_id,warehouse_id)
        USING(product_id,warehouse_id)''', ([p for p, _ in pairs], [w for _, w in pairs])).fetchall()


def publish(conn, pairs):
    """Call as the last statement of a stock transaction (row locks still held)."""
    redis = client()
    pairs = sorted(set(pairs))
    if redis is None or not pairs:
        return
    rows = {(r['product_id'], r['warehouse_id']): r['available'] for r in available_rows(conn, pairs)}
    try:
        with redis.pipeline(transaction=False) as pipe:
            for pair in pairs:
                pipe.set(key(*pair), rows.get(pair, 0), ex=TTL_SECONDS)
            pipe.execute()
    except Exception as error:  # noqa: BLE001 -- the cache must never break a stock change
        failed(error)


def forget(pairs):
    """After a failed commit: drop the published values so readers go back to PostgreSQL."""
    redis = client()
    if redis is None or not pairs:
        return
    try:
        redis.delete(*[key(*pair) for pair in set(pairs)])
    except Exception as error:  # noqa: BLE001
        failed(error)


def read(conn, pairs):
    """{(product_id, warehouse_id): available} from Redis, PostgreSQL for misses or when Redis is down."""
    pairs = list(dict.fromkeys(pairs))
    result, missing = {}, pairs
    redis = client()
    if redis is not None:
        try:
            values = redis.mget([key(*pair) for pair in pairs])
            result = {pair: int(value) for pair, value in zip(pairs, values, strict=True) if value is not None}
            missing = [pair for pair in pairs if pair not in result]
        except Exception as error:  # noqa: BLE001
            failed(error)
            redis, result, missing = None, {}, pairs
    if missing:
        found = {(r['product_id'], r['warehouse_id']): r['available'] for r in available_rows(conn, missing)}
        for pair in missing:
            result[pair] = found.get(pair, 0)
        if redis is not None:
            try:
                with redis.pipeline(transaction=False) as pipe:
                    for pair in missing:
                        pipe.set(key(*pair), result[pair], ex=TTL_SECONDS, nx=True)
                    pipe.execute()
            except Exception as error:  # noqa: BLE001
                failed(error)
    return result
