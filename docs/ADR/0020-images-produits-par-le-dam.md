# ADR 0020 : images produits par le DAM d'UnoPim

Statut : **en cours**.
- **11a, implémentée** : module DAM installé dans UnoPim.
- **11b à 11d, à venir** : visuels, publication, affichage.

**À valider par le propriétaire du dépôt** :
- **Images d'UnoPim construites en local.** Les services `unopim`, `unopim-queue` et `unopim-scheduler` tournent sur des images construites à partir des images officielles, toujours épinglées par empreinte, plus le module officiel `unopim/dam` 3.1.1 (licence MIT). Recette : [`infrastructure/unopim/Dockerfile`](../../infrastructure/unopim/Dockerfile).
- **Ajouts dans la base du PIM.** L'entrypoint d'UnoPim crée les tables `dam_*` à chaque démarrage. Ce sont uniquement des ajouts : aucune table existante n'est modifiée.
- **Nouveau script** `scripts/configure-dam.py`, appelé par `start-catalog.ps1`. Idempotent, il crée le dossier racine du DAM et copie ses vignettes par défaut.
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

## Alternatives écartées

- **DAM séparé** (ResourceSpace, Pimcore) : une base, des comptes et un lien de plus à maintenir avec UnoPim, pour un besoin que le module officiel couvre.
- **Attribut `image` ou `gallery` natif d'UnoPim, sans DAM** : il n'offre ni médiathèque, ni réutilisation d'un média entre produits, ni métadonnées de droits.
- **Images servies directement par UnoPim à la boutique** : le PIM serait exposé au trafic public, y compris au pic du Black Friday, et des images non approuvées pourraient être vues.

## Conséquences et mesures (11a)

Détail : [`docs/evidence/etape11-images/README.md`](../evidence/etape11-images/README.md).
- Le catalogue publié ne bouge pas : 1 996 produits `READY`, aucun republié, aucune tâche en erreur ni en attente.
- `test_phase3.py` (PIM et catalogue) passe en entier.
- La base d'UnoPim a été sauvegardée avant l'installation, dans `.local/`, qui n'est pas suivi par git.
