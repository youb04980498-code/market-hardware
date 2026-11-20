# Matrice de conformité : Black Friday et logistique

Point au 17/11/2026, branche `feature/black-friday-logistique` (étapes 1 à 10 et 5b, étape 11 en cours).
Sources : [sujet EFREI](../EFREI-assignment.md), [cahier des charges V3](../MARKET_HARDWARE_CAHIER_DES_CHARGES_V3.md), [matrice de la phase 8](../archive/phase8-compliance-matrix.md).

Cette matrice complète celle de la phase 8 sans la remplacer.
- La partie A ne reprend que les exigences du sujet que la branche fait progresser.
- Les autres exigences sont inchangées depuis la phase 8, et ses preuves restent la référence : sauvegardes et restaurations, lakehouse en 4 zones, catalogue de données, circuit breaker, traces, checkpoint Spark, etc.

Statuts :
- **Fait** : implémenté, avec un test négatif par règle et une mesure ;
- **Partiel** : la limite est écrite ;
- **Reporté** : la décision est écrite dans l'ADR cité.

Chiffres avant/après et graphiques : [RAPPORT.md](RAPPORT.md).

## A. Exigences du sujet EFREI que la branche fait progresser

| Exigence (volet) | Phase 8 | Maintenant | Preuve |
|---|---|---|---|
| Index : une requête avant et après avec `EXPLAIN` (1) | Fait, une table de session | **Fait**, au volume (200 000 commandes, 279 378 colis) | plans dans `etape2-triggers/*.json`, `etape5-logistique/benchmark-*.json`, `etape7-logistique/indicator-queries.json` ; [RAPPORT.md](RAPPORT.md) |
| Découper les très grosses tables, par exemple les commandes par date (1) | Partiel : stratégie écrite, rien de partitionné | **Fait, décidé sur mesure** : `monitoring.application_logs` partitionnée par jour (purge 7 fois plus rapide, 270 fois moins de WAL) ; `orders` et `shipment_events` gardées entières, car la recherche par numéro serait 12 fois plus lente | migration 021, [ADR 0018](../ADR/0018-partitionnement-et-retours.md), `scripts/benchmark-partitioning.py`, `etape9-partitionnement-retours/partitioning.json` |
| Contrôles des quantités et des montants, transaction complète (1) | Fait | **Étendu** : triggers de codes promo, de stock, de colis, de retours et de frais de port, avec un test négatif par règle | `tests/integration/test_trigger_rules.py`, `test_promo_rules.py`, `test_stock_api.py`, `test_logistics_rules.py`, `test_return_rules.py`, `test_shipping_rules.py` |
| Un schéma et un rôle par service (1) | Fait | **Inchangé** : toujours 4 schémas métier et `monitoring` ; les retours vivent dans `inventory`, et les remboursements passent par l'API du paiement | `test_phase2.py` (inventaire des schémas), [ADR 0018](../ADR/0018-partitionnement-et-retours.md) |
| Gateway : limiter le nombre d'appels (3) | Partiel : limiteur configuré, saturation non mesurée | **Fait** : charge mesurée au niveau nominal et en rafale ; file d'attente du checkout (`429 CHECKOUT_QUEUE`, `Retry-After`). La limite par utilisateur est **reportée** | `etape6-charge/`, [ADR 0015](../ADR/0015-tenue-de-charge-black-friday.md) |
| Saga et idempotence (3) | Fait | **Étendu** : remboursement d'un retour idempotent (clé `return:<id>`), jamais payé deux fois ; 500 acheteurs pour 10 unités donnent exactement 10 commandes | `test_returns_api.py`, `etape4-stock/README.md` |
| Observabilité, tableau de bord Grafana (3) | Fait | **Étendu** : métriques et tableau de bord « Logistique », deux règles d'alerte. Le panneau « coût des triggers » est **reporté** | [ADR 0016](../ADR/0016-tableaux-de-bord-logistiques.md) |
| Flux de clics dans Kafka (4) | Non : seules les commandes étaient émises | **Fait** : contrat `market.clickstream.v1`, endpoint d'ingestion, générateur | [ADR 0017](../ADR/0017-clics-et-paniers-abandonnes.md), `test_clickstream.py`, `etape8-clics/` |
| Cas d'usage temps réel : panier abandonné (4) | Reporté (aucun événement de panier) | **Fait** : fenêtre de session Spark de 30 minutes, alerte `CART_ABANDONED` et taux d'abandon dans l'admin, événements bruts en Delta dans la zone raw | `etape8-clics/README.md`, `tests/unit/test_clickstream_sessions.py` |
| Démonstration d'un cas temps réel devant le jury (4) | Fait (pics de commandes, pannes) | **Étendu** : démo scriptée de bout en bout (commande, livraison, alerte de retard, retour) | `scripts/demo-jury.ps1`, [GUIDE-SOUTENANCE.md](GUIDE-SOUTENANCE.md), `tests/integration/test_demo_jury.py` |
| Absorber les pics (soldes, Black Friday) sans dégradation (contexte) | Non mesuré | **Fait jusqu'à la rafale** : 99,9 % de succès au niveau nominal, 98,1 % en rafale. Le niveau stress (245 req/s) dépasse la machine de test : **partiel** | `etape6-charge/README.md` |
| Tests lancés à chaque commit (tout le projet) | Partiel : contrôles locaux, CI distante non vérifiée | **Inchangé** : les contrôles de la CI sont passés en local avant chaque commit d'étape | historique des commits « Étape N » |

## B. Plan de la branche (cahier des charges V3, Black Friday et logistique)

| Étape | Exigence | Statut | Preuve |
|---|---|---|---|
| 1 | Jeu de données au volume, déterministe (1 953 produits, 25 000 clients, 200 000 commandes, scénario Black Friday) ; démo V3 intacte | **Fait** | [volume-data.md](../volume-data.md), `tests/unit/test_volume_dataset.py`, `data/seeds/volume.py verify` |
| 2 | Coût des triggers mesuré et réduit | **Fait** : factures 266,9 fois plus rapides, réservations 4,8 fois plus rapides à 50 clients | [ADR 0011](../ADR/0011-optimisation-des-triggers.md), `etape2-triggers/report.md` |
| 3 | Codes promo : limite globale, une utilisation par client, rendue en cas d'échec | **Fait** : 5 000 tentatives sur une limite de 1 000 donnent exactement 1 000 commandes | [ADR 0012](../ADR/0012-codes-promo.md), `etape3-promo/`, `test_promo_rules.py`, `test_promo_api.py` |
| 4 | Stock sous forte affluence, jamais de stock négatif | **Fait** : 8,9 fois plus de commandes par seconde à 50 clients ; 500 acheteurs pour 10 unités donnent 10 commandes | [ADR 0013](../ADR/0013-stock-forte-affluence.md), `etape4-stock/` |
| 5 | Logistique du paiement à la livraison (colis, préparation, transporteur simulé, suivi) | **Fait** | [ADR 0014](../ADR/0014-logistique-jusqu-a-la-livraison.md), `etape5-logistique/`, `test_logistics_rules.py`, `test_logistics_api.py` |
| 5b | Frais de port : tarif daté (5,90 €, offert dès 100 €), code « livraison offerte », frais de port remboursés avec toute la commande | **Fait** | [ADR 0019](../ADR/0019-frais-de-port.md), `etape5b-frais-de-port/`, `test_shipping_rules.py`, `test_shipping_api.py` |
| 6 | Tenue de charge : cache Redis du catalogue, pool de connexions, processus multiples, file d'attente, mode Black Friday | **Fait** ; PgBouncer et répliques Docker écartés sur mesure ; limite par utilisateur **reportée** | [ADR 0015](../ADR/0015-tenue-de-charge-black-friday.md), `etape6-charge/` |
| 7 | Tableaux de bord et alertes logistiques (« payée non expédiée », « livraison en retard »), suivi client | **Fait** ; panneau Grafana du coût des triggers **reporté** | [ADR 0016](../ADR/0016-tableaux-de-bord-logistiques.md), `etape7-logistique/` |
| 8 | Flux de clics et paniers abandonnés | **Fait** | [ADR 0017](../ADR/0017-clics-et-paniers-abandonnes.md), `etape8-clics/` |
| 9 | Partitionnement mesuré ; retours produits (demande, réception, remise en stock, remboursement) | **Fait** : partitionnement limité aux journaux techniques, décision justifiée par mesure | [ADR 0018](../ADR/0018-partitionnement-et-retours.md), `etape9-partitionnement-retours/` |
| 10 | Rapport avant/après avec graphiques, matrice, script de démo | **Fait** | [RAPPORT.md](RAPPORT.md), cette matrice, [GUIDE-SOUTENANCE.md](GUIDE-SOUTENANCE.md) |
| 11 | Images produits gérées dans le DAM d'UnoPim, puis publiées par product-sync | **Fait** : 11a (module DAM), 11b (1 996 visuels rangés et reliés), 11c (image approuvée avec la fiche, publiée en lecture seule sous `/media/`, refusée si le fichier change après approbation) 11d (affichage dans la boutique et l'admin, seules les adresses `/media/products/` sont acceptées) et 11e (dépôt marketing nommé par la référence, pivot `redirections.csv` : 978 vraies photos sous licence libre, 1 018 articles redirigés, 1 996 fiches approuvées, 0 rejet) | [ADR 0020](../ADR/0020-images-produits-par-le-dam.md), `etape11-images/`, `test_product_visuals.py`, `test_product_photos.py`, [guide de dépôt](../GUIDE-DEPOT-PHOTOS.md) |
| 12 | Découplage stockage / calcul (cours « plateformes data distribuées », section 2) : stockage objet unique, un compte MinIO par moteur, batch à la demande | **Fait** pour 12a (droits par moteur, imposés par MinIO) et 12b/12c (recalcul complet au volume en 229 s au lieu de jamais, 0 Mo hors exécution) , 12d (DuckDB à la demande sur les mêmes tables : environ 5 s et 105 Mo par question, mêmes chiffres que l'API, lecture seule) | [ADR 0021](../ADR/0021-decouplage-stockage-calcul.md), `etape12-stockage-calcul/`, `test_lakehouse_access.py`, `test_lakehouse_batch.py`, `test_lakehouse_sql.py`, `test_lakehouse_decoupling.py` |
| 13 | Contrats de données (cours « plateformes data distribuées », §3.4) : propriétaire, garanties de fraîcheur et de qualité, versionnement, vérifiés en CI et en direct | **Fait** : 4 produits, 12 garanties mesurées ; le contrat a révélé que 5,91 % seulement du chiffre d'affaires était classé (catalogue lu sur une seule page) ; 99,25 % après correctif, 12 garanties sur 12 tenues | [ADR 0022](../ADR/0022-contrats-de-donnees.md), `etape13-contrats/`, `contracts/data-products/`, `test_data_contracts.py` |
| 14 | Goulot du streaming analytique (cours : bottleneck, latence / débit) : règles par lot au lieu de toute l'historique | **Fait** : environ −36 % sur 30 lots de 1 000 événements, tables produites identiques ligne à ligne ; puis compactage des petits fichiers, mesuré avant d'être adopté (−18 % de plus) ; sur la plateforme, les clics passent de 10 984 fichiers à 6, et une question DuckDB de 34 s à 0,25 s | [ADR 0021](../ADR/0021-decouplage-stockage-calcul.md), `etape14-streaming/`, `scripts/benchmark-stream-ingest.py`, `test_stream_ingest.py` |
| 15 | Marge mémoire du batch (cours : dimensionnement du calcul, goulot mémoire) : instantané source libéré au fur et à mesure, tas Spark ajusté à la mesure, budget vérifié au démarrage | **Fait** : mémoire non récupérable au pic de 3,87 Go à 2,87 Go (−26 %) sous une limite de 4 Go, publication identique, environ +5 % de durée ; la configuration d'origine est refusée au démarrage (test négatif) | [ADR 0021](../ADR/0021-decouplage-stockage-calcul.md), `etape15-batch-memoire/`, `scripts/benchmark-batch-memory.py`, `test_batch_memory.py` |
| 16 | Rejeu du journal Kafka (cours : architecture Kappa, un seul code de traitement, recalcul par relecture du log) | **Fait** : 68 279 événements métier relus depuis l'offset 0 avec la fonction du streaming, sur bucket jetable, tables identiques ligne à ligne au lake (lots de 5 000 ou de 20 000 offsets, 226 à 355 événements/s) ; refus d'un journal tronqué et d'une cible de production (tests négatifs, vérifiés en réel). **Révélé et corrigé** : le journal était hors du volume persistant (perdu à chaque recréation de Kafka) et gardé 7 jours ; il est migré sur le volume sans perte (389 fichiers vérifiés par MD5, environ 70 s d'arrêt), avec une conservation illimitée des événements métier ; il survit à `--force-recreate` | [ADR 0023](../ADR/0023-rejeu-kafka-kappa.md), `etape16-rejeu/`, `market_lakehouse/replay.py`, `test_kafka_replay.py`, `migrate-kafka-log-dir.py`, `configure-kafka-retention.py`, `test_kafka_retention.py` |

## Limites assumées

- **Mesures sur une seule machine** (Docker Desktop sous Windows) : le niveau stress du scénario dépasse la capacité du générateur de charge lui-même.
- **Démo et tests** : un seul ajustement direct en base remplace le passage du temps. Le colis est sorti du calendrier du transporteur simulé, puis sa promesse de livraison est datée d'une heure plus tôt. Tout le reste passe par l'API publique et les règles en base.
- **Verrou de product-sync** : le verrou du catalogue est pris produit par produit, avec un bail de 5 minutes. Diagnostic précisé le 17/11/2026, avec 1 996 produits dans le PIM :
  - le cycle du worker permanent dure environ 45 s sur 60, donc un `product-sync --once` lancé par un test tombe presque toujours en conflit avec lui (`RuntimeError`) ;
  - un worker arrêté en plein cycle garde le verrou jusqu'à 5 minutes.

  Effets constatés : 3 tests de `test_phase3.py` (18 sur 18 avec le worker arrêté) et `test_live_pim_price_change_preserves_purchase_snapshot` en phase 4. Ce ne sont pas des défauts des règles testées. À traiter avec le propriétaire du dépôt : rendre le verrou à l'arrêt (gestion de SIGTERM), ou n'en prendre qu'un par cycle.
- **Audit npm** : le 18/11/2026, la CI a échoué sur `npm audit --audit-level=high` sans aucun changement de l'interface. Deux avis récents en sont la cause :
  - `picomatch` <= 4.0.7 (GHSA-fc5q-39xc-vjpf), un risque de déni de service par expression régulière, via vite, vitest et tinyglobby. Aucune version corrigée n'est publiée ;
  - `minimatch` (GHSA-g3hv-75wg-m249), via eslint et typescript-eslint.

  Ces deux paquets ne servent qu'aux outils de développement et ne sont pas livrés au navigateur. `npm audit --omit=dev` ne trouve aucune vulnérabilité. La CI audite donc désormais les dépendances livrées au niveau `high`, et l'ensemble au niveau `critical`. À revoir dès qu'un correctif de `picomatch` sera publié : `npm update`, puis retour à l'audit `high` complet.
- **Healthcheck du catalogue** : il ne fait pas de vraie requête GraphQL, et n'a donc pas détecté la panne des métriques après un redémarrage (corrigée à l'étape 9).
- **Rafraîchissement analytique sur le volume complet** (**levée le 19/11/2026 par l'étape 12** : la cause du blocage était une boucle quadratique dans `model.source_totals`, plus une base écrite en une seule ligne JSON ; le recalcul passe en 229 s, voir l'[ADR 0021](../ADR/0021-decouplage-stockage-calcul.md)). Historique : avec tout le jeu de volume chargé dans `market_db`, le worker Spark manque de mémoire (`--driver-memory 1g`) en fusionnant l'instantané brut de la source. Constaté le 17/11/2026, avant comme après l'étape 5b. Essais le même jour :
  - zone brute écrite enregistrement par enregistrement, plus 2 Go pour Spark et 4,5 Go pour le conteneur : le manque de mémoire disparaît, mais le rafraîchissement se fige à l'étape Spark 146, plus d'une heure sans progrès ;
  - la cause est structurelle : chaque rafraîchissement relit et recalcule tout le volume.

  Ces changements ont été annulés, faute de pouvoir les valider jusqu'au bout. La piste retenue est un rafraîchissement incrémental, à mener avec le propriétaire du lakehouse. L'API analytique continue de servir la dernière version publiée, et la démo ne dépend pas de ce worker.
- **Coût du streaming analytique** : chaque micro-lot relisait toute la table `raw/kafka_events` (28 s par lot à 31 000 événements stockés). **Levé à l'étape 14** : règles par lot (environ −36 %) et compactage régulier des petits fichiers par chaque worker (−18 % de plus).
