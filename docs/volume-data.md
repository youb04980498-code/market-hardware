# Données en volume et scénario Black Friday

Les données de démonstration V3 (42 produits, 72 commandes) prouvent le fonctionnement, mais pas la tenue en charge. Ce jeu « volume » ajoute **un an d'activité réaliste** pour mesurer les index et les triggers, alimenter le PIM, l'analytique et la logistique, et préparer le Black Friday.

Il est **déterministe** : même graine + mêmes paramètres = fichiers identiques au bit près. Les fichiers générés ne sont pas versionnés (`data/volume/generated/` est ignoré par Git). Le générateur, lui, est versionné, et `manifest.json` contient le SHA-256 de chaque fichier.

## Contenu (paramètres par défaut, graine 20261127)

| Élément | Volume | Détail |
|---|---|---|
| Produits (PIM) | 1 953 | **1 825 produits réels** (catalogue Kaggle nettoyé, voir plus bas) + 128 produits récents complétés (Ryzen 9000, Core Ultra, RTX 50, RX 9070, B850/X870/Z890, ATX 3.1…) ; ~3 % inactifs |
| Par catégorie | | CPU 97, cartes mères 230, RAM 504, GPU 207, SSD 216, alimentations 171, boîtiers 455, ventirads 73 |
| Compatibilités | 353 117 | les 8 règles de `valid_pair` (`services/catalog-service/app/services/compatibility.py`), recalculées sur les attributs |
| Entrepôts | 4 | Lille, Lyon, Bordeaux, Strasbourg ; remplissage 64 / 76 / 83 / **91,5 %** (Strasbourg déclenche l'alerte > 90 %) |
| Lignes de stock | 3 527 | ~2 % en rupture, ~6 % en stock faible (1 à 4 unités) |
| Clients | 25 000 | répartition log-normale : quelques gros acheteurs, une longue traîne |
| Commandes | 200 000 | du 01/11/2025 au 31/10/2026, 368 212 lignes, ~10 000 PC complets compatibles |
| Paiements | 202 810 | dont des refus suivis d'un nouvel essai réussi |
| Factures | 189 588 | une par paiement réussi ou remboursé (chargement optionnel, voir plus bas) |
| Codes promo | 5 | BLACKFRIDAY2025 (−10 % dès 150 €), CYBERMONDAY2025 (−25 € dès 300 €), SOLDESHIVER2026 et SOLDESETE2026 (−5 % dès 100 €), BIENVENUE10 (−10 € sur la première commande dès 100 €) |
| Utilisations de codes | 11 424 | dont 876 rendues (commande refusée, annulée ou remboursée) ; total de commande = lignes − remise ([ADR 0012](ADR/0012-codes-promo.md)) |
| Colis (expéditions) | 279 378 | un par entrepôt d'une commande payée, expédiée, livrée ou remboursée (189 588 commandes, 1,47 colis par commande) ; 275 671 livrés, 1 540 retournés après deux échecs de livraison, le reste en cours au 31/10/2026 ([ADR 0014](ADR/0014-logistique-jusqu-a-la-livraison.md)) |
| Lignes de colis / tâches de préparation | 348 879 / 348 879 | exactement les lignes payées, chacune préparée depuis l'entrepôt de la ligne |
| Événements de suivi | 1 973 510 | chaque changement de statut, avec lieu (entrepôt, plateforme de tri, agence, adresse) |
| Retours produits | 4 617 | pour les 3 132 commandes remboursées dont les colis avaient été livrés (les autres n'ont jamais été livrées) : demandés dans les 14 jours, 5 219 unités remises en stock et 924 au rebut, remboursements égaux au montant payé ([ADR 0018](ADR/0018-partitionnement-et-retours.md)) |
| Entonnoir d'achat journalier | 365 jours | 8 007 388 sessions, 684 701 paniers, 484 701 abandonnés (70,8 %), conversion 2,5 %, cohérent avec les commandes de chaque jour ; base analytique `clickstream_daily` ([ADR 0017](ADR/0017-clics-et-paniers-abandonnes.md)) |

Répartition des statuts : 183 917 livrées, 992 expédiées, 514 payées, 4 165 remboursées, 7 446 paiements refusés, 2 966 annulées. Chiffre d'affaires reconnu : 93,65 M€, après 292 554 € de remises par code (les prix barrés des événements restent appliqués sur les lignes).

Logistique : un colis est **en retard** s'il est livré après la promesse du transporteur (date d'expédition + 1, 3 ou 4 jours selon le transporteur simulé). Retards : **4,0 %** des colis livrés en temps normal, **12,2 %** pendant les achats de Noël et **19,6 %** autour du Black Friday. Premières tentatives de livraison échouées (destinataire absent) : 3,0 %, 6,0 % et 7,6 %. La préparation est aussi plus lente en période de pointe (2 à 20 h en temps normal, 12 à 48 h au Black Friday). Ces taux sont des paramètres du générateur (`data/volume/logistics_model.py`), pas des observations.

## Catalogue réel (source Kaggle)

Source : [General Computer Hardware Dataset](https://www.kaggle.com/datasets/dilshaansandhu/general-computer-hardware-dataset) (Kaggle, utilisateur dilshaansandhu). Ce sont des produits réels avec leurs caractéristiques techniques, et des prix relevés sur amazon.ca en 2022-2023. Le jeu ne précise pas de licence : il est cité ici comme source, et seul un extrait nettoyé est versionné.

`data/volume/prepare_real_catalog.py` transforme l'archive Kaggle en `data/volume/catalog_real.csv` (versionné, ~440 Ko). Il n'est utile que pour reconstruire ce fichier :

```powershell
.\.venv\Scripts\python.exe data/volume/prepare_real_catalog.py C:\chemin\vers\archive.zip
```

On ne garde que les produits utiles à une boutique qui vend en 2025-2026 :

| Catégorie | Source | Sans prix (écartés) | Non utiles (écartés) | Doublons | **Gardés** |
|---|---|---|---|---|---|
| CPU | 328 | 148 | 97 | 0 | **83** |
| Cartes mères | 1 545 | 1 116 | 229 | 0 | **200** |
| RAM | 1 674 | 1 007 | 131 | 48 | **488** |
| GPU | 1 417 | 1 041 | 199 | 0 | **177** |
| SSD | 456 | 245 | 0 | 3 | **208** |
| Alimentations | 937 | 777 | 2 | 1 | **157** |
| Boîtiers | 1 358 | 909 | 0 | 0 | **449** |
| Ventirads | 767 | 520 | 184 | 0 | **63** |
| **Total** | **9 482** | | | | **1 825** |

Règles de sélection et de nettoyage :
- **aucun prix estimé** : tout produit sans prix est écarté. Les prix USD sont convertis en euros au taux fixe de 0,92, puis arrondis en prix de vente (,90 / ,99) ;
- **plateformes actuelles uniquement** : sockets AM4, AM5, LGA1200 et LGA1700 ; DDR4 et DDR5 ; GPU RTX 20/30/40, GTX 16, RX 6000/7000 et Arc ; alimentations ATX/SFX de 400 W et plus. Les écrans et disques durs ne sont pas repris ;
- **normalisation** : `1700` → `LGA1700`, `Micro-ATX` → `mATX`, `80 PLUS Gold` / `80 Plus Gold` → `80PLUS Gold`, marques unifiées ;
- **dédoublonnage** par référence fabricant (MPN) et par nom. Les noms trop génériques sont complétés (capacité et vitesse de la RAM, puissance de l'alimentation, VRAM, chipset) ;
- les **attributs absents de la source sont déduits par des règles explicites** et listés dans la colonne `derived` : type de mémoire d'un CPU (selon le socket), nombre d'emplacements M.2 (selon le chipset et le format), connecteurs PCIe d'une alimentation (selon la puissance), capacité de refroidissement d'un ventirad sans TDP (selon la hauteur, ou le radiateur pour un watercooling), adaptateur 8 broches des RTX 40.

Les 128 produits récents complétés pour la saison 2025-2026 proviennent du modèle synthétique (`catalog_model.py`) et sont comptés à part dans le manifeste (`products_by_origin`). Le catalogue entièrement synthétique reste disponible : `generate.py --catalog synthetic`.

**Limite de la règle de compatibilité CPU ↔ carte mère (à discuter avec Youb).** La règle compare **un seul** type de mémoire, alors qu'un CPU LGA1700 accepte DDR4 et DDR5. Le catalogue réel attribue DDR4 aux 12e génération et DDR5 aux 13e/14e. Une évolution naturelle serait une liste `memory_types` côté CPU.

### Calendrier commercial

- **Black Friday** (4e vendredi de novembre) : ×8 un jour normal, avec un pic à minuit (ouverture des offres) et un pic le soir. La semaine qui précède monte de ×1,6 à ×2,6, le week-end est à ×4 et ×3,2, le **Cyber Monday** à ×5. 35 % du catalogue est remisé de 10 à 35 %, et les produits remisés se vendent 2,5 fois plus.
- **Soldes d'hiver et d'été**, aux dates légales : le 2e mercredi de janvier (le 1er si le 2e tombe après le 12) et le dernier mercredi de juin. ×3,5 et ×3 à l'ouverture (8 h), puis une décroissance sur 4 semaines.
- Noël (×1,4 jusqu'au 20 décembre, creux le 25), rentrée (×1,25), creux d'août (×0,8), effet jour de la semaine et croissance de +15 % sur l'année.
- Le taux de refus de paiement **double les jours de pic** (7 % contre 3,5 %).

Résultat : le Black Friday 2025 compte **3 756 commandes, contre ~550 un jour moyen**.

### Scénario Black Friday 2026

Le fichier `generated/scenarios/black-friday.json` sert de base au test de charge de l'étape 6. Il contient :
- la date (27/11/2026) et environ 4 750 commandes attendues (×8 la base récente, +15 % de croissance) ;
- la courbe horaire et deux rafales de ventes flash (00:00 et 20:00) ;
- trois niveaux de test : nominal ~27 req/s, rafale ~49 req/s, stress ×5 ~245 req/s ;
- les 25 « offres phares », avec prix barré, stock disponible et limite de 2 par client.

## Deux cibles de chargement

| Cible | Où | Usage |
|---|---|---|
| `bench` | base PostgreSQL isolée `market_volume`, avec les mêmes migrations | mesures de performance (étape 2) ; l'application, ses données et ses tests ne sont pas touchés |
| `main` | `market_db` + catalogue via **UnoPim** | la boutique, l'admin et l'analytique travaillent sur le volume |

```powershell
# bench : base isolée, environ 35 s
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\initialize-volume.ps1 -Target bench

# main : historique commercial + stock, puis catalogue dans UnoPim (environ 1 h 15 pour 1 953 produits)
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\initialize-volume.ps1 -Target main
# variante rapide pour une démo : seulement les 300 premiers produits dans le PIM
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\initialize-volume.ps1 -Target main -PimLimit 300

# contrôle à tout moment
.\.venv\Scripts\python.exe data/seeds/volume.py verify --target main
```

### Pourquoi le catalogue passe par UnoPim

La boutique n'affiche que les révisions **approuvées dans le PIM et publiées par `product-sync`** (`sync_state: READY`, empreinte d'approbation ; ADR 0002). Écrire directement les produits dans MongoDB les laisserait invisibles et contournerait cette gouvernance. Le chargeur crée donc chaque produit dans UnoPim par l'API REST, l'approuve (`UnoPim.import_volume`), puis `product-sync` publie MongoDB et Neo4j comme pour n'importe quel produit. Les compatibilités du volume rejoignent la liste explicite des candidats (`graph.candidates_for`) et sont **revalidées à chaque publication**, comme celles des fixtures.

UnoPim est limité à environ 2 requêtes par seconde : comptez ~1 h 15 pour 1 953 produits. L'import peut être interrompu : les SKU déjà présents sont ignorés au redémarrage.

### Garanties du chargeur

- Les identifiants sont éloignés de ceux des fixtures : produits à partir de 100001, clients de 1000001, commandes de 10000001, paiements de 30000001, factures de 40000001, entrepôts de 101 à 104, codes promo de 101, utilisations de codes de 50000001, colis de 60000001, tâches de préparation de 70000001, événements de suivi de 80000001, retours de 90000001. `verify` ne compte que les identifiants générés (base + 1 à base + nombre du manifeste) : les lignes réelles créées ensuite prennent la suite dans ces plages.
- Le chargement passe par **COPY dans des tables temporaires, puis des INSERT mois par mois**, chacun dans sa propre transaction : **tous les triggers métier s'exécutent**. Un chargement interrompu reprend là où il s'était arrêté.
- Les statuts historiques (DELIVERED, REFUNDED…) utilisent le mode d'import audité des migrations 002/004 (`market.seed_snapshot`, propriétaire de la base) : aucun événement outbox n'est émis pour l'historique. L'analytique le récupère par l'export de sources existant (ADR 0005).
- `verify` contrôle les volumes, l'égalité total = somme des lignes, la distribution des statuts, le chiffre d'affaires, le jour de pic, le remplissage des entrepôts, que les **fixtures V3 sont intactes** (72 commandes, 20 clients, 3 entrepôts) et l'avancement de la publication du catalogue.

## Mesures (référence avant optimisation)

PostgreSQL 16, cible `bench`, triggers d'origine :

| Phase | Lignes | Durée |
|---|---|---|
| COPY vers les tables de staging | ~800 000 | < 1 s |
| Stock (trigger de capacité) | 3 527 | 0,3 s |
| Commandes + lignes + paiements | 771 022 | 31 à 43 s selon la machine (~18 000 à 25 000 lignes/s) |
| **Factures, 1 seul mois (novembre 2025)** | **19 957** | **144,7 s** (~138 lignes/s, 180 fois plus lent) |

Le trigger `payments.check_invoice` relit **toute** la jointure factures × paiements à chaque facture insérée ou à chaque paiement modifié. Le coût grandit donc avec le carré du nombre de factures. À petite échelle (19 000 factures), chaque mois prend plus de temps que le précédent (1,4 s → 10,5 s), pour 72 s au total. À pleine échelle, un seul mois (19 957 factures) prend 145 s : les 189 612 factures de l'année prendraient plusieurs heures. C'est le point de départ de l'étape 2 (optimisation des triggers et des index).

**Après l'étape 2** (migration `015_targeted_trigger_checks.sql`, [ADR 0011](ADR/0011-optimisation-des-triggers.md)) : les 189 588 factures de l'année se chargent en **26 s** (environ 2 s par mois, sans dégradation), contre 2 094 s pour seulement 3 mois avant. `--with-invoices` est donc utilisable. Mesures reproductibles : `python scripts/benchmark-triggers.py run --label before --until 014`, puis `run --label after`, puis `compare` → [`docs/evidence/etape2-triggers/report.md`](evidence/etape2-triggers/report.md).

## Limites connues

- Le stock est un **état actuel** : les réservations historiques ne sont pas rejouées (le trigger n'accepte que des réservations `ACTIVE` à la création).
- Les colis historiques sont importés tels quels (mode d'import audité) : leurs événements de suivi sont copiés, aucun événement outbox n'est émis et la règle « quantité expédiée ≤ quantité payée » n'est pas rejouée (l'historique n'a pas de réservations). `verify` contrôle à la place que chaque commande payée a ses colis et que les colis contiennent exactement les lignes payées.
- Les PDF de factures ne sont pas générés (le worker de facturation reste à faire dans le projet).
- Le chargement `main` a été exécuté sur la plateforme complète (Windows + Docker Desktop) : produits créés et approuvés dans UnoPim, publiés par `product-sync` dans MongoDB, compatibilités projetées dans Neo4j (270 arêtes attendues = 270 publiées sur le premier lot de 56 produits). `product-sync` lit le fichier des candidats générés via un montage en lecture seule déclaré dans `docker-compose.yml`. Sans ce fichier, seules les compatibilités des fixtures V3 sont publiées.
- Neo4j : avec 353 117 compatibilités, les 512 Mo de heap par défaut provoquent des `OutOfMemoryError` sur les requêtes qui parcourent tout le graphe (catalogue puis commandes indisponibles). Régler `NEO4J_HEAP_MAX_SIZE=2g` et `NEO4J_PAGECACHE_SIZE=1g` dans `.env` avant de charger le volume (`.env.example` garde les valeurs adaptées aux fixtures).
- Analytique (Spark/Delta) : le rafraîchissement recopie à chaque cycle l'instantané complet de la base (une ligne JSON brute, une partition, 1 Go de mémoire). Avec le volume chargé dans `market_db`, un cycle ne se termine pas en plus d'une heure et `analytics-worker` passe en mauvais état ; `tests/integration/test_phase6.py` et `test_phase8.py` en dépendent. Un rafraîchissement incrémental est à concevoir avec le propriétaire du pipeline.
- Les 50 premiers produits du fichier sont tous des processeurs : un import partiel `-PimLimit 50` ne publie donc aucune compatibilité (deux CPU ne sont jamais compatibles). Ce n'est pas une erreur.
- Sur Windows + Docker Desktop, le chargement des commandes, lignes et paiements prend 106 à 154 s (contre 31 à 43 s mesurées sous Linux), selon la charge de la plateforme.

## Fichiers

| Fichier | Rôle |
|---|---|
| `data/volume/prepare_real_catalog.py` | nettoyage et sélection du catalogue Kaggle |
| `data/volume/catalog_real.csv` | catalogue réel nettoyé (1 825 produits, source et attributs déduits tracés) |
| `data/volume/catalog_model.py` | chargement du catalogue réel + modèle synthétique (produits récents) |
| `data/volume/generate.py` | calendrier, commandes, paiements, factures, stock, scénario, manifeste |
| `data/volume/logistics_model.py` | colis, préparation et suivi des commandes payées (étape 5) |
| `data/volume/clickstream_model.py` | entonnoir d'achat journalier (étape 8) |
| `data/volume/returns_model.py` | retours produits des commandes remboursées (étape 9) |
| `data/seeds/volume.py` | chargement `bench` / `main`, import PIM, vérification |
| `scripts/initialize-volume.ps1` | génération + chargement + vérification sous Windows |
| `tests/unit/test_volume_dataset.py` | déterminisme, invariants métier, catalogue réel, aller-retour PIM, calendrier |

Fichiers existants modifiés :
- `services/catalog-service/app/repositories/graph.py` : candidats de compatibilité indexés par produit (`candidates_for`, `all_candidates`), avec le volume en option. La liste des fixtures est inchangée.
- `workers/product-sync/product_sync/pim.py` : ajout de `import_volume`.
- `tests/integration/test_phase2.py`, `test_phase3.py`, `test_phase4.py` : les comptes exacts des fixtures (42 produits, 163 compatibilités) sont limités aux identifiants des fixtures, pour que ces tests restent valides quand le volume est chargé.
- `.github/workflows/ci.yml` : lint des nouveaux fichiers.
- `.gitignore` : fichiers générés.
