# Inventaire des points uniques de défaillance

Généré par `python scripts/check-spof.py --write` depuis la configuration Compose résolue. « Rayon d'impact » : nombre de services qui en dépendent directement ou par ricochet, d'après leur configuration (adresses réseau, `depends_on`). C'est une dépendance déclarée : l'impact réel d'une panne est mesuré par `scripts/spof-drill.py` (voir le README). Toutes les données des clients passent par `traefik`, le point d'entrée unique, qui n'apparaît pas ici car ses appelants sont hors de Docker.

| Composant | Instances | Redémarrage | Contrôle de santé | État | Rayon d'impact | Dépendants directs |
|---|---|---|---|---|---|---|
| `postgres` | 1 | unless-stopped | oui | volume | 15 | analytics, analytics-worker, auth, checkout-saga, clickstream-worker, inventory, lakehouse-batch, orders, outbox-publisher, payments, postgres-exporter |
| `mongo` | 1 | unless-stopped | oui | volume | 13 | catalog-graphql, mongodb-exporter, product-sync |
| `auth` | 1 | unless-stopped | oui | — | 12 | analytics, catalog-graphql, checkout-saga, inventory, orders, payments |
| `catalog-graphql` | 1 | unless-stopped | oui | — | 12 | analytics-worker, click-generator, lakehouse-batch, orders, product-sync, traefik |
| `inventory` | 1 | unless-stopped | oui | — | 12 | auth, checkout-saga, orders, payments |
| `neo4j` | 1 | unless-stopped | oui | volume | 12 | catalog-graphql, product-sync |
| `orders` | 1 | unless-stopped | oui | — | 12 | auth, checkout-saga, inventory, payments |
| `otel-collector` | 1 | unless-stopped | **non** | — | 12 | analytics, auth, catalog-graphql, checkout-saga, inventory, orders, payments |
| `payments` | 1 | unless-stopped | oui | — | 12 | auth, checkout-saga, inventory, orders |
| `redis` | 1 | unless-stopped | oui | volume | 12 | catalog-graphql, inventory, product-sync |
| `kafka` | 1 | unless-stopped | oui | volume | 6 | analytics, analytics-worker, click-generator, clickstream-worker, kafka-exporter, outbox-publisher |
| `minio` | 1 | unless-stopped | oui | volume | 5 | analytics-worker, clickstream-worker, lakehouse-batch, lakehouse-sql, product-sync |
| `unopim-elasticsearch` | 1 | unless-stopped | oui | volume | 4 | unopim, unopim-queue, unopim-scheduler |
| `unopim-mailpit` | 1 | unless-stopped | **non** | — | 4 | unopim, unopim-queue, unopim-scheduler |
| `unopim-pgsql` | 1 | unless-stopped | oui | volume | 4 | unopim, unopim-queue, unopim-scheduler |
| `unopim-redis` | 1 | unless-stopped | oui | volume | 4 | unopim, unopim-queue, unopim-scheduler |
| `unopim` | 1 | unless-stopped | oui | volume | 3 | product-sync, unopim-queue, unopim-scheduler |
| `prometheus` | 1 | unless-stopped | **non** | volume | 2 | analytics, grafana |
| `alertmanager` | 1 | unless-stopped | **non** | volume | 1 | analytics |
| `jaeger-storage-init` | 1 | no | **non** | — | 1 | jaeger |
| `analytics` | 1 | unless-stopped | oui | — | 0 | — |
| `analytics-worker` | 1 | unless-stopped | oui | — | 0 | — |
| `checkout-saga` | 1 | unless-stopped | oui | — | 0 | — |
| `click-generator` | 1 | unless-stopped | oui | — | 0 | — |
| `clickstream-worker` | 1 | unless-stopped | oui | — | 0 | — |
| `frontend` | 1 | unless-stopped | oui | — | 0 | — |
| `grafana` | 1 | unless-stopped | **non** | volume | 0 | — |
| `jaeger` | 1 | unless-stopped | **non** | — | 0 | — |
| `kafka-exporter` | 1 | unless-stopped | **non** | — | 0 | — |
| `lakehouse-batch` | 1 | no | **non** | — | 0 | — |
| `lakehouse-sql` | 1 | no | **non** | — | 0 | — |
| `log-retention` | 1 | unless-stopped | **non** | — | 0 | — |
| `mongodb-exporter` | 1 | unless-stopped | **non** | — | 0 | — |
| `outbox-publisher` | 1 | unless-stopped | oui | — | 0 | — |
| `postgres-exporter` | 1 | unless-stopped | **non** | — | 0 | — |
| `product-sync` | 1 | unless-stopped | oui | — | 0 | — |
| `traefik` | 1 | unless-stopped | oui | — | 0 | — |
| `unopim-queue` | 1 | unless-stopped | **non** | — | 0 | — |
| `unopim-scheduler` | 1 | unless-stopped | **non** | — | 0 | — |

Règles bloquantes : 0 écart(s).
