# Étape 4 : preuves, stock sous forte affluence

PostgreSQL 16.16 et Redis 7 sous Docker Desktop (Windows). Décision : [ADR 0013](../../ADR/0013-stock-forte-affluence.md).

## 1. Verrou d'entrepôt retiré du service de stock

`python scripts/benchmark-stock.py --label before --warehouse-lock`, puis `--label after`. Chaque mesure utilise une base jetable (`market_volume_stock`) et rejoue **exactement le chemin SQL de stock-service** pour une commande : réservation (verrou de commande, verrou d'entrepôt pour « avant », `create_reservation`, expiration), puis confirmation. Chaque client achète un produit différent, mais dans le **même entrepôt**. Données brutes : [`before.json`](before.json), [`after.json`](after.json).

| Clients | Avant : commandes/s | Après : commandes/s | p95 avant | p95 après | En attente de verrou, avant / après |
|---|---|---|---|---|---|
| 1 | 29,5 | 37,7 | 51 ms | 41 ms | 0 / 0 |
| 10 | 30,4 | **165,8** | 432 ms | **99 ms** | 8,4 / 0 |
| 50 | 28,0 | **249,2** | 2 438 ms | **342 ms** | 48,4 / 0 |

Avant, le débit restait plat : toutes les commandes de l'entrepôt passaient l'une après l'autre. Après, il augmente avec le nombre de clients (×8,9 à 50 clients).

**500 acheteurs simultanés pour 10 unités**, 50 connexions libérées en même temps :

| | Réservées et confirmées | Refusées « Insufficient available stock » | Autres erreurs | Stock final (quantité / réservé) |
|---|---|---|---|---|
| Avant | **10** | 490 | 0 | 0 / 0 |
| Après | **10** | 490 | 0 | 0 / 0 |

Jamais de survente, avant comme après : la garantie vient de la mise à jour conditionnelle de la ligne de stock, pas du verrou d'entrepôt.

## 2. Refus rapide d'un produit épuisé, via l'API réelle

`python scripts/benchmark-checkout.py --label no-precheck` (Orders recréé avec `ORDERS_STOCK_PRECHECK=0`), puis `--label precheck` (valeur par défaut). 500 commandes `POST /api/orders` sont envoyées par 50 connexions, à travers la passerelle et avec les vrais jetons, pour 10 unités d'un produit dans un entrepôt de test. Données brutes : [`rush-no-precheck.json`](rush-no-precheck.json), [`rush-precheck.json`](rush-precheck.json).

| Mesure | Sans pré-vérification | Avec pré-vérification |
|---|---|---|
| Commandes payées | **10** | **10** |
| Stock final (quantité / réservé) | 0 / 0 | 0 / 0 |
| Commandes créées | 461 | **30** |
| dont refusées par la Saga (`PAYMENT_FAILED`) | 432 (+19 encore en cours à la fin de l'attente) | 20 |
| Refus immédiats `409 OUT_OF_STOCK` (aucune écriture) | 0 | **282** |
| Événements outbox écrits | 954 | **110** |
| Durée des 500 requêtes | 150 s | **83 s** |
| Erreurs de plateforme (`AUTH_UNAVAILABLE`, `DATABASE_UNAVAILABLE`, `UPSTREAM_UNAVAILABLE`, passerelle) | 39 | 188 |

**Lecture.**
- La pré-vérification évite de créer puis de compenser des commandes vouées à l'échec. Les 20 commandes compensées restantes sont celles qui ont passé la vérification avant que la dernière unité ne soit réservée ; c'est attendu, et la réservation reste l'arbitre.
- **La plateforme sature ailleurs**, avec ou sans pré-vérification :
  - chaque requête fait valider son jeton par le service auth (`AUTH_UNAVAILABLE`) ;
  - PostgreSQL limite les connexions à 100 (`DATABASE_UNAVAILABLE`) ;
  - le débit à travers la passerelle reste de quelques requêtes par seconde, avec un p50 de plusieurs secondes.

  Ces erreurs varient d'une mesure à l'autre selon la charge de la machine. Ce sont les cibles de l'étape 6 : cache des validations de jetons, PgBouncer, répliques.

## 3. Règles et tests

- `tests/integration/test_purchase_limits.py` (11 tests) couvre la limite dépassée en une commande, la limite cumulée sur la période, les commandes refusées ou annulées non comptées, les commandes hors période, l'indépendance entre clients, les limites inactives ou futures et les conditions figées. Une course de 10 commandes simultanées d'un même client pour une limite de 3 donne **exactement 3**.
- `services/stock-service/tests/test_availability_cache.py` couvre :
  - la lecture en cache sans PostgreSQL ;
  - une clé absente lue dans PostgreSQL puis mise en cache ;
  - une mise en cache qui n'écrase jamais une valeur publiée entre-temps ;
  - la suppression de la clé après un échec de validation ;
  - la panne de Redis, avec repli et pause des tentatives ;
  - le cache désactivé.
- `services/orders-service/tests/test_out_of_stock.py` et `test_limits.py` vérifient le refus sans commande, sans prix et sans Saga, ainsi que la traduction des refus de la base.
- `tests/integration/test_stock_api.py` passe par la vraie passerelle :
  - produit épuisé refusé sans commande créée ;
  - cache égal à PostgreSQL après une commande et un réassort ;
  - arrêt de Redis pendant une commande sans erreur ;
  - limite d'achat par client.
