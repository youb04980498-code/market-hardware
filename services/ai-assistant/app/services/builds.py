"""POST /api/ai/builds: gathers the authorised inputs, runs the solver, explains the result (step 22, ADR 0028).

Tools, in order: Catalog GraphQL (published prices and attributes), Inventory (sellable stock per operational
warehouse), Neo4j in read-only mode (validated compatibility edges), then the deterministic solver. A build is a
quote, not a reservation: Orders re-prices and Inventory reserves at checkout.
"""
import hashlib
import json
import time

from market_common.common import RemoteError, fail

from ..clients import catalog, inventory
from ..repositories import graph
from . import solver

ROLE = {'CPU': 'Processeur', 'MOTHERBOARD': 'Carte mère', 'RAM': 'Mémoire', 'GPU': 'Carte graphique',
        'SSD': 'Stockage', 'PSU': 'Alimentation', 'CASE': 'Boîtier', 'COOLER': 'Refroidissement'}


def money(cents):
    euros, rest = divmod(int(cents), 100)
    return f'{euros:,}'.replace(',', ' ') + f',{rest:02d} €'


def fresh_edges(rows, parts):
    """Edges count only when both ends are still at the publication version the edge was validated for."""
    versions = {p.product_id: p.version for p in parts}
    return [row for row in rows if versions.get(int(row['from_id'])) == row['from_version']
            and versions.get(int(row['to_id'])) == row['to_version']]


def justification(category, part, request, plan):
    a = part.attributes
    if category == 'CPU':
        return f'Score processeur {a["performance_score"]}/100, socket {a["socket"]}, {a["memory_type"]}, {a["tdp_w"]} W.'
    if category == 'GPU':
        return f'Score graphique {a["performance_score"]}/100, {a["length_mm"]} mm, {a["board_power_w"]} W.'
    if category == 'RAM':
        return f'{a["capacity_gb"]} Go {a["memory_type"]} en {a["modules"]} barrette(s) : exigence de {request.ram()} Go.'
    if category == 'SSD':
        return f'{a["capacity_gb"]} Go {a["interface"]} : exigence de {request.storage()} Go.'
    if category == 'PSU':
        _, watts = solver.power_needed(plan.parts['CPU'], plan.parts.get('GPU'))
        connectors = ' ; connecteurs de la carte graphique fournis' if plan.parts.get('GPU') else ''
        return f'{a["wattage_w"]} W pour {watts} W requis{connectors}.'
    if category == 'CASE':
        return f'Carte graphique jusqu\'à {a["max_gpu_length_mm"]} mm, ventirad jusqu\'à {a["max_cooler_height_mm"]} mm.'
    if category == 'COOLER':
        return f'Dissipe {a["cooling_capacity_w"]} W, hauteur {a["height_mm"]} mm.'
    return f'Format {a["form_factor"]}, la moins chère compatible avec le processeur, la mémoire, le SSD et le boîtier.'


def alternative(label, plan):
    gpu = plan.parts.get('GPU')
    return {'label': label, 'total_cents': plan.total_cents, 'warehouse_id': plan.warehouse_id,
            'performance_score': plan.score, 'cpu': plan.parts['CPU'].name, 'gpu': gpu.name if gpu else None}


def build(body):
    started = time.perf_counter()
    request = solver.Request(body.budget_cents, body.usage, body.requirements.min_ram_gb,
                             body.requirements.min_storage_gb, body.requirements.warehouse_id,
                             body.preferences.cpu_brand, body.preferences.include_gpu)
    try:
        parts, price_checked_at = catalog.published_parts()
        stock, names, stock_checked_at = inventory.operational_stock([p.product_id for p in parts])
        ids = solver.edge_candidates(request, parts, stock)
        rows = graph.validated_edges([(rule, ids[a], ids[b]) for rule, (a, b) in solver.EDGES.items()])
    except catalog.CatalogUnavailable:
        fail(503, 'CATALOG_UNAVAILABLE', 'Catalogue temporarily unavailable')
    except RemoteError:
        fail(503, 'INVENTORY_UNAVAILABLE', 'Stock temporarily unavailable')
    except graph.GraphUnavailable:
        fail(503, 'GRAPH_UNAVAILABLE', 'Compatibility graph temporarily unavailable')
    edges = fresh_edges(rows, parts)
    result = solver.solve(request, parts, stock, solver.Evidence(edges))
    plan = result['best']
    not_reserved = ('Configuration indicative : le stock n\'est pas réservé, les prix et la disponibilité sont '
                    'revérifiés au paiement.')
    warnings = [not_reserved, 'Aucun nombre d\'images par seconde n\'est promis : les scores sont relatifs au catalogue.']
    response = {'usage': request.usage, 'budget_cents': request.budget_cents, 'price_checked_at': price_checked_at,
                'stock_checked_at': stock_checked_at, 'alternatives': [], 'adjustments': [], 'items': [],
                'compatibility_checks': [], 'solver': {
                    'feasible_plans': result['plans'], 'edges_used': len(edges), 'warehouses': result['warehouses'],
                    'products_excluded_missing_specification': result['excluded_incomplete'],
                    'seconds': round(time.perf_counter() - started, 3)}}
    if plan is None:
        cheapest = result['cheapest']
        if cheapest:
            response['adjustments'].append(f'Budget minimum pour cet usage et ces exigences : {money(cheapest.total_cents)} '
                                           f'(entrepôt {cheapest.warehouse_id}).')
            response['alternatives'].append(alternative('Configuration la moins chère', cheapest))
        else:
            response['adjustments'].append('Aucune configuration complète et compatible n\'est en stock pour ces exigences.')
        if body.requirements.min_ram_gb or body.requirements.min_storage_gb:
            response['adjustments'].append('Réduire les exigences de mémoire ou de stockage élargit le choix.')
        if body.requirements.warehouse_id:
            response['adjustments'].append('Laisser le choix de l\'entrepôt élargit le choix.')
        response.update(status='no_feasible_build', total_cents=None, remaining_cents=None, warehouse_id=None,
                        warehouse=None, performance_score=None, fully_validated=False, warnings=warnings)
    else:
        # Re-check the chosen set against the proof of each of its edges (re-read, still at the same versions).
        pairs = [(rule, plan.parts[a].product_id, plan.parts[b].product_id)
                 for rule, (a, b) in solver.EDGES.items() if plan.parts.get(a) and plan.parts.get(b)]
        try:
            proof = fresh_edges(graph.edge_details(pairs), parts)
        except graph.GraphUnavailable:
            fail(503, 'GRAPH_UNAVAILABLE', 'Compatibility graph temporarily unavailable')
        checks = solver.checks(plan, solver.Evidence(proof))
        for item in checks:  # step 25: every graph check carries its replayable Cypher proof
            if item['rule'] in solver.EDGES:
                item['proof'] = {'cypher': graph.PROOF, 'access_mode': 'READ', 'parameters': {
                    'rule': item['rule'], 'from_id': item['products'][0], 'to_id': item['products'][1]}}
        unknown = [c for c in checks if c['status'] != 'VALIDATED']
        if any(c['rule'] == 'BIOS_VERSION' for c in unknown):
            warnings.insert(0, 'Compatibilité du BIOS inconnue : les fiches ne donnent pas de version minimale. '
                               'La configuration n\'est donc pas déclarée entièrement validée.')
        items = [{'category': category, 'product_id': part.product_id, 'sku': part.sku, 'name': part.name,
                  'brand': part.brand, 'quantity': 1, 'unit_price_cents': part.price_cents,
                  'line_total_cents': part.price_cents,
                  'justification': f'{ROLE[category]} : ' + justification(category, part, request, plan)}
                 for category in solver.CATEGORIES if (part := plan.parts.get(category))]
        total = sum(item['line_total_cents'] for item in items)
        assert total == plan.total_cents <= request.budget_cents  # re-check before returning (§6.4, step 5)
        if result['runner_up']:
            response['alternatives'].append(alternative('Autre choix processeur / carte graphique', result['runner_up']))
        if result['cheapest'] and result['cheapest'].total_cents < plan.total_cents:
            response['alternatives'].append(alternative('Configuration la moins chère', result['cheapest']))
        name, city = names.get(plan.warehouse_id, ('', ''))
        response.update(status='BUILD', total_cents=total, remaining_cents=request.budget_cents - total,
                        warehouse_id=plan.warehouse_id, warehouse=f'{name} ({city})' if name else None,
                        performance_score=plan.score, fully_validated=not unknown, items=items,
                        compatibility_checks=checks, warnings=warnings)
    identity = {'request': body.model_dump(), 'items': [(i['product_id'], i['unit_price_cents']) for i in response['items']],
                'warehouse_id': response['warehouse_id']}
    response['build_id'] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16]
    return response
