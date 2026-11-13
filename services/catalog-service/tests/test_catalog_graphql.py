"""GraphQL input validation and the published operations contract, without MongoDB or Neo4j."""
import json
from pathlib import Path

import pytest
from graphql import GraphQLError

from catalog_service.main import app
from catalog_service.routers.graphql import schema
from catalog_service.schemas.graphql import identifier

ROOT = Path(__file__).resolve().parents[3]


def test_operations_openapi_matches_versioned_contract():
    assert app.openapi() == json.loads((ROOT / 'contracts/openapi/catalog-operations.v1.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('value', ['0', '-4', 'abc', str(2 ** 63), None])
def test_product_identifiers_must_be_positive_64_bit_integers(value):
    with pytest.raises(GraphQLError):
        identifier(value)


def test_graphql_schema_matches_published_contract():
    contract = (ROOT / 'contracts/graphql/catalog.graphql').read_text(encoding='utf-8')
    assert schema.as_str().strip() == contract.replace('\r\n', '\n').strip()


def test_schema_exposes_queries_only():
    sdl = schema.as_str()
    assert 'type Query' in sdl and 'type Mutation' not in sdl
    for field in ('products(', 'product(', 'categories', 'compatibleProducts('):
        assert field in sdl
