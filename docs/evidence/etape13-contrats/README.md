# Étape 13 : contrats de données

Décision : [ADR 0022](../../ADR/0022-contrats-de-donnees.md). Contrats : [`contracts/data-products/`](../../../contracts/data-products/). Mesures du 20/11/2026, plateforme complète, jeu de volume chargé.

## Garanties mesurées en direct

`python scripts/check-data-contracts.py --live --label <avant|après>` :
- [`live-before.json`](live-before.json) : avant le correctif de la classification ;
- [`live-after.json`](live-after.json) : après le correctif et une nouvelle publication.

| Produit | Garantie | Seuil | Avant | Après |
|---|---|---|---|---|
| catalog.products | révision approuvée encore non publiée | ≤ 120 s | 0 s, PASS | 0 s, PASS |
| catalog.products | produits actifs avec un prix | 100 % | 100 %, PASS | 100 %, PASS |
| catalog.products | produits actifs avec une photo | ≥ 99 % | 100 %, PASS | 100 %, PASS |
| catalog.products | fiches publiées non approuvées | 0 | 0, PASS | 0, PASS |
| orders.curated | écarts lake / publication servie | 0 | 0, PASS | 0, PASS |
| orders.curated | identifiants de commande en double | 0 | 0, PASS | 0, PASS |
| orders.curated | identifiants client non pseudonymisés | 0 | 0, PASS | 0, PASS |
| analytics.release | âge de la publication servie | ≤ 24 h | 16 h 20, PASS | 7 min, PASS |
| analytics.release | réconciliation financière | PASS | PASS | PASS |
| analytics.release | **chiffre d'affaires classé par catégorie** | ≥ 95 % | **5,91 %, FAIL** | **99,25 %, PASS** |
| clickstream.events | âge du dernier clic dans le lake | ≤ 120 s | 3,1 s, PASS | 6,2 s, PASS |
| clickstream.events | types d'événement hors contrat | 0 | 0, PASS | 0, PASS |

**Cause de l'échec** : le pipeline analytique ne lisait que la première page du catalogue (100 produits sur 1 916). Il lit maintenant toutes les pages (`source.catalog_classification`).

## Contrôles statiques (CI)

`python scripts/check-data-contracts.py` donne PASS pour les 4 produits. `tests/unit/test_data_contracts.py` (21 tests) couvre notamment ces cas négatifs :
- un champ absent de l'interface, ou dont le type a changé : dérive détectée ;
- un champ publié retiré, avec seulement une version mineure : refusé, il faut la version 2.0.0 et 30 jours de préavis ;
- une version qui recule, ou un champ ajouté sans nouvelle version mineure : refusé ;
- un contrat sans propriétaire, avec un préavis de moins de 30 jours, une unité inconnue ou une version hors semver : refusé ;
- un catalogue qui annonce toujours une page suivante : refusé après 200 pages.

La première exécution a corrigé le contrat lui-même : `freshness_seconds` est un nombre décimal ou nul dans l'API, et non un entier.
