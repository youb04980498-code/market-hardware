"""AI assistant service identity and settings (step 22, ADR 0028). No database of its own: it reads the catalogue
(Catalog GraphQL), the stock (Inventory internal API) and the compatibility graph (Neo4j, read-only)."""
from market_common.common import env

SERVICE = 'ai'


def settings():
    config = env()
    return {'catalog_graphql_url': config.get('CATALOG_GRAPHQL_URL', 'http://127.0.0.1:8080/graphql'),
            'neo4j_http_url': config.get('NEO4J_HTTP_URL', 'http://127.0.0.1:7474'),
            'neo4j_password': config.get('NEO4J_PASSWORD'),
            'catalog_cache_seconds': float(config.get('BUILDER_CATALOG_CACHE_SECONDS', '30'))}
