# Étape 6 : preuves, tenue de charge Black Friday

Plateforme complète sous Docker Desktop (Windows, 12 cœurs logiques), base applicative chargée avec le volume (200 000 commandes, 279 378 colis). Décision : [ADR 0015](../../ADR/0015-tenue-de-charge-black-friday.md).

## Méthode

`python scripts/load-test.py --level nominal|burst|stress --label <nom>`. Chaque exécution produit `load-<nom>-<niveau>.json`.

- **Débit imposé (modèle ouvert)**, arrivées de Poisson avec une graine fixe. Le générateur ne ralentit pas quand la plateforme sature : les files d'attente grossissent et cela se voit dans les latences.
- **Trafic du scénario** :
  - 80 % de navigation : listes GraphQL, fiche produit, pièces compatibles, stock ;
  - 15 % de validations de panier ;
  - 5 % de commandes, passées avec les vrais comptes de développement dans un entrepôt `TEST` créé pour l'exécution.
- **60 s d'envoi par mesure**, plus le temps de vidage des réponses en attente (colonne « vidage »).
- « Réussies/s » compte les réponses 2xx par seconde écoulée, vidage compris.
- **La machine est bruitée** : l'analytique, product-sync et la simulation logistique tournent pendant les mesures. Deux exécutions de la même configuration ont différé d'un facteur 3. La comparaison qui fait foi est donc **alternée** : A, B, A, B au niveau nominal, puis A et B en burst, avec les services et PostgreSQL recréés entre chaque variante.

## Diagnostic (avant)

| Mesure | Nominal (27,2 req/s) | Burst (49 req/s) |
|---|---|---|
| Réussies/s | 18,6 | 15,7 |
| Succès | 98,9 % | 94,0 % |
| p50 / p95 | **7,1 s / 34 s** | **57 s / 135 s** |
| Vidage après l'envoi | 26 s | 113 s |
| Erreurs principales | `AUTH_UNAVAILABLE`, `UPSTREAM_UNAVAILABLE` | `CATALOGUE_UNAVAILABLE` (105), `AUTH_UNAVAILABLE` (54) |

Au niveau stress (245 req/s), l'exécution n'avait pas fini de se vider au bout de 10 minutes.

Observations sous charge nominale :
- **CPU des conteneurs** : PostgreSQL 380 %, Neo4j 180 %, Orders 111 % (un processus Python saturé).
- **`pg_stat_database`** : **59 nouvelles connexions par seconde**, pour 121 transactions/s.
- **`pg_stat_activity`**, échantillonné toutes les 100 ms : les requêtes en cours étaient surtout l'insertion des journaux techniques (`monitoring.application_logs`, 97 échantillons) et la lecture de session d'Auth (52, puis 29 pour les rôles). Les tables concernées sont minuscules : 77 utilisateurs, 194 sessions, requêtes en 0,1 ms selon `EXPLAIN ANALYZE`. Le coût était celui de la **connexion neuve** : processus serveur, SCRAM-SHA-256 et recompilation des triggers PL/pgSQL.

## Résultat de la 6a : comparaison alternée

- **A** = comportement d'origine : `PG_POOL=0`, `AUTH_CACHE_SECONDS=0`, et PostgreSQL avec `shared_buffers=128MB`, `work_mem=4MB`, `commit_delay=0`.
- **B** = la 6a : pool, mémoire des validations de jeton, réglages PostgreSQL.

| Mesure | A, tour 1 | B, tour 1 | A, tour 2 | B, tour 2 |
|---|---|---|---|---|
| Nominal : réussies/s | 15,2 | **26,7** | 20,3 | **26,7** |
| Nominal : succès | 93,7 % | **100 %** | 94,8 % | **100 %** |
| Nominal : p50 | 8 890 ms | **84 ms** | 4 808 ms | **85 ms** |
| Nominal : p95 | 50 537 ms | **666 ms** | 16 359 ms | **632 ms** |
| Nominal : p99 | 64 667 ms | **1 172 ms** | 24 857 ms | **1 198 ms** |
| Nominal : vidage | 39 s | **0,2 s** | 15 s | **0,2 s** |

| Burst | A | B |
|---|---|---|
| Réussies/s | 18,3 | **25,2** |
| Succès | 97,5 % (71 `CATALOGUE_UNAVAILABLE`) | **100 %** |
| p50 / p95 | 41 s / 114 s | 20 s / 75 s |
| Vidage | 93 s | 54 s |

**Lecture.**
- Le niveau **nominal est tenu** : la plateforme sert tout ce qu'on lui envoie, sans erreur, avec un p95 sous la seconde.
- Le **burst ne l'est pas encore**. Plus aucune erreur, mais la plateforme plafonne vers 25 réponses/s. Le goulot s'est déplacé :
  - `catalog-graphql` sature un cœur (99 %), car l'analyse et l'exécution GraphQL tournent dans un seul processus Python ;
  - MongoDB monte à 100 %.

  C'est la cible de la 6b : cache du catalogue et processus multiples.
- Avec le pool, les nouvelles connexions passent de **59/s à 0,5/s** et le CPU de PostgreSQL de **380 % à 55 %**.

## Mesures intermédiaires, une variante à la fois

Ces mesures ne sont pas alternées ; elles sont plus bruitées.

| Exécution | Configuration | Nominal p50 / p95 | Succès nominal | Burst réussies/s |
|---|---|---|---|---|
| `pool-off` | même image, `PG_POOL=0` | 6 660 / 20 147 ms | 89,9 % | 14,3 |
| `pool-on` | pool seul | 1 691 / 7 269 ms | 98,2 % | 20,0 |
| `authcache-off` | pool, mémoire des jetons coupée | 486 / 2 852 ms | 99,9 % | 20,9 |
| `authcache-on` | pool + mémoire des jetons | 167 / 2 156 ms | 100 % | 21,2 |

`pool-on` et `authcache-off` ont la même configuration effective, mais un écart d'un facteur 3 : c'est la mesure du bruit de la machine. L'effet de la mémoire des jetons se lit le mieux sur les requêtes authentifiées. Pour `stock`, le p50 passe de **130 à 47 ms** et le p95 de **404 à 129 ms**. L'effet des réglages PostgreSQL n'est pas isolé : il est compris dans B.

## Tests

- `tests/unit/test_auth_cache.py` (7 tests) :
  - un jeton validé n'est pas renvoyé à Auth ;
  - un appelant ne peut pas modifier l'utilisateur mémorisé ;
  - un refus n'est jamais mémorisé ;
  - la mémoire expire, peut être désactivée et ne survit jamais au jeton ;
  - la capacité est bornée ;
  - `PG_POOL=0` désactive le pool.
- Tests d'intégration des étapes 2 à 5 avec le pool et la mémoire des jetons : 86 réussis, 3 ignorés (courses réservées aux bases isolées).
- Campagne officielle `scripts/test-commerce.ps1`, avec le volume chargé : **phases 2 et 3, 401 réussis** ; **phase 4, 46 réussis**, dont les redémarrages de PostgreSQL, Kafka et des services. Bilan : `PASS`. Les phases 2 et 3 prennent 16,6 min, contre 24 min avant le pool.
- CI : ruff, `tests/unit` et `services`, contrats, secrets et compose sont au vert.
