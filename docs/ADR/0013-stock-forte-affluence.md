# ADR 0013 : stock sous forte affluence

Statut : implémenté (stock-service, service Orders, migration `017_purchase_limits.sql`), mesuré. À valider par le propriétaire du dépôt : le service de stock ne verrouille plus l'entrepôt lors d'une réservation, il utilise Redis, et un produit épuisé est désormais refusé au passage de commande (`409 OUT_OF_STOCK`) au lieu d'être créé puis compensé.

## Contexte

Au Black Friday, des centaines d'acheteurs visent les mêmes offres en même temps. Trois propriétés comptent :
1. **jamais de survente** ;
2. un débit qui augmente avec le nombre d'acheteurs ;
3. un produit épuisé qui coûte peu à refuser.

L'audit de l'existant :
- **Survente impossible, déjà garantie.** `inventory.create_reservation` déplace `reserved_quantity` par une mise à jour conditionnelle de la ligne de stock (`quantity - reserved_quantity >= n`).
- **Sérialisation par entrepôt dans le service.** `stock-service` prenait `SELECT … FROM inventory.warehouses … FOR UPDATE` pour chaque réservation, confirmation et expiration. Toutes les commandes d'un entrepôt passaient donc l'une après l'autre, même pour des produits différents. L'étape 2 avait retiré ce verrou du trigger, mais il restait dans le code. Mesure : **28 commandes/s, que l'on ait 1, 10 ou 50 clients**, et un p95 de 2,4 s à 50 clients.
- **Un produit épuisé coûte cher à refuser.** La commande est créée, la Saga démarre, la réservation échoue, puis il faut compenser. Avec 500 acheteurs pour 10 unités, cela fait 451 commandes créées puis compensées, et 954 événements outbox.
- **L'expiration des réservations non payées existe déjà** : 15 minutes, gérée par le worker checkout-saga, et testée.

## Décision

1. **Plus de verrou d'entrepôt** pour réserver, confirmer, libérer ou expirer. Aucune de ces opérations n'augmente la charge d'un entrepôt. Le verrou est conservé pour les réassorts (`adjustments`), qui contrôlent la capacité. Les lignes de stock sont verrouillées dans l'ordre (entrepôt, produit) ; un réassort prend l'entrepôt puis la ligne de stock, une réservation ne prend plus jamais l'entrepôt. Il n'y a donc aucune inversion d'ordre, donc pas d'interblocage.
2. **Cache de disponibilité Redis, propriété du service de stock.**
   - PostgreSQL reste la référence.
   - Les écritures publient `quantity - reserved_quantity` **à la fin de la transaction, pendant qu'elles tiennent encore le verrou de la ligne**. Les publications suivent donc l'ordre des validations, et une valeur ancienne ne peut pas en écraser une plus récente. Si la validation échoue, la clé est supprimée.
   - Les lectures font un `MGET`. Une clé absente est lue dans PostgreSQL, puis ajoutée seulement si elle n'existe toujours pas (`SET NX`).
   - Les clés expirent après 60 s.
   - Si Redis est indisponible, la lecture passe par PostgreSQL et Redis est ignoré pendant 30 s.
3. **Refus rapide au passage de commande.** Orders interroge la disponibilité via l'API du stock (jamais Redis directement : chaque service possède ses données). Si un produit est épuisé, il répond `409 OUT_OF_STOCK` **avant** de créer la commande ou de démarrer la Saga. La vérification a lieu après la validation du panier par le catalogue : un produit inconnu ou non publié reste une erreur de panier (`422`), pas un problème de stock. Ce n'est pas une garantie : deux acheteurs peuvent passer ensemble pour la dernière unité, et la réservation de la Saga reste l'arbitre. L'interrupteur `ORDERS_STOCK_PRECHECK=0` désactive ce refus.
4. **Limite d'achat par client** (migration 017, schéma `orders`).
   - `purchase_limits` définit un produit, un maximum par client et une période. Les conditions sont figées ; une limite se désactive.
   - Le contrôle est fait en base à chaque écriture de ligne de commande : unités déjà achetées par le client pendant la période, commandes refusées ou annulées exclues.
   - Un verrou consultatif sur le couple (client, produit) fait passer l'une après l'autre les commandes simultanées d'un même client.
   - L'import historique n'est pas concerné.
   - Le service traduit le refus en `409 PURCHASE_LIMIT_EXCEEDED`.
   - Administration par le staff : `/api/orders/purchase-limits` et la page « Codes promo ».

## Alternatives écartées

- **Compteur Redis décrémenté comme référence** (`DECR` avant réservation). Il est rapide, mais il diverge de PostgreSQL à chaque panne, timeout ou compensation, et il faudrait une réconciliation. Ici Redis ne fait qu'accélérer les refus et ne décide jamais d'une vente.
- **Garder le verrou d'entrepôt et augmenter les connexions.** Le goulot vient du verrou, pas de la capacité : le débit restait plat de 1 à 50 clients.
- **Limite d'achat seulement dans le service.** Deux commandes simultanées du même client passeraient entre la lecture et l'écriture.

## Conséquences et mesures

Détail : `docs/evidence/etape4-stock/`.

- Même chemin SQL que le service, 50 clients sur un même entrepôt : **28 → 249 commandes/s**, p95 **2 438 → 342 ms**, et 0 client en attente de verrou au lieu de 48. 500 acheteurs pour 10 unités : **exactement 10** avant comme après, stock final 0.
- Via l'API réelle, 500 commandes pour 10 unités : **10 payées** dans les deux cas. Avec la pré-vérification, 30 commandes créées au lieu de 461, 110 événements outbox au lieu de 954, et 83 s au lieu de 150 s.
- **Goulots révélés pour l'étape 6.** Sous 50 commandes simultanées, la plateforme renvoie `AUTH_UNAVAILABLE`, car chaque requête fait valider son jeton par le service auth. Elle renvoie aussi `DATABASE_UNAVAILABLE`, car les connexions PostgreSQL sont limitées à 100. Le débit à travers la passerelle reste de quelques requêtes par seconde, avec un p50 de plusieurs secondes : cache des validations de jetons, PgBouncer et répliques sont à traiter à l'étape 6.
- Le test `test_last_unit_is_not_oversold` de la phase 4 accepte désormais les deux issues correctes pour le perdant : un refus immédiat `OUT_OF_STOCK`, ou une commande compensée.
