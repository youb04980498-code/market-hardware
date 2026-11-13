"""Compatibility rules revalidated against approved attributes. Missing evidence means not compatible."""
import json
from collections import Counter

from ..repositories import graph
from ..repositories.graph import all_candidates, candidates, candidates_for
from ..schemas.graphql import CompatibilityCandidate, product_type

__all__ = ['all_candidates', 'candidates', 'candidates_for', 'compatible_products', 'sync_product', 'valid_pair']


def valid_pair(relation, a, b):
    if not a or not b or not a['active'] or not b['active']:
        return False
    at, bt = a['attributes'], b['attributes']
    rules = {
        'CPU_MOTHERBOARD_COMPATIBLE': ('CPU', 'MOTHERBOARD', lambda: at['socket'] == bt['socket'] and at['memory_type'] == bt['memory_type']),
        'CPU_COOLER_COMPATIBLE': ('CPU', 'COOLER', lambda: at['socket'] in bt['sockets'] and bt['cooling_capacity_w'] >= at['tdp_w']),
        'MOTHERBOARD_RAM_COMPATIBLE': ('MOTHERBOARD', 'RAM', lambda: at['memory_type'] == bt['memory_type'] and bt['capacity_gb'] <= at['max_memory_gb']),
        'MOTHERBOARD_CASE_COMPATIBLE': ('MOTHERBOARD', 'CASE', lambda: at['form_factor'] in bt['motherboard_forms']),
        'MOTHERBOARD_STORAGE_COMPATIBLE': ('MOTHERBOARD', 'SSD', lambda: (bt['interface'] == 'NVMe' and at['m2_slots'] > 0) or (bt['interface'] == 'SATA' and at['sata_ports'] > 0)),
        'GPU_CASE_COMPATIBLE': ('GPU', 'CASE', lambda: at['length_mm'] <= bt['max_gpu_length_mm']),
        'GPU_PSU_CONNECTORS_COMPATIBLE': ('GPU', 'PSU', lambda: all(bt['gpu_connectors'].get(k, 0) >= v for k, v in Counter(at['power_connectors']).items())),
        'COOLER_CASE_COMPATIBLE': ('COOLER', 'CASE', lambda: at['height_mm'] <= bt['max_cooler_height_mm']),
    }
    try:
        ac, bc, predicate = rules[relation]
        return a['category'] == ac and b['category'] == bc and predicate()
    except (KeyError, TypeError, ValueError):
        return False


def sync_product(document, published):
    """Projects one approved product and its allowlisted, revalidated edges into Neo4j (used by product-sync)."""
    pid = document['product_id']
    attributes = document['attributes']
    properties = {key: document[key] for key in ['product_id', 'sku', 'name', 'category', 'brand',
        'active', 'source_version', 'source_revision', 'publication_version', 'published_at',
        'validation_status', 'technical_validation_version', 'source_system']}
    properties.update(technical_attributes_json=json.dumps(attributes, sort_keys=True, separators=(',', ':')),
                      provenance='UnoPim approved revision', publication_digest=document['publication_digest'])
    properties.update({key: json.dumps(value, sort_keys=True) if isinstance(value, dict) else value
                       for key, value in attributes.items()})
    edges = []
    for source in candidates_for(pid):
        a_id, b_id = int(source['from_id']), int(source['to_id'])
        if pid not in (a_id, b_id):
            continue
        a, b = published.get(a_id), published.get(b_id)
        if not a or not b:
            continue
        edges.append({'a': a_id, 'b': b_id, 'rule': source['rule'], 'relation_type': source['type'],
            'props': {'validation_status': 'RULE_VALIDATED' if valid_pair(source['type'], a, b) else 'INVALIDATED',
                'rule_version': source['rule_version'], 'provenance': source['provenance'],
                'source': 'UnoPim approved projections; explicit V3 fixture candidate',
                'source_version': source['source_version'], 'validated_at': document['published_at'],
                'updated_at': document['published_at'], 'from_publication_version': a['publication_version'],
                'to_publication_version': b['publication_version'], 'from_source_version': a['source_version'],
                'to_source_version': b['source_version']}})
    graph.upsert_product(pid, properties, edges, document['published_at'])


def compatible_products(catalogue, product_id, category):
    """Edges count only when both endpoints still match the exact published versions and digests."""
    source = catalogue.active_source(product_id)
    if source is None:
        return []
    rows = graph.compatible(product_id, category.value if category else None)
    result = []
    for row in rows:
        if row['source_version'] != source['publication_version'] or row['source_digest'] != source['publication_digest']:
            continue
        other = catalogue.active_publication(row['id'], row['version'], row['digest'])
        if other is None:
            continue
        versions = (source['publication_version'], other['publication_version'])
        edge_versions = (row['from_version'], row['to_version'])
        if row['from_id'] != product_id:
            edge_versions = edge_versions[::-1]
        if versions != edge_versions:
            continue
        result.append(CompatibilityCandidate(product=product_type(other), rule=row['rule'],
            rule_version=row['rule_version'], provenance=row['provenance'], validation_status=row['validation_status']))
    return result
