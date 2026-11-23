# ADR 0024 : points uniques de défaillance

Statut : **mesurée** (étape 17). Corrections locales faites ; recommandations d'architecture **à valider avec Youb**.

## Contexte

Le cours « Architecture des plateformes data distribuées » demande d'identifier les **points uniques de défaillance** : les composants dont la panne arrête le service. Il demande aussi de distinguer ce qui doit être redondé de ce qui peut se dégrader proprement.

Le Black Friday tombe le 27/11/2026. L'étape 16 venait de montrer qu'un défaut invisible pouvait tout effacer (le journal Kafka hors du volume). Il fallait savoir, mesures à l'appui, ce qui casse quand chaque composant tombe.

## Décision

1. **Inventaire statique vérifié dans la CI** (`scripts/check-spof.py`) à partir de la configuration Compose résolue. Deux règles bloquantes :
   - une image avec état dont le dossier de données n'est sur aucun volume ;
   - un service permanent sans politique de redémarrage.

   L'outil produit aussi la matrice des dépendances déclarées.
2. **Pannes provoquées et mesurées** (`scripts/spof-drill.py`) : un composant à la fois, 60 s, avec une sonde qui joue les parcours réels et vérifie qu'aucune commande ni aucun événement n'est perdu.
3. **Corriger ce qui est petit et mesurable**, et **recommander** le reste.

## Résultats ([preuves](../evidence/etape17-spof/README.md))

- **39 services, tous en une seule instance.**
- **Bloquants pour l'achat** : la passerelle Traefik (tout tombe), le catalogue GraphQL et Inventory (le panier et la commande tombent).
- **Dégradation partielle** : MongoDB (catalogue servi seulement depuis le cache, à 13–25 %, mais commandes à 92 %) et Neo4j (seules les compatibilités tombent).
- **Sans effet pour l'acheteur** : Redis, Payments, Kafka, l'outbox, MinIO, UnoPim et l'analytique. L'outbox transactionnelle et la saga de paiement absorbent les pannes : **aucune des 226 commandes de la sonde n'a été perdue ni bloquée**.
- Reprise après redémarrage : de 0,9 à 17 s selon le composant.

**Défaut révélé et corrigé** : l'API analytique était tuée en boucle par manque de mémoire depuis le 19/11.
- Cause : elle rechargeait un document de 60 Mo à chaque requête, contrôle de santé compris.
- Correction : document chargé une fois par publication, rapports calculés une fois par période, limite à 1 Go d'après la mesure.
- Effet : de 0 sur 390 requêtes réussies à 835 sur 835, avec 20 clients simultanés.

**Corrections locales** : contrôles de santé de Redis et MinIO ; règles bloquantes dans la CI.

## Recommandations, à valider avec Youb

| Composant | Risque mesuré | Recommandation |
|---|---|---|
| Traefik | panne totale | En production, deux instances derrière une adresse virtuelle (keepalived) ou un équilibreur de l'hébergeur. En local, un seul port hôte : redémarrage automatique (1,5 s de reprise mesurée). |
| catalog-graphql, inventory | achat impossible | Sans état : plusieurs répliques. Traefik les lit aujourd'hui en fournisseur de fichiers avec une seule adresse ; il faut lister plusieurs serveurs ou passer au fournisseur Docker. |
| MongoDB | catalogue réduit au cache | Servir le cache Redis même expiré quand MongoDB ne répond pas (*stale-if-error*). En production, un *replica set* à 3 membres. |
| PostgreSQL (non testé) | tout le commerce en dépend (rayon d'impact : 15 services) | Réplique en *streaming* avec bascule automatique (Patroni ou équivalent), en plus des sauvegardes existantes (`backup-platform.py`). La panne réelle reste à mesurer, avec l'accord du propriétaire. |
| Auth (non testé) | chaque route authentifiée vérifie la session en direct auprès d'Auth | Mesurer cette panne. Accepter brièvement un jeton encore valide si Auth est injoignable, à arbitrer côté sécurité. |
| `env()` de `market_analytics` | relit `.env` sur le disque à chaque appel | Charger la configuration une fois par processus : chaque requête l'appelle plusieurs fois. |
| Document de publication (60 Mo) | mémoire de l'API et du batch | Servir les grandes tables (`product_performance`, `customer_activity`) depuis des tables SQL indexées plutôt que dans un seul document JSON. C'est un changement de contrat (`analytics.release`, ADR 0022). |

## Conséquences

- Un nouveau service avec état sans volume, ou un service sans redémarrage, fait échouer la CI.
- **Impacts pour le propriétaire du dépôt** :
  - `market_analytics/serving.py` : cache du document et des rapports, nouveau `health()` ;
  - `analytics_service` : contrôle de santé, `revenue` et `today` ;
  - `docker-compose.yml` : limite de l'API analytique (`ANALYTICS_API_MEM_LIMIT`, 1 Go), contrôles de santé de Redis et MinIO ;
  - nouvelle étape de CI `check-spof.py`.
