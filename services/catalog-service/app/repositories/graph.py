"""Fixed parameterized Cypher over the Neo4j HTTP API, plus the explicit V3 fixture candidates."""
import csv
from collections import defaultdict
from functools import lru_cache

import httpx

from ..core.config import ROOT, settings


def query(statement, **parameters):
    env = settings()
    with httpx.Client(timeout=30, trust_env=False) as client:
        response = client.post(env.get('NEO4J_HTTP_URL', 'http://127.0.0.1:7474') + '/db/neo4j/tx/commit',
            auth=('neo4j', env['NEO4J_PASSWORD']),
            json={'statements': [{'statement': statement, 'parameters': parameters}]})
        response.raise_for_status()
        data = response.json()
        if data['errors']:
            raise RuntimeError('Neo4j: ' + data['errors'][0]['code'])
        result = data['results'][0]
        return [dict(zip(result['columns'], row['row'])) for row in result['data']]


VOLUME_CANDIDATES = ROOT / 'data/volume/generated/neo4j/compatibility_edges.csv'


def candidates():
    """Tracked V3 fixture allowlist."""
    with (ROOT / 'data/neo4j/compatibility_edges.csv').open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


@lru_cache(maxsize=2)
def _indexed_candidates(volume_stamp):
    """Allowlist indexed by product id: tracked fixtures plus the optional generated volume dataset.

    Volume candidates are explicit rows written by data/volume/generate.py; like fixture rows they
    are revalidated against the approved attributes at every publication (valid_pair)."""
    rows = candidates()
    if volume_stamp is not None:
        with VOLUME_CANDIDATES.open(encoding='utf-8-sig', newline='') as stream:
            rows += list(csv.DictReader(stream))
    index = defaultdict(list)
    for row in rows:
        index[int(row['from_id'])].append(row)
        if row['to_id'] != row['from_id']:
            index[int(row['to_id'])].append(row)
    return index, rows


def _volume_stamp():
    try:
        return VOLUME_CANDIDATES.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def candidates_for(product_id):
    return _indexed_candidates(_volume_stamp())[0].get(product_id, [])


def all_candidates():
    return _indexed_candidates(_volume_stamp())[1]


def upsert_product(product_id, properties, edges, updated):
    # One graph transaction invalidates every old incident edge before revalidating only allowlisted candidates.
    return query('''MERGE (p:Product {product_id:$id})
        WITH p, coalesce(p.provenance,$props.provenance) AS provenance
        SET p = $props SET p.provenance=provenance, p.pim_source='UnoPim approved revision'
        WITH p OPTIONAL MATCH (p)-[r:COMPATIBLE]-(:Product)
        SET r.validation_status='INVALIDATED', r.updated_at=$updated
        WITH DISTINCT p
        CALL (p) {
            UNWIND $edges AS e
            MATCH (a:Product {product_id:e.a}), (b:Product {product_id:e.b})
            MERGE (a)-[r:COMPATIBLE {rule:e.rule,relation_type:e.relation_type}]->(b)
            SET r += e.props
        }
        RETURN p.product_id AS id''', id=product_id, props=properties, edges=edges, updated=updated)


def compatible(product_id, category=None):
    return query('''MATCH (a:Product {product_id:$id})-[r:COMPATIBLE]-(b:Product)
        WHERE a.active=true AND b.active=true AND r.validation_status='RULE_VALIDATED'
          AND ($category IS NULL OR b.category=$category)
          AND a.validation_status='APPROVED' AND b.validation_status='APPROVED'
        RETURN a.publication_version AS source_version, a.publication_digest AS source_digest,
          b.product_id AS id, b.publication_version AS version, b.publication_digest AS digest,
          r.rule AS rule, r.rule_version AS rule_version, r.provenance AS provenance,
          r.from_publication_version AS from_version, r.to_publication_version AS to_version,
          startNode(r).product_id AS from_id, r.validation_status AS validation_status
        ORDER BY id,rule LIMIT 100''', id=product_id, category=category)
