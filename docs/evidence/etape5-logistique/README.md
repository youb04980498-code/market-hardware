# Étape 5 : preuves, logistique du paiement à la livraison

PostgreSQL 16.16 sous Docker Desktop (Windows). Décision : [ADR 0014](../../ADR/0014-logistique-jusqu-a-la-livraison.md).

## 1. Règles en base : un test négatif par règle

`tests/integration/test_logistics_rules.py` contient **21 tests**. Chaque essai tourne dans une transaction annulée, sur `market_db` ou sur une base jetable (`TRIGGER_TEST_DATABASE`).

| Règle (migration 018) | Cas refusé par la base |
|---|---|
| Un colis naît `PENDING` | insertion directe d'un colis `SHIPPED` avec numéro de suivi |
| Aucune étape sautée ni rejouée | `PENDING → SHIPPED`, `PICKING → DELIVERED`, `SHIPPED → DELIVERED`, `IN_TRANSIT → PACKED`, `DELIVERED → IN_TRANSIT` |
| Emballage seulement après préparation | `PACKED` avec une tâche de préparation ouverte, ou sans aucune ligne |
| Pas d'expédition sans paiement | ligne de colis sur une réservation `ACTIVE` (stock réservé, paiement non capturé) ou `RELEASED` (paiement refusé) |
| Jamais plus que payé | 3 unités pour 2 payées, à l'insertion comme à la modification, et produit non commandé |
| Contenu figé dès l'emballage | modification ou ajout de ligne sur un colis emballé ou expédié |
| Ligne modifiée = préparation à refaire | la tâche repasse `OPEN` avec la nouvelle quantité |
| Numéro de suivi obligatoire au départ | `PACKED → SHIPPED` sans numéro de suivi |
| Identité, numéro de suivi et transporteur figés | changement de commande, de numéro de suivi, ou de transporteur après le départ |
| Pas d'annulation après le départ | `SHIPPED → CANCELLED` |
| Échec de livraison | deux tentatives, puis `RETURNED` ; impossible ensuite de passer `DELIVERED` |
| Commande livrée avec son dernier colis | deux colis venant de deux entrepôts : `DELIVERED` n'est transmis qu'au second |
| Historique de suivi en ajout seul | `UPDATE` et `DELETE` sur `shipment_events` |
| Parcours complet | 7 statuts, donc 7 événements de suivi et 7 événements outbox `shipment.*`, dates renseignées |

## 2. Parcours réel à travers la passerelle

`tests/integration/test_logistics_api.py` (4 tests, environ 2 min 20 s) passe par les vrais jetons et la vraie passerelle :
- **Une commande payée ouvre son colis.** Il est visible par son propriétaire. Un autre client reçoit `404` ; un client qui essaie de faire avancer un colis reçoit `403`. Les champs internes (`order_sync`, `next_step_at`) ne sont pas exposés.
- **Le staff mène le colis jusqu'à la porte.** Sauter une étape renvoie `409 INVALID_SHIPMENT_TRANSITION`, et emballer avant la préparation `409 PICKING_INCOMPLETE`. Au départ du colis, la commande passe **`SHIPPED`** ; à la livraison, **`DELIVERED`**. Le suivi compte les 7 étapes, et les 7 événements `shipment.*` sont dans l'outbox.
- **Une commande remboursée n'est pas déplacée par une livraison tardive.** Orders répond `409 ORDER_NOT_FULFILLABLE`, et le refus est noté sur le colis.
- **L'entrepôt et le transporteur simulés livrent seuls**, par la boucle de maintenance de checkout-saga. Le test ne fait qu'avancer les échéances. Chaque étape a un lieu, et la commande finit `DELIVERED`.

Tests unitaires :
- `services/stock-service/tests/test_shipments.py` : parcours simulé, tirage déterministe, taux d'échec du transporteur (20 % visés, 17 à 23 % observés sur 5 000 colis), seconde tentative puis retour, aucune échéance quand la simulation est coupée, et notification d'Orders conservée tant qu'Orders est indisponible ;
- `services/orders-service/tests/test_fulfilment.py` : uniquement vers l'avant, idempotent, et refus hors `PAID`/`SHIPPED`/`DELIVERED`.

## 3. Historique du volume

`python data/seeds/volume.py load --target bench`. Journal : [`load-bench.md`](load-bench.md).

| Élément | Lignes |
|---|---|
| Colis | 279 378 (1,47 par commande payée) |
| Lignes de colis | 348 879 |
| Tâches de préparation | 348 879 |
| Événements de suivi | 1 973 510 |
| **Total importé** | **2 950 646 lignes en 391 s** (environ 7 500 lignes/s) |

`verify` est entièrement `[OK]` :
- chaque commande payée a ses colis (0 manquant) ;
- les colis contiennent **exactement** les lignes payées par (commande, entrepôt, produit), avec 0 écart ;
- la répartition des statuts est égale au manifeste.

Les taux de retard sont des paramètres du générateur, mesurés sur les colis livrés :

| Période | Colis livrés | En retard sur la promesse | 1ʳᵉ tentative échouée |
|---|---|---|---|
| Normale | 240 341 | 4,0 % | 3,0 % |
| Achats de Noël | 16 693 | 12,2 % | 6,0 % |
| Black Friday | 18 637 | **19,6 %** | 7,6 % |

**Où part le temps d'import.** Profil d'un mois (novembre 2025, 209 134 événements de suivi) : sur 23 s, **19,2 s viennent de la vérification de clé étrangère** `shipment_events → shipments`, soit 92 µs par ligne. Chaque vérification pose un verrou `FOR KEY SHARE` sur le colis parent, ce qui écrit sur la page et dans le journal. La lecture du staging ne coûte que 0,3 s. C'est un coût ponctuel d'import historique : en fonctionnement, un changement de statut n'écrit qu'un événement. La clé étrangère est donc gardée. L'étape 9 (partitionnement de `shipment_events`) reprendra ce point.

## 4. Coût de la logistique au volume

`python scripts/benchmark-logistics.py --label benchmark-20-clients`, puis `--label benchmark-1-client --clients 1 --checkouts 200 --parcels 150`. Chaque mesure se fait sur une copie jetable de `market_volume` (279 378 colis, 1 973 510 événements de suivi), avec le SQL même du service de stock (ses fonctions de dépôt sont importées). Données brutes : [`benchmark-20-clients.json`](benchmark-20-clients.json), [`benchmark-1-client.json`](benchmark-1-client.json).

### Confirmation d'une commande payée, avec et sans ouverture du colis

Les variantes alternent sur 3 tours ; le tableau donne les médianes.

| | Sans colis | Avec colis |
|---|---|---|
| 20 clients : confirmations/s | 93,5 | 71,9 (−23 %) |
| 20 clients : p50 / p95 | 189 / 350 ms | 218 / 443 ms |
| 1 client : p50 / p95 | 52 / 76 ms | 62 / 90 ms (+10 ms) |

Pendant ces mesures, les sessions PostgreSQL attendent l'**écriture du journal** au commit (`WALWrite` et `WALSync`, 30 à 40 % des échantillons) ou travaillent (CPU). Aucune attente de verrou de ligne n'apparaît. Une hypothèse a été testée et **réfutée** : le ralentissement viendrait des clés étrangères vers les lignes « chaudes » du transporteur et de l'entrepôt. Sans ces deux clés, le débit ne s'améliore pas (66 contre 85 confirmations/s dans la même exécution). Le surcoût est donc le travail ajouté : colis, lignes, tâches, événement de suivi, événement outbox et leurs triggers. Il est payé une fois par commande, à l'étape FINALIZE de la Saga, après le paiement.

### Changements de statut

20 clients font avancer chacun 25 colis de `PENDING` à `DELIVERED`, une transaction par étape : **416 changements de statut par seconde**, 3 500 événements de suivi et 3 500 événements outbox écrits, soit exactement 7 par colis, et 500 colis livrés. À un client, 28 ms par changement.

### Lectures au volume (`EXPLAIN (ANALYZE, BUFFERS)`)

| Lecture | Plan | Durée |
|---|---|---|
| Suivi client d'un colis (parmi 1,97 M d'événements) | index `shipment_events_shipment_idx` | 0,5 ms |
| Colis d'une commande | index unique (commande, entrepôt) | 0,3 ms |
| Liste staff « en transit », 50 derniers | index | 1,1 ms |
| File du transporteur simulé (échéances dues) | index partiel `shipments_due_idx` | 0,05 ms |
| Notifications d'Orders en attente | index partiel `shipments_sync_idx` | 0,3 ms |
| **Comptage par statut, avant 019** (tous les colis) | parcours complet parallèle | **93,8 ms** (59 à 170 ms selon les exécutions) |
| **Comptage des colis en cours, après 019** | `Index Only Scan` de l'index partiel `shipments_open_idx` | **4,3 ms** (3,3 à 9,8 ms) |

La vue staff comptait les colis par statut sur toute la table, soit 99 % de colis livrés ou retournés, à chaque chargement de page. La migration additive `019_logistics_open_parcels.sql` remplace l'index `(status, created_at)` par un index partiel sur les colis en cours. Le service ne compte plus que ceux-là (`open_counts`) : le comptage passe de **94 ms à 4 ms**, quelle que soit la taille de l'historique. La mesure « avant » rejoue l'état de la migration 018 dans une transaction annulée, sur la même copie.

## 5. Campagne de tests avant commit (base applicative avec le volume chargé)

| Suite | Résultat |
|---|---|
| `test_logistics_rules.py` + `test_logistics_api.py` | 25 réussis |
| Étapes 2 à 4 (`test_trigger_rules`, `test_promo_rules`, `test_purchase_limits`, `test_promo_api`, `test_stock_api`) | 61 réussis, 3 ignorés (courses réservées aux bases isolées) |
| `scripts/test-commerce.ps1`, phases 2 et 3 | 393 réussis, 1 échec, voir ci-dessous (24 min : la phase 3 relit le volume) |
| Phase 4 | 46 réussis (les tests Kafka avec `outbox-publisher` arrêté, comme dans le script) |
| CI : ruff, `tests/unit` + `services` (345), contrats, secrets, compose | vert |

**L'échec venait d'un premier état de `test_logistics_api.py`.** Le test passait une commande à `REFUNDED` par une écriture SQL directe, sans rembourser son paiement. Le contrôle de cohérence de la phase 2 a donc détecté deux paiements `SUCCEEDED` rattachés à des commandes `REFUNDED`. Les corrections :
- le test rembourse désormais par l'API de paiement du staff ;
- les deux commandes de test concernées (10201087 et 10201091, comptes de développement) ont été remboursées par la même API ;
- le contrôle `test_relational_and_financial_consistency` repasse au vert.
