# ADR 0015 : tenue de charge Black Friday

Statut : **partie 6a implémentée et mesurée** (connexions PostgreSQL, validations de jeton, réglages PostgreSQL). La partie 6b (catalogue, processus multiples, limite par utilisateur, file d'attente, mode dégradé) suivra dans un second temps.

**À valider par le propriétaire du dépôt** :
- la bibliothèque commune `market_common` reçoit un pool de connexions (`pooled_connection`, utilisé par `transaction()` et par l'écriture des journaux techniques) et une mémoire courte des validations de jeton ;
- une nouvelle dépendance, `psycopg-pool==3.3.3`, entre dans les images auth, orders, stock, payments et dans les workers bâtis sur `market_common` ;
- PostgreSQL reçoit des réglages explicites dans `docker-compose.yml`.

## Contexte

Le scénario `data/volume/generated/scenarios/black-friday.json` fixe trois niveaux de charge :
- **nominal**, 27,2 requêtes/s (heure de pointe moyenne) ;
- **burst**, 49 requêtes/s (ouverture des ventes flash) ;
- **stress**, 245 requêtes/s.

Le trafic se répartit en 80 % de navigation catalogue, 15 % de validations de panier et 5 % de commandes. `scripts/load-test.py` rejoue ce trafic à travers la passerelle réelle, avec de vrais jetons, à débit imposé (modèle ouvert) : une plateforme saturée ne ralentit pas le générateur, ses files d'attente grossissent.

**Avant cette étape**, la plateforme ne tenait pas le niveau nominal :
- latence médiane de **7,1 s** et p95 de 34 s ;
- en burst, médiane de 57 s et 6 % d'erreurs (`AUTH_UNAVAILABLE`, `CATALOGUE_UNAVAILABLE`) ;
- le niveau stress, lui, n'a pas fini de se vider en 10 minutes.

Ce qu'on observe sous charge nominale :
- **PostgreSQL à 380 % de CPU** alors que ses tables métier sont petites et que les requêtes prennent 0,1 ms ;
- **59 nouvelles connexions par seconde**. `market_common.connection()` ouvrait une connexion par transaction, et chaque requête HTTP en ouvrait au moins une de plus, pour sa ligne de journal technique. Chaque connexion coûte un processus serveur, une authentification SCRAM-SHA-256 et la recompilation des fonctions de trigger PL/pgSQL qu'elle touche, car ce cache est propre à chaque processus serveur. Les échantillons de `pg_stat_activity` montraient surtout l'insertion des journaux techniques et la lecture de session d'Auth, deux requêtes triviales qui payaient ce coût ;
- **un appel HTTP à Auth par requête authentifiée**, plus une lecture de session.

## Décision (6a)

1. **Pool de connexions par processus**, dans `market_common`, avec `psycopg_pool`.
   - `transaction()` et l'écriture des journaux techniques empruntent une connexion déjà ouverte. Le contrat ne change pas : validation à la fin du bloc, annulation sur exception. Les paramètres de transaction (`set_config(..., true)`) restaient déjà locaux à la transaction.
   - Le pool contient au plus `PG_POOL_MAX` connexions (10 par défaut), soit environ 60 pour toute la plateforme, sous la limite de 100.
   - Un pool plein fait attendre l'appelant `PG_POOL_TIMEOUT` secondes, puis le refuse en `503 DATABASE_UNAVAILABLE`. La concurrence vers la base est ainsi bornée, au lieu d'ouvrir jusqu'à épuisement.
   - Une connexion est vérifiée avant chaque prêt, ce qui couvre le redémarrage de PostgreSQL.
   - `PG_POOL=0` rétablit le comportement d'origine.
   - **`connection()` est inchangée** : un healthcheck de compose l'appelle sans bloc `with`. Le pool est donc exposé par une nouvelle fonction, `pooled_connection()`.
2. **Mémoire courte des validations de jeton**, côté services appelants (`market_common.authenticated`).
   - Seules les validations réussies sont gardées, indexées par une empreinte du jeton, pendant `AUTH_CACHE_SECONDS` (30 s par défaut, 0 pour désactiver), jamais au-delà de l'expiration du jeton.
   - La signature et l'expiration sont toujours vérifiées à chaque requête.
   - La mémoire est bornée à 20 000 entrées.
   - **Compromis à valider** : une session révoquée (déconnexion, compte désactivé) peut rester acceptée par les autres services pendant au plus 30 s.
3. **Réglages PostgreSQL** dans compose, au lieu des valeurs par défaut :
   - `shared_buffers` passe de 128 Mo à 1 Go et `work_mem` de 4 à 8 Mo ;
   - `max_wal_size` à 2 Go et `random_page_cost` à 1,1 (disque SSD) ;
   - `commit_delay` à 200 µs, pour grouper les écritures du journal de commits simultanés. `synchronous_commit` reste activé : la durabilité ne change pas ;
   - `shm_size` à 256 Mo, pour les requêtes parallèles.

   Chaque valeur est surchargeable par variable d'environnement.

## Alternatives écartées

- **PgBouncer**, prévu au départ. Il supprime le coût côté serveur, mais chaque transaction s'authentifierait encore auprès de lui : SCRAM, dans un processus unique. Il faut aussi un conteneur de plus et la gestion des mots de passe des 8 rôles. Le pool dans le processus supprime les deux coûts, sans nouvelle pièce. PgBouncer redeviendra utile si les processus multiples de la 6b multiplient les pools au-delà de la limite de connexions.
- **Faire valider les jetons localement par chaque service**, signature seule, sans appel à Auth. Une déconnexion ne serait alors jamais vue avant l'expiration du jeton (15 min). La mémoire de 30 s borne ce délai.
- **`synchronous_commit=off`**. Des commandes payées pourraient être perdues en cas de panne.

## Conséquences et mesures

Détail et données brutes : `docs/evidence/etape6-charge/`.

Comparaison alternée sur la même machine (A = comportement d'origine, B = 6a) :

- **Niveau nominal (27,2 req/s), tenu.**
  - Tout est servi : 26,7 réponses réussies par seconde, contre 15 à 20 avant.
  - 100 % de succès, contre 94 %.
  - p50 de **84 ms** (contre 4,8 à 8,9 s), p95 de **0,65 s** (contre 16 à 51 s) et p99 de 1,2 s.
- **Burst (49 req/s), pas encore tenu.**
  - Plus aucune erreur (100 % de succès, contre 97,5 %) et 25,2 réponses réussies par seconde (contre 18,3).
  - Médiane de 20 s, contre 41 s.
  - La plateforme plafonne vers 25 réponses/s : le goulot est désormais le catalogue. `catalog-graphql` tourne sur un seul processus Python saturé, et MongoDB est à 100 %. C'est la cible de la 6b.
- **Effets sur PostgreSQL** : les nouvelles connexions passent de 59/s à 0,5/s, et son CPU de 380 % à 55 % sous charge nominale.
- **Bruit de la machine** : deux exécutions identiques ont varié d'un facteur 3. Seule la comparaison alternée fait foi. L'effet des réglages PostgreSQL seuls n'est pas isolé.
