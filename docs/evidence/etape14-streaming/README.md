# Étape 14 : goulot du streaming analytique

Décision : [ADR 0021](../../ADR/0021-decouplage-stockage-calcul.md), section « Streaming incrémental ». Mesures du 20/11/2026, **sur des buckets MinIO jetables**, jamais sur le lakehouse de la plateforme.

## Le problème

Chaque micro-lot Kafka de `market_lakehouse.main.ingest` relançait les règles (doublons, conflits d'identifiant, premier événement par identité) **sur toute la table** `raw/kafka_events`, puis faisait six comptages complets. Le coût d'un lot croissait avec l'historique : 28 s par lot de 1 000 événements à 31 000 événements stockés, pendant le rattrapage du 19/11.

## Le changement

- **Règles incrémentales.** Seules les identités livrées dans le lot sont réexaminées, avec toutes leurs livraisons passées. Un conflit (un même `event_id` avec deux contenus) ne peut apparaître qu'à l'arrivée d'une nouvelle livraison, donc dans le lot. Chaque règle décide donc toujours sur l'historique complet de l'identité concernée.
- **Comptages complets** : à chaque lot en mode `embedded` (comportement d'origine), au plus une fois par minute en mode `job` (`STREAM_METRICS_SECONDS`), mêmes définitions.
- **MERGE de `raw/kafka_events` filtré par offset** : Delta peut ignorer les fichiers plus anciens que le lot. Aucun gain mesurable à cette taille, mais correct, y compris en cas de rejeu.
- **Compactage régulier** des tables écrites par le streaming (voir plus bas).

## Mesures

`scripts/benchmark-stream-ingest.py` rejoue les **mêmes** 30 lots de 1 000 événements (96 % de nouveaux, 2 % de redélivraisons, 1 % de conflits, 1 % de JSON invalide) avec l'ancienne puis la nouvelle version, chacune sur son bucket jetable, puis compare les tables produites.

| | Avant | Après |
|---|---|---|
| Total des 30 lots, passage 1 / passage 2 | 460,4 s / 489,3 s | 302,9 s / 301,5 s (**environ −36 %**) |
| Moyenne des 5 premiers lots | 17,4 s / 19,1 s | 8,1 s / 7,2 s (**environ −55 %**) |
| Moyenne des 5 derniers lots | 18,4 s / 17,8 s | 12,1 s / 12,4 s (**environ −32 %**) |
| Tables produites (`raw`, `invalid_events`, `curated/events`) | 30 000 / 920 / 28 785 lignes | **identiques ligne à ligne** (`same_tables: true`) |

Fichiers : [`stream-ingest-incremental.json`](stream-ingest-incremental.json) (passage 1) et [`stream-ingest-offset-pruning.json`](stream-ingest-offset-pruning.json) (passage 2, avec le filtrage par offset).

## Compactage des petits fichiers

Après le premier changement, le temps d'un lot croissait encore lentement. Hypothèse : l'accumulation de petits fichiers Delta, chaque lot en ajoutant plusieurs. **Mesurée avant d'être adoptée** : même banc, 30 lots, nouvelle version avec et sans `OPTIMIZE` des trois tables tous les 10 lots ([`stream-ingest-compaction.json`](stream-ingest-compaction.json)). Le premier lot, qui inclut le démarrage de la JVM, est exclu.

| Lots 2 à 30 | Sans compactage | Compactage tous les 10 lots |
|---|---|---|
| Temps total, compactage compris | 337,2 s | **275,8 s (−18 %)** |
| Moyenne des 10 derniers lots | 12,2 s | **9,4 s (−23 %)** |
| Fichiers à la fin (`raw` / `invalid` / `curated`) | 60 / 60 / 17 | 1 / 1 / 1 |
| Coût d'un compactage | — | 3,8 à 5,1 s |
| Tables produites | | identiques |

**Adopté.** Chaque worker compacte les tables qu'il possède, et lui seul, puisque c'est l'unique écrivain de ces tables :
- `analytics-worker` : `raw/kafka_events`, `staging/invalid_events` et `curated/events`, tous les 10 lots non vides (`STREAM_COMPACT_BATCHES`) ;
- `clickstream-worker` : les partitions du jour et de la veille de `raw/clickstream`, tous les 90 lots, soit environ 30 min (`CLICKSTREAM_COMPACT_BATCHES`).

Le compactage ne change aucune ligne. Les anciens fichiers restent disponibles pour le *time travel* de Delta jusqu'à un `VACUUM`.

**Sur la plateforme** ([`compaction-platform.json`](compaction-platform.json)), un compactage unique de l'historique a été fait le 20/11/2026, workers arrêtés pour respecter la règle d'un seul écrivain, puis repris depuis leurs points de reprise Kafka :

| | Avant | Après |
|---|---|---|
| `raw/clickstream` | 10 984 fichiers Parquet (1,8 Go, 164 Ko en moyenne) | **6 fichiers actifs**, compactés en 152 s |
| Tables Kafka (`raw` / `invalid` / `curated`) | 178 / 85 / 177 objets | 1 / 0 / 1 fichier actif (la table des invalides n'a aucune ligne) |
| Question DuckDB `count(*), max(event_time)` sur les clics | **31,9 à 35,4 s**, 305 Mo | **0,22 à 0,31 s**, 118 Mo |

La même question DuckDB est environ **130 fois plus rapide**. Spark et le contrat de données lisent les mêmes fichiers, mais leur gain n'a pas été mesuré séparément.

## Déploiement

`analytics-worker` et `clickstream-worker` ont été redéployés avec cette version le 20/11/2026, avec `STREAM_COMPACT_BATCHES=10` et `CLICKSTREAM_COMPACT_BATCHES=90`. Ils sont sains, sans erreur au journal, et les clics continuent d'arriver dans le lake (840 601 clics, le dernier datant de quelques secondes).
