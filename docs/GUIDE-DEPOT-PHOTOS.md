# Déposer les photos produits (équipe marketing)

Les photos ne se rangent pas à la main dans le PIM. L'équipe marketing les dépose dans un dossier : chaque photo est reconnue par son nom de fichier, rangée dans le DAM d'UnoPim, reliée à l'article, approuvée, puis publiée sur la boutique par `product-sync`.

## Le dossier de dépôt

Par défaut, c'est `depot-photos/` à la racine du dépôt. Ce dossier n'est jamais committé.

| Ce que vous déposez | Effet |
| --- | --- |
| `MH-CPU-1001.jpg` | Photo principale de l'article `MH-CPU-1001`. |
| `MH-CPU-1001_2.jpg`, `MH-CPU-1001_3.png` | Vues supplémentaires du même article, dans l'ordre du numéro. |
| `redirections.csv` | Le pivot : donne à un article la photo d'un autre article (voir plus bas). |

- Formats acceptés : JPEG, PNG et WebP. La casse du nom n'a pas d'importance (`mh-cpu-1001.JPG` fonctionne).
- Chaque photo est convertie en WebP, 1 200 pixels au plus sur le grand côté. L'orientation de l'appareil est appliquée.
- Une nouvelle photo pour un article remplace la précédente sur la boutique. L'ancienne reste dans le DAM : rien n'est supprimé.

## Le pivot `redirections.csv`

Le pivot sert quand plusieurs articles partagent la même photo, par exemple les déclinaisons de couleur d'un boîtier. La photo n'est stockée qu'une fois dans le DAM, et chaque article y est relié.

```text
sku;image
MHV-CASE-2001;MHV-CASE-2000
MHV-CASE-2002;MHV-CASE-2000
MHV-RAM-3105;kit-ddr5-noir.jpg
```

- `sku` est l'article qui reçoit la photo.
- `image` est soit la référence d'un autre article, qui a déjà une photo ou en reçoit une dans le même dépôt, soit le nom d'un fichier déposé en même temps.
- Le séparateur peut être le point-virgule (Excel en français) ou la virgule.

## Lancer le traitement

```powershell
# un passage
.\.venv\Scripts\python.exe data/seeds/product_photos.py ingest
# surveillance continue du dossier (toutes les 30 s)
.\.venv\Scripts\python.exe data/seeds/product_photos.py ingest --watch
```

Après le traitement :

- les fichiers traités sont rangés dans `depot-photos/traites/<date-heure>/`, avec le pivot utilisé ;
- les fichiers refusés vont dans `depot-photos/rejets/`, accompagnés d'un fichier `.erreur.txt` qui donne la raison (référence inconnue dans le PIM, image illisible). Corrigez le nom ou le fichier, puis redéposez-le ;
- dans le DAM d'UnoPim, les photos sont rangées dans `Root / Marketing / <catégorie>`, avec les étiquettes `photo-reelle` et `depot-marketing`.

La boutique affiche la nouvelle photo au cycle suivant de `product-sync`, en général moins d'une minute plus tard.

## Pourquoi une approbation

Chaque dépôt crée une nouvelle révision approuvée de la fiche, qui enregistre l'empreinte SHA-256 de la photo. Si quelqu'un remplace ensuite le fichier directement dans le DAM, la boutique refuse de le publier tant qu'il n'a pas été approuvé à nouveau (voir l'[ADR 0020](ADR/0020-images-produits-par-le-dam.md)).

## Photos de démonstration

`data/seeds/product_photos.py fetch` constitue une bibliothèque locale de vraies photos sous licence libre. La source par défaut est Wikimedia Commons. Sa politique pour les robots exige une adresse de contact, lue dans `PHOTO_CONTACT_EMAIL` du `.env` local, qui n'est jamais committé. `--source openverse` passe par Openverse, sans contact, mais avec un quota anonyme faible. Elle est rangée dans `.local/photo-library/`, avec les auteurs et licences dans `credits.csv`. `stage` simule ensuite un dépôt marketing complet : une photo par article tant que la bibliothèque en contient, et les autres articles reçoivent une photo déjà déposée par le pivot, répartie pour qu'une même photo serve au moins d'articles possible.

### Revue visuelle avant dépôt

Un filtre sur le titre ne suffit pas : il laissait passer des boîtiers décorés de salon, des montagnes russes nommées « Titan » ou des photos de puces au microscope. Chaque catégorie est donc revue à l'œil avant d'être déposée :

```powershell
.\.venv\Scripts\python.exe data/seeds/product_photos.py sheet --category CASE                # planches numérotées dans .local/photo-library/review/
.\.venv\Scripts\python.exe data/seeds/product_photos.py exclude --category CASE --items 3,7,12
`````n
Une photo exclue n'est plus jamais reprise par `fetch`. `stage` ne redépose que les articles dont la photo change : il compare l'empreinte SHA-256 avec celle déjà approuvée.
