# ADR 0021 : découplage du stockage et du calcul du lakehouse

Statut : **implémentée et mesurée** : 12a (comptes par moteur), 12b et 12c (batch à la demande, recalcul au volume), 12d (moteur SQL interactif à la demande).

Complète l'[ADR 0005](0005-lakehouse-analytics.md) (lakehouse Bronze/Silver/Gold sur Delta) sans le contredire : même bucket, mêmes tables, même publication atomique dans `market_analytics`.

## Contexte

Le cours « Architecture des plateformes data distribuées » (section 2) pose le principe : un **stockage objet** unique et durable, un **format de table ouvert** qui apporte les garanties transactionnelles, et des **moteurs de calcul qui s'y branchent à la demande**, démarrent, se dimensionnent et s'arrêtent sans déplacer la donnée.

Le projet avait déjà le stockage (MinIO, bucket `market-lakehouse`) et le format (Delta Lake). Le calcul, lui, était couplé :
- `analytics-worker` (2,5 Go, 2 CPU) tournait en permanence et faisait à la fois le streaming Kafka et un recalcul complet de la base toutes les 60 s ;
- au volume Black Friday, ce recalcul ne se terminait jamais. Il manquait de mémoire, puis restait figé (limite notée le 17/11/2026). On payait donc 2,5 Go en continu pour un calcul qui n'aboutissait pas ;
- tous les moteurs utilisaient le compte administrateur de MinIO.

## Décision

**12a : un socle, un compte par moteur.** `scripts/configure-lakehouse-access.py` crée quatre comptes MinIO à partir de `market_analytics.access.ENGINES`. Chaque compte peut lire tout le bucket, mais **n'écrit que les tables Delta qu'il possède** :

| Compte | Moteur | Écrit |
|---|---|---|
| `lakehouse-stream` | streaming Kafka, permanent | `raw/kafka_events`, `staging/invalid_events`, `curated/events`, ses checkpoints |
| `lakehouse-clickstream` | flux de clics, permanent | `raw/clickstream`, ses checkpoints |
| `lakehouse-batch` | job batch, à la demande | `raw/source/*`, `staging/<table>`, `curated/<table>`, `consumption/*`, `metadata/batch_runs` |
| `lakehouse-sql` | SQL interactif, à la demande | rien (lecture seule) |

La règle « un seul écrivain par table », qu'exige `S3SingleDriverLogStore`, n'est plus seulement une convention : MinIO la fait respecter. S3A garde les marqueurs de dossier (`directory.marker.retention=keep`) pour ne jamais supprimer un objet hors de son domaine.

**12b : le batch devient un moteur à la demande.**
- `market_lakehouse.batch` démarre, prend le verrou batch (606007), recalcule la publication, traite les demandes en file (backfill, trimestriel), puis s'arrête.
- Service `lakehouse-batch`, profil `batch`, `restart: "no"`, lancé par `docker compose --profile batch run --rm lakehouse-batch`. Un second job pendant le premier est refusé (`ANALYTICS_BATCH_ALREADY_ACTIVE`).
- `analytics-worker` passe en `ANALYTICS_REFRESH_MODE=job` : streaming seul, verrou de streaming (606006), contrôle de santé `health --stream`. Le mode `embedded` reste le comportement par défaut du code, et prend alors aussi le verrou batch.

**12c : le recalcul tient au volume.** Trois causes trouvées et corrigées :
1. toute la base était écrite comme **une seule ligne JSON** dans `raw/source_snapshots`, puis relue sur **une partition**. Elle est maintenant écrite table par table dans `raw/source/<table>`, une ligne par ligne source, sur plusieurs partitions ;
2. l'empreinte de la publication construisait une seconde copie complète de la base en mémoire. Elle est calculée table par table, sur **exactement les mêmes octets** : les identifiants de publication ne changent pas (test unitaire) ;
3. `model.source_totals` reconstruisait l'ensemble des 207 000 paiements **pour chacune des 374 000 lignes de commande** (environ 77 milliards d'opérations). L'ensemble est maintenant construit une fois, avec le même résultat. C'était la vraie cause du blocage observé le 17/11.

Les tables de chaque publication sont ajoutées de façon idempotente (`append_release`) au lieu d'un MERGE sur tout l'historique. L'évolution de schéma de Delta (`mergeSchema`) ajoute les colonnes apparues depuis, comme les frais de port, sans réécrire les anciennes publications.

**12d : un second moteur sur la même donnée.** `market_lakehouse.sql` est un moteur SQL interactif en DuckDB, dans une image sans Java (`Dockerfile.sql`, DuckDB 1.4.1, extensions `delta` et `httpfs` installées à la construction).
- Lancement : `docker compose --profile sql run --rm lakehouse-sql "SELECT ..."` (profil `sql`, `restart: "no"`).
- Il lit les tables Delta **en place** dans MinIO avec le compte `lakehouse-sql`, en lecture seule : aucune copie, aucun export.
- Des vues donnent la publication courante (`overview`, `orders`…) et tout l'historique (`history_<table>`). Les publications sont immuables : comparer deux publications revient à remonter le temps.
- Seules les instructions de lecture sont acceptées, et la configuration de la session est verrouillée (`lock_configuration`). MinIO refuse de toute façon l'écriture.
- Rapports prêts à l'emploi : `--report top-products`, `revenue-by-month`, `black-friday`, `releases`.

## Mesures

Le 19/11/2026, sur le jeu de volume (205 336 commandes, 373 872 lignes, 207 177 paiements) : [preuves](../evidence/etape12-stockage-calcul/README.md).

| | Avant | Après |
|---|---|---|
| Recalcul complet au volume | jamais terminé (manque de mémoire, puis boucle quadratique) | **229 s**, publication en ligne |
| Mémoire du calcul batch hors exécution | 2,5 Go réservés en permanence | **0** : le conteneur n'existe plus |
| Mémoire pendant le recalcul | — | pic de 4,09 Go (limite : 4 Go de `BATCH_MEM_LIMIT`) ; **étape 15** : 2,87 Go de mémoire non récupérable au lieu de 3,87 Go |
| Comptes MinIO | 1 compte administrateur partagé | 4 comptes, écriture limitée aux tables possédées |
| Question SQL ad hoc sur le lake | impossible : aucun moteur ne lisait Delta hors du worker Spark | **≈ 5 s** au total (conteneur compris), requête de 0,2 à 0,5 s, **≈ 105 Mo** |
| Mémoire des moteurs à la demande hors utilisation | — | **0** (batch comme SQL) |

## Conséquences et limites

- **La fraîcheur devient un choix.** Les indicateurs ne sont plus recalculés toutes les 60 s, mais à chaque lancement du job : à heure fixe, ou à la demande avant un comité. L'API sert toujours la dernière publication, avec sa date.
- **Mémoire du batch (étape 15).** Le pic touchait la limite (4,09 Go sur 4 Go). Une mesure phase par phase, sur bucket jetable, a montré deux causes : le driver Python gardait tout l'instantané source pendant le calcul Spark, et la JVM avait un tas de 2 Go dont elle n'avait pas besoin. Désormais, chaque table source est libérée dès qu'elle est écrite, les totaux de réconciliation étant calculés au début, et le tas est de 1 500 Mo. Résultat : environ −1 Go de mémoire non récupérable au pic (−26 %), pour un recalcul environ 5 % plus lent, et une publication identique. Le job refuse de démarrer si son tas ne laisse pas la mémoire mesurée hors du tas sous la limite du conteneur (`BATCH_MEMORY_BUDGET_TOO_SMALL`) ([preuves](../evidence/etape15-batch-memoire/README.md)).
- **Streaming incrémental (étape 14).** Chaque micro-lot de `ingest` relisait toute la table `raw/kafka_events` pour appliquer les règles, puis faisait six comptages complets. Il ne réexamine plus que les identités du lot, avec tout leur historique, et compte une fois par minute en mode `job`. Mesure sur buckets jetables : environ −36 % sur 30 lots, tables produites identiques ligne à ligne ([preuves](../evidence/etape14-streaming/README.md)). Les petits fichiers expliquaient la croissance restante : chaque worker compacte maintenant les tables qu'il possède (`OPTIMIZE`, −18 % de plus sur le banc). Sur la plateforme, `raw/clickstream` est passée de 10 984 fichiers à 6, et une question DuckDB sur les clics de 34 s à 0,25 s.
- **Catégories UNKNOWN** : `source.py` ne lit que les 100 premiers produits du catalogue pour classer les ventes (`pageSize:100`). Les produits du volume, au-delà, apparaissent en `UNKNOWN` dans `product_performance`. Cette limite existait avant l'étape 12. **Corrigée à l'étape 13** ([ADR 0022](0022-contrats-de-donnees.md)) : le catalogue est lu page par page, et 99,25 % du chiffre d'affaires est classé.
- **Coût de démarrage du moteur SQL** : environ 3 s par question (chargement des extensions, lecture des journaux Delta). Pour une exploration longue, on garde une session ouverte (`docker compose --profile sql run --rm --entrypoint python lakehouse-sql`).
- **Impacts pour le propriétaire du dépôt** :
  - `docker-compose.yml` : nouveaux services `lakehouse-batch` et `lakehouse-sql`, mode `job`, comptes par moteur ;
  - `market_lakehouse` : `batch.py`, `sql.py`, `append_release`, `normalise` ;
  - `market_analytics` : `access.py`, verrous et identifiants ;
  - `test_phase6` et `test_phase8` supposent un worker qui recalcule : ils se lancent avec `ANALYTICS_REFRESH_MODE=embedded`.
