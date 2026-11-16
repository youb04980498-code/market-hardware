# ADR 0015 : tenue de charge Black Friday

Statut : **implémenté et mesuré**, en deux parties.
- **6a** : connexions PostgreSQL, validations de jeton, réglages PostgreSQL.
- **6b** : cache et processus multiples du catalogue, file d'attente de commande, mode Black Friday.

Les chiffres de la 6a ont été **refaits** avec le générateur corrigé (voir « Correction de mesure »). La limite par utilisateur est reportée (voir plus bas).

**À valider par le propriétaire du dépôt** :
- la bibliothèque commune `market_common` reçoit un pool de connexions (`pooled_connection`, utilisé par `transaction()` et par l'écriture des journaux techniques) et une mémoire courte des validations de jeton ;
- une nouvelle dépendance, `psycopg-pool==3.3.3`, entre dans les images auth, orders, stock, payments et dans les workers bâtis sur `market_common` ;
- PostgreSQL reçoit des réglages explicites dans `docker-compose.yml` ;
- 6b, catalogue : cache Redis des réponses GraphQL publiques, invalidé par product-sync (nouvelle dépendance `redis==7.4.1` dans l'image catalogue/product-sync) ; 4 processus uvicorn ; mode multiprocessus des métriques Prometheus dans `market_common.telemetry`, actif seulement si `PROMETHEUS_MULTIPROC_DIR` est défini ;
- 6b, Orders : au plus 8 commandes simultanées par processus, puis `429 CHECKOUT_QUEUE` avec `Retry-After`. Le gestionnaire d'erreurs de `market_common` transmet désormais les en-têtes des `HTTPException`. La boutique réessaie seule la même tentative.

## Contexte

Le scénario `data/volume/generated/scenarios/black-friday.json` fixe trois niveaux de charge :
- **nominal**, 27,2 requêtes/s (heure de pointe moyenne) ;
- **burst**, 49 requêtes/s (ouverture des ventes flash) ;
- **stress**, 245 requêtes/s.

Le trafic se répartit en 80 % de navigation catalogue, 15 % de validations de panier et 5 % de commandes. `scripts/load-test.py` rejoue ce trafic à travers la passerelle réelle, avec de vrais jetons, à débit imposé (modèle ouvert) : une plateforme saturée ne ralentit pas le générateur, ses files d'attente grossissent.

**Avant cette étape**, la plateforme ne tenait pas le niveau nominal. Mesuré avec le générateur corrigé, depuis le réseau Docker :
- 59 à 86 % de succès ;
- latence médiane de 5,6 à 6 s ;
- en burst, 15 % de succès seulement (expirations du catalogue en cascade).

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

## Décision (6b)

4. **Cache des réponses du catalogue**, dans Redis.
   - Il ne concerne que les lectures GraphQL anonymes et sans erreur, soit 80 % du trafic, identiques pour tous.
   - La clé combine la génération du catalogue et l'empreinte du corps de requête.
   - Durée : `CATALOG_CACHE_SECONDS`, 60 s par défaut.
   - product-sync incrémente la génération autour de chaque publication : le produit est masqué pendant la publication, puis publié. Toutes les clés sont alors manquées d'un coup. La durée de vie borne le retard si une incrémentation se perd.
   - MongoDB et Neo4j restent la référence. Une panne de Redis coupe le cache 30 s, sans jamais faire échouer une lecture.
   - **Leçon mesurée** : un délai Redis dépassé ne coupe plus le cache. Sous charge, la boucle d'événements saturée faisait passer Redis pour lent ; le cache se coupait, et toutes les lectures retombaient sur MongoDB au pire moment. Désormais, un délai dépassé fait seulement passer cette requête-là.
5. **4 processus pour le catalogue** (`CATALOG_WORKERS`). Un processus Python plafonnait vers 80 requêtes/s sans cache (236 avec cache) ; 4 processus en servent 370 depuis le cache. Les métriques de tous les processus sont agrégées dans un `tmpfs`, vidé à chaque démarrage.
6. **File d'attente virtuelle à la commande.**
   - Chaque processus Orders admet au plus `ORDERS_CHECKOUT_CONCURRENCY` commandes simultanées (8 par défaut). La commande est la requête la plus lourde : elle enchaîne réservation, paiement et confirmation.
   - Au-delà de `ORDERS_CHECKOUT_WAIT_SECONDS` (1 s) d'attente, la réponse est `429 CHECKOUT_QUEUE`, avec un `Retry-After` aléatoire de 2 à 5 s pour étaler les retours.
   - La boutique affiche « Forte affluence : vous êtes dans la file d'attente » et renvoie **la même tentative** (même clé d'idempotence), jusqu'à 20 fois : jamais de double commande.
   - La navigation n'est pas concernée.
7. **Mode Black Friday** (`scripts/black-friday-mode.py on|off`) :
   - il coupe d'abord l'analytique, la charge non critique la plus lourde ; l'API analytique garde sa dernière version complète ;
   - il préchauffe le cache avec les requêtes exactes de la boutique, vérifiées octet par octet contre `JSON.stringify`. Cela couvre l'accueil, les 10 premières pages, chaque catégorie, ainsi que les fiches et pièces compatibles des 25 offres phares ;
   - il vérifie que tout est servi par le cache.
8. **Limite par utilisateur : reportée.** Sur une seule machine, avec deux comptes de développement et une authentification limitée par IP, elle ne peut pas être mesurée honnêtement. C'est aussi une politique de passerelle (Traefik, `sourceCriterion` par jeton) à décider avec le propriétaire du dépôt. La passerelle limite déjà chaque IP à 100 requêtes/s, et la file d'attente protège la commande.

## Alternatives écartées

- **PgBouncer**, prévu au départ. Il supprime le coût côté serveur, mais chaque transaction s'authentifierait encore auprès de lui : SCRAM, dans un processus unique. Il faut aussi un conteneur de plus et la gestion des mots de passe des 8 rôles. Le pool dans le processus supprime les deux coûts, sans nouvelle pièce. PgBouncer redeviendra utile si les processus multiples de la 6b multiplient les pools au-delà de la limite de connexions.
- **Faire valider les jetons localement par chaque service**, signature seule, sans appel à Auth. Une déconnexion ne serait alors jamais vue avant l'expiration du jeton (15 min). La mémoire de 30 s borne ce délai.
- **`synchronous_commit=off`**. Des commandes payées pourraient être perdues en cas de panne.
- **Cache par objet (produit par produit) plutôt que par réponse.** Il faudrait toujours analyser et exécuter chaque requête GraphQL, or c'était ce travail qui saturait le processus.
- **Répliques Docker derrière Traefik**, au lieu de processus multiples. Le fournisseur fichier de Traefik résout un seul nom d'hôte, et les métriques seraient éclatées entre répliques sans agrégation. Les processus uvicorn partagent le port, et leurs métriques sont agrégées.

## Conséquences et mesures

Détail et données brutes : `docs/evidence/etape6-charge/`.

### Bilan

- **Nominal, configuration finale** : 99,9 % de succès, p50 de **51 ms**, p95 de 535 ms. Au départ : 59 à 86 % de succès et 5,6 à 6 s de médiane.
- **Burst** : 98,1 à 99,7 % de succès, p50 de 67 à 79 ms. Au départ : 15 % de succès.
- **Stress** : non mesurable sur un seul PC (voir plus bas).

### Correction de mesure

Le premier générateur envoyait toutes ses requêtes par **un seul client HTTP asynchrone** (`httpx`), depuis l'hôte. Au-delà de quelques centaines de requêtes en vol, ce client faisait lui-même la queue. En burst, il affichait 49 requêtes/s envoyées, alors que le journal d'accès de Traefik n'en recevait qu'environ 15, servies en 155 ms côté serveur. Les médianes de 30 à 75 s mesurées alors venaient du générateur. Une sonde lancée pendant la charge répondait en 13 à 20 ms.

Le générateur répartit maintenant le débit sur plusieurs processus, chacun avec son propre client, et s'exécute **dans le réseau Docker**. Les chiffres de la 6a ci-dessous ont été refaits ainsi. Les premiers sont archivés dans `generateur-v1/`, avec leur biais.

### 6a (comparaison alternée, catalogue dans son état de la 6a)

| Niveau | A = origine | B = 6a |
|---|---|---|
| Nominal, 2 tours : succès | 85,9 % / 59,4 % | **100 % / 99,9 %** |
| Nominal : réussies/s | 21,7 / 15,0 | **27,5 / 27,5** |
| Nominal : p50 | 5,6 s / 6,0 s | **0,23 s / 1,2 s** |
| Burst : succès | 14,9 % | 23,7 % (le catalogue sature) |

Les nouvelles connexions PostgreSQL passent de 59/s à 0,5/s, et le CPU de PostgreSQL de 380 % à 55 %. L'effet des réglages PostgreSQL seuls n'est pas isolé.

### 6b, catalogue (comparaison alternée en burst, 49 req/s)

| | A = 6a (sans cache, 1 processus) | B = 6b (cache, 4 processus) |
|---|---|---|
| Tour 1 : réussies/s, succès | 9,3/s, 24,0 % | **46,9/s, 98,1 %** |
| Tour 1 : p50 / p95 | 15 s (expiration) | **79 ms / 2,6 s** |
| Tour 2 : réussies/s, succès | 9,9/s, 25,4 % | **47,2/s, 99,7 %** |
| Tour 2 : p50 / p95 | 15 s (expiration) | **67 ms / 0,92 s** |

**Le burst des ventes flash est tenu.**

### Niveau stress (245 req/s) : non mesurable sur cette machine

- **Depuis une seule IP**, la passerelle limite à 100 req/s et retarde l'excédent : c'est cette protection qui est mesurée.
- **Depuis 4 conteneurs** (4 IP), le PC (12 cœurs logiques) sature. Les générateurs consomment à eux seuls environ 330 % de CPU, et le reste de la plateforme le reste. On obtient 10 % de succès, en variante A comme en variante B.
- Ce niveau demande un générateur sur une autre machine.
- Capacité mesurée du catalogue servi par le cache : 370 req/s avec 4 processus, p95 de 162 ms. Le trafic du scénario au niveau stress demanderait environ 196 req/s de catalogue.
