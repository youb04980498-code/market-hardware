# ADR 0011 : optimisation des triggers métier PostgreSQL

Statut : implémenté (migration `015_targeted_trigger_checks.sql`), mesuré sur la base isolée `market_volume_<label>`. À valider par le propriétaire du dépôt, car la migration remplace des fonctions définies dans 002, 005 et 008.

## Contexte

Les règles métier critiques sont garanties en base par des triggers (migrations 002 à 008) : cohérence facture ↔ paiement, capacité des entrepôts, solde des réservations, total de commande, audit et outbox transactionnelle. Elles sont correctes, mais certaines ont été écrites sans tenir compte du volume :

- `payments.check_invoice` relit **toute** la jointure factures × paiements à chaque facture insérée ou modifiée, et à chaque paiement modifié. Le coût d'un lot croît avec le nombre de factures déjà présentes (coût quadratique) : charger l'historique d'un an prendrait plusieurs heures.
- `inventory.guard_capacity` s'exécute à **chaque** mise à jour de `inventory.stock`, y compris pour une simple réservation. Il verrouille la ligne de l'entrepôt (`FOR UPDATE`) jusqu'à la fin de la transaction et additionne tout son stock. Toutes les commandes d'un même entrepôt passent ainsi l'une après l'autre : c'est le goulot d'étranglement du scénario Black Friday.
- `inventory.check_reserved` recalcule le solde des réservations même quand `reserved_quantity` ne change pas.
- `monitoring.audit_change` et `monitoring.emit_event` convertissent la ligne en JSON plusieurs fois, et `emit_event` est appelé pour des mises à jour sans changement de statut (il ressort immédiatement).

Mesures, script et rapport : `scripts/benchmark-triggers.py`, `docs/evidence/etape2-triggers/`.

## Décision

Garder **les mêmes règles, les mêmes messages et les mêmes codes d'erreur**, mais ne les évaluer que pour les lignes réellement modifiées, et seulement quand la modification peut violer la règle. Une nouvelle migration additive (015) remplace fonctions et triggers ; les migrations 001 à 014, vérifiées par checksum, ne sont pas modifiées.

1. **Facture ↔ paiement.** Le contrôle différé relit, au moment du commit, la facture touchée (par `invoice_id`) ou les factures du paiement touché (index unique sur `payment_id`). Côté paiements, le trigger ne se déclenche que si `payment_id`, `order_id`, `amount_cents` ou `status` changent (clause `WHEN`). Une ligne non touchée ne peut pas devenir invalide : ces deux tables sont les seules à écrire dans la relation.
2. **Capacité d'entrepôt.** Le contrôle et le verrou ne s'exécutent plus qu'à l'insertion, lors d'une **augmentation** de `quantity` (réassort) ou lors d'un changement d'entrepôt. Réserver, libérer ou expédier ne peut jamais augmenter la charge d'un entrepôt. Un petit trigger séparé (`touch_stock`) conserve la mise à jour de `updated_at`, que faisait `guard_capacity`.
3. **Solde des réservations.** Côté stock, le contrôle n'est déclenché que si `reserved_quantity` (ou l'identité de la ligne) change. Un index partiel `reservations_active_stock_idx (product_id, warehouse_id) INCLUDE (quantity) WHERE status = 'ACTIVE'` permet de calculer la somme par un parcours d'index seul.
4. **Audit et outbox.** La ligne n'est convertie en JSON qu'une seule fois. Les triggers d'outbox sont scindés en insertion et changement de statut (`AFTER UPDATE OF status … WHEN (OLD.status IS DISTINCT FROM NEW.status)`) : les événements produits sont identiques.
5. **Total de commande** (`orders.check_order_total`) : inchangé à cette étape. La mesure montre qu'il représente environ 40 à 48 s sur 130 à 139 s de chargement de l'historique : 568 212 appels (un par commande et un par ligne) à environ 0,08 ms. Ce coût est **linéaire** (1,8 ligne par commande en moyenne) et ne crée aucune contention entre transactions. Dédoublonner le contrôle par commande est possible, mais demande de modifier la vérification du total, qui sera de toute façon revue à l'étape 3 (codes promo : total = lignes − remise + frais de port). La décision est donc reportée à cette étape.

## Alternatives écartées

- **Compteur `used_units` sur `inventory.warehouses`**, maintenu par delta. Il supprimerait aussi la somme lors des réassorts, mais ajoute une colonne et un point de contention : chaque réassort mettrait à jour la même ligne. Les réassorts sont rares ; ce n'est pas justifié par les mesures.
- **Triggers au niveau instruction avec tables de transition** (`REFERENCING NEW TABLE`). Les triggers de contrainte différés ne peuvent pas être de niveau instruction en PostgreSQL 16. Or le caractère différé fait partie du contrat existant (002) : une transaction peut écrire la facture avant de passer le paiement à `SUCCEEDED`, et seul l'état au commit compte (couvert par un test).
- **Désactiver les triggers pendant les imports.** C'est rapide, mais les données historiques ne seraient plus vérifiées par les mêmes règles que les données en production.

## Conséquences

- Même comportement fonctionnel. `tests/integration/test_trigger_rules.py` (11 tests négatifs et leurs cas positifs) passe **à l'identique** sur le schéma d'avant (migrations jusqu'à 014) et sur le schéma d'après : `TRIGGER_TEST_DATABASE=<base> pytest tests/integration/test_trigger_rules.py`.
- Nuance : avant, une facture invalide **n'importe où** dans la base faisait échouer toute transaction écrivant une facture. Désormais, seules les lignes touchées sont contrôlées : c'est le comportement normal d'une contrainte. Une incohérence préexistante ne peut pas apparaître par une autre voie, puisque toutes les écritures passent par ces triggers.
- Le verrou d'entrepôt reste pris lors des réassorts et des baisses de capacité, ce qui garantit toujours qu'aucun dépassement n'est possible en concurrence. Une baisse de stock concurrente rend la somme lue plus prudente, jamais plus permissive.
- Les noms de triggers `stock_capacity`, `stock_reserved` et `*_outbox` sont conservés pour les insertions ; de nouveaux noms (`*_growth`, `*_change`, `*_status`, `stock_touch`) portent les nouvelles conditions. Aucun code applicatif ne dépend de ces noms.
## Résultats mesurés

PostgreSQL 16.16 sous Docker Desktop (Windows), jeu `market-hardware-volume-v1`. Chaque variante est chargée dans une base neuve. Détail : `docs/evidence/etape2-triggers/report.md`, données brutes `before.json` et `after.json`.

| Mesure | Avant (migrations ≤ 014) | Après (015) |
|---|---|---|
| Factures chargées | 56 760 en 2 094 s (budget épuisé après 3 mois) | **189 588 (année complète) en 26 s** |
| Débit de chargement des factures | 27 /s, en baisse continue (92 → 56 → 12 /s) | **7 236 /s**, constant (environ 2 s par mois) |
| Même mois, janvier 2026 (19 018 factures) | 1 557 s | **1,7 s** |
| Réservations, 10 clients, même entrepôt | 83 /s, p95 145 ms | **238 /s, p95 73 ms** |
| Réservations, 50 clients, même entrepôt | 81 /s, p95 1 025 ms, 48 clients sur 50 en attente de verrou | **389 /s, p95 234 ms, 0,08 en moyenne** |
| Temps cumulé dans `guard_capacity` (50 clients, 20 s) | 999 s (attente du verrou d'entrepôt) | 0 (plus appelé lors des réservations) |
| Commandes, lignes et paiements (771 022 lignes) | 139 s | 131 s (non ciblé, écart dans le bruit) |

Avant, ajouter des clients n'augmentait plus le débit au-delà d'environ 80 réservations par seconde et par entrepôt. Après, le débit progresse avec le nombre de clients : la limite devient la machine (processeur, journal WAL), et non plus un verrou. Sous 50 clients, le temps par appel des autres triggers augmente (audit, outbox, solde des réservations), car ils s'exécutent maintenant réellement en parallèle et se partagent le processeur. C'est le point de départ de l'étape 6 (tenue de charge).
