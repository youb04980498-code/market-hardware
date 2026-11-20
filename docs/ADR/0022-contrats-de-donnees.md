# ADR 0022 : contrats de données des produits de données

Statut : **implémentée et mesurée** (étape 13).

## Contexte

Le cours « Architecture des plateformes data distribuées » (section 3.4) définit le **data contract** : un accord explicite entre le producteur d'un produit de données et ses consommateurs. Il précise le schéma, les garanties de qualité (fraîcheur, complétude), le versionnement et les modalités d'évolution. Le cours précédent insiste sur la **fraîcheur** : « une application rapide ne signifie pas que ses données sont fraîches ».

Le dépôt avait des contrats de **forme** : OpenAPI, GraphQL, schémas d'événements Kafka, vérifiés par `check-contracts.py`. Il ne disait nulle part :
- **qui** possède chaque donnée ;
- **ce qui est garanti** : sous quel délai, avec quelle complétude ;
- **comment le contrat peut évoluer** sans casser ses consommateurs.

Depuis l'étape 12, les mêmes tables sont lues par plusieurs moteurs (Spark, DuckDB, l'API). Cet accord devient nécessaire.

## Décision

**Un contrat par produit de données**, dans `contracts/data-products/<id>.v<majeure>.json`, validé par `data-contract.schema.json` :

| Produit | Propriétaire | Interface | Garanties |
|---|---|---|---|
| `catalog.products` | Catalogue (UnoPim, puis product-sync) | GraphQL `Product` | révision approuvée publiée en moins de 120 s ; 100 % des produits actifs avec un prix ; au moins 99 % avec une photo ; seulement des fiches approuvées |
| `orders.curated` | Commandes (puis lakehouse-batch) | table Delta `curated/orders` | mêmes totaux que la publication servie ; pas de doublon ; clients pseudonymisés |
| `analytics.release` | Analytique | OpenAPI `Overview`, `Freshness` | publication de moins de 24 h ; réconciliation PASS ; au moins 95 % du chiffre d'affaires classé |
| `clickstream.events` | Marketing | schéma `market.clickstream.v1` | dernier clic dans le lake depuis moins de 120 s ; types d'événement valides |

Chaque contrat déclare aussi ses **consommateurs** et sa **politique de version** : semver, avec un préavis d'au moins 30 jours avant tout changement cassant.

**Vérification statique, dans la CI** (`scripts/check-data-contracts.py`, `market_analytics.data_contracts`) :
- le contrat est bien formé ;
- chaque champ déclaré existe dans l'interface réelle, avec le même type. Un renommage dans le code sans mise à jour du contrat fait échouer la CI ;
- par rapport aux contrats publiés (`published.json`, régénéré par `--write` après revue) : retirer ou retyper un champ publié exige une **nouvelle version majeure** ; ajouter un champ exige une nouvelle version mineure ; une version ne recule jamais.

**Vérification en direct** (`--live`), contre la plateforme réelle :
- le PIM, par REST ;
- le catalogue publié, dans MongoDB, avec le compte en lecture seule ;
- la publication servie, dans PostgreSQL ;
- le lake, par le moteur DuckDB de l'étape 12, avec le compte en lecture seule, en une seule exécution.

Le rapport va dans `docs/evidence/etape13-contrats/`.

## Ce que le contrat a révélé, et la correction

La première mesure en direct (`live-before.json`) a donné 11 garanties sur 12. La garantie `analytics.release.completeness.classified_revenue` mesurait **5,91 %**, pour un seuil de 95 %. Le pipeline analytique ne lisait que la **première page** du catalogue, soit 100 produits sur 1 916. Les ventes de tous les autres produits étaient classées `UNKNOWN` dans les indicateurs par produit et par catégorie.

`market_lakehouse.source.catalog_classification` lit maintenant **toutes les pages**, avec une borne de 200 pages pour qu'une pagination défaillante ne boucle pas sans fin. Après une nouvelle publication (`live-after.json`), la même garantie mesure **99,25 %**, et les 12 garanties sont tenues.

La vérification statique a aussi corrigé le contrat lui-même : `freshness_seconds` est un nombre décimal ou nul dans l'API, et non un entier.

## Conséquences

- Un changement cassant d'interface, comme retirer `images` du type GraphQL, est bloqué par la CI tant que le contrat n'a pas sa version majeure et que les consommateurs listés n'ont pas été prévenus.
- Les garanties en direct ne sont pas dans la CI distante, qui n'a pas de plateforme. Elles se lancent en local et avant une démonstration, comme les autres tests d'intégration.
- **Impact pour le propriétaire du dépôt** :
  - `market_lakehouse/source.py` : lecture paginée du catalogue. La classification change, donc la première publication qui suit a un nouvel identifiant ;
  - nouvelle étape de CI `check-data-contracts.py` ;
  - nouvelle vue `clickstream` dans le moteur SQL.
