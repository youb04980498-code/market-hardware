# ADR 0019 : frais de port

Statut : implémenté (migrations `023_shipping_fees.sql` et `024_return_shipping_refund.sql`, orders-service, stock-service, lakehouse, interface), mesuré.

**À valider par le propriétaire du dépôt** :
- **`orders.check_order_total()` est remplacée** par la migration 023. La formule devient : lignes − remise + frais de port. Le message d'erreur et les triggers ne changent pas ;
- **le lakehouse** exporte `shipping_cents`. Son contrôle de cohérence de la source ajoute les frais de port au total attendu (`market_lakehouse/source.py`, `TRANSFORM_VERSION = step5b-shipping-fees-v1`), et le schéma Spark gagne la colonne (`market_analytics/model.py`). Le lecteur analytique reçoit le droit sur cette colonne via `scripts/configure-analytics.py`. **Le chiffre d'affaires reste le montant encaissé, frais de port compris** : comme la remise, les frais de port sont répartis sur les lignes, ce qui garde la réconciliation produit = encaissé ;
- **le contrat `orders.v1.json`** : nouveau type de code `FREE_SHIPPING`, valeur à 0 par défaut ; les réponses du panier et des commandes portent `shipping_cents`.

## Contexte

Jusqu'ici, le total d'une commande était égal à ses lignes moins la remise : la livraison était gratuite et implicite. Le plan prévoyait des frais de port, un code « livraison offerte » (étape 3), et le remboursement des frais de port avec les retours (droit de rétractation, étape 9).

## Décision

1. **Tarif daté** dans `orders.shipping_rates` : 5,90 € la livraison standard, offerte dès 100 € de panier, remise déduite. Un changement de tarif est une nouvelle ligne avec une nouvelle date : les lignes existantes ne se modifient ni ne se suppriment, et une commande est toujours contrôlée avec le tarif en vigueur à sa création. Le premier tarif prend effet au déploiement de la migration : les commandes historiques (démo V3, volume) gardent 0 € de frais de port.
2. **Règles en base**, chacune avec son test négatif (`tests/integration/test_shipping_rules.py`) :
   - total = lignes − remise + frais de port ;
   - frais de port = tarif en vigueur, appliqué au panier remise déduite ; 0 pour une commande sans ligne ;
   - frais de port figés dès que la commande n'est plus `PENDING` ;
   - code `FREE_SHIPPING` : frais de port à 0, aucune remise produit, minimum de panier respecté. Il est refusé si la livraison est déjà offerte. Un code d'un autre type ne peut pas valoir 0.
3. **Calcul côté serveur** par Orders, avec le tarif lu en base. La base recontrôle à la validation de la transaction. Si le tarif change entre le devis et la validation, la commande est refusée en `409 SHIPPING_RATE_CHANGED`, et le client recommence.
4. **Paiement et facture inchangés** : ils encaissent déjà le total de la commande.
5. **Retours** (migration 024) : les frais de port sont remboursés avec le retour qui complète le retour de toute la commande, jamais avec un retour partiel, et jamais deux fois. La base vérifie que chaque unité de chaque colis est livrée et couverte par un retour non refusé. Deux retours partiels qui couvrent toute la commande remboursent donc exactement ce qui a été payé.
6. **Interface** :
   - panier et checkout : ligne « Livraison », et « Plus que X € pour la livraison offerte » ;
   - détail de commande, côté client et côté staff ;
   - type « Livraison offerte » dans la page Promotions.

## Mesure

`scripts/benchmark-shipping.py` mesure, sur `market_volume`, 2 000 commandes de 3 lignes. Chaque commande est insérée, ses contrôles différés sont forcés, puis la transaction est annulée.

| | Avant (022) | Après (023) |
|---|---|---|
| Une commande, médiane | 13,3 ms | 12,0 ms |
| Une commande, 95ᵉ centile | 23,5 ms | 18,6 ms |
| Nouveau contrôle `check_order_shipping` | — | 0,48 ms par commande |

L'écart entre avant et après est dans le bruit de la machine : il n'y a pas de surcoût mesurable. Une première version du contrôle appelait une fonction SQL, que PostgreSQL replanifiait à chaque appel (0,74 ms). La requête est maintenant écrite dans le trigger, dont le plan est mis en cache.

## Alternatives écartées

- **Livraison offerte sous forme de remise** égale aux frais de port. Les retours auraient remboursé une « remise » qui ne portait pas sur les produits, et l'analytique aurait compté les frais offerts comme des remises produits.
- **Frais de port par colis.** Une commande peut partir de deux entrepôts ; le client n'a pas à payer ce découpage, qui est un choix logistique.
- **Recalculer l'historique avec des frais de port.** Il faudrait régénérer les paiements, les factures et les retours du volume. Les commandes passées n'avaient pas de frais de port, et les données de démo V3 ne doivent pas changer.
- **Tarif dans la configuration du service** plutôt qu'en base. La base n'aurait plus pu contrôler les frais de port.
