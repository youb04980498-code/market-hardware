# Étape 14 : goulot du streaming analytique

Décision : [ADR 0021](../../ADR/0021-decouplage-stockage-calcul.md), section « Streaming incrémental ». Mesures du 20/11/2026, **sur des buckets MinIO jetables**, jamais sur le lakehouse de la plateforme.

## Le problème

Chaque micro-lot Kafka de `market_lakehouse.main.ingest` relançait les règles (doublons, conflits d'identifiant, premier événement par identité) **sur toute la table** `raw/kafka_events`, puis faisait six comptages complets. Le coût d'un lot croissait avec l'historique : 28 s par lot de 1 000 événements à 31 000 événements stockés, pendant le rattrapage du 19/11.

## Le changement

- **Règles incrémentales.** Seules les identités livrées dans le lot sont réexaminées, avec toutes leurs livraisons passées. Un conflit (un même `event_id` avec deux contenus) ne peut apparaître qu'à l'arrivée d'une nouvelle livraison, donc dans le lot. Chaque règle décide donc toujours sur l'historique complet de l'identité concernée.
- **Comptages complets** : à chaque lot en mode `embedded` (comportement d'origine), au plus une fois par minute en mode `job` (`STREAM_METRICS_SECONDS`), mêmes définitions.
- **MERGE de `raw/kafka_events` filtré par offset** : Delta peut ignorer les fichiers plus anciens que le lot. Aucun gain mesurable à cette taille, mais correct, y compris en cas de rejeu.

## Mesures

`scripts/benchmark-stream-ingest.py` rejoue les **mêmes** 30 lots de 1 000 événements (96 % de nouveaux, 2 % de redélivraisons, 1 % de conflits, 1 % de JSON invalide) avec l'ancienne puis la nouvelle version, chacune sur son bucket jetable, puis compare les tables produites.

| | Avant | Après |
|---|---|---|
| Total des 30 lots, passage 1 / passage 2 | 460,4 s / 489,3 s | 302,9 s / 301,5 s (**environ −36 %**) |
| Moyenne des 5 premiers lots | 17,4 s / 19,1 s | 8,1 s / 7,2 s (**environ −55 %**) |
| Moyenne des 5 derniers lots | 18,4 s / 17,8 s | 12,1 s / 12,4 s (**environ −32 %**) |
| Tables produites (`raw`, `invalid_events`, `curated/events`) | 30 000 / 920 / 28 785 lignes | **identiques ligne à ligne** (`same_tables: true`) |

Fichiers : [`stream-ingest-incremental.json`](stream-ingest-incremental.json) (passage 1) et [`stream-ingest-offset-pruning.json`](stream-ingest-offset-pruning.json) (passage 2, avec le filtrage par offset).

## Limite restante

Le temps d'un lot croît encore lentement avec l'historique (de 7 à 12 s sur 30 lots). Hypothèse non mesurée : l'accumulation de petits fichiers Delta sur MinIO, chaque lot en ajoutant plusieurs. La parade classique est un compactage régulier (`OPTIMIZE`), déjà relevé pour les clics dans l'ADR 0017. Il faudrait le mesurer avant de l'adopter.

## Déploiement

`analytics-worker` redéployé avec cette version le 20/11/2026 : sain (`health --stream`), aucune erreur au journal, aucun retard Kafka.
