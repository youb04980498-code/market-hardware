# Étape 8 : preuves, flux de clics et paniers abandonnés

Décision : [ADR 0017](../../ADR/0017-clics-et-paniers-abandonnes.md).

## 1. Chaîne de bout en bout

Boutique ou générateur → `POST /api/analytics/events` → Kafka `market.clickstream.v1` → `clickstream-worker` (Spark Structured Streaming) → zone raw Delta et base analytique → API staff → page Analytics et alertes.

`tests/integration/test_clickstream.py` (2 tests, environ 4 min) passe par la vraie passerelle avec le compte client de développement. Il envoie une session : une fiche vue, 2 × 600 € ajoutés, 1 × 50 € ajouté puis retiré, puis une commande commencée sans être passée. Le test vérifie :
- que la session est fermée par Spark et enregistrée comme **abandonnée**, avec une valeur de 1 200 €, la commande commencée et l'identifiant du client tiré du jeton ;
- que le panier abandonné contient **exactement** la ligne restante (la ligne retirée en est exclue) ;
- que l'alerte `CART_ABANDONED` est active et visible dans `GET /api/analytics/alerts`, et que le panier figure dans `GET /api/analytics/clickstream` ;
- **les refus** : un événement avec un champ personnel (`email`) est refusé (`422`) ; un client n'a pas accès à l'entonnoir staff (`403`).

## 2. Débit de réception

`scripts/benchmark-clickstream.py`, exécuté depuis le réseau Docker, à travers Traefik. Lots continus pendant 30 s. Données : [`ingestion.json`](ingestion.json).

| Clients | Taille des lots | Événements acceptés/s | p50 | p95 | Perdus |
|---|---|---|---|---|---|
| 1 | 20 | **966** | 12 ms | 58 ms | 0 |
| 8 | 20 | 544 | 280 ms | 595 ms | 0 |
| 16 | 50 | 865 | 869 ms | 1 610 ms | 0 |

Le service analytique est limité à 0,5 cœur (`cpus: 0.5` dans compose) : c'est ce plafond qui apparaît au-delà d'un client. Au pic du scénario Black Friday, environ 27 pages vues par seconde donnent quelques dizaines d'événements/s, soit une marge d'environ 30 fois.

## 3. Détection et flux réel

Mesures dans la base analytique, après environ 25 minutes de générateur à 1 session/s, en configuration de démonstration (`CLICKSTREAM_SESSION_GAP=2 minutes`, `CLICKSTREAM_WATERMARK=1 minute`) :

| Mesure | Valeur |
|---|---|
| Sessions closes | 1 128 |
| Avec un panier | 390, dont **290 abandonnés** (74 %) et 100 commandes |
| Délai entre la dernière action et l'enregistrement | **213 s (médiane), 222 s (95ᵉ centile)** = 120 s d'inactivité + 60 s de tolérance + lot de 20 s |
| Alertes | `CART_ABANDONED` pour les paniers de plus de 500 € ; un `CART_ABANDONMENT_SPIKE` au démarrage |
| Zone raw `raw/clickstream` | Delta, partitionnée par jour : 225 fichiers, 6,2 Mo |
| Mémoire du worker Spark | environ 1 Go (limite 1,4 Go) |

**Le pic d'abandon du démarrage.** Les sessions qui finissent par une commande durent plus longtemps : dans les premières minutes, elles ne sont pas encore closes, et le taux mesuré est donc surestimé. L'alerte fonctionne ; sa fenêtre de 5 minutes et son minimum de 20 paniers sont réglables.

## 4. Historique (volume)

`data/volume/clickstream_model.py` génère `analytics/clickstream_daily.csv` : 365 jours, cohérents avec les commandes générées. Le chargement dans la base analytique (`volume.py load --target main`) prend 0,1 s, et `verify` est `[OK]` : 365 jours et 484 701 paniers abandonnés.

| Mesure sur l'année | Valeur |
|---|---|
| Sessions | 8 007 388 |
| Paniers | 684 701 |
| Paniers abandonnés | 484 701 (**70,8 %**) |
| Conversion | 2,5 % |

`tests/unit/test_volume_dataset.py::test_daily_shopping_funnel_matches_the_orders` vérifie que chaque jour a exactement les commandes générées et respecte les contraintes de la table : commandes ≤ commandes commencées ≤ paniers ≤ sessions, et abandons = paniers − commandes.

## 5. Interface

- `ui/tests/clickstream.spec.ts` (Playwright) :
  - la fiche produit et l'ajout au panier envoient `product_view` et `cart_add` dans la même session, sans champ personnel, avec une réponse `202` ;
  - la page Analytics affiche le panneau « Parcours d'achat et paniers abandonnés » (31 jours, ligne « Direct » du jour, derniers paniers), sans violation d'accessibilité grave.
- `ui/src/shared/clickstream.test.ts` :
  - session renouvelée après 30 min d'inactivité ;
  - quantités déplacées et prix affiché dans les événements du panier ;
  - lot envoyé, et jamais d'erreur quand le réseau tombe.

## 6. Tests

| Suite | Contenu |
|---|---|
| `services/analytics-service/tests/test_clickstream.py` (14 cas) | messages conformes au contrat ; identifiant client tiré du seul jeton ; **refus** d'un champ personnel, d'une ligne de panier sans prix, d'un type inconnu, d'un lot vide ou de plus de 50, d'une date trop éloignée ; panne de Kafka sans erreur pour la boutique |
| `tests/unit/test_clickstream_sessions.py` (7) | panier net ; abandon et valeur ; commande passée ; ajout après une commande ; navigation seule ou panier vidé ; événements désordonnés ; taux d'abandon |
| `tests/integration/test_clickstream.py` (2) | bout en bout, refus, accès staff uniquement |

## 7. Tests de navigateur existants de la boutique (`ui/tests/market.spec.ts`)

Lancés à cette étape : 9 réussis et 6 échecs. Aucun ne vient de l'étape 8.
- **Menu d'administration** : le test attendait 6 entrées ; il y en a 8 depuis « Codes promo » (étape 3) et « Logistique » (étape 7). Ce compte a été corrigé.
- **Catalogue** : 2 tests attendent les 42 produits de démonstration seuls ; il y en a 1 916 avec le volume de l'étape 1.
- **Mode test** : 3 tests de commande demandent `COMMERCE_TESTING=1` (`/api/orders/testing/plans` répond `404` en mode normal).
- **Accessibilité** : 1 test signale le lien « AI PC Builder » du menu de Youb (nom accessible différent du texte affiché, violation antérieure à l'étape 8).
