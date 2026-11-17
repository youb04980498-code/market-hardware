# Étape 5b : preuves, frais de port

Décision : [ADR 0019](../../ADR/0019-frais-de-port.md). Tarif en vigueur : 5,90 €, offert dès 100 € de panier, remise déduite.

## 1. Règles en base : un test négatif par règle

`tests/integration/test_shipping_rules.py` (21 tests, transactions annulées) :

| Règle | Cas refusé par la base |
|---|---|
| Le total inclut les frais de port | frais de port de 5,90 € avec un total égal aux lignes |
| Les frais de port suivent le tarif | panier de 40 € sans frais de port ; panier de 100 € facturé 5,90 € |
| Le seuil s'applique remise déduite | 100 € − 10 % = 90 € sans frais de port |
| Rien à expédier, pas de frais | commande sans ligne facturée 5,90 € |
| Frais de port figés après confirmation | modification des frais de port d'une commande confirmée |
| Tarif daté, jamais réécrit | modification ou suppression d'un tarif ; un nouveau tarif n'invalide pas une commande plus ancienne |
| Historique sans frais de port | une commande antérieure au premier tarif reste valide à 0 € |
| Code « livraison offerte » | frais de port encore facturés ; remise produit en plus ; livraison déjà offerte ; minimum de panier non atteint ; valeur non nulle |
| Seul ce code ne vaut rien | code en pourcentage utilisé pour 0 € |
| Frais de port remboursés avec toute la commande (migration 024) | sur un retour partiel ; une seconde fois ; au-delà de la valeur ; en dehors du remboursement |

Les fixtures de mes tests des étapes 3 et 4 (`test_promo_rules.py`, `test_purchase_limits.py`) paient désormais les frais de port comme un vrai checkout. Les tests de Youb n'ont pas été modifiés : ses commandes sans ligne ne paient rien, et ses commandes passent par le produit 1001 à 189 €, livré gratuitement.

## 2. Parcours réel à travers la passerelle

`tests/integration/test_shipping_api.py` (3 tests) :
- **panier de 39 €** : 5,90 € de frais de port, seuil de 100 € renvoyé pour l'interface ; la commande est payée, et **le paiement encaisse le total, frais de port compris** ;
- **panier de 189 €** : livraison offerte ;
- **code « livraison offerte »** : refusé avec une valeur (`422 INVALID_PROMO_VALUE`) ; refusé sur un panier déjà livré gratuitement (`422 PROMO_NOT_APPLICABLE`) ; sur le panier de 39 €, frais de port à 0 et 5,90 € signalés comme offerts, sans remise produit ;
- **retours** : deux unités à 39 €. Le premier retour rembourse 39 € sans les frais de port. Le second rembourse 39 € plus 5,90 €. **La somme est exactement le total payé** : le paiement passe `REFUNDED`, puis la commande.

## 3. Coût, mesuré sur la base de volume

`python scripts/benchmark-shipping.py before|after` mesure, sur `market_volume`, 2 000 commandes de 3 lignes (paniers de 31,90 € et de 394 € en alternance). Chaque commande est insérée, ses contrôles différés sont forcés, puis la transaction est annulée. Fichiers : [`before.json`](before.json) et [`after.json`](after.json).

| | Avant (migrations jusqu'à 022) | Après (023) |
|---|---|---|
| Une commande, médiane | 13,3 ms | 12,0 ms |
| Une commande, 95ᵉ centile | 23,5 ms | 18,6 ms |
| `check_order_total` (8 000 appels) | 1 110 ms | 663 ms |
| `check_order_shipping` (2 000 appels) | — | 963 ms, soit 0,48 ms par commande |

L'écart global est dans le bruit de la machine. Première version du contrôle : 0,74 ms par commande, parce que l'appel à une fonction SQL était planifié à chaque fois. La requête est désormais dans le trigger, avec un plan mis en cache.

## 4. Unitaires et interface

- `services/orders-service/tests/test_shipping.py` :
  - seuil après remise ;
  - pas de tarif, pas de frais ;
  - total du panier ;
  - code « livraison offerte » et refus sur une livraison déjà offerte ;
  - validation de la valeur d'un code ;
  - tarif changé pendant la commande (`409 SHIPPING_RATE_CHANGED`).
- `services/stock-service/tests/test_returns.py` : les frais de port ne sont pas comptés dans le remboursement des lignes, et ils reviennent seulement avec la commande entière.
- `ui/src/shared/shipping.test.ts` : libellés « Livraison : 5,90 € », « offerte par le code », « offerte », et « Plus que X € pour la livraison offerte ».

## 5. Campagne de non-régression

- Tests d'intégration des étapes 2 à 10 et 5b, sur la base applicative : **130 réussis**, 3 ignorés (courses réservées aux bases isolées), 1 échec.
  - L'échec est `test_clickstream.py::test_an_abandoned_cart_becomes_a_session_an_alert_and_a_staff_view`. En le reconstruisant pour la 5b, j'avais relancé `clickstream-worker` avec les réglages par défaut (session close après 30 min d'inactivité plus 10 min de tolérance), alors que le test demande la configuration de démonstration indiquée dans son en-tête (`CLICKSTREAM_SESSION_GAP="2 minutes"`, `CLICKSTREAM_WATERMARK="1 minute"`). C'est une erreur de manipulation, pas un défaut du code. **Une fois le worker relancé avec ces réglages, les 2 tests de `test_clickstream.py` passent** (3 min 57 s).
- CI : ruff, 412 tests unitaires et de services, contrats (seul `orders.v1.json` change), secrets, compose ; côté interface, lint, typecheck, 49 tests, compilation, audit (aucune vulnérabilité de niveau « high »).
- Rafraîchissement analytique : le contrôle de la source passe avec les frais de port, mais le worker Spark manque de mémoire plus loin, à la fusion de l'instantané brut du volume complet. Ce défaut existait avant l'étape (voir la matrice de conformité). Les essais de correction, plus de mémoire et une zone brute écrite enregistrement par enregistrement, n'aboutissent pas : voir les limites de la [matrice de conformité](../matrice-conformite.md). Le worker reste arrêté, et la piste est un rafraîchissement incrémental.
