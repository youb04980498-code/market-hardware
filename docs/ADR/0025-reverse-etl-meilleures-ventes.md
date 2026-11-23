# ADR 0025 : reverse ETL des meilleures ventes vers le PIM

Statut : **implémentée et mesurée** (étape 18).

## Contexte

Le cours « Architecture des plateformes data distribuées » présente le **reverse ETL** : renvoyer ce que la plateforme analytique calcule vers les outils opérationnels, pour qu'il agisse sur le métier au lieu de rester dans des tableaux de bord.

Ici, le lakehouse savait ce qui se vend, mais la boutique ne le montrait pas : son catalogue était trié par identifiant. À l'approche du Black Friday, mettre en avant les meilleures ventes est une action commerciale directe.

## Décision

Un job à la demande, **`reverse-etl`** (`workers/reverse-etl`, profil Compose `reverse-etl`) :
1. il lit la **publication courante du lake** avec DuckDB et le compte MinIO en lecture seule de l'étape 12 ;
2. il calcule les 10 meilleures ventes de chaque catégorie sur les 30 jours qui précèdent la publication ;
3. il les écrit dans **UnoPim**, la source de vérité du catalogue (ADR 0002), sous la forme `mh_bestseller` et `mh_sales_rank`. Chaque changement est une **nouvelle révision versionnée et approuvée**, avec le même mécanisme que les photos de l'étape 11 ;
4. `product-sync` publie ensuite ces révisions comme les autres, après contrôle de leur empreinte. Rien n'est jamais écrit directement dans MongoDB.

Ces deux attributs n'entrent dans le document publié **que pour les produits que le job a écrits**. Les empreintes d'approbation de tous les autres produits restent identiques.

**Garde-fous** :
- seule une publication de moins de 24 h, dont la réconciliation financière est PASS, est poussée ;
- seuls les produits dont l'approbation est à jour sont modifiés, pour ne jamais publier une modification humaine encore en attente de validation ;
- seules les valeurs qui changent sont écrites ;
- au plus 200 produits par passage ;
- un seul passage à la fois (verrou Redis) ;
- rien n'est écrit tant que la boutique ne sert pas les deux champs (`SHOP_NOT_READY`) ;
- un mode essai (`--dry-run`) montre le plan sans rien écrire.

**Exposition** :
- GraphQL `Product.bestseller` et `Product.salesRank` ;
- argument `products(sort: BESTSELLERS)` : les meilleures ventes d'abord, par rang, puis le reste du catalogue ;
- contrat de données `catalog.products` en 1.1.0, un ajout compatible ;
- boutique : badge « Meilleure vente · n°k », tri « Les plus vendus », et accueil sur les meilleures ventes.

## Mesures ([preuves](../evidence/etape18-reverse-etl/README.md))

- 80 meilleures ventes, sur 1 996 produits du PIM.
- Le job dure 17 à 23 s, dont 4 à 5 s de calcul DuckDB.
- **Délai du lake à la boutique : environ 32 s.**
- Un second passage n'écrit rien.
- Les refus réels vérifiés : publication périmée et essai sans écriture.

## Conséquences

- Les meilleures ventes suivent les ventes réelles à chaque passage du batch analytique suivi du reverse ETL, par exemple chaque matin, ou juste avant le Black Friday.
- **Ordre de déploiement** : d'abord les lecteurs (`product-sync`, `catalog-graphql`, boutique), puis le job. À la mise en place, l'ordre inverse a fait refuser 80 révisions pendant 20 minutes, sans perte ni affichage faux. Le garde-fou `SHOP_NOT_READY` l'empêche désormais.
- Chaque changement de classement crée une révision dans le PIM : l'historique est traçable, au prix de versions plus nombreuses pour les produits qui entrent et sortent du classement.
- **Impacts pour le propriétaire du dépôt, à valider** :
  - `product_sync/pim.py` : `to_document` lit les deux attributs ;
  - validateur MongoDB : deux propriétés ;
  - `catalog-service` : champs GraphQL, énumération `ProductSort`, tri dans `listing` ;
  - `contracts/graphql/catalog.graphql` et le contrat de données 1.1.0 ;
  - boutique : badge, tri et accueil ;
  - nouveaux service et image `reverse-etl` ;
  - deux attributs et leur place dans les familles UnoPim.
