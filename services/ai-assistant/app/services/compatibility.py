"""Step 25 (ADR 0031): compatibility answers proven by Neo4j, returned with the Cypher query to replay them.

The answer text is built only from the rows the proof query returned: a compatibility is stated only when a
RULE_VALIDATED edge exists between the two products at their current publication versions. Anything else is
"not proven" (never "compatible"). POST /api/ai/proofs/verify replays a proof, and only the exact proof query.
"""
import re

from market_common.common import fail

from ..clients import catalog
from ..repositories import graph
from . import solver

LABEL = {'CPU': 'processeur', 'MOTHERBOARD': 'carte mère', 'RAM': 'mémoire', 'GPU': 'carte graphique', 'SSD': 'SSD',
         'PSU': 'alimentation', 'CASE': 'boîtier', 'COOLER': 'ventirad'}


def rule_between(a, b):
    """(rule, from part, to part) for the pair, in the direction edges are stored; None when no direct rule."""
    for rule, (first, second) in solver.EDGES.items():
        if (a.category, b.category) == (first, second):
            return rule, a, b
        if (b.category, a.category) == (first, second):
            return rule, b, a
    return None


def product(part):
    return {'product_id': part.product_id, 'name': part.name, 'category': part.category,
            'publication_version': part.version}


def check(first_id, second_id):
    try:
        parts, _ = catalog.published_parts()
    except catalog.CatalogUnavailable:
        fail(503, 'CATALOG_UNAVAILABLE', 'Catalogue temporarily unavailable')
    by_id = {p.product_id: p for p in parts}
    missing = [pid for pid in (first_id, second_id) if pid not in by_id]
    if missing:
        return {'status': 'UNKNOWN_PRODUCT', 'products': [], 'rule': None, 'proof': None,
                'answer': f"Produit inconnu du catalogue publié : {', '.join(map(str, missing))}. "
                          'Aucune compatibilité ne peut être affirmée.'}
    a, b = by_id[first_id], by_id[second_id]
    found = rule_between(a, b)
    if found is None:
        return {'status': 'NO_DIRECT_RULE', 'products': [product(a), product(b)], 'rule': None, 'proof': None,
                'answer': f"Il n'existe pas de règle de compatibilité directe entre un(e) {LABEL[a.category]} et "
                          f"un(e) {LABEL[b.category]}. Leur association se vérifie dans une configuration complète."}
    rule, source, target = found
    try:
        proof = graph.prove(rule, source.product_id, target.product_id)
    except graph.GraphUnavailable:
        fail(503, 'GRAPH_UNAVAILABLE', 'Compatibility graph temporarily unavailable')
    current = [row for row in proof['rows']
               if row['from_version'] == source.version and row['to_version'] == target.version]
    if current:
        row = current[0]
        answer = (f"Oui : {source.name} et {target.name} sont compatibles selon la règle {row['rule']} "
                  f"({row['rule_version']}, {row['provenance']}), validée le {row['validated_at']}. "
                  f"Preuve : {len(proof['rows'])} relation trouvée par la requête Cypher ci-dessous.")
        status = 'VALIDATED'
    elif proof['rows']:
        answer = (f"Non prouvé : la relation {rule} existe, mais pour une autre version publiée de "
                  f"{source.name} ou {target.name}. Elle ne compte pas tant qu'elle n'est pas revalidée.")
        status = 'NOT_PROVEN'
    else:
        answer = (f"Non prouvé : la requête Cypher ne trouve aucune relation {rule} validée entre {source.name} et "
                  f"{target.name} (0 ligne). Le configurateur ne les associera jamais.")
        status = 'NOT_PROVEN'
    return {'status': status, 'products': [product(source), product(target)], 'rule': rule, 'proof': proof,
            'answer': answer}


def normalized(cypher):
    return re.sub(r'\s+', ' ', cypher or '').strip()


def verify(cypher, parameters, expected_rows):
    """Replays a proof; refuses any query but the proof query itself, and any extra or mistyped parameter."""
    if normalized(cypher) != normalized(graph.PROOF):
        fail(422, 'PROOF_QUERY_NOT_ALLOWED', 'Only the compatibility proof query can be replayed')
    if set(parameters) != {'rule', 'from_id', 'to_id'} or parameters['rule'] not in solver.EDGES \
            or not all(isinstance(parameters[k], int) and not isinstance(parameters[k], bool) for k in ('from_id', 'to_id')):
        fail(422, 'PROOF_PARAMETERS_INVALID', 'Parameters must be rule, from_id and to_id')
    try:
        replay = graph.prove(parameters['rule'], parameters['from_id'], parameters['to_id'])
    except graph.GraphUnavailable:
        fail(503, 'GRAPH_UNAVAILABLE', 'Compatibility graph temporarily unavailable')
    return {'matches': replay['rows'] == expected_rows, 'rows': replay['rows'], 'expected_rows': expected_rows,
            'executed_at': replay['executed_at'], 'access_mode': replay['access_mode']}


IDS = re.compile(r'(?:#|\bmh-[a-z]+-|\b)(\d{4,6})\b', re.IGNORECASE)


def asked_pair(message):
    """Two product ids in a compatibility question ('le 1001 est-il compatible avec le 1010 ?'), else None."""
    if not re.search(r'compatib|va avec|rentre dans|fonctionne avec', message, re.IGNORECASE):
        return None
    ids = [int(found) for found in IDS.findall(message)]
    unique = list(dict.fromkeys(ids))
    return tuple(unique[:2]) if len(unique) >= 2 else None
