"""Step 22 (AC-23 to AC-26): the PC Build Solver on a small synthetic catalogue.

Edges are produced by the catalogue's own rule function (catalog_service.services.compatibility.valid_pair), the
one product-sync uses before writing RULE_VALIDATED edges to Neo4j: each negative test breaks one real rule.
"""
import copy

import pytest

from ai_service.services import solver
from catalog_service.services.compatibility import valid_pair

WAREHOUSE = 101
BASE = {
    'CPU': (10, 'AMD', 20_000, {'socket': 'AM5', 'memory_type': 'DDR5', 'tdp_w': 105, 'performance_score': 80,
                                'integrated_gpu': True}),
    'MOTHERBOARD': (20, 'ASUS', 15_000, {'socket': 'AM5', 'memory_type': 'DDR5', 'form_factor': 'ATX',
                                         'max_memory_gb': 128, 'm2_slots': 2, 'sata_ports': 4, 'bios_generation': 1}),
    'RAM': (30, 'Kingston', 8_000, {'capacity_gb': 32, 'memory_type': 'DDR5', 'modules': 2}),
    'GPU': (40, 'AMD', 50_000, {'length_mm': 300, 'board_power_w': 250, 'power_connectors': ['8pin', '8pin'],
                                'performance_score': 90}),
    'SSD': (50, 'Samsung', 7_000, {'capacity_gb': 1000, 'interface': 'NVMe'}),
    'PSU': (60, 'Corsair', 9_000, {'wattage_w': 750, 'gpu_connectors': {'8pin': 2}, 'efficiency': '80PLUS Gold'}),
    'CASE': (70, 'NZXT', 8_000, {'max_gpu_length_mm': 360, 'max_cooler_height_mm': 165,
                                 'motherboard_forms': ['ATX', 'mATX']}),
    'COOLER': (80, 'Noctua', 5_000, {'sockets': ['AM5'], 'cooling_capacity_w': 180, 'height_mm': 150}),
}
TOTAL = sum(price for _, _, price, _ in BASE.values())  # 122_000


def part(category, product_id=None, price=None, **changes):
    pid, brand, cents, attributes = BASE[category]
    return solver.Part(product_id or pid, category, f'{category} {product_id or pid}', brand, f'SKU-{product_id or pid}',
                       cents if price is None else price, 1, {**copy.deepcopy(attributes), **changes})


def edges(parts):
    """RULE_VALIDATED edges exactly as product-sync would write them, from the real rule function."""
    docs = {p.product_id: {'active': True, 'category': p.category, 'attributes': p.attributes} for p in parts}
    found = []
    for rule, (a_cat, b_cat) in solver.EDGES.items():
        for a in (p for p in parts if p.category == a_cat):
            for b in (p for p in parts if p.category == b_cat):
                if valid_pair(rule, docs[a.product_id], docs[b.product_id]):
                    found.append({'rule_type': rule, 'from_id': a.product_id, 'to_id': b.product_id, 'rule': f'R-{rule}',
                                  'rule_version': 'v1', 'provenance': 'test', 'validated_at': '2026-11-27',
                                  'from_version': 1, 'to_version': 1})
    return found


def run(parts, budget=200_000, usage='gaming', stock=None, evidence=None, **request):
    stock = stock if stock is not None else {(p.product_id, WAREHOUSE): 5 for p in parts}
    found = solver.solve(solver.Request(budget, usage, **request), parts, stock,
                         solver.Evidence(edges(parts) if evidence is None else evidence))
    return found['best'], found


def catalogue(**replace):
    """The base set with some categories replaced by the given parts."""
    return [p for c in solver.CATEGORIES for p in replace.get(c, [part(c)])]


def test_complete_build_with_exact_total_and_remaining():
    best, _ = run(catalogue(), budget=150_000)
    assert best is not None and best.total_cents == TOTAL
    assert {c: p.product_id for c, p in best.parts.items()} == {c: v[0] for c, v in BASE.items()}
    checks = solver.checks(best, solver.Evidence(edges(catalogue())))
    assert all(c['status'] == 'VALIDATED' for c in checks if c['rule'] != 'BIOS_VERSION')


@pytest.mark.parametrize('budget', [122_000, 150_000, 300_000])
def test_several_budgets_never_exceeded(budget):
    best, _ = run(catalogue(), budget=budget)
    assert best.total_cents <= budget


def test_insufficient_budget_is_no_feasible_build_with_the_minimum():
    best, found = run(catalogue(), budget=TOTAL - 1)
    assert best is None and found['cheapest'].total_cents == TOTAL


def test_same_inputs_same_build_whatever_the_order():
    parts = catalogue(GPU=[part('GPU'), part('GPU', 41, 50_000)], CPU=[part('CPU'), part('CPU', 11, 20_000)])
    first, _ = run(parts)
    second, _ = run(list(reversed(parts)))
    assert first.key() == second.key()
    assert first.parts['GPU'].product_id == 40 and first.parts['CPU'].product_id == 10  # tie -> lowest id


def test_better_performance_wins_within_budget_then_cheaper():
    fast = part('GPU', 41, 60_000, performance_score=99)
    best, _ = run(catalogue(GPU=[part('GPU'), fast]), budget=TOTAL + 10_000)
    assert best.parts['GPU'].product_id == 41
    best, _ = run(catalogue(GPU=[part('GPU'), fast]), budget=TOTAL + 9_999)
    assert best.parts['GPU'].product_id == 40


# AC-24: one negative test per constraint. Each breaks the only option of a category.
@pytest.mark.parametrize(('category', 'changes'), [
    ('MOTHERBOARD', {'socket': 'LGA1700'}),                 # CPU / socket
    ('RAM', {'memory_type': 'DDR4'}),                       # RAM generation
    ('MOTHERBOARD', {'max_memory_gb': 16}),                 # RAM capacity of the board
    ('CASE', {'max_gpu_length_mm': 299}),                   # GPU / case length
    ('CASE', {'max_cooler_height_mm': 149}),                # cooler / case height
    ('CASE', {'motherboard_forms': ['ITX']}),               # motherboard / case form factor
    ('COOLER', {'cooling_capacity_w': 104}),                # cooling capacity
    ('COOLER', {'sockets': ['LGA1700']}),                   # cooler mount
    ('PSU', {'gpu_connectors': {'8pin': 1}}),               # power connectors
    ('PSU', {'wattage_w': 568}),                            # power budget: (105 + 250 + 100) x 1.25 = 569 W
    ('MOTHERBOARD', {'m2_slots': 0}),                       # storage interface
])
def test_each_incompatibility_is_rejected(category, changes):
    best, found = run(catalogue(**{category: [part(category, **changes)]}))
    assert best is None and found['cheapest'] is None


def test_power_budget_boundary_is_accepted():
    best, _ = run(catalogue(PSU=[part('PSU', wattage_w=569)]))
    assert best is not None


def test_missing_relation_is_unknown_never_compatible():
    parts = catalogue()
    without_gpu_case = [e for e in edges(parts) if e['rule_type'] != 'GPU_CASE_COMPATIBLE']
    best, found = run(parts, evidence=without_gpu_case)
    assert best is None and found['plans'] == 0


def test_missing_specification_excludes_the_part():
    best, found = run(catalogue(GPU=[part('GPU', length_mm=None)]))
    assert best is None and found['excluded_incomplete'] == 1


def test_out_of_stock_part_is_not_proposed():
    parts = catalogue(GPU=[part('GPU'), part('GPU', 41, 60_000, performance_score=99)])
    stock = {(p.product_id, WAREHOUSE): 5 for p in parts if p.product_id != 41}
    best, _ = run(parts, stock=stock)
    assert best.parts['GPU'].product_id == 40


def test_all_parts_come_from_one_warehouse():
    parts = catalogue()
    stock = {(p.product_id, 101 if p.category != 'GPU' else 102): 5 for p in parts}
    best, _ = run(parts, stock=stock)
    assert best is None
    stock[(40, 101)] = 1
    best, _ = run(parts, stock=stock)
    assert best.warehouse_id == 101


def test_office_uses_the_integrated_gpu_and_gaming_does_not():
    office, _ = run(catalogue(), usage='office')
    assert office.parts['GPU'] is None and office.total_cents == TOTAL - 50_000
    gaming, _ = run(catalogue(), usage='gaming')
    assert gaming.parts['GPU'] is not None


def test_ram_and_storage_requirements():
    best, _ = run(catalogue(), min_ram_gb=64)
    assert best is None
    best, _ = run(catalogue(RAM=[part('RAM'), part('RAM', 31, 15_000, capacity_gb=64)]), min_ram_gb=64)
    assert best.parts['RAM'].product_id == 31


def test_four_module_kits_are_not_used():
    best, _ = run(catalogue(RAM=[part('RAM', modules=4)]))
    assert best is None


def test_cpu_brand_preference():
    best, _ = run(catalogue(CPU=[part('CPU')]), cpu_brand='Intel')
    assert best is None


def test_bios_is_always_reported_unknown():
    best, _ = run(catalogue())
    bios = [c for c in solver.checks(best, solver.Evidence(edges(catalogue()))) if c['rule'] == 'BIOS_VERSION']
    assert bios[0]['status'] == 'UNKNOWN'
