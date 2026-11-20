# Étape 15 : marge mémoire du batch

Décision : [ADR 0021](../../ADR/0021-decouplage-stockage-calcul.md), section « Mémoire du batch ». Mesures du 20/11/2026 sur le jeu de volume, **sur des buckets MinIO jetables**. La source est lue avec le compte en lecture seule. Les écritures hors du bucket (statut du pipeline, alertes, publication) sont neutralisées : le lakehouse et la publication servie de la plateforme ne sont jamais touchés.

## Le problème

À l'étape 12, le recalcul complet atteignait **4,09 Go pour une limite de 4 Go**. À volume un peu plus grand, le conteneur risquait d'être tué en pleine publication.

## La mesure

`scripts/benchmark-batch-memory.py` lance le recalcul complet dans le conteneur `lakehouse-batch`, avec ses limites réelles. Toutes les 0,5 s, il relève dans le cgroup :
- `memory.current`, ce qu'affiche `docker stats`, cache de fichiers compris ;
- `anon`, la mémoire que le noyau ne peut pas récupérer, celle qui déclenche le *OOM killer* ;
- la mémoire résidente de chaque groupe de processus : JVM Spark, driver Python, workers PySpark.

Chaque échantillon est rattaché à la phase du pipeline en cours.

Ce que la première mesure a montré :
- **le driver Python gardait tout l'instantané source**, environ 870 Mo, pendant tout le calcul Spark. Il n'en a besoin qu'au début, et pour quelques totaux de réconciliation à la fin ;
- **la JVM occupait environ 2,9 Go** pour un tas de 2 Go. Au moment du pic, le manifeste de publication (62 Mo de JSON) existe en plusieurs copies.

## Les changements

1. **Instantané libéré au fur et à mesure** (`pipeline.refresh`) :
   - les totaux de réconciliation côté source sont calculés tout de suite (`source_checks`) ;
   - chaque table source est libérée du driver dès qu'elle est écrite dans le lake.

   La réconciliation compare toujours les mêmes valeurs.
2. **Tas du driver Spark à 1 500 Mo** au lieu de 2 Go (`BATCH_DRIVER_MEMORY`). La mesure montre que le calcul tient dans ce tas.
3. **Budget vérifié au démarrage** (`batch.check_memory_budget`) : le job refuse de démarrer (`BATCH_MEMORY_BUDGET_TOO_SMALL`) si le tas laisse moins de `BATCH_NON_HEAP_MIB` (2 304 Mo par défaut) sous la limite du conteneur. Ce seuil couvre ce qui a été mesuré hors du tas, environ 2 Go au total : 0,9 Go de JVM, 0,9 Go de driver Python et 0,2 Go de workers, plus une marge. Il vaut mieux un refus immédiat et explicite qu'un arrêt brutal au pic.

## Résultats

Deux exécutions par version, mêmes sources ([`before-run1.json`](before-run1.json), [`before-run2.json`](before-run2.json), [`after-run1.json`](after-run1.json), [`after-run2.json`](after-run2.json)).

| | Avant (tas de 2 Go) | Après (tas de 1 500 Mo, instantané libéré) |
|---|---|---|
| **Mémoire non récupérable au pic** (`anon`) | 3 862 / 3 875 Mo | **2 866 / 2 881 Mo (environ −1 Go, −26 %)** |
| Pic du cgroup, cache de fichiers compris (`memory.peak`) | 3 939 / **4 096 Mo, la limite** | 3 658 / 3 622 Mo |
| JVM, au pic | 2 890 / 2 913 Mo | 2 341 / 2 368 Mo |
| Driver Python après l'écriture des tables source | environ 640 à 980 Mo | environ 210 à 670 Mo |
| Durée | 155,5 / 154,4 s | 160,9 / 168,7 s (environ +5 %) |
| Publication produite | `66aace7f…` | **identique** : même identifiant, même document (`fa6f13c1…`) |

Le document est comparé table par table, lignes triées, car Spark ne garantit pas leur ordre. Trois champs sont exclus de la comparaison : l'heure de la capture (`snapshot_at`, `observed_at`) et la frontière de transaction. Ils changent à chaque exécution, même avec le code d'origine.

**Effet de chaque changement**, mesuré séparément pendant la mise au point, sur une exécution chacun :
- tas réduit seul : −595 Mo ;
- instantané libéré en plus : −516 Mo.

**Coût** : le recalcul est un peu plus lent (environ +5 %). Les durées varient d'environ ±6 s d'une exécution à l'autre, mais l'écart va dans le même sens sur toutes les exécutions. Cela correspond à un ramasse-miettes Java plus fréquent avec un tas plus petit.

## Test négatif

Dans `tests/unit/test_batch_memory.py`, la configuration d'origine (tas de 2 Go pour une limite de 4 Go), qui touchait la limite, est **refusée** avant toute prise de verrou et toute écriture. Vérifié aussi sur la plateforme :

```
BATCH_DRIVER_MEMORY=2g docker compose --profile batch run --rm lakehouse-batch
{"status": "ERROR", "error": "BATCH_MEMORY_BUDGET_TOO_SMALL"}   (code de sortie 1)
```

## Ce qui reste

Le manifeste de publication de 62 Mo, surtout `product_performance` (194 734 lignes) et `customer_activity` (182 661 lignes), est maintenant le plus gros poste au pic. Le réduire voudrait dire changer le document servi par l'API. C'est un changement de contrat (`analytics.release`, ADR 0022) qui doit être décidé avec Youb. Il n'est pas fait ici.
