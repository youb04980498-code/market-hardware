# Étape 18 : reverse ETL, des meilleures ventes du lake jusqu'à la boutique

Décision : [ADR 0025](../../ADR/0025-reverse-etl-meilleures-ventes.md). Mesures du 23/11/2026 sur la plateforme complète, avec le jeu de volume.

## Ce qui circule

```
lakehouse (Delta, publication courante) --DuckDB, compte en lecture seule--> reverse-etl
   --> UnoPim : mh_bestseller, mh_sales_rank (nouvelle révision approuvée)
   --> product-sync (contrôle de l'empreinte) --> MongoDB --> GraphQL --> boutique (badge, tri, accueil)
```

- **Calcul** : les 10 meilleures ventes de chaque catégorie, en unités, puis en chiffre d'affaires net, sur les 30 jours qui précèdent la publication analytique. Résultat : 80 produits.
- **Écriture** : rien n'est jamais écrit dans MongoDB. Le PIM reste la source de vérité (ADR 0002).

## Passages réels

Publication analytique `aeea35ee…`, recalculée le jour même par le batch (197 s), réconciliation PASS. Fichiers `run-*.json` :

| Passage | Produits du PIM | Écritures | Durée du job | Délai jusqu'à la boutique (GraphQL) |
|---|---|---|---|---|
| [`a`](run-a-idempotence.json) : top 10, juste après le premier passage | 1 996 | **0** | 16,7 s | — |
| [`b`](run-b-top9.json) : top 9 | 1 996 | 8 badges retirés | 22,5 s | **31,7 s** |
| [`c`](run-c-top10.json) : top 10 | 1 996 | 8 badges rendus | 22,0 s | **31,5 s** |
| [`d`](run-d-idempotence.json) : top 10 | 1 996 | **0** | 17,4 s | — |

- **Coût du calcul** : environ 4 à 5 s de DuckDB sur le lake. Le reste du job est la lecture des 1 996 fiches du PIM, limitée à environ 2 requêtes par seconde par le client existant.
- **Délai de bout en bout, environ 32 s** : il comprend le cycle de `product-sync` (15 s) et l'invalidation du cache du catalogue. Le contrat `catalog.products` garantit moins de 120 s.
- **Aucun produit sauté** : aucune fiche n'avait de modification en attente de validation.
- **Après les passages** :
  - MongoDB compte 80 produits `bestseller: true`, et les 1 996 produits sont `READY` ;
  - le tri `BESTSELLERS` des CPU renvoie les rangs 1 à 10, puis le reste dans l'ordre du catalogue ;
  - l'accueil montre le n°1 de chaque catégorie.
- **Validateur MongoDB** : réappliqué avec `bestseller` (booléen) et `sales_rank` (entier de 1 à 10) ; 0 document en infraction.

## Incident pendant la mise en place, et garde-fou ajouté

Le premier passage réel a écrit les 80 révisions **avant** que `product-sync` et `catalog-graphql` soient redéployés avec le nouveau code.
- L'ancien `product-sync` ne connaissait pas les deux attributs : il calculait une autre empreinte et refusait ces 80 révisions (`PimError`), à chaque cycle de 15 s, pendant une vingtaine de minutes (1 643 lignes de refus).
- **Aucune donnée n'a été perdue, et la boutique n'a rien montré de faux** : un refus ne remplace rien, donc les 80 produits sont restés en ligne dans leur version précédente. Après le redéploiement, tout a été publié, sans aucun refus depuis.
- Le rapport de ce premier passage n'a pas été conservé : le job s'est arrêté pendant son attente, car `catalog-graphql` redémarrait.

Corrections :
- **`SHOP_NOT_READY`** : le job n'écrit rien tant que l'API du catalogue ne sert pas `bestseller` et `salesRank` ;
- l'attente tolère un redémarrage de l'API ;
- **ordre de déploiement documenté** : d'abord les lecteurs (`product-sync`, `catalog-graphql`, boutique), puis le job.

## Garde-fous vérifiés

| Cas | Résultat |
|---|---|
| Publication de plus de 24 h (celle du 20/11, 73 h) | `{"status": "REFUSED", "error": "RELEASE_TOO_OLD"}`, en réel |
| Essai (`--dry-run`) | plan complet de 80 produits, aucune écriture, en réel |

Tests `tests/unit/test_reverse_etl.py` (16 tests), dont :
- un produit jamais touché garde **exactement le même document et la même empreinte**, même avec les attributs vides dans sa famille. Sans cela, l'ajout des attributs aurait bloqué tout le catalogue ;
- une publication périmée, ou dont la réconciliation n'est pas PASS, est refusée ;
- un produit avec une modification en attente de validation n'est **jamais** publié par le job ;
- une révision ne change que les deux attributs et les versions, jamais le prix ni le reste ;
- un second passage n'écrit rien ;
- plus de `--max-changes` écritures : refus avant toute écriture ;
- deux passages en même temps : le second est refusé ;
- une boutique encore sur l'ancien schéma : refus, et le PIM n'est même pas ouvert ;
- un rang hors de 1 à 10, ou un `bestseller` non booléen, est refusé par le validateur.

Boutique (`ui/src/shared/commerce.test.tsx`) : le badge n'apparaît que sur une meilleure vente classée.
