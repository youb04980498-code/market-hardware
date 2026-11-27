"""PC Build Solver (step 22, ADR 0028): deterministic, budget-bounded, evidence-only.

Pure functions, no I/O: the caller passes published products (price, attributes), sellable stock per operational
warehouse and the RULE_VALIDATED compatibility edges read from Neo4j. Rules:
- every pairwise constraint needs a validated edge; no edge means unknown, never compatible;
- power, RAM slots and BIOS are checked from approved attributes; BIOS has no source data and stays UNKNOWN;
- all parts come from one warehouse (an order ships from one warehouse);
- total_cents = sum of unit prices (quantity 1 each) and never exceeds budget_cents;
- the best performance score wins, then the lower total, then the lower warehouse and product ids: the same
  inputs always give the same build.
"""
from dataclasses import dataclass, field

CATEGORIES = ('CPU', 'MOTHERBOARD', 'RAM', 'GPU', 'SSD', 'PSU', 'CASE', 'COOLER')
EDGES = {  # rule -> (from category, to category); edges are stored from -> to in Neo4j
    'CPU_MOTHERBOARD_COMPATIBLE': ('CPU', 'MOTHERBOARD'),
    'CPU_COOLER_COMPATIBLE': ('CPU', 'COOLER'),
    'MOTHERBOARD_RAM_COMPATIBLE': ('MOTHERBOARD', 'RAM'),
    'MOTHERBOARD_CASE_COMPATIBLE': ('MOTHERBOARD', 'CASE'),
    'MOTHERBOARD_STORAGE_COMPATIBLE': ('MOTHERBOARD', 'SSD'),
    'GPU_CASE_COMPATIBLE': ('GPU', 'CASE'),
    'GPU_PSU_CONNECTORS_COMPATIBLE': ('GPU', 'PSU'),
    'COOLER_CASE_COMPATIBLE': ('COOLER', 'CASE'),
}
REQUIRED_ATTRIBUTES = {
    'CPU': ('socket', 'memory_type', 'tdp_w', 'performance_score'),
    'MOTHERBOARD': ('socket', 'memory_type', 'form_factor'),
    'RAM': ('capacity_gb', 'memory_type', 'modules'),
    'GPU': ('length_mm', 'board_power_w', 'power_connectors', 'performance_score'),
    'SSD': ('capacity_gb', 'interface'),
    'PSU': ('wattage_w', 'gpu_connectors'),
    'CASE': ('max_gpu_length_mm', 'max_cooler_height_mm', 'motherboard_forms'),
    'COOLER': ('sockets', 'cooling_capacity_w', 'height_mm'),
}
USAGES = {
    # usage: (CPU weight, GPU weight, dedicated GPU required, default min RAM GB, default min storage GB)
    'gaming': (3, 7, True, 16, 500),
    'creation': (5, 4, True, 32, 1000),
    'office': (10, 0, False, 8, 250),
}
PLATFORM_W, POWER_MARGIN_PERCENT, MAX_MODULES = 100, 25, 2
PER_SIGNATURE = 6
CASES_PER_FORMS = 8  # cheapest cases of the size front, for each set of accepted motherboard formats


@dataclass(frozen=True)
class Part:
    product_id: int
    category: str
    name: str
    brand: str
    sku: str
    price_cents: int
    version: int
    attributes: dict = field(hash=False, compare=False)


@dataclass
class Request:
    budget_cents: int
    usage: str = 'gaming'
    min_ram_gb: int | None = None
    min_storage_gb: int | None = None
    warehouse_id: int | None = None
    cpu_brand: str | None = None
    include_gpu: bool | None = None

    def ram(self):
        return self.min_ram_gb if self.min_ram_gb is not None else USAGES[self.usage][3]

    def storage(self):
        return self.min_storage_gb if self.min_storage_gb is not None else USAGES[self.usage][4]


def complete(part):
    """True when every attribute a check needs is present: a missing one makes the part unusable (unknown)."""
    return all(part.attributes.get(key) not in (None, '', []) for key in REQUIRED_ATTRIBUTES[part.category])


def power_needed(cpu, gpu):
    load = int(cpu.attributes['tdp_w']) + (int(gpu.attributes['board_power_w']) if gpu else 0) + PLATFORM_W
    return load, -(-load * (100 + POWER_MARGIN_PERCENT) // 100)


def score(request, cpu, gpu):
    cpu_weight, gpu_weight, *_ = USAGES[request.usage]
    return cpu_weight * int(cpu.attributes['performance_score']) + \
        gpu_weight * (int(gpu.attributes['performance_score']) if gpu else 0)


def gpu_required(request, cpu):
    if request.include_gpu is not None:
        return request.include_gpu or not cpu.attributes.get('integrated_gpu')
    return USAGES[request.usage][2] or not cpu.attributes.get('integrated_gpu')


def eligible(request, part):
    a = part.attributes
    if part.category == 'RAM':
        return int(a['capacity_gb']) >= request.ram() and int(a['modules']) <= MAX_MODULES
    if part.category == 'SSD':
        return int(a['capacity_gb']) >= request.storage()
    if part.category == 'CPU' and request.cpu_brand:
        return part.brand.lower() == request.cpu_brand.lower()
    return True


def _cheapest(parts, key, keep=PER_SIGNATURE):
    groups = {}
    for part in sorted(parts, key=lambda p: (p.price_cents, p.product_id)):
        group = groups.setdefault(key(part), [])
        if len(group) < keep:
            group.append(part)
    return [part for group in groups.values() for part in group]


def _pareto(parts, better):
    """Parts not dominated: sorted by price, kept only if strictly better than every cheaper kept part."""
    kept = []
    for part in sorted(parts, key=lambda p: (p.price_cents, p.product_id)):
        if all(better(part, other) for other in kept):
            kept.append(part)
    return kept


def prune(request, parts):
    """Bounded candidate set per category, with deterministic rules that keep the useful trade-offs."""
    by = {category: [p for p in parts if p.category == category] for category in CATEGORIES}
    perf = lambda p: int(p.attributes['performance_score'])
    faster = lambda a, b: perf(a) > perf(b)

    def front(items, signature):
        """Per signature, the parts that buy a higher score than every cheaper one (price/performance front)."""
        return [p for key in sorted({signature(q) for q in items}, key=repr)
                for p in _pareto([q for q in items if signature(q) == key], faster)]

    return {
        # Performance parts: only price/performance improvements, for each constraint signature.
        'CPU': front(by['CPU'], lambda p: (p.attributes['socket'], p.attributes['memory_type'],
                                          bool(p.attributes.get('integrated_gpu')))),
        'GPU': front(by['GPU'], lambda p: tuple(sorted(p.attributes['power_connectors']))),
        # Cost parts: the cheapest few for each technical signature that a constraint looks at.
        'MOTHERBOARD': _cheapest(by['MOTHERBOARD'], lambda p: (p.attributes['socket'], p.attributes['memory_type'],
                                                               p.attributes['form_factor']), 2),
        'RAM': _cheapest(by['RAM'], lambda p: (p.attributes['memory_type'], int(p.attributes['capacity_gb'])), 3),
        'SSD': _cheapest(by['SSD'], lambda p: p.attributes['interface'], 4),
        'PSU': [p for signature in sorted({tuple(sorted(p.attributes['gpu_connectors'].items())) for p in by['PSU']})
                for p in _pareto([q for q in by['PSU'] if tuple(sorted(q.attributes['gpu_connectors'].items())) == signature],
                                 lambda a, b: int(a.attributes['wattage_w']) > int(b.attributes['wattage_w']))],
        'CASE': [p for forms in sorted({tuple(sorted(p.attributes['motherboard_forms'])) for p in by['CASE']})
                 for p in _pareto([q for q in by['CASE'] if tuple(sorted(q.attributes['motherboard_forms'])) == forms],
                                  lambda a, b: int(a.attributes['max_gpu_length_mm']) > int(b.attributes['max_gpu_length_mm'])
                                  or int(a.attributes['max_cooler_height_mm']) > int(b.attributes['max_cooler_height_mm']))[:CASES_PER_FORMS]],
        'COOLER': [p for sockets in sorted({tuple(sorted(p.attributes['sockets'])) for p in by['COOLER']})
                   for p in _pareto([q for q in by['COOLER'] if tuple(sorted(q.attributes['sockets'])) == sockets],
                                    lambda a, b: int(a.attributes['cooling_capacity_w']) > int(b.attributes['cooling_capacity_w'])
                                    or int(a.attributes['height_mm']) < int(b.attributes['height_mm']))],
    }


@dataclass
class Plan:
    score: int
    total_cents: int
    warehouse_id: int
    parts: dict

    def key(self):
        """Sort key: best score, then cheapest, then lowest warehouse and product ids."""
        return (-self.score, self.total_cents, self.warehouse_id,
                tuple(self.parts[c].product_id if self.parts.get(c) else 0 for c in CATEGORIES))


class Evidence:
    """Validated edges, keyed (rule, from id, to id)."""

    def __init__(self, edges):
        self.edges = {(e['rule_type'], int(e['from_id']), int(e['to_id'])): e for e in edges}

    def has(self, rule, a, b):
        return (rule, a.product_id, b.product_id) in self.edges

    def get(self, rule, a, b):
        return self.edges.get((rule, a.product_id, b.product_id))


def plans_for_warehouse(request, warehouse_id, candidates, evidence):
    """Every feasible (CPU, GPU) choice of this warehouse with its cheapest compatible completion."""
    c = candidates
    has = evidence.has
    ram_best, ssd_best = {}, {}
    for mb in c['MOTHERBOARD']:
        ram = next((r for r in sorted(c['RAM'], key=lambda p: (p.price_cents, p.product_id))
                    if has('MOTHERBOARD_RAM_COMPATIBLE', mb, r)), None)
        ssd = next((s for s in sorted(c['SSD'], key=lambda p: (p.price_cents, p.product_id))
                    if has('MOTHERBOARD_STORAGE_COMPATIBLE', mb, s)), None)
        if ram and ssd:
            ram_best[mb], ssd_best[mb] = ram, ssd
    boards = sorted(ram_best, key=lambda mb: (mb.price_cents + ram_best[mb].price_cents + ssd_best[mb].price_cents,
                                              mb.product_id))
    coolers = sorted(c['COOLER'], key=lambda p: (p.price_cents, p.product_id))
    psus = sorted(c['PSU'], key=lambda p: (p.price_cents, p.product_id))
    plans = []
    for cpu in c['CPU']:
        # Cheapest motherboard (+ its RAM and SSD) and cooler of this CPU for every case.
        platform = {}
        for case in c['CASE']:
            mb = next((m for m in boards if has('CPU_MOTHERBOARD_COMPATIBLE', cpu, m)
                       and has('MOTHERBOARD_CASE_COMPATIBLE', m, case)), None)
            cooler = next((k for k in coolers if has('CPU_COOLER_COMPATIBLE', cpu, k)
                           and has('COOLER_CASE_COMPATIBLE', k, case)), None)
            if mb and cooler:
                platform[case] = (mb.price_cents + ram_best[mb].price_cents + ssd_best[mb].price_cents
                                  + cooler.price_cents + case.price_cents, mb, cooler)
        if not platform:
            continue
        gpus = c['GPU'] if gpu_required(request, cpu) else [None]
        for gpu in gpus:
            _, watts = power_needed(cpu, gpu)
            psu = next((p for p in psus if int(p.attributes['wattage_w']) >= watts
                        and (gpu is None or has('GPU_PSU_CONNECTORS_COMPATIBLE', gpu, p))), None)
            if psu is None:
                continue
            fits = [(cost, case.product_id, case, mb, cooler) for case, (cost, mb, cooler) in platform.items()
                    if gpu is None or has('GPU_CASE_COMPATIBLE', gpu, case)]
            if not fits:
                continue
            cost, _, case, mb, cooler = min(fits, key=lambda f: (f[0], f[1]))
            total = cpu.price_cents + (gpu.price_cents if gpu else 0) + psu.price_cents + cost
            plans.append(Plan(score(request, cpu, gpu), total, warehouse_id, {
                'CPU': cpu, 'MOTHERBOARD': mb, 'RAM': ram_best[mb], 'GPU': gpu, 'SSD': ssd_best[mb],
                'PSU': psu, 'CASE': case, 'COOLER': cooler}))
    return plans


def checks(plan, evidence):
    """Full re-check of the chosen set: one entry per constraint, with its proof or UNKNOWN."""
    p = plan.parts
    result = []
    for rule, (a_cat, b_cat) in EDGES.items():
        a, b = p.get(a_cat), p.get(b_cat)
        if a is None or b is None:
            continue
        edge = evidence.get(rule, a, b)
        result.append({'rule': rule, 'products': [a.product_id, b.product_id],
                       'status': 'VALIDATED' if edge else 'UNKNOWN',
                       'evidence': (f'Neo4j COMPATIBLE {edge["rule"]} ({edge["rule_version"]}), {edge["provenance"]}, '
                                    f'validée le {edge["validated_at"]}') if edge else 'Aucune relation validée'})
    load, watts = power_needed(p['CPU'], p.get('GPU'))
    psu_w = int(p['PSU'].attributes['wattage_w'])
    gpu_w = int(p['GPU'].attributes['board_power_w']) if p.get('GPU') else 0
    result.append({'rule': 'POWER_BUDGET', 'products': [part.product_id for part in (p['CPU'], p.get('GPU'), p['PSU']) if part],
                   'status': 'VALIDATED' if psu_w >= watts else 'FAILED',
                   'evidence': f'CPU {p["CPU"].attributes["tdp_w"]} W + GPU {gpu_w} W + plate-forme {PLATFORM_W} W = '
                               f'{load} W, marge {POWER_MARGIN_PERCENT} % : {watts} W requis, alimentation {psu_w} W'})
    modules = int(p['RAM'].attributes['modules'])
    result.append({'rule': 'RAM_SLOTS', 'products': [p['MOTHERBOARD'].product_id, p['RAM'].product_id],
                   'status': 'VALIDATED' if modules <= MAX_MODULES else 'UNKNOWN',
                   'evidence': f'Kit de {modules} barrette(s) : au plus {MAX_MODULES}, le minimum de toute carte mère '
                               f'(format ITX compris). Le nombre exact d\'emplacements n\'est pas dans les fiches.'})
    result.append({'rule': 'BIOS_VERSION', 'products': [p['CPU'].product_id, p['MOTHERBOARD'].product_id],
                   'status': 'UNKNOWN',
                   'evidence': 'Aucune version minimale de BIOS dans les fiches approuvées : '
                               'une mise à jour peut être nécessaire, à vérifier avant le montage.'})
    return result


def solve(request, parts, stock, evidence):
    """Best plan within budget, the cheapest plan at any budget, and the runner-up; None when infeasible."""
    usable = [p for p in parts if complete(p) and eligible(request, p)]
    warehouses = sorted({wid for (_, wid) in stock})
    if request.warehouse_id is not None:
        warehouses = [w for w in warehouses if w == request.warehouse_id]
    plans = []
    for wid in warehouses:
        here = [p for p in usable if stock.get((p.product_id, wid), 0) >= 1]
        plans += plans_for_warehouse(request, wid, prune(request, here), evidence)
    within = sorted((plan for plan in plans if plan.total_cents <= request.budget_cents), key=Plan.key)
    cheapest = min(plans, key=lambda plan: (plan.total_cents, plan.warehouse_id, Plan.key(plan)), default=None)
    best = within[0] if within else None
    runner_up = next((plan for plan in within[1:] if best and
                      (plan.parts['CPU'], plan.parts.get('GPU')) != (best.parts['CPU'], best.parts.get('GPU'))), None)
    return {'best': best, 'cheapest': cheapest, 'runner_up': runner_up, 'plans': len(plans),
            'excluded_incomplete': sum(1 for p in parts if not complete(p)), 'warehouses': warehouses}


def edge_candidates(request, parts, stock):
    """Product ids per category whose edges the solver may need (union of every warehouse's pruned set)."""
    usable = [p for p in parts if complete(p) and eligible(request, p)]
    ids = {category: set() for category in CATEGORIES}
    for wid in sorted({wid for (_, wid) in stock}):
        if request.warehouse_id is not None and wid != request.warehouse_id:
            continue
        here = [p for p in usable if stock.get((p.product_id, wid), 0) >= 1]
        for category, kept in prune(request, here).items():
            ids[category].update(p.product_id for p in kept)
    return ids
