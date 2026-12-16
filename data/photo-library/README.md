# Bibliothèque de photos des produits

Photographies réelles de composants, trouvées sur Wikimedia Commons et Flickr (via Openverse), sous licences libres (Creative Commons, Art Libre, domaine public). Elles servent uniquement à illustrer le catalogue de démonstration de ce projet étudiant, sans usage commercial.

- Chaque photo est réduite à 1 200 px au plus et convertie en WebP.
- L'auteur, le titre, la licence et la page d'origine de chaque photo sont dans [`credits.csv`](credits.csv).
- `index.json` indique à quelle catégorie ou à quel modèle chaque photo est attribuée.

Le script de démarrage les importe automatiquement : `python data/seeds/product_photos.py stage` puis `ingest`.
