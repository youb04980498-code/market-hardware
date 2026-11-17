# ADR 0020 : images produits par le DAM d'UnoPim

Statut : **en cours**.
- **11a, implémentée** : module DAM installé dans UnoPim.
- **11b, implémentée** : 1 996 visuels générés, rangés dans le DAM et reliés à leur produit.
- **11c et 11d, à venir** : publication, affichage.

**À valider par le propriétaire du dépôt** :
- **Images d'UnoPim construites en local.** Les services `unopim`, `unopim-queue` et `unopim-scheduler` tournent sur des images construites à partir des images officielles, toujours épinglées par empreinte, plus le module officiel `unopim/dam` 3.1.1 (licence MIT). Recette : [`infrastructure/unopim/Dockerfile`](../../infrastructure/unopim/Dockerfile).
- **Ajouts dans la base du PIM.** L'entrypoint d'UnoPim crée les tables `dam_*` à chaque démarrage. Ce sont uniquement des ajouts : aucune table existante n'est modifiée.
- **Nouveau script** `scripts/configure-dam.py`, appelé par `start-catalog.ps1` après `configure-catalog.py`. Idempotent, il :
  - crée le dossier racine du DAM et copie ses vignettes par défaut ;
  - ajoute au robot d'intégration 16 droits de l'API du DAM, sans aucun droit de suppression. Ses droits existants ne changent pas ([`grant-dam-api.php`](../../infrastructure/unopim/grant-dam-api.php)).
- **Nouvel attribut PIM `mh_images`**, de type `asset`, dans le groupe général des 8 familles. Il reste hors de l'empreinte d'approbation (11b).
- **Nouvelle dépendance de développement** : `pillow==12.0.0`, pour générer les visuels. La police Inter (licence SIL OFL 1.1) est versionnée dans `data/seeds/fonts/` : la police intégrée à Pillow n'a pas les lettres accentuées.
- **À venir (11c)** : `product-sync`, le validateur MongoDB et le contrat GraphQL gagneront un champ `images`, uniquement par ajout. Les 1 996 produits seront republiés une fois, y compris les 42 produits V3 : leurs fichiers source ne changent pas, mais leur version de publication avance.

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

## Alternatives écartées

- **DAM séparé** (ResourceSpace, Pimcore) : une base, des comptes et un lien de plus à maintenir avec UnoPim, pour un besoin que le module officiel couvre.
- **Attribut `image` ou `gallery` natif d'UnoPim, sans DAM** : il n'offre ni médiathèque, ni réutilisation d'un média entre produits, ni métadonnées de droits.
- **Images servies directement par UnoPim à la boutique** : le PIM serait exposé au trafic public, y compris au pic du Black Friday, et des images non approuvées pourraient être vues.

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
