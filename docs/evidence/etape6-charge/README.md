# Étape 6 : preuves, tenue de charge Black Friday

Plateforme complète sous Docker Desktop (Windows, 12 cœurs logiques), base applicative chargée avec le volume (200 000 commandes, 279 378 colis). Décision : [ADR 0015](../../ADR/0015-tenue-de-charge-black-friday.md).

## Méthode

`scripts/load-test.py` rejoue le trafic du scénario Black Friday (`data/volume/generated/scenarios/black-friday.json`) à travers la passerelle réelle.
- **Débit imposé (modèle ouvert)**, avec des arrivées de Poisson et une graine fixe.
- **Trafic** :
  - 80 % de navigation : listes GraphQL, fiche produit, pièces compatibles, stock ;
  - 15 % de validations de panier ;
  - 5 % de commandes, passées avec les vrais comptes de développement dans un entrepôt `TEST` créé pour l'exécution.
- **Niveaux** : nominal 27,2 req/s, burst 49 req/s, stress 245 req/s.
- **60 s d'envoi**, puis le vidage des réponses en attente. Une requête qui dépasse 15 s compte comme expirée.
- **Exécution depuis le réseau Docker** (`--base http://traefik:80`), avec 8 processus clients :

```bash
docker compose --profile commerce run --rm --no-deps -v "$PWD:/repo" -w /repo --entrypoint python orders \
    scripts/load-test.py --base http://traefik:80 --processes 8 --level burst --label <nom>
```

- **Comparaisons alternées** (A, B, A, B), avec les services, et PostgreSQL si besoin, recréés entre chaque variante. La machine est bruitée : deux exécutions identiques peuvent différer d'un facteur 3.

## Bilan : état final de l'étape 6, sur les trois niveaux

| Niveau | Réussies/s | Succès | p50 | p95 | Fichier |
|---|---|---|---|---|---|
| Nominal (27,2 req/s) | 27,6 | **99,9 %** (un `429 CHECKOUT_QUEUE`, réessayé seul par la boutique) | **51 ms** | **535 ms** | `load-6b-final-nominal.json` |
| Burst (49 req/s) | 46,9 à 47,2 | **98,1 à 99,7 %** | **67 à 79 ms** | 0,9 à 2,6 s | `load-cat-B*-burst.json` |
| Stress (245 req/s) | non mesurable sur cette machine | | | | voir plus bas |

Au départ, avec le même générateur : 59 à 86 % de succès et un p50 de 5,6 à 6 s au niveau nominal, 15 % de succès en burst.

## Correction de mesure : le premier générateur faisait lui-même la queue

La première version lançait toutes ses requêtes par **un seul client `httpx` asynchrone**, depuis l'hôte. Les mesures faites avec elle sont archivées dans [`generateur-v1/`](generateur-v1/). Elles ne doivent pas être lues comme des latences de la plateforme.

Le diagnostic, pendant un burst, est sans ambiguïté :

| Observation pendant la charge | Valeur |
|---|---|
| Débit annoncé par le générateur | 49 req/s |
| Débit reçu par Traefik (journal d'accès) | **environ 15 req/s** |
| Durée côté serveur, catalogue (journal Traefik) | p50 155 ms, p95 443 ms |
| Durée côté serveur, Orders | p50 246 ms |
| Sonde neuve via Traefik, à +45 s | **13 à 20 ms** |
| Médiane affichée par le générateur | 30 à 75 s |

Le client unique faisait la queue au-delà de quelques centaines de requêtes en vol. Le générateur répartit maintenant le débit sur plusieurs processus, chacun avec son propre client, et le journal de Traefik confirme que le débit envoyé arrive bien. La comparaison de la 6a a été **refaite** dans ces conditions (ci-dessous).

## 6a : connexions PostgreSQL et validations de jeton

**Diagnostic** (CPU des conteneurs, `pg_stat_database`, échantillons de `pg_stat_activity`) :
- 59 nouvelles connexions PostgreSQL par seconde sous charge nominale ;
- PostgreSQL à 380 % de CPU, alors que les requêtes prennent 0,1 ms ;
- les requêtes en cours étaient surtout l'insertion des journaux techniques et la lecture de session d'Auth, qui payaient chacune une connexion neuve.

Comparaison alternée :
- **A** = origine : `PG_POOL=0`, `AUTH_CACHE_SECONDS=0`, PostgreSQL par défaut ;
- **B** = 6a.

Le catalogue est dans son état de la 6a dans les deux cas. Données : `load-6a-*.json`.

| Mesure | A, tour 1 | B, tour 1 | A, tour 2 | B, tour 2 |
|---|---|---|---|---|
| Nominal : réussies/s | 21,7 | **27,5** | 15,0 | **27,5** |
| Nominal : succès | 85,9 % | **100 %** | 59,4 % | **99,9 %** |
| Nominal : p50 | 5 603 ms | **230 ms** | 5 993 ms | **1 217 ms** |
| Nominal : p95 | 12 204 ms | **2 591 ms** | 15 045 ms | **4 960 ms** |

| Burst | A | B |
|---|---|---|
| Réussies/s | 5,8 | 9,2 |
| Succès | 14,9 % | 23,7 % |

Avec le pool, les nouvelles connexions passent de 59/s à 0,5/s, et le CPU de PostgreSQL de 380 % à 55 %. **Le niveau nominal est tenu** (100 % de succès). Le burst ne l'est pas : le catalogue sature, et les paniers et commandes, qui le consultent, échouent avec lui.

## 6b : catalogue

**Diagnostic** :
- `catalog-graphql` tournait sur un seul processus Python : environ 80 req/s sans cache ;
- le premier cache se coupait lui-même sous charge : la boucle d'événements saturée faisait dépasser leur délai aux lectures Redis, ce qui coupait le cache 30 s. Désormais, seule une vraie panne de Redis le coupe.

Capacité en boucle fermée, sur la requête de liste servie par le cache, avec 32 clients depuis le réseau Docker :

| Processus | Débit | p50 | p95 | Servies par le cache |
|---|---|---|---|---|
| 1 | 236 req/s | 125 ms | 215 ms | 99 % |
| 4 | **370 req/s** | 81 ms | 162 ms | 100 % |

Comparaison alternée en burst :
- **A** = 6a : sans cache, 1 processus ;
- **B** = cache et 4 processus.

Données : `load-cat-*-burst.json`.

| Burst (49 req/s) | A, tour 1 | B, tour 1 | A, tour 2 | B, tour 2 |
|---|---|---|---|---|
| Réussies/s | 9,3 | **46,9** | 9,9 | **47,2** |
| Succès | 24,0 % | **98,1 %** | 25,4 % | **99,7 %** |
| p50 | 15 s (expiration) | **79 ms** | 15 s (expiration) | **67 ms** |
| p95 | 15 s | **2,6 s** | 15 s | **0,92 s** |

**Le burst des ventes flash est tenu.**

## Niveau stress (245 req/s) : limite de la machine de test

| Exécution | Réussies/s | Succès | Lecture |
|---|---|---|---|
| Une seule IP, A / B (`load-cat-*-stress.json`) | 13,5 / 22,0 | 10,6 % / 30,6 % | La passerelle limite chaque IP à 100 req/s et retarde l'excédent (2 695 / 211 refus `429`) : on mesure la protection. |
| 4 conteneurs, 4 IP, A / B (`load-multi-*-stress.json`) | 15,9 / 18,1 | 10,3 % / 10,7 % | Le PC sature : les générateurs prennent environ 330 % de CPU, le catalogue 180 %, Orders 95 %, Traefik 70 %. Une lecture du catalogue en cache met 0,17 s juste après la charge, mais 42 s pendant. |

Ce niveau ne peut pas être évalué avec le générateur et la plateforme sur le même PC. Il faut un générateur sur une autre machine. D'après les capacités mesurées, le trafic du scénario demanderait au catalogue environ 196 req/s, pour 370 req/s disponibles depuis le cache.

## File d'attente de commande et mode Black Friday

- `ORDERS_CHECKOUT_CONCURRENCY=8` par processus Orders. Au-delà d'1 s d'attente, la réponse est `429 CHECKOUT_QUEUE` avec un `Retry-After` de 2 à 5 s, et la boutique renvoie seule la même tentative.
- **Tests** :
  - `services/orders-service/tests/test_admission.py` : file pleine, refus avec délai, place rendue après un échec, en-tête transmis au client ;
  - `ui/src/shared/checkoutQueue.test.ts` : réessai de la même tentative après le délai annoncé, aucun réessai pour une autre erreur, abandon après le nombre d'essais permis.
- **`python scripts/black-friday-mode.py on`** :
  - analytique coupée ;
  - 69 requêtes de la boutique préchauffées, **69/69 servies par le cache** au second passage ;
  - corps de requête identique, octet pour octet, à `JSON.stringify` du navigateur.

## Tests de non-régression

- `tests/unit/test_auth_cache.py` (7 tests) : mémoire des jetons et interrupteur du pool.
- `services/catalog-service/tests/test_response_cache.py` (5 tests) :
  - lectures anonymes identiques calculées une seule fois ;
  - lectures authentifiées et réponses en erreur jamais mises en cache ;
  - invalidation par génération ;
  - panne de Redis tolérée ;
  - délai dépassé sans coupure du cache.
- Tests d'intégration des étapes 2 à 5 : 86 réussis, 3 ignorés.
- Campagne officielle `scripts/test-commerce.ps1`, plateforme 6b, volume chargé : **phases 2 et 3, 409 réussis ; phase 4, 46 réussis**, dont les commandes concurrentes, la course pour la dernière unité et les redémarrages. Bilan : `PASS`.
- CI : ruff, `tests/unit` et `services` (360), contrats, secrets et compose sont au vert ; côté interface, lint, typecheck, 37 tests et build.
