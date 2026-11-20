# ADR 0023 : rejeu du journal Kafka (architecture Kappa)

Statut : **implémentée et mesurée** (étape 16) : rejeu, journal sur le volume persistant, rétention explicite.

## Contexte

Le cours « Architecture des plateformes data distribuées » oppose deux architectures :
- **Lambda** : deux chemins de calcul, un batch et un streaming, à maintenir en cohérence ;
- **Kappa** : un seul code de traitement, celui du streaming. Pour recalculer (nouvelle règle, correction d'un bogue, table perdue), on **relit le journal** depuis le début avec ce même code.

Pour les événements métier (`market.auth|orders|inventory|payments.v1`), la plateforme applique déjà des règles de streaming dans `analytics-worker` : doublons, conflits d'identifiant, événements invalides. Mais elle n'avait aucun moyen de rejouer ces règles, et rien ne garantissait que le journal soit encore là pour le faire.

## Décision

**`market_lakehouse.replay`**, un job à la demande dans l'image du batch :
1. il relève, avec un client qui ne rejoint aucun groupe et ne valide aucun offset, le premier offset conservé et l'offset de fin de chaque partition ;
2. il **refuse** de rejouer si la rétention a déjà effacé le début d'un topic (`KAFKA_LOG_TRUNCATED`). Un rejeu partiel produirait des tables incomplètes sans le dire ;
3. il relit chaque partition de l'offset 0 jusqu'à l'offset de fin, par lots, et applique **`main.apply_rules`, exactement la fonction du streaming**, extraite d'`ingest` pour l'occasion. L'écriture du statut reste dans `ingest` : le rejeu n'écrit rien dans la base de l'application ;
4. il écrit dans un **bucket cible qui n'est jamais celui de production** (`REPLAY_TARGET_IS_LIVE`), pendant que le worker de streaming continue de tourner ;
5. il compare les tables reconstruites avec celles du lake **jusqu'aux mêmes offsets**, ligne à ligne. Seuls les champs qui dépendent de l'heure de traitement sont exclus.

La bascule des tables de production vers des tables rejouées n'est pas automatisée. Elle se ferait en arrêtant le worker, en faisant pointer ses tables vers le résultat, puis en repartant de son point de reprise.

## Ce que l'étape a révélé

1. **Le rejeu reproduit le streaming à l'identique.** Les 68 279 événements métier relus donnent les mêmes `raw/kafka_events`, `staging/invalid_events` et `curated/events`, avec des lots de 5 000 comme de 20 000 offsets ([preuves](../evidence/etape16-rejeu/README.md)).
2. **`late` n'est pas rejouable.** `parse_record` compare l'heure de l'événement à l'heure de *traitement*, donc un rejeu marque en retard tout événement de plus de 5 minutes. C'est une mesure de délai d'arrivée dans le lake, pas une propriété de l'événement. Pour qu'elle soit rejouable, il faudrait la calculer avec l'horodatage Kafka. Cela changerait la définition de l'indicateur `late_records` : c'est **à décider avec Youb**.
3. **Le journal ne vit que 7 jours** (`retention.ms` par défaut, aucune configuration par topic). Le plus vieux message date du 13/11/2026, donc la première semaine sera effacée vers le **27/11, jour du Black Friday**. Après cette date, plus aucun rejeu complet n'est possible : le job le refusera.
4. **Le journal n'est pas sur le volume persistant.** Le volume `kafkadata` est monté sur `/var/lib/kafka/data`, mais il est vide. L'image `apache/kafka` écrit par défaut dans `/tmp/kafka-logs`, donc dans la couche du conteneur. Les données survivent à un redémarrage, mais pas à une recréation du conteneur (`docker compose up` après un changement, une nouvelle image ou un `down`). Ce jour-là, le journal (environ 425 Mo), les offsets des groupes de consommateurs et la cohérence avec les points de reprise Spark dans MinIO seraient perdus.
5. **Les clics ne sont pas rejouables de façon vérifiable.** `raw/clickstream` ne garde ni le topic, ni la partition, ni l'offset : on ne peut pas comparer un rejeu « jusqu'aux mêmes offsets ». De plus, le worker des clics lit avec `failOnDataLoss=false`, donc il ignorerait en silence un journal tronqué.

## Conservation du journal (configuration Kafka, appliquée le 20/11/2026)

- **`KAFKA_LOG_DIRS: /var/lib/kafka/data`** dans `docker-compose.yml` : le journal est sur le volume `kafkadata`. `scripts/migrate-kafka-log-dir.py`, appelé par `start-analytics.ps1` et `start-market.ps1 -WithKafka` **avant** tout `up` de Kafka, déplace un journal existant sans perte :
  1. arrêt propre de Kafka ;
  2. sauvegarde du journal (tar dans `.local/kafka-backups/`) ;
  3. copie dans le volume, qui doit être vide ;
  4. vérification de chaque fichier par MD5 ;
  5. recréation du conteneur seulement si tout concorde. Sinon, l'ancien conteneur est relancé intact.

  Le script ne fait rien quand le journal est déjà sur le volume, ou quand il n'existe pas.
- **Rétention explicite par topic** (`scripts/configure-kafka-retention.py`, idempotent, appelé par `start-analytics.ps1`) :
  - événements métier : conservation illimitée (`retention.ms=-1`, `retention.bytes=-1`), environ 47 Mo pour 68 000 événements. C'est la source de vérité du rejeu ;
  - clics : 30 jours et 5 Gio au plus, environ 378 Mo pour 868 000 clics. Leur historique est dans le lake.
- **Restent à décider avec Youb** :
  - garder l'offset Kafka dans `raw/clickstream` ;
  - passer `failOnDataLoss` à `true` pour les clics ;
  - définir `late` sur l'horodatage Kafka plutôt que sur l'heure de traitement.

## Conséquences

- La plateforme peut prouver qu'un recalcul par rejeu donne le même résultat que le streaming. C'est la condition pour corriger une règle et recalculer l'historique sans maintenir un second pipeline.
- Le rejeu ne s'exécute qu'à la demande et sur un bucket séparé : 0 ressource hors exécution, aucun risque pour le lake de production.
- **Impacts pour le propriétaire du dépôt** :
  - `market_lakehouse/main.py` : `ingest` est découpé en `to_records` et `apply_rules`, avec le même comportement ;
  - nouveau module `market_lakehouse/replay.py` ;
  - `docker-compose.yml` : `KAFKA_LOG_DIRS`. **Sur toute autre machine, lancer `start-analytics.ps1` (ou `scripts/migrate-kafka-log-dir.py`) avant le premier `docker compose up`**. Sinon, Kafka est recréé sur le volume vide, et le journal existant disparaît avec l'ancien conteneur ;
  - nouveaux scripts `configure-kafka-retention.py` et `migrate-kafka-log-dir.py`, appelés par `start-analytics.ps1` et `start-market.ps1`.
