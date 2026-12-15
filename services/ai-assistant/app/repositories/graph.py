"""Graph Compatibility Query (step 22): fixed, parameterized Cypher in a READ access-mode transaction.

Neo4j Community has no read-only role; every transaction is opened with `Access-Mode: READ`, so even a write
statement would be refused by the server. No caller-supplied Cypher is ever executed.

Two queries: the solver needs only which pairs are validated (compact rows), and the response needs the proof
(rule, version, provenance, date) of the few edges of the chosen build.
"""
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from ..core.config import settings

VALIDATED = '''MATCH (a:Product)-[r:COMPATIBLE {relation_type:$type}]->(b:Product)
WHERE a.product_id IN $from_ids AND b.product_id IN $to_ids
  AND r.validation_status='RULE_VALIDATED' AND a.active=true AND b.active=true
  AND a.validation_status='APPROVED' AND b.validation_status='APPROVED'
RETURN [a.product_id, b.product_id, r.from_publication_version, r.to_publication_version] AS edge'''
DETAILS = '''UNWIND $pairs AS pair
MATCH (a:Product {product_id:pair[1]})-[r:COMPATIBLE {relation_type:pair[0]}]->(b:Product {product_id:pair[2]})
WHERE r.validation_status='RULE_VALIDATED'
RETURN r.relation_type AS rule_type, a.product_id AS from_id, b.product_id AS to_id, r.rule AS rule,
  r.rule_version AS rule_version, r.provenance AS provenance, r.validated_at AS validated_at,
  r.from_publication_version AS from_version, r.to_publication_version AS to_version'''
CACHE_SECONDS, CACHE_SIZE = 60, 32
_CACHE, _LOCK = {}, threading.Lock()


class GraphUnavailable(RuntimeError):
    pass


def _run(statements):
    config = settings()
    try:
        response = httpx.post(config['neo4j_http_url'] + '/db/neo4j/tx/commit', auth=('neo4j', config['neo4j_password']),
                              headers={'Access-Mode': 'READ'}, json={'statements': statements}, timeout=30,
                              trust_env=False)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError):
        raise GraphUnavailable('NEO4J_UNAVAILABLE') from None
    if data['errors']:
        raise GraphUnavailable(data['errors'][0]['code'])
    return data['results']


def validated_edges(requests):
    """requests: [(relation type, from ids, to ids)] -> compact validated edges, in one read-only transaction.

    The same candidate sets give the same statements: they are kept CACHE_SECONDS. Freshness is still checked
    by the caller against the current publication versions."""
    requests = [(kind, sorted(a), sorted(b)) for kind, a, b in requests if a and b]
    key = hashlib.sha256(json.dumps(requests).encode()).hexdigest()
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and time.monotonic() - cached[1] < CACHE_SECONDS:
            return cached[0]
    # One read-only transaction per relation type, in parallel: each walks every edge of its source products,
    # so the eight run in the time of the slowest instead of their sum.
    with ThreadPoolExecutor(max_workers=max(1, len(requests))) as pool:
        results = list(pool.map(lambda r: _run([{'statement': VALIDATED, 'parameters': {
            'type': r[0], 'from_ids': r[1], 'to_ids': r[2]}}])[0], requests))
    rows = [{'rule_type': kind, 'from_id': edge[0], 'from_version': edge[2], 'to_id': edge[1], 'to_version': edge[3]}
            for (kind, _, _), result in zip(requests, results) for (edge,) in (row['row'] for row in result['data'])]
    with _LOCK:
        if len(_CACHE) >= CACHE_SIZE:
            _CACHE.pop(min(_CACHE, key=lambda k: _CACHE[k][1]))
        _CACHE[key] = (rows, time.monotonic())
    return rows


def edge_details(pairs):
    """pairs: [(relation type, from id, to id)] -> the proof of each validated edge."""
    if not pairs:
        return []
    result = _run([{'statement': DETAILS, 'parameters': {'pairs': [list(pair) for pair in pairs]}}])[0]
    return [dict(zip(result['columns'], row['row'])) for row in result['data']]


def ping():
    _run([{'statement': 'RETURN 1'}])


# Step 25: the proof of ONE compatibility, returned with every answer so that anyone can replay it in the Neo4j
# Browser (http://localhost:7474) or through POST /api/ai/proofs/verify. Only this exact text is ever replayed.
PROOF = '''MATCH (a:Product {product_id: $from_id})-[r:COMPATIBLE {relation_type: $rule}]->(b:Product {product_id: $to_id})
WHERE r.validation_status = 'RULE_VALIDATED' AND a.active = true AND b.active = true
RETURN r.rule AS rule, r.rule_version AS rule_version, r.provenance AS provenance,
       r.validated_at AS validated_at, r.from_publication_version AS from_version,
       r.to_publication_version AS to_version'''


def prove(rule, from_id, to_id):
    """Runs the proof query (READ access mode) and returns it with its parameters and rows."""
    from datetime import UTC, datetime
    parameters = {'rule': rule, 'from_id': int(from_id), 'to_id': int(to_id)}
    started = time.perf_counter()
    result = _run([{'statement': PROOF, 'parameters': parameters}])[0]
    return {'cypher': PROOF, 'parameters': parameters, 'access_mode': 'READ',
            'rows': [dict(zip(result['columns'], row['row'])) for row in result['data']],
            'executed_at': datetime.now(UTC).isoformat(timespec='seconds'),
            'seconds': round(time.perf_counter() - started, 3)}
