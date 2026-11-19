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

## Reproduire

```powershell
.\.venv\Scripts\python.exe scripts\configure-lakehouse-access.py
docker compose --profile analytics --profile batch build analytics-worker
docker compose --profile batch run --rm lakehouse-batch          # recalcul à la demande
.\.venv\Scripts\python.exe scripts\benchmark-decoupling.py --label after
```
