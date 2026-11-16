# Étape 7 : preuves, tableaux de bord et alertes logistiques

Décision : [ADR 0016](../../ADR/0016-tableaux-de-bord-logistiques.md).

## 1. Requêtes au volume

`python scripts/benchmark-logistics-indicators.py`, sur `market_volume` (279 378 colis). La mesure « sans la 020 » supprime les trois index dans une transaction annulée, sur la même base et dans la même exécution. Données et plans complets : [`indicator-queries.json`](indicator-queries.json).

| Requête (SQL même du service) | Sans la 020 | Avec la 020 | Plan avec la 020 |
|---|---|---|---|
| Indicateurs, une journée (28/11/2025) | 54,5 ms | **4,6 ms** | `Index Only Scan` × 3 |
| Indicateurs, mois du Black Friday | 90,5 ms | **67,8 ms** | `Index Only Scan` × 3 (25 528 colis expédiés, 19 952 livrés) |
| Indicateurs, année | 660 ms | 602 ms | `Index Only Scan`, puis calcul des percentiles |
| Alertes (100 plus récentes) | 4,4 ms | 2,5 ms | index partiel des colis en cours (migration 019) |
| Comptage des alertes | 1,9 ms | 0,8 ms | idem |

Pour référence, la première version de la requête d'indicateurs, avec une sous-requête corrélée par entrepôt, prenait **3 116 ms** pour le mois du Black Friday, sur la base applicative.

## 2. Ce que montrent les données

Valeurs lues via `GET /api/inventory/logistics/overview`, entrepôts réels, sur la base applicative chargée avec le volume :

| Période | Expédiés | Paiement → expédition, médiane / 90ᵉ centile | Livrés | À l'heure | 2ᵉ tentative | Retournés |
|---|---|---|---|---|---|---|
| Novembre 2025 (Black Friday) | 25 528 | **24,1 h / 52,1 h** | 19 952 | **92,0 %** | 4,1 % | 108 |
| Mars 2026 (période normale) | 20 653 | 18,3 h / 63,2 h | 20 521 | **95,9 %** | 2,7 % | 96 |

Novembre 2025, par entrepôt :

| Entrepôt | Expédiés | Médiane paiement → expédition | Livrés | À l'heure | Retournés |
|---|---|---|---|---|---|
| Lille Lesquin | 6 219 | 23,8 h | 4 914 | 91,7 % | 26 |
| Lyon Saint-Exupery | 6 358 | 23,7 h | 4 995 | 91,8 % | 22 |
| Bordeaux Merignac | 6 600 | 24,2 h | 5 112 | 92,3 % | 32 |
| Strasbourg Entzheim | 6 351 | 24,9 h | 4 931 | 91,9 % | 28 |

Le pic du Black Friday se voit : préparation plus lente (24 h de médiane, contre 18 h en mars), plus de retards (8 % contre 4 %) et plus de secondes tentatives. Ces écarts correspondent aux paramètres du générateur de l'étape 5 ; les indicateurs les retrouvent à partir des seules dates des colis.

Alertes en cours, entrepôts réels : **776 commandes payées non expédiées** et **1 391 livraisons en retard**. Ce sont les colis du volume figés au 31/10/2026, que le transporteur simulé ne fait pas avancer, à dessein.

## 3. Interface

Captures produites par `ui/tests/logistics.spec.ts`, dans `.local/screenshots/logistics/` (non versionnées) :
- **page staff « Logistique », 1440 px** : indicateurs, tableau par entrepôt, alertes, colis en cours ; ouverture du détail d'un colis en alerte avec sa frise ;
- **suivi côté client, 390 px** : frise complète d'un colis livré (7 étapes, lieux, numéro de suivi, « Livré le … »).

Les deux pages passent les contrôles axe (WCAG 2.1 AA, aucune violation grave ou critique) et n'ont pas de défilement horizontal. L'interface d'administration existante fait au moins 1 280 px de large : comme les autres pages d'administration, la page staff n'est vérifiée qu'en version bureau.

## 4. Supervision

- `GET /metrics` du service de stock : `market_logistics_open_parcels{status}` et `market_logistics_alerts{kind="paid_not_shipped"|"late_delivery"}`, entrepôts `TEST` exclus.
- Prometheus collecte ces métriques. Les règles `PaidOrdersNotShipped` et `LateDeliveries` passent `pending`, puis se déclenchent après 5 min au-dessus de 0. **Les deux alertes sont arrivées actives dans l'Alertmanager** (`GET /api/v2/alerts`, état `active`).
- Grafana : le tableau de bord « Logistique » est provisionné dans le dossier « Market Hardware ».

## 5. Tests

| Suite | Contenu |
|---|---|
| `services/stock-service/tests/test_logistics.py` | période par défaut ; période vide, inversée ou trop longue refusée (`422 INVALID_PERIOD`) ; taux calculés sur les colis livrés ; aucun taux inventé sur une période vide |
| `tests/integration/test_logistics_api.py::test_staff_dashboard_shows_indicators_and_a_late_parcel` | **client refusé** (`403`) sur les indicateurs et les alertes ; période invalide ; indicateurs historiques cohérents (somme par entrepôt = total) ; un colis dont la promesse est dépassée apparaît en `LATE_DELIVERY` |
| `ui/src/features/logistics/logistics.test.tsx` | frise limitée aux étapes enregistrées ; retard signalé, jamais pour un colis livré ; aucune date inventée avant la remise au transporteur ; seule l'étape suivante légale proposée |
| `ui/tests/logistics.spec.ts` (Playwright) | page staff et suivi client sur la plateforme réelle, accessibilité, captures |

## 6. Campagne de non-régression

- Tests d'intégration des étapes 2 à 7 : **87 réussis**, 3 ignorés (courses réservées aux bases isolées).
- `scripts/test-commerce.ps1` : **phases 2 et 3, 415 réussis** ; phase 4, 45 réussis et **1 échec, instable et sans lien avec l'étape 7** : `test_cancel_ambiguous_captured_payment_reconciles_before_refund`.
  - Ce test doit annuler la commande dans la fenêtre d'environ 2 s qui sépare la réponse de commande et la reprise du paiement ambigu par le worker Saga.
  - Sur la machine chargée, la fenêtre est parfois manquée (`409 CANCELLATION_NOT_ALLOWED`).
  - Relancé seul trois fois : 2 réussites sur 3.
  - L'étape 7 ne touche ni aux commandes ni à la Saga. La piste est de le rendre déterministe, par exemple avec une pause injectée avant la reprise comme le fait déjà `pause_after_reserve`. C'est à décider par le propriétaire du test.
- CI : ruff, `tests/unit` et `services` (366), contrats, secrets et compose sont au vert ; côté interface, lint, typecheck et 41 tests ; Playwright `logistics.spec.ts` réussit (2 tests).
