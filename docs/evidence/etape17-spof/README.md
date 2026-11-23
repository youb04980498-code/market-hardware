# Étape 17 : points uniques de défaillance (SPOF)

Décision : [ADR 0024](../../ADR/0024-points-uniques-de-defaillance.md). Mesures du 23/11/2026 sur la plateforme complète, avec le jeu de volume.

## 1. Inventaire statique

[`inventaire.md`](inventaire.md), généré par `python scripts/check-spof.py --write docs/evidence/etape17-spof/inventaire.md` depuis la configuration Compose résolue (39 services, UnoPim compris).

- **Les 39 services n'ont qu'une seule instance** : chacun est, par construction, un point unique de défaillance. La question utile est donc ce que sa panne casse réellement, d'où les pannes provoquées plus bas.
- Rayon d'impact déclaré : PostgreSQL (15 services), MongoDB (13), puis Auth, le catalogue, Inventory, Orders, Payments et Neo4j (12 chacun).
- **Règles bloquantes, dans la CI** (`check-spof.py --env-file .env.example`) :
  - `STATE_OUTSIDE_VOLUME` : le dossier de données d'une image avec état n'est couvert par aucun volume. C'est le défaut Kafka de l'étape 16, que la règle aurait détecté ;
  - `NO_RESTART_POLICY` : un service permanent n'est pas redémarré après un crash.

  Résultat : 0 écart.
- **Contrôles de santé ajoutés** à Redis (`redis-cli ping`) et MinIO (`/minio/health/live`), qui ont des dépendants et n'en avaient pas. Il en reste 12 sans contrôle, tous de supervision ou annexes : exporteurs, Grafana, Prometheus, mailpit, files UnoPim.

## 2. Pannes provoquées

`python scripts/spof-drill.py` arrête un composant à la fois, 60 s (`docker compose stop`, puis `start` ; jamais de suppression ni de volume touché).

- **La sonde** passe par la vraie passerelle, avec de vrais comptes. Chaque seconde, elle envoie une requête de chaque parcours ; elle passe aussi une commande toutes les 5 s dans un entrepôt TEST créé pour l'occasion.
- **Après chaque panne**, elle relit le statut de chaque commande passée et compte les événements restés dans les outbox.
- **PostgreSQL et Auth n'ont pas été arrêtés** : la base de l'application, par choix, et Auth, qui n'était pas dans la liste.

Taux de succès **pendant les 60 s de panne** (avant la panne : 100 % partout) :

| Composant arrêté | Boutique | Catalogue | Fiche | Compatibilités | Stock | Panier | Analytique | Commande | Reprise après redémarrage |
|---|---|---|---|---|---|---|---|---|---|
| **traefik** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | 1,5 s |
| **catalog-graphql** | 100 | **0** | **0** | **0** | 100 | **0** | 100 | **0** | 2,9 s |
| **inventory** | 100 | 100 | 100 | 100 | **0** | **0** | 100 | **0** | 15,2 s |
| **mongo** | 100 | 25 | 13 | 25 | 100 | 87 | 100 | 92 | 0,9 s |
| **neo4j** | 100 | 100 | 100 | 12 | 100 | 100 | 100 | 100 | 17,1 s |
| analytics (API) | 100 | 100 | 100 | 100 | 100 | 100 | **0** | 100 | 9,2 s |
| redis | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 0,9 s |
| payments | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 0,9 s |
| outbox-publisher | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 0,9 s |
| kafka | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 0,9 s |
| minio | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 0,9 s |
| unopim | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 0,9 s |
| analytics-worker | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 100 | 0,9 s |

« Reprise » : temps entre le redémarrage du composant et le moment où tous les parcours redeviennent sûrs, sans échec pendant 15 s.

**Pertes : aucune.**
- Les 226 commandes passées par la sonde, dont celles passées pendant les pannes de payments, de Kafka et de l'outbox, sont toutes allées au bout : 192 `DELIVERED`, 24 `SHIPPED`, 10 `PAID`, aucune bloquée.
- Aucun événement n'est resté dans les outbox : 0 à 9 événements en transit à chaque relevé, publiés ensuite.

**Lecture métier pour le Black Friday** :
- **Bloquants pour l'achat** : la passerelle, le catalogue GraphQL (la commande relit les prix publiés) et Inventory (réservation du stock).
- **Dégradation partielle** :
  - sans MongoDB, le catalogue ne sert plus que ce que le cache Redis contient (13 à 25 %), mais le panier et la commande restent à 87 et 92 % ;
  - sans Neo4j, seules les compatibilités tombent.
- **Sans effet pour l'acheteur** : Redis, Payments (paiement repris après coup), Kafka et l'outbox (événements gardés en base, puis publiés), MinIO, UnoPim, l'analytique et ses workers.

[`drill-run1.json`](drill-run1.json) : les 6 premiers composants. Les 7 suivants y ont échoué en 401 parce que le jeton de la sonde avait expiré au bout d'une vingtaine de minutes : c'est un défaut de la sonde, pas de la plateforme. La sonde ouvre maintenant une session par composant, et ces 7 composants ont été relancés : [`drill-run2.json`](drill-run2.json).

## 3. Défaut révélé et corrigé : l'API analytique tuée en boucle

La mesure de référence de la première panne a montré **l'analytique à 0 %** avant toute panne. Diagnostic :
- le document de publication est passé de 2,3 Mo à 60 Mo le 19/11, au premier recalcul réussi au volume complet (étape 12) ;
- l'API le rechargeait **à chaque requête**, y compris pour son contrôle de santé toutes les 15 s. Un chargement monte à environ 400 Mo pour une limite de 384 Mo : le conteneur était tué en boucle par le noyau (événement `oom`) ;
- de plus, chaque rapport recalculait en Python environ 380 000 lignes (3 à 6 s), et `operations/today` relisait le fichier `.env` sur le disque pour chacune des 3 961 lignes de stock.

Corrections (`market_analytics/serving.py`, `analytics_service`) :
1. le document est chargé **une fois par publication**, protégé par un verrou et partagé en lecture seule ;
2. le contrôle de santé lit seulement le pointeur de publication ;
3. chaque rapport par période est calculé **une fois par publication**, dans un cache de 32 périodes au plus, vidé à chaque nouvelle publication ;
4. `revenue` travaille sur des copies, et `today` lit le seuil une seule fois ;
5. la limite mémoire passe de 384 Mo à 1 Go, d'après le pic mesuré.

`python scripts/benchmark-analytics-api.py --label <x>` : 20 clients du personnel simultanés pendant 60 s sur 8 routes.

| | Avant (384 Mo, [`analytics-api-before.json`](analytics-api-before.json)) | Après, à froid, juste après un redémarrage ([`after-cold`](analytics-api-after-cold.json)) | Après, à chaud ([`after-warm`](analytics-api-after-warm.json)) |
|---|---|---|---|
| Requêtes réussies | **0 sur 390** (toutes en 502) | **816 sur 816** | **835 sur 835** |
| Redémarrages pendant la mesure | **4 en 60 s** | 0 | 0 |
| Pic mémoire du conteneur | collé à la limite de 384 Mo | 760 Mo | 766 Mo (limite : 1 Go) |
| Latence médiane par route | — | — | 0,8 à 1,4 s avec 20 clients simultanés ; 20 à 250 ms pour une requête seule |

Tests (`services/analytics-service/tests/test_release_cache.py`, 8 tests) :
- un seul chargement par publication, même avec 8 requêtes simultanées ;
- le contrôle de santé ne charge jamais le document ;
- un rapport par période n'est calculé qu'une fois, et le cache est borné et vidé à chaque nouvelle publication ;
- le seuil de stock est lu une seule fois par requête ;
- **aucun rapport ne modifie le document partagé**. Ce test échoue sur l'ancien code de `revenue`, qui ajoutait un champ aux lignes.

## Tests de la vérification statique

`tests/unit/test_check_spof.py` (8 tests), dont :
- **le journal Kafka laissé dans la couche du conteneur est refusé** : c'est le défaut de l'étape 16 ;
- une base sans volume est refusée, même avec une image épinglée par empreinte ;
- un dossier de données déplacé par option (`--storage.path`) est suivi ;
- un service permanent sans politique de redémarrage est refusé, alors que les tâches ponctuelles sont exemptées ;
- seules les vraies adresses réseau comptent comme dépendances : `REDIS_HOST=redis` oui, `CACHE_DRIVER=redis` non.
