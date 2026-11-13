# ADR 0012 : codes promo

Statut : implémenté (migration `016_promo_codes.sql`, service Orders, interface, analytique, volume). À valider par le propriétaire du dépôt : la formule du total de commande change, l'API Orders gagne des routes, et le modèle analytique répartit désormais les remises.

## Contexte

Le Black Friday repose sur des codes promo : pourcentage ou montant fixe, période de validité, panier minimum, produits ou catégories ciblés, nombre total d'utilisations limité, une utilisation par client, et pas de cumul de codes. Les risques sont connus :
- un code limité à 1 000 utilisations ne doit jamais être utilisé 1 001 fois, même avec des milliers de paniers simultanés ;
- une remise ne doit jamais venir du client ;
- une commande qui échoue ou qui est remboursée doit rendre son utilisation ;
- le chiffre d'affaires doit rester juste au centime.

Jusqu'ici, le total d'une commande était, par contrainte en base, égal à la somme de ses lignes. Il n'existe pas de frais de port.

## Décision

**Schéma `orders`, pas de nouveau schéma.** Trois tables :
- `promo_codes` : les conditions, figées à la création ;
- `promo_code_targets` : le ciblage par produit ou par catégorie ;
- `promo_redemptions` : une ligne par commande remisée, `ACTIVE` ou `RELEASED`.

La colonne `orders.discount_cents` est ajoutée.

**La base est la dernière ligne de défense** (triggers de la migration 016) :
- **Consommation atomique** : `UPDATE promo_codes SET used_count = used_count + 1 WHERE … AND used_count < max_uses`. La mise à jour verrouille la ligne du code, donc deux transactions ne peuvent pas prendre la dernière utilisation. La validité s'évalue à la date de création de la commande.
- **Une utilisation par client** : index unique partiel `(code_id, customer_id) WHERE status = 'ACTIVE' AND once_per_customer`. Une deuxième utilisation simultanée échoue sur l'unicité.
- **Pas de cumul** : `order_id` est unique dans `promo_redemptions`.
- **Total = lignes − remise.** `check_order_total` est remplacé, avec le même message. Un contrôle différé vérifie que la remise de la commande est celle de l'utilisation, que le panier atteint le minimum, et que la remise ne dépasse ni la valeur du code ni le panier.
- **Restitution** : quand une commande passe en `PAYMENT_FAILED`, `CANCELLED` ou `REFUNDED`, quel que soit le chemin (Saga, remboursement par le staff, réconciliation), son utilisation passe à `RELEASED` et le compteur est décrémenté, une seule fois. Une utilisation rendue ne peut pas être réactivée.
- **Garde-fous** : le compteur ne bouge que par les utilisations ; les conditions d'un code sont immuables ; la remise d'une commande confirmée est figée.

**Service Orders.** Le client n'envoie que le code. Le serveur calcule la remise à partir des prix publiés :
- les pourcentages sont arrondis au centime inférieur ;
- un montant fixe est plafonné au montant éligible ;
- le ciblage s'applique par produit ou par catégorie, la catégorie venant du catalogue publié.

Une vérification préalable, en lecture seule, renvoie une erreur précise (`PROMO_CODE_EXPIRED`, `PROMO_MINIMUM_NOT_REACHED`, …). Le refus éventuel de la base au commit, en cas de course, est traduit en `409 PROMO_CODE_EXHAUSTED` ou `PROMO_ALREADY_USED`. L'empreinte d'idempotence d'une commande sans code est inchangée. Routes ajoutées : `GET/POST /api/orders/promo-codes` et `POST /api/orders/promo-codes/{code}/deactivate` (staff), ainsi que le champ `promo_code` du panier et de la commande. Le contrat OpenAPI ne change que par ajouts.

**Analytique.** Le montant payé (lignes − remise) est réparti sur les lignes au prorata de leur valeur ; les remboursements sont ensuite répartis sur ce montant payé. La méthode est celle des différences de proportions cumulées entières, déjà utilisée pour les remboursements : aucun centime n'est perdu, et un remboursement ne dépasse jamais la part payée d'une ligne. Sans remise, le résultat est strictement identique à l'ancien. Une nouvelle table de résultats, `promo_performance`, donne par code les utilisations, les restitutions, la remise accordée et le chiffre d'affaires capturé.

**Historique.** Le générateur crée 5 codes déduits du calendrier commercial (BLACKFRIDAY2025, CYBERMONDAY2025, SOLDESHIVER2026, SOLDESETE2026, BIENVENUE10) et 11 424 utilisations, toutes conformes aux règles de la migration 016. Un générateur aléatoire dédié à chaque commande laisse inchangé tout le reste du jeu : statuts, dates, produits.

## Alternatives écartées

- **Livraison offerte.** Il n'y a pas encore de frais de port. Elle sera ajoutée avec la logistique (étape 5), en même temps que `shipping_cents` dans la formule du total.
- **Compteur dans Redis comme référence.** Il est rapide, mais il pourrait diverger de PostgreSQL en cas de panne. Redis pourra servir de pré-filtre à l'étape 4 ; la base reste la référence.
- **Vérifier la limite en comptant les utilisations** (`SELECT count(*)` puis `INSERT`). Ce n'est pas sûr sans verrou explicite, et c'est plus coûteux que la mise à jour conditionnelle.
- **Restitution codée uniquement dans la Saga.** Elle ne couvrirait pas les remboursements faits par le staff ni la réconciliation. Le trigger sur le statut de la commande couvre tous les chemins.

## Conséquences

- Preuves dans `docs/evidence/etape3-promo/` :
  - **5 000 commandes simultanées sur un code limité à 1 000 : exactement 1 000 acceptées, 4 000 refusées**, compteur = 1 000, aucune autre erreur (`scripts/benchmark-promo.py`) ;
  - `tests/integration/test_promo_rules.py` : un test négatif par règle ;
  - `services/orders-service/tests/test_promotions.py` : calcul de la remise côté serveur.
- **Point chaud** : toutes les commandes qui utilisent un même code se sérialisent sur sa ligne pendant leur transaction. Mesuré sur 50 connexions, pire cas où chaque tentative atteint la base : 277 commandes/s avec le code contre 665 sans, et un p95 de 641 ms contre 112 ms. Sur le chargement de l'historique, les deux nouveaux triggers représentent 9 % du temps passé dans les triggers. Le service limite cet effet : une fois le code épuisé, la vérification préalable refuse sans toucher à la ligne. Pour un code très populaire, l'étape 4 ou 6 pourra ajouter un pré-filtre (compteur Redis, réservation par lots).
- Le contrôle de `test_phase2` sur les totaux reste valable pour les données de démo (aucune remise). Les événements de commande contiennent désormais `discount_cents` ; l'enveloppe `market.commerce.v1` accepte un `payload` libre, donc ce changement est rétrocompatible.
