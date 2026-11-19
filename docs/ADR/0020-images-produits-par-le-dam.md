# ADR 0020 : images produits par le DAM d'UnoPim

Statut : **en cours**.
- **11a, implémentée** : module DAM installé dans UnoPim.
- **11b, implémentée** : 1 996 visuels générés, rangés dans le DAM et reliés à leur produit.
- **11c, implémentée** : l'image fait partie de l'approbation ; `product-sync` la publie dans MinIO, la passerelle la sert sous `/media/`, et GraphQL l'expose.
- **Liste des produits dans UnoPim** : l'API REST ne permet pas de rendre un attribut utilisable dans la grille, donc `mh_images` était absent de « Gérer les colonnes ». Les colonnes « Image » et « Name » par défaut lisent les attributs de démonstration `image` et `name`, que nos produits ne remplissent pas. `configure-dam.py` lance `infrastructure/unopim/configure-product-grid.php`, qui rend `mh_images`, `mh_name`, `mh_brand`, `mh_category` et `mh_price_cents` utilisables dans la grille, puis enregistre la vue partagée « Market Hardware : photos ». Les valeurs des produits ne sont pas touchées.
- **11e, dépôt marketing et vraies photos** : l'équipe marketing dépose ses photos dans un dossier, nommées par la référence de l'article. Un pivot `redirections.csv` donne à un article la photo d'un autre sans la stocker deux fois. `data/seeds/product_photos.py ingest` range chaque photo dans le DAM (`Root/Marketing/<catégorie>`), la relie à la fiche et crée une révision approuvée qui lie son empreinte ; `product-sync` la publie sans changement de code. Voir le [guide de dépôt](../GUIDE-DEPOT-PHOTOS.md). Les photos de démonstration sont de vraies photos sous licence Creative Commons (Openverse), gardées en local avec leurs crédits ; elles ne sont pas committées.
- **11d, faite** : affichage dans la boutique (carte, fiche produit, panier) et dans l'admin (vignette du catalogue, image dans le détail). Le navigateur n'affiche qu'une adresse relative de la forme `/media/products/<SKU>/<fichier>` ; toute autre valeur, externe ou avec `..`, retombe sur l'illustration générique. Le serveur de développement Vite relaie `/media` vers la passerelle.

**À valider par le propriétaire du dépôt** :
- **Images d'UnoPim construites en local.** Les services `unopim`, `unopim-queue` et `unopim-scheduler` tournent sur des images construites à partir des images officielles, toujours épinglées par empreinte, plus le module officiel `unopim/dam` 3.1.1 (licence MIT). Recette : [`infrastructure/unopim/Dockerfile`](../../infrastructure/unopim/Dockerfile).
- **Ajouts dans la base du PIM.** L'entrypoint d'UnoPim crée les tables `dam_*` à chaque démarrage. Ce sont uniquement des ajouts : aucune table existante n'est modifiée.
- **Nouveau script** `scripts/configure-dam.py`, appelé par `start-catalog.ps1` après `configure-catalog.py`. Idempotent, il :
  - crée le dossier racine du DAM et copie ses vignettes par défaut ;
  - ajoute au robot d'intégration 16 droits de l'API du DAM, sans aucun droit de suppression. Ses droits existants ne changent pas ([`grant-dam-api.php`](../../infrastructure/unopim/grant-dam-api.php)).
- **Nouvel attribut PIM `mh_images`**, de type `asset`, dans le groupe général des 8 familles. Il reste hors de l'empreinte d'approbation (11b).
- **Nouvelle dépendance de développement** : `pillow==12.0.0`, pour générer les visuels. La police Inter (licence SIL OFL 1.1) est versionnée dans `data/seeds/fonts/` : la police intégrée à Pillow n'a pas les lettres accentuées.
- **`product-sync` (11c)** :
  - `pim.py` : `to_document` ajoute `images` (identifiant du média et SHA-256) seulement si la fiche porte les deux attributs `mh_images` et `mh_image_sha256`. Une fiche sans image garde exactement son empreinte d'approbation d'avant ;
  - `approve()` calcule l'empreinte des fichiers liés depuis le DAM ;
  - `download()` suit le lien signé du DAM ;
  - nouveau module `media.py` ; `main.py` publie les images avant d'écrire la projection.
- **Nouvelle dépendance** de l'image catalogue/product-sync : `minio==7.2.18` (SDK officiel ; ses dépendances sont ajoutées au verrou, sans aucun autre changement).
- **MongoDB** : propriété `images` ajoutée au validateur, appliquée par `collMod`. Rien d'autre ne change, et `additionalProperties` reste tel quel.
- **Contrat GraphQL** : `Product.images: [ProductImage!]!` et un nouveau type `ProductImage` (`url`, `alt`, `width`, `height`). C'est un ajout pur.
- **MinIO** : dossier `catalog-media`, en lecture anonyme des seuls objets `products/*`, sans liste ni écriture. Compte `catalog-media-writer` pour `product-sync`, limité à lire et écrire `catalog-media/products/*` ([`scripts/configure-media.py`](../../scripts/configure-media.py), idempotent ; secrets dans `.env`).
- **Traefik** : route `catalogue-media`, `GET` et `HEAD` seulement sous `/media/products/`, réécrite vers MinIO, avec `nosniff` et sans les en-têtes propres à MinIO.
- **Republication** : les 1 996 produits sont republiés une fois, y compris les 42 produits V3. Leurs fichiers source ne changent pas, mais leur version de publication avance d'un cran.

## Contexte

La boutique n'a aucune image produit, et l'admin affiche une icône « image non fournie ». UnoPim est la source de vérité du catalogue : les 1 996 produits publiés viennent tous d'UnoPim (`source_system: UnoPim`, `validation_status: APPROVED`). Les images doivent suivre le même chemin. Elles sont gérées et approuvées dans le PIM, et `product-sync` les publie. La boutique ne les lit jamais directement dans UnoPim.

## Décision

1. **Le DAM officiel d'UnoPim**, plutôt qu'un DAM séparé ou un simple dossier MinIO.
   - Ce que le module apporte :
     - médias rangés en dossiers, avec métadonnées et étiquettes ;
     - type d'attribut `asset`, qui relie un produit à ses médias ;
     - API REST (`/api/v1/rest/assets`, `/directories`, `/linked-resource`).
   - La version 3.x vise la base installée : Laravel 13 et PHP 8.4.
2. **Installation minimale.**
   - Avec `composer require`, seul `unopim/dam` entre dans `composer.lock` : 1 installation, 0 mise à jour, 0 suppression.
   - Le même Dockerfile sert pour l'image web et pour l'image de la file d'attente. Les travaux du DAM (vignettes) tournent dans le worker. Composer est copié depuis l'image web épinglée, l'image de la file d'attente n'en ayant pas.
3. **Les travaux du DAM restent sur la file `default`**, déjà traitée par le worker existant. Aucune file dédiée n'est ajoutée.
4. **Les visuels sont générés, sans photos de fabricants.**
   - Les photos des fabricants et des sites marchands sont protégées. Le catalogue source (Kaggle) n'a pas d'images.
   - Chaque visuel est généré à partir de la fiche (silhouette de la catégorie, marque, nom, caractéristique clé) et marqué « visuel d'illustration » dans le DAM. Choix validé le 17/11/2026.
5. **Les visuels sont rangés et reliés dans le DAM** (11b, `data/seeds/product_visuals.py`).
   - **`render`** lit chaque fiche du PIM et écrit une image WebP de 800 × 800, environ 18 Ko. Le rendu est déterministe.
   - **`import`** :
     - envoie les images par lots de 20 dans `Root/Produits/<catégorie>` ;
     - les étiquette `visuel-illustration` et `source-generee` ;
     - écrit l'identifiant du média dans `mh_images`.
     L'import reprend où il s'était arrêté : un produit déjà relié est sauté, et un fichier déjà présent dans le DAM est réutilisé.
   - **`verify`** contrôle que chaque produit est relié à exactement un média, et que ce média porte son SKU.
6. **En 11b, `mh_images` reste hors de l'approbation.** `product_sync.pim.to_document` ne lit que les champs communs et les attributs `mh_spec_*`. Relier un visuel ne change donc ni l'empreinte approuvée, ni ce qui est publié. C'est la 11c qui fera entrer l'image dans le contenu approuvé, avec une nouvelle révision par produit.

7. **L'image fait partie du contenu approuvé (11c).**
   - L'approbation enregistre dans `mh_image_sha256` l'empreinte SHA-256 du fichier présent dans le DAM, et `to_document` l'inclut dans l'empreinte d'approbation.
   - À la publication, `product-sync` télécharge le fichier et **refuse de le publier si son empreinte a changé**. Un fichier remplacé dans le DAM après l'approbation n'atteint donc jamais la boutique : il faut une nouvelle approbation. Le travail passe en erreur et sera retenté.
   - Seuls WebP, PNG et JPEG sont acceptés, reconnus par leurs premiers octets et non par le nom du fichier, dans la limite de 5 Mo.
8. **Des adresses immuables.**
   - Clé `products/<SKU>/<16 premiers caractères du SHA-256>.<extension>`, servie avec `Cache-Control: public, max-age=31536000, immutable`.
   - Une nouvelle image a une nouvelle adresse : aucun cache n'est à purger, et l'ancienne image reste lisible pour les pages déjà chargées.
9. **La boutique ne lit jamais UnoPim.** Le PIM n'est sollicité qu'à l'approbation et à la publication, jamais par le trafic public, y compris au pic du Black Friday.

## Alternatives écartées

- **DAM séparé** (ResourceSpace, Pimcore) : une base, des comptes et un lien de plus à maintenir avec UnoPim, pour un besoin que le module officiel couvre.
- **Attribut `image` ou `gallery` natif d'UnoPim, sans DAM** : il n'offre ni médiathèque, ni réutilisation d'un média entre produits, ni métadonnées de droits.
- **Images servies directement par UnoPim à la boutique** : le PIM serait exposé au trafic public, y compris au pic du Black Friday, et des images non approuvées pourraient être vues.
- **Utiliser le compte root de MinIO dans `product-sync`**, comme le fait l'analytique : un worker du catalogue pourrait alors lire et effacer le lakehouse. Un compte dédié, limité à `catalog-media/products/*`, suffit.
- **Lier le média sans son empreinte** : un fichier remplacé dans le DAM changerait l'image publiée sans aucune approbation.

## Conséquences et mesures

Détail : [`docs/evidence/etape11-images/README.md`](../evidence/etape11-images/README.md).
- Le catalogue publié ne bouge pas : 1 996 produits `READY`, aucun republié, aucune tâche en erreur ni en attente.
- `test_phase3.py` (PIM et catalogue) passe en entier.
- La base d'UnoPim a été sauvegardée avant l'installation, dans `.local/`, qui n'est pas suivi par git.
- **11b** :
  - 1 996 visuels générés en 12 min, soit 36 Mo ; 39 Mo une fois dans le stockage d'UnoPim ;
  - import en 24 min, environ 2 requêtes par seconde ;
  - `verify` : 0 problème ;
  - catalogue publié : 0 republication, 0 erreur.
- **11c** :
  - 1 993 nouvelles révisions approuvées en 55 min ; 1 996 produits publiés avec leur image, 0 erreur ;
  - 36 Mo dans `catalog-media` ;
  - une image par la passerelle : p50 3,3 ms ;
  - page de 24 produits : +0,1 ms et +3 Ko avec `images` (`media-benchmark.json`).
