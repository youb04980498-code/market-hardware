# Étape 16 : rejeu du journal Kafka (Kappa)

Décision : [ADR 0023](../../ADR/0023-rejeu-kafka-kappa.md). Mesures du 20/11/2026 sur la plateforme en fonctionnement. Kafka est seulement lu, et les tables reconstruites vont dans des **buckets MinIO jetables**, supprimés après le rapport. Le lake de production n'est jamais écrit.

## État du journal au départ

| Topic | Premier offset conservé | Offset de fin | Taille | Rétention |
|---|---|---|---|---|
| `market.auth.v1` | 0 | 119 | 80 Ko | 7 jours (valeur par défaut) |
| `market.orders.v1` | 0 | 22 623 | 16 Mo | 7 jours |
| `market.inventory.v1` | 0 | 36 706 | 25 Mo | 7 jours |
| `market.payments.v1` | 0 | 8 831 | 6,1 Mo | 7 jours |
| `market.clickstream.v1` | 0 | 867 829 | 378 Mo | 7 jours |

Le journal est complet aujourd'hui. Le plus vieux message date du 13/11/2026, donc il sera tronqué vers le 27/11. Il est stocké dans `/tmp/kafka-logs`, dans la couche du conteneur, et **non sur le volume `kafkadata`**, qui est vide. Voir l'ADR pour la proposition de correction.

## Rejeu des événements métier

```
docker compose --profile batch run --rm --no-deps -e ANALYTICS_S3_ACCESS_KEY= -e ANALYTICS_S3_SECRET_KEY=
    --entrypoint python lakehouse-batch -m market_lakehouse.replay
    --target-bucket market-replay-<n> --throw-away [--chunk-size 20000]
```

| | Lots de 5 000 offsets ([`replay-chunk-5000.json`](replay-chunk-5000.json)) | Lots de 20 000 offsets ([`replay-chunk-20000.json`](replay-chunk-20000.json)) |
|---|---|---|
| Événements relus depuis l'offset 0 | 68 279 | 68 279 |
| Lots | 16 | 6 |
| Durée du rejeu, compactage compris | 301,4 s | 192,5 s |
| Débit | 226 événements/s | 355 événements/s |
| `raw/kafka_events` comparé au lake | 68 279 lignes, **identiques** | **identiques** |
| `curated/events` | 68 270 lignes, **identiques** | **identiques** |
| `staging/invalid_events` | 0 ligne des deux côtés | 0 ligne des deux côtés |

La comparaison porte sur les lignes du lake **jusqu'aux offsets de fin relevés au départ**, car le worker de streaming continuait d'écrire pendant le rejeu. Deux colonnes sont exclues, car elles dépendent de l'heure de traitement :
- `ingested_at` ;
- `late`, qui compare l'heure de l'événement à l'heure de traitement : un rejeu marque donc en retard tout événement ancien (voir l'ADR).

Le résultat ne dépend pas du découpage en lots. Les données réelles ne contiennent aucun événement invalide ni en conflit, donc ces règles n'ont pas été mises à l'épreuve par ce rejeu. Elles sont dans la même fonction `apply_rules`, et le banc de l'étape 14 les éprouve avec 1 % de conflits et 1 % de JSON invalide, tables identiques ([`etape14-streaming`](../etape14-streaming/README.md)).

## Refus, vérifiés en réel

| Cas | Résultat |
|---|---|
| Cible = bucket de production (`--target-bucket market-lakehouse`) | `{"status": "REFUSED", "error": "REPLAY_TARGET_IS_LIVE"}`, code de sortie 1, rien n'est lu ni écrit |
| Topic jetable `market-replay-truncation-test` : 10 messages, puis `kafka-delete-records` jusqu'à l'offset 5 (premier offset conservé : 5) | `{"status": "REFUSED", "error": "KAFKA_LOG_TRUNCATED"}`, code de sortie 1, aucune table produite ; topic supprimé ensuite |

Tests unitaires : `tests/unit/test_kafka_replay.py` (9 tests), dont :
- un journal tronqué est refusé, et rien n'est lu ;
- le bucket de production, ou une cible vide, est refusé ;
- les lots couvrent chaque offset une seule fois, depuis 0.

## Ce qui n'est pas rejouable aujourd'hui

- **Les clics** : `raw/clickstream` ne garde pas l'offset, donc un rejeu ne peut pas être comparé au lake jusqu'aux mêmes offsets. Le worker lit avec `failOnDataLoss=false`, donc il ignorerait en silence un journal tronqué.
- **Tout ce qui est plus vieux que 7 jours**, dès le 27/11, tant que la rétention n'est pas configurée.
- **Tout le journal**, si le conteneur Kafka est recréé avant que ses données soient sur le volume.
