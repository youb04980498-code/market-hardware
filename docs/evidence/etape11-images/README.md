# Étape 11 : preuves, images produits par le DAM

Décision : [ADR 0020](../../ADR/0020-images-produits-par-le-dam.md).

## 11a : module DAM dans UnoPim

**Avant**
- UnoPim officiel, sans DAM. Il ne reste dans `public/themes/dam` que des fichiers d'interface, sans le code du module.
- MongoDB : 1 996 produits publiés, tous `source_system: UnoPim` et `validation_status: APPROVED`. 1 916 sont actifs, et aucun n'est sans révision PIM.

**Installation**
- `docker compose build unopim unopim-queue` : `Lock file operations: 1 install, 0 updates, 0 removals`. Seul `unopim/dam` v3.1.1 entre dans `composer.lock`.
- Au démarrage, l'entrypoint applique uniquement des migrations `dam_*`, de `create_dam_*` à `add_performance_indexes_to_dam_tables`.
- `scripts/configure-dam.py`, lancé deux fois, ne crée qu'un seul dossier `Root`.

**Après**

| Contrôle | Résultat |
|---|---|
| `GET /up` | 200 |
| `GET /admin/dam` sans session | 302 vers la connexion |
| Types d'attribut | `asset` ajouté aux types existants (`image`, `gallery`…) |
| API REST du DAM | `/api/v1/rest/assets`, `/directories`, `/linked-resource` présentes |
| Catalogue publié | 1 996 `READY`, **0 republié**, 0 tâche `ERROR`, 0 `PENDING` |
| `product-sync` | cycles complets en 200, `failures: 0` ; `--once` se termine avec le code 0 |

**Tests**
- `tests/integration/test_phase3.py` (PIM, publication, GraphQL) : tous réussis.
- `tests/integration/test_phase4.py`, routes de test activées le temps de la campagne (`COMMERCE_TESTING=1`, remis à `0` ensuite) : 43 réussis, 3 échecs sans lien avec le DAM.
  - `test_live_pim_price_change_preserves_purchase_snapshot` : c'est la limite déjà notée dans la matrice de conformité.
    - Le test arrête `product-sync` en plein cycle. Le verrou du catalogue (`sync_locks`) reste alors à l'ancien propriétaire pendant 5 minutes : constaté, expiration à 14 h 12 pour un arrêt vers 14 h 07.
    - Le `--once` du test est donc refusé.
    - Avec 1 996 produits, le worker est presque toujours en plein cycle, d'où un échec systématique. Lancé hors de ce délai, `--once` réussit.
    - Le test a bien remis le prix d'origine : 189 €.
  - `test_kafka_unavailable_then_restored_keeps_durable_event` et `test_crash_after_kafka_ack_redelivers_and_inbox_deduplicates` : course avec le `outbox-publisher`, qui tourne en continu. Ces tests ne passent ni par UnoPim ni par le catalogue.
- CI : ruff, 82 tests unitaires, `docker compose config`, recherche de secrets.

## 11b : visuels rangés dans le DAM et reliés aux produits

![Un visuel par catégorie](apercu-visuels.webp)

Le visuel montre la silhouette de la catégorie, la marque, le nom et une caractéristique clé, avec la mention « Visuel d'illustration, non contractuel » et le SKU. Tout vient de la fiche approuvée dans le PIM : aucune caractéristique n'est inventée. S'il manque un attribut, la ligne de caractéristique reste vide.

**Commandes**

```powershell
.\.venv\Scripts\python.exe data/seeds/product_visuals.py render   # PIM -> data/volume/generated/visuals (hors git)
.\.venv\Scripts\python.exe data/seeds/product_visuals.py import   # DAM, puis lien mh_images ; reprend où il s'était arrêté
.\.venv\Scripts\python.exe data/seeds/product_visuals.py verify
```

**Mesures**

| Étape | Résultat |
|---|---|
| `render` | 1 996 visuels WebP de 800 × 800, 36 Mo, environ 18 Ko chacun ; 12 min, dont la lecture du PIM |
| `import` | essai sur 3 produits, puis 1 993 envoyés et reliés en 24 min, au rythme limité d'UnoPim (environ 2 requêtes par seconde) |
| `import` relancé | 0 envoyé, 0 relié : tout était déjà fait |
| `verify` | 1 996 produits contrôlés, **0 problème** |
| Stockage du DAM | 39 Mo dans `storage/app/private/assets/Root/Produits` |
| Familles | `mh_images` ajouté aux 8 familles, **aucun attribut perdu** (comparaison avant/après) |
| Catalogue publié | 1 996 `READY`, **0 republication** depuis le début de l'import, 0 tâche `ERROR`, 0 `sync_errors` |

**Tests**
- `tests/unit/test_product_visuals.py` (12 tests) :
  - le rendu de chaque catégorie est déterministe, en WebP carré de moins de 60 Ko ;
  - la caractéristique clé vient des attributs, et rien n'est inventé s'ils manquent ;
  - lecture des valeurs du DAM ;
  - **cas négatif** : relier ou remplacer un visuel ne change pas le contenu approuvé.
- `tests/integration/test_product_visuals.py` (4 tests) :
  - chaque produit est relié à exactement son visuel ;
  - les médias sont rangés par catégorie, liés au produit et portent les deux étiquettes ;
  - aucune approbation n'est cassée et rien n'est publié ;
  - **l'API du DAM refuse un appel anonyme** (401).
- `tests/integration/test_phase3.py` : 18 sur 18, avec le worker permanent `product-sync` arrêté.
  - Avec ce worker en marche, 3 tests échouent : leur `product-sync --once` se dispute le verrou du catalogue avec lui. Son cycle prend le verrou produit par produit, et dure maintenant environ 45 s sur 60, à cause des 1 996 produits.
  - Même cause que la limite de la phase 4 : voir la matrice de conformité.
- CI : ruff (les deux nouveaux fichiers Python sont ajoutés à son périmètre), 94 tests unitaires, contrats, secrets, `docker compose config`.

## 11c : l'image est approuvée avec la fiche, puis publiée

**Chaîne**
1. `approve` crée une nouvelle révision par produit. Elle enregistre dans `mh_image_sha256` le SHA-256 du fichier présent dans le DAM, puis l'approuve. L'empreinte d'approbation couvre donc l'image.
2. `product-sync` télécharge le fichier par le lien signé du DAM et vérifie son SHA-256. Il l'écrit ensuite dans MinIO, sous `catalog-media/products/<SKU>/<sha16>.webp`, avec un compte limité à ce préfixe. Enfin, il ajoute `images` à la projection MongoDB.
3. La passerelle sert `/media/products/...` en lecture seule. GraphQL expose `Product.images {url alt width height}`.

**Mesures** ([`media-benchmark.json`](media-benchmark.json), `python scripts/benchmark-media.py`)

| | Résultat |
|---|---|
| Approbation | 1 993 nouvelles révisions en 55 min, plus 3 lors de l'essai ; environ 1,7 s par produit, au rythme limité d'UnoPim |
| Publication | `product-sync` suit le rythme de l'approbation : 1 996 produits `READY` avec image, **0 tâche `ERROR`**, 0 `PENDING`, 0 erreur de publication |
| Dossier `catalog-media` | 1 996 objets, 36,0 Mo, 18 Ko en moyenne |
| Une image par la passerelle | p50 3,3 ms, p95 4,6 ms (300 images différentes) |
| Page de 24 produits, sans cache | sans `images` : p50 18,95 ms, 6,2 Ko ; avec `images` : p50 19,09 ms, 9,2 Ko. **+0,1 ms (dans le bruit), +3 Ko** |

**Sécurité, vérifiée sur la plateforme**

| Essai | Résultat |
|---|---|
| Compte `catalog-media-writer` : écrire et relire sous `products/` | autorisé |
| Même compte : écrire hors de `products/`, supprimer, lister, lire le dossier du lakehouse | **refusé** (`AccessDenied`) |
| Anonyme sur MinIO : lister `catalog-media`, écrire | **403** |
| Passerelle : `PUT` et `DELETE` sur une image | **405** |
| Passerelle : `/media/products/` (liste) ; objet inconnu | 404 |
| Passerelle : `/media/lakehouse/...`, `../` | servis par la boutique (nginx, HTML), jamais par MinIO ; une barre oblique encodée est refusée par MinIO (400) |
| Réponse d'une image | `Content-Type: image/webp`, `Cache-Control: public, max-age=31536000, immutable`, `X-Content-Type-Options: nosniff`, en-têtes MinIO masqués ; les octets sont identiques au fichier du DAM |

**Tests**
- `tests/unit/test_product_media.py` (14 tests) :
  - dimensions lues dans l'en-tête (WebP avec et sans perte, PNG ; JPEG sans dimensions) ;
  - SVG, HTML, GIF et fichier vide refusés ;
  - adresse immuable ;
  - **cas négatifs** : fichier remplacé après approbation, fichier absent, fichier trop gros, aucun stockage configuré ;
  - **un lien sans empreinte ne publie rien et ne change pas une approbation existante** ;
  - le nombre d'empreintes doit correspondre au nombre de médias.
- `tests/integration/test_product_visuals.py` (6 tests), en plus de ceux de la 11b :
  - chaque approbation contient son image, et chaque produit publié la porte ;
  - l'image est servie en lecture seule et de façon immuable par la passerelle ;
  - **fichier remplacé dans le DAM après l'approbation** : `publish_images` le refuse, l'image publique reste l'ancienne, puis le fichier d'origine est restauré.
- `tests/integration/test_phase3.py` : 18 sur 18 avec le worker permanent arrêté (limite du verrou, voir la matrice). Ses révisions et approbations conservent l'image.
- `services/catalog-service/tests` : le schéma GraphQL correspond au contrat régénéré, qui n'a reçu qu'un ajout.
- CI : ruff, 438 tests unitaires et de services, contrats OpenAPI, secrets, `docker compose config`.
