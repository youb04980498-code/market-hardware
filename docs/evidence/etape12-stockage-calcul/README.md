# Étape 12 : découplage du stockage et du calcul

Décision : [ADR 0021](../../ADR/0021-decouplage-stockage-calcul.md). Mesures du 19/11/2026, Docker Desktop sous Windows, jeu de volume chargé (205 336 commandes, 373 872 lignes de commande, 207 177 paiements, 25 053 clients).

## Avant

- `analytics-worker` : 2,5 Go et 2 CPU réservés en permanence, streaming et recalcul complet toutes les 60 s dans le même conteneur.
- Au volume, le recalcul ne se terminait pas : manque de mémoire avec 1 Go de tas, puis blocage observé le 17/11 même avec 2 Go de tas et 4,5 Go de conteneur. Voir `matrice-conformite.md`, « Limites assumées ».
- Dernière publication analytique avant cette étape : le 13/11/2026.

## Après

[`decoupling-first-run.json`](decoupling-first-run.json) : `python scripts/benchmark-decoupling.py --label first-run`.

| Mesure | Valeur |
|---|---|
| Recalcul complet, du démarrage du conteneur à son arrêt | **236,6 s** (229 s de calcul) |
| Publication | `0f22fdba…`, à 15:53 UTC, réconciliation financière `PASS` |
| Pic mémoire du conteneur batch | 4 091 Mo, pour une limite de 4 Go |
| Pic mémoire Python dans le conteneur | 1 120 Mo |
| CPU moyen pendant le recalcul | 161 % (2 cœurs) |
| Conteneur batch après l'exécution | aucun : 0 Mo, 0 CPU |

Au même moment, les moteurs permanents occupaient :

| Moteur | Mémoire |
|---|---|
| `clickstream-worker` | 1 283 Mo |
| `minio` | 981 Mo |
| `analytics` (API) | 229 Mo |

`analytics-worker` était arrêté depuis le 17/11. En mode streaming seul, il occupe environ 2 Go pendant le rattrapage de Kafka (voir les limites dans l'ADR).

## Comptes et droits (12a)

`tests/integration/test_lakehouse_access.py`, contre MinIO réel, donne 8 tests réussis :
- chaque moteur écrit et nettoie ses propres tables ;
- aucun moteur ne peut écrire la table d'un autre : AccessDenied, y compris sur un préfixe voisin (`raw/kafka_events_shadow`) ;
- le compte SQL lit tout et n'écrit ni ne supprime rien.

## Un seul écrivain (12b)

`tests/integration/test_lakehouse_batch.py` :
- un second job batch est refusé pendant qu'un premier tient le verrou (`ANALYTICS_BATCH_ALREADY_ACTIVE`, code 1) ;
- un job publie la publication courante, puis aucun conteneur `lakehouse-batch` ne reste.

## Moteur SQL à la demande (12d)

[`sql-benchmark.json`](sql-benchmark.json) : `python scripts/benchmark-sql.py --runs 5`, valeurs médianes. Chaque question démarre un conteneur DuckDB neuf, qui répond puis disparaît.

| Question | Lignes rendues | Temps total, conteneur compris | Mise en place | Requête | Mémoire |
|---|---|---|---|---|---|
| Vue d'ensemble (indicateurs) | 1 | 4,97 s | 3,04 s | 0,38 s | 106 Mo |
| Top 10 produits | 10 | 5,00 s | 3,16 s | 0,46 s | 109 Mo |
| Commandes par jour, publication courante (205 336 commandes) | 404 | 5,41 s | 3,38 s | 0,38 s | 112 Mo |
| Toutes les publications (706 117 commandes) | 25 | 4,48 s | 2,88 s | 0,19 s | 101 Mo |

Pour comparaison, le recalcul Spark complet monte à 4,09 Go.

`tests/integration/test_lakehouse_sql.py` (3 tests) :
- DuckDB et la publication servie par l'API donnent les mêmes chiffres (205 336 commandes, mêmes montants bruts et nets) : deux moteurs, une seule donnée ;
- une écriture vers le lake est refusée avant même d'atteindre MinIO (code 2), et MinIO la refuserait aussi ;
- aucun conteneur ne reste après la réponse.

Exemple, `--report black-friday` : 3 756 commandes le 28/11/2025, contre 469 à 1 162 dans la semaine qui précède.

## Reproduire

```powershell
.\.venv\Scripts\python.exe scripts\configure-lakehouse-access.py
docker compose --profile analytics --profile batch build analytics-worker
docker compose --profile batch run --rm lakehouse-batch          # recalcul à la demande
docker compose --profile sql build lakehouse-sql
docker compose --profile sql run --rm lakehouse-sql --report black-friday
.\.venv\Scripts\python.exe scripts\benchmark-sql.py --runs 5
.\.venv\Scripts\python.exe scripts\benchmark-decoupling.py --label after
```
