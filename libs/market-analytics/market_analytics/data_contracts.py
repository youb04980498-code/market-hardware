"""Data contracts of the platform's data products (step 13): static checks, no services.

A contract (contracts/data-products/<id>.v<major>.json) names the owner, the interface, the fields
consumers rely on, the guarantees (freshness, completeness, consistency, privacy) and the versioning
policy. Static checks, run in CI:
- the contract is well formed (data-contract.schema.json);
- every declared field exists in the interface, with the declared type (no silent drift);
- against the last published contracts (published.json): removing or retyping a published field
  needs a new major version; versions never go backwards.
Live checks (the guarantees themselves) are in scripts/check-data-contracts.py.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / 'contracts/data-products'
META = CONTRACTS / 'data-contract.schema.json'
PUBLISHED = CONTRACTS / 'published.json'


class ContractError(ValueError):
    pass


def load_contracts(folder=CONTRACTS):
    return {c['id']: c for c in (json.loads(p.read_text(encoding='utf-8'))
                                 for p in sorted(folder.glob('*.v*.json')))}


def version(text):
    return tuple(int(part) for part in text.split('.'))


# ---------------------------------------------------------------- interface field readers
def graphql_fields(path, type_name):
    text = (ROOT / path).read_text(encoding='utf-8')
    match = re.search(r'\btype\s+' + re.escape(type_name) + r'\s*\{(.*?)\}', text, re.DOTALL)
    if not match:
        raise ContractError(f'GraphQL type {type_name} not found in {path}')
    return dict(re.findall(r'^\s*(\w+)\s*(?:\([^)]*\))?\s*:\s*([^\s#]+)', match.group(1), re.MULTILINE))


def openapi_fields(path, schema):
    components = json.loads((ROOT / path).read_text(encoding='utf-8'))['components']['schemas']
    if schema not in components:
        raise ContractError(f'OpenAPI schema {schema} not found in {path}')

    def kind(spec):
        if 'anyOf' in spec:
            return '|'.join(sorted(kind(s) for s in spec['anyOf']))
        if '$ref' in spec:
            return spec['$ref'].rsplit('/', 1)[-1]
        return spec.get('type', 'any')
    return {name: kind(spec) for name, spec in components[schema].get('properties', {}).items()}


def event_fields(path):
    properties = json.loads((ROOT / path).read_text(encoding='utf-8')).get('properties', {})

    def kind(spec):
        if 'enum' in spec:
            return 'enum'
        value = spec.get('type', 'any')
        return '|'.join(value) if isinstance(value, list) else value
    return {name: kind(spec) for name, spec in properties.items()}


def spark_fields(table):
    from market_analytics.model import SCHEMAS
    if table not in SCHEMAS:
        raise ContractError(f'lake table {table} not in market_analytics.model.SCHEMAS')
    return dict(column.strip().split(' ', 1) for column in SCHEMAS[table].split(','))


def interface_fields(interface):
    kind = interface['kind']
    if kind == 'graphql':
        return graphql_fields(interface['path'], interface['type'])
    if kind == 'openapi':
        return openapi_fields(interface['path'], interface['schema'])
    if kind == 'event-schema':
        return event_fields(interface['path'])
    if kind == 'lake-table':
        return spark_fields(interface['table'])
    raise ContractError(f'unknown interface kind {kind}')


# ---------------------------------------------------------------- checks
def check_shape(contract):
    import jsonschema
    meta = json.loads(META.read_text(encoding='utf-8'))
    errors = sorted(jsonschema.Draft202012Validator(meta).iter_errors(contract), key=lambda e: list(e.path))
    if errors:
        raise ContractError(f"{contract.get('id', '?')}: {errors[0].message}")


def check_fields(contract):
    """Every declared field exists in the interface with the declared type."""
    problems = []
    for interface in contract['interfaces']:
        actual = interface_fields(interface)
        for field in interface['fields']:
            if field['name'] not in actual:
                problems.append(f"{contract['id']}: field {field['name']} is not in {interface['kind']} "
                                f"{interface.get('type') or interface.get('schema') or interface.get('table') or ''}")
            elif actual[field['name']] != field['type']:
                problems.append(f"{contract['id']}: field {field['name']} is {actual[field['name']]}, "
                                f"contract says {field['type']}")
    return problems


def field_map(contract):
    return {f"{i['kind']}:{i.get('type') or i.get('schema') or i.get('table') or i.get('path')}:{f['name']}": f['type']
            for i in contract['interfaces'] for f in i['fields']}


def check_compatibility(contract, published):
    """A published field removed or retyped needs a new major version; versions never go backwards."""
    previous = published.get(contract['id'])
    if not previous:
        return []
    problems = []
    current_version, previous_version = version(contract['version']), version(previous['version'])
    if current_version < previous_version:
        problems.append(f"{contract['id']}: version {contract['version']} < published {previous['version']}")
    fields = field_map(contract)
    broken = [name for name, kind in previous['fields'].items() if fields.get(name) != kind]
    if broken and current_version[0] <= previous_version[0]:
        problems.append(f"{contract['id']}: breaking change ({', '.join(sorted(broken))}) needs version "
                        f"{previous_version[0] + 1}.0.0 and {contract['versioning']['breaking_change_notice_days']} "
                        'days of notice to consumers')
    if not broken and fields != previous['fields'] and current_version == previous_version:
        problems.append(f"{contract['id']}: fields added, bump the minor version")
    return problems


def check_all(contracts=None, published=None):
    contracts = load_contracts() if contracts is None else contracts
    published = (json.loads(PUBLISHED.read_text(encoding='utf-8')) if PUBLISHED.exists() else {}) \
        if published is None else published
    problems = []
    for contract in contracts.values():
        try:
            check_shape(contract)
            problems += check_fields(contract)
        except ContractError as exc:
            problems.append(str(exc))
            continue
        problems += check_compatibility(contract, published)
    return problems


def snapshot(contracts=None):
    contracts = load_contracts() if contracts is None else contracts
    return {cid: {'version': c['version'], 'fields': field_map(c)} for cid, c in sorted(contracts.items())}


def verdict(guarantee, measured):
    """PASS/FAIL of one guarantee: seconds and counts are ceilings, percents floors, booleans exact."""
    if measured is None:
        return 'FAIL'
    threshold, unit = guarantee['threshold'], guarantee['unit']
    if unit in ('seconds', 'count'):
        return 'PASS' if measured <= threshold else 'FAIL'
    if unit == 'percent':
        return 'PASS' if measured >= threshold else 'FAIL'
    return 'PASS' if bool(measured) == bool(threshold) else 'FAIL'