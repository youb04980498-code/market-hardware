# ADR 0016 : tableaux de bord et alertes logistiques

Statut : implémenté (migration `020_logistics_indicators.sql`, stock-service, interface staff et client, Prometheus, Grafana), mesuré.

**À valider par le propriétaire du dépôt** :
- les indicateurs logistiques sont calculés par le service de stock, et non par le pipeline Spark (voir le contexte) ;
- une page « Logistique » et une entrée de menu sont ajoutées à l'interface d'administration ;
- la frise de suivi remplace, dans le détail de commande côté client, la mention « Suivi transporteur : intégration ultérieure » ; elle est aussi ajoutée à l'inspecteur de commande du staff ;
- deux métriques métier sont ajoutées dans `market_common.telemetry`, ainsi que deux règles dans `observability/prometheus/rules.yml` et un tableau de bord Grafana ;
- la classe CSS `kpi-grid`, sans style, est remplacée par la classe existante `kpi-strip` dans la page « Codes promo » (étape 3).

## Contexte

L'étape 5 a créé les colis et leur suivi. Il manquait :
- au staff, une vue d'ensemble et des alertes ;
- au client, l'affichage du suivi.

Le plan initial prévoyait des indicateurs Spark, versés dans la table `operational_alerts` de l'analytique. Or ce pipeline relit l'instantané complet de la base à chaque cycle, et avec le volume chargé, un cycle ne se termine pas (limite déjà connue, notée dans `docs/volume-data.md`). Des alertes calculées là ne se déclencheraient jamais.

## Décision

1. **Indicateurs calculés par le propriétaire des colis**, en SQL sur le schéma `inventory`, accessibles au staff uniquement :
   - `GET /api/inventory/logistics/overview?start&end` porte sur une période `[start, end)` en jours UTC, de 30 jours par défaut et de 400 au plus. Il donne :
     - les colis en cours par statut ;
     - les deux alertes ;
     - par entrepôt et au total : colis expédiés, délai paiement → expédition (médiane et 90ᵉ centile), colis livrés, taux de livraison à l'heure, taux de seconde tentative et colis retournés.

     Une période vide donne des taux absents (`null`), jamais inventés.
   - `GET /api/inventory/logistics/alerts` liste les alertes, les plus récentes d'abord, avec leurs comptages.
   - Un colis est ouvert au moment où le paiement est capturé. Le délai paiement → expédition se lit donc sur le colis lui-même : `shipped_at - created_at`.
   - Une seule agrégation par mesure, groupée par entrepôt avec le total (`GROUPING SETS`). La première version naïve, avec des sous-requêtes corrélées par entrepôt, prenait 3,1 s pour le mois du Black Friday.
2. **Deux alertes**, conformément au plan :
   - **payée non expédiée** : colis encore à l'entrepôt (`PENDING`, `PICKING`, `PACKED`) plus de `LOGISTICS_ALERT_HOURS` après le paiement (24 h par défaut) ;
   - **livraison en retard** : colis en route au-delà de la promesse du transporteur.
3. **Entrepôts `TEST` exclus par défaut** (`include_test=true` pour les inclure), comme le fait déjà le résumé des entrepôts. Les tests et les tests de charge créent un entrepôt par exécution : la première capture d'écran comptait une centaine d'entrepôts.
4. **Index partiels couvrants** (migration 020) sur `shipped_at`, sur `delivered_at` (colis livrés) et sur `updated_at` (colis retournés). Les lectures d'indicateurs deviennent des parcours d'index seul.
5. **Supervision** :
   - métriques `market_logistics_open_parcels{status}` et `market_logistics_alerts{kind}`, calculées avec les métriques métier existantes du stock, entrepôts `TEST` exclus ;
   - règles `PaidOrdersNotShipped` et `LateDeliveries` (5 min au-dessus de 0) vers l'Alertmanager existant ;
   - tableau de bord Grafana « Logistique ».
6. **Interface** :
   - page staff « Logistique » : indicateurs, tableau par entrepôt, alertes, colis en cours par statut, détail d'un colis avec ses actions (préparer, passer à l'étape suivante) et sa frise ;
   - côté client, frise de suivi dans le détail de commande : uniquement les étapes enregistrées par la base, avec lieu, transporteur, numéro de suivi, et date promise ou de livraison. Aucune date n'est inventée avant la remise au transporteur.

## Alternatives écartées

- **Indicateurs Spark versés dans `operational_alerts`.** Ils seraient bloqués tant que le pipeline n'est pas incrémental. Les événements `shipment.*` arrivent déjà dans la zone brute du lakehouse et pourront servir aux analyses historiques une fois le pipeline revu.
- **Vue matérialisée rafraîchie périodiquement.** Avec les index partiels, la lecture directe suffit (moins de 5 ms pour une journée, 68 ms pour le mois du Black Friday au volume), sans données périmées.
- **Panneau « coût des triggers » dans Grafana.** Il demande de configurer l'exporteur PostgreSQL (`track_functions`, requêtes personnalisées). Il est reporté et sera à décider avec le propriétaire de l'observabilité.

## Conséquences et mesures

Détail : `docs/evidence/etape7-logistique/`.

- Au volume (`market_volume`, 279 378 colis), meilleur de 3 exécutions à cache chaud :

  | Requête | Sans la 020 | Avec la 020 |
  |---|---|---|
  | Indicateurs, une journée | 54,5 ms | 4,6 ms |
  | Indicateurs, mois du Black Friday | 90,5 ms | 67,8 ms |
  | Indicateurs, année | 660 ms | 602 ms |

  Sur les longues périodes, le temps restant est le calcul des percentiles sur des dizaines de milliers de colis, pas la lecture. Les alertes prennent 2,5 ms et leur comptage 0,8 ms.
- **Historique** : 776 colis payés non expédiés et 1 391 en retard. Ce sont les colis du volume figés au 31/10/2026, que le transporteur simulé ne fait pas avancer, à dessein. Ils démontrent les alertes sur des données réalistes.
- **Interface staff : bureau uniquement.** L'interface d'administration existante fait au moins 1 280 px de large ; la page Logistique est donc vérifiée en 1440 px, comme les autres pages d'administration. La page client est vérifiée en 390 px.
