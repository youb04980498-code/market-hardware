# Rapport avant/après : Black Friday et logistique

Généré par `python scripts/build-evidence-report.py` à partir des mesures enregistrées dans `docs/evidence/` ; ne pas modifier à la main.
Toutes les mesures ont été prises sur la base de mesure `market_volume` (200 000 commandes, 279 378 colis) ou à travers la passerelle réelle.
Matrice de conformité : [matrice-conformite.md](matrice-conformite.md). Démonstration : [GUIDE-SOUTENANCE.md](GUIDE-SOUTENANCE.md).
Dans les graphiques, la barre orange est la mesure avant, la barre bleue la mesure après ; le chiffre est écrit au bout de chaque barre.

## Étape 2 : coût des triggers ([ADR 0011](../ADR/0011-optimisation-des-triggers.md), [détail](etape2-triggers/report.md))

**Problème.** Le contrôle des factures relisait toute la table à chaque insertion, et la réservation de stock verrouillait l'entrepôt entier.

| Mesure | Avant | Après | Gain |
|---|---|---|---|
| Factures chargées | 56 760 / 189 588 en 2 093,5 s (abandon) | 189 588 / 189 588 en 26,2 s | × 266,9 en débit |
| Réservations, 50 clients | 81,3 cycles/s | 389,4 cycles/s | × 4,8 |

![Réservations de stock concurrentes](rapport/etape2-reservations.svg)

Plan clé : le contrôle d'une facture, global avant, ciblé après.

```text
Result  (cost=0.87..0.88 rows=1 width=1) (actual time=37.167..37.169 rows=1 loops=1)
->  Index Scan using invoices_payment_id_key on invoices i  (cost=0.29..2461.69 rows=56760 width=24) (actual time=0.011..8.444 rows=56760 loops=1)
->  Index Scan using payments_pkey on payments p  (cost=0.42..8778.57 rows=202810 width=33) (actual time=0.010..10.653 rows=60997 loops=1)
```
```text
Result  (cost=17.37..17.38 rows=1 width=1) (actual time=0.280..0.284 rows=1 loops=1)
->  Result  (cost=0.47..0.48 rows=1 width=8) (actual time=0.076..0.077 rows=1 loops=1)
->  Index Only Scan using invoices_payment_id_key on invoices  (cost=0.42..8678.21 rows=189588 width=8) (actual time=0.072..0.072 rows=1 loops=1)
```

## Étape 4 : stock sous forte affluence ([ADR 0013](../ADR/0013-stock-forte-affluence.md), [détail](etape4-stock/README.md))

**Problème.** Un verrou par entrepôt sérialisait toutes les commandes, même sur des produits différents.

| Mesure | Avant | Après |
|---|---|---|
| 50 clients : commandes/s | 28 | **249,2** (× 8,9) |
| 50 clients : p95 | 2 438 ms | **342 ms** |
| 500 acheteurs pour 10 unités | 10 réservées, stock final 0 | **10 réservées, stock final 0** |

![Commandes réservées en parallèle](rapport/etape4-checkout.svg)

## Étape 5b : frais de port ([ADR 0019](../ADR/0019-frais-de-port.md), [détail](etape5b-frais-de-port/README.md))

**Problème.** Ajouter des frais de port (5,90 €, offerts dès 100 €), contrôlés en base, sans ralentir la commande.
Le total d'une commande devient lignes − remise + frais de port, et les frais de port suivent un tarif daté.

![Insertion d'une commande avec ses contrôles](rapport/etape5b-commande.svg)

Le nouveau contrôle coûte 0,48 ms par commande ; l'écart global est dans le bruit de la machine.

## Étape 6 : tenue de charge Black Friday ([ADR 0015](../ADR/0015-tenue-de-charge-black-friday.md), [détail](etape6-charge/README.md))

**Problème.** Au niveau nominal du scénario, le catalogue saturait (`503 CATALOGUE_UNAVAILABLE`) et la médiane dépassait 5 s.
Avant : sans les correctifs (nominal : avant 6a ; rafale : avant 6b, avec 6a). Solutions : pool de connexions et cache des jetons (6a), cache Redis et workers multiples du catalogue, file d'attente du checkout (6b).

| Niveau | Avant | Après |
|---|---|---|
| Nominal (27 req/s) | 21,7 req/s, 85,9 %, p50 5 603 ms | **27,6 req/s, 99,9 %, p50 51 ms** |
| Rafale (49 req/s) | 9,3 req/s, 24 %, p50 15 020 ms | **46,9 req/s, 98,1 %, p50 79 ms** |

![Black Friday : requêtes réussies](rapport/etape6-charge.svg)

Le niveau stress (245 req/s) dépasse la machine de test : le générateur lui-même plafonne (voir le détail).

## Étape 7 : tableaux de bord logistiques ([ADR 0016](../ADR/0016-tableaux-de-bord-logistiques.md), [détail](etape7-logistique/README.md))

**Problème.** Les indicateurs parcouraient les 279 378 colis à chaque affichage.
Migration 020 : index couvrants par date d'expédition, de livraison et de retour.

![Tableau de bord logistique](rapport/etape7-indicateurs.svg)

Plan clé, indicateurs d'une journée : parcours séquentiel avant, index seul après.

```text
->  Parallel Seq Scan on shipments  (cost=1.06..7114.19 rows=342 width=24) (actual time=5.455..10.266 rows=530 loops=3)
```
```text
->  Index Only Scan using shipments_shipped_at_idx on shipments  (cost=1.48..48.31 rows=821 width=24) (actual time=0.047..0.433 rows=1591 loops=1)
```

## Étape 9 : partitionnement mesuré ([ADR 0018](../ADR/0018-partitionnement-et-retours.md), [détail](etape9-partitionnement-retours/README.md))

**Problème.** Le plan prévoyait de partitionner `orders`, `payments` et `shipment_events`. Chaque candidat a été mesuré d'abord, en copie normale contre copie partitionnée.
Décision : seuls les journaux techniques sont partitionnés ; partitionner `orders` aurait ralenti la requête la plus fréquente.

![Partitionner orders ? Recherche par numéro](rapport/etape9-recherche.svg)

```text
Index Scan using orders_plain_pkey on orders_plain  (cost=0.42..2.64 rows=1 width=102) (actual time=0.054..0.057 rows=1 loops=1)
```
```text
Append  (cost=0.00..30.52 rows=96 width=145) (actual time=0.230..0.329 rows=1 loops=1)
->  Seq Scan on orders_p202001 orders_part_1  (cost=0.00..0.00 rows=1 width=152) (actual time=0.008..0.008 rows=0 loops=1)
->  Seq Scan on orders_p202002 orders_part_2  (cost=0.00..0.00 rows=1 width=152) (actual time=0.001..0.001 rows=0 loops=1)
```

![Purge des journaux techniques (7 jours gardés)](rapport/etape9-purge.svg)

![Journal écrit par la purge (WAL)](rapport/etape9-wal.svg)

## Règles métier sous concurrence (preuves sans « avant »)

Ces étapes ajoutent des règles ; la preuve est qu'elles tiennent sous charge, et qu'un test négatif couvre chacune.

| Étape | Preuve | Résultat |
|---|---|---|
| 3, codes promo ([ADR 0012](../ADR/0012-codes-promo.md), [détail](etape3-promo/README.md)) | 5 000 commandes, 50 en parallèle, sur un code limité à 1 000 | **1 000 acceptées**, 4 000 refusées, 0 autre erreur ; compteur final 1 000 |
| 4, dernières unités ([détail](etape4-stock/README.md)) | 500 acheteurs pour 10 unités | **10 réservées**, 490 refusées, stock final 0 |
| 5, logistique ([ADR 0014](../ADR/0014-logistique-jusqu-a-la-livraison.md), [détail](etape5-logistique/README.md)) | machine à états du colis en base | une transition illégale par test, refusée ; 2 950 646 lignes d'historique importées |
| 8, clics ([ADR 0017](../ADR/0017-clics-et-paniers-abandonnes.md), [détail](etape8-clics/README.md)) | réception des événements de navigation | 966 événements/s, 0 perdu ; paniers abandonnés détectés par Spark |
| 9, retours ([ADR 0018](../ADR/0018-partitionnement-et-retours.md)) | 15 tests négatifs, parcours réel | jamais plus que livré, jamais remboursé deux fois |

## Plateforme de données (étapes 12 à 18, notions du cours)

### Étape 12 : stockage et calcul séparés ([ADR 0021](../ADR/0021-decouplage-stockage-calcul.md), [détail](etape12-stockage-calcul/README.md))

Le recalcul analytique tourne dans un conteneur à la demande, qui démarre, publie et disparaît : **236,6 s** au volume complet, 0 Mo hors exécution, au lieu de 2,5 Go réservés en permanence. Un second moteur (DuckDB) lit les mêmes tables Delta sans copie, avec un compte en lecture seule : **5 s** par question, dont 0,38 s de requête et 106 Mo de mémoire.

### Étape 13 : contrats de données ([ADR 0022](../ADR/0022-contrats-de-donnees.md), [détail](etape13-contrats/README.md))

Quatre produits de données ont un propriétaire, des garanties mesurées en direct et une politique de version vérifiée par la CI. La première mesure a révélé que le pipeline ne classait que 100 produits sur 1 916.

![Chiffre d'affaires classé par catégorie (contrat de données)](rapport/etape13-classement.svg)

### Étape 14 : goulot du streaming ([détail](etape14-streaming/README.md))

Les règles s'appliquent aux seules identités du lot, et chaque worker compacte ses propres tables. Les tables produites sont identiques, ligne à ligne.

![Streaming : 30 micro-lots de 1 000 événements](rapport/etape14-streaming.svg)

![Question DuckDB sur les clics après compactage](rapport/etape14-clics.svg)

### Étape 15 : marge mémoire du batch ([détail](etape15-batch-memoire/README.md))

Instantané source libéré au fur et à mesure, tas Spark ajusté à la mesure, budget vérifié au démarrage. La publication est identique.

![Recalcul analytique complet : mémoire au pic](rapport/etape15-memoire.svg)

### Étape 16 : rejeu Kafka, architecture Kappa ([ADR 0023](../ADR/0023-rejeu-kafka-kappa.md), [détail](etape16-rejeu/README.md))

| Lots | Événements relus depuis l'offset 0 | Durée | Débit | Tables identiques au lake |
|---|---|---|---|---|
| 5 000 offsets | 68 279 | 301,4 s | 226 /s | oui |
| 20 000 offsets | 68 279 | 192,5 s | 355 /s | oui |

Le journal Kafka n'était pas sur le volume persistant, et il était gardé 7 jours. Il a été migré sans perte (389 fichiers vérifiés par MD5), avec une conservation illimitée des événements métier.

### Étape 17 : points uniques de défaillance ([ADR 0024](../ADR/0024-points-uniques-de-defaillance.md), [détail](etape17-spof/README.md))

Chaque composant a été arrêté 60 s, avec la sonde des parcours réels. Aucune commande n'a été perdue sur 226.

| Composant arrêté | Catalogue pendant la panne | Compatibilités | Commande | Reprise |
|---|---|---|---|---|
| `traefik` | 0 % | 0 % | 0 % | 1,5 s |
| `catalog-graphql` | 0 % | 0 % | 0 % | 2,9 s |
| `mongo` | 25 % | 25 % | 92 % | 0,9 s |
| `neo4j` | 100 % | 12 % | 100 % | 17,1 s |
| `redis` | 100 % | 100 % | 100 % | 0,9 s |
| `inventory` | 100 % | 100 % | 0 % | 15,2 s |
| `payments` | 100 % | 100 % | 100 % | 0,9 s |
| `outbox-publisher` | 100 % | 100 % | 100 % | 0,9 s |
| `kafka` | 100 % | 100 % | 100 % | 0,9 s |
| `minio` | 100 % | 100 % | 100 % | 0,9 s |
| `unopim` | 100 % | 100 % | 100 % | 0,9 s |
| `analytics` | 100 % | 100 % | 100 % | 9,2 s |
| `analytics-worker` | 100 % | 100 % | 100 % | 0,9 s |

La mesure de référence a révélé l'API analytique tuée en boucle par manque de mémoire. Le document est maintenant chargé une fois par publication :

![API analytique, 20 clients pendant 60 s](rapport/etape17-api.svg)

### Étape 18 : reverse ETL des meilleures ventes ([ADR 0025](../ADR/0025-reverse-etl-meilleures-ventes.md), [détail](etape18-reverse-etl/README.md))

Les 10 meilleures ventes de chaque catégorie sont calculées dans le lake, écrites dans le PIM comme révisions approuvées, puis publiées par product-sync jusqu'à la boutique (badge, tri, accueil).

| Passage | Écritures | Durée du job | Délai du lake à la boutique |
|---|---|---|---|
| top 10 | 0 | 16,7 s | — |
| top 9 | 8 | 22,5 s | 31,7 s |
| top 10 | 8 | 22 s | 31,5 s |
| top 10 | 0 | 17,4 s | — |

## Commerce complet et assistant PC (étapes 20 à 23)

### Étape 20 : factures PDF automatiques ([ADR 0026](../ADR/0026-factures-pdf-automatiques.md), [détail](etape20-factures/README.md))

Chaque paiement réussi produit une seule facture PDF, rangée dans un bucket MinIO privé et téléchargeable par son propriétaire.

| Mesure | Résultat |
|---|---|
| Paiement → facture disponible (20 commandes) | médiane 2,43 s, p95 3,35 s |
| Worker arrêté pendant 5 paiements | 0 facture pendant l'arrêt, une par paiement 24 s après le retour |
| Même événement rejoué 10 fois | 1 facture |

### Étape 21 : e-mails de confirmation ([ADR 0027](../ADR/0027-e-mails-de-confirmation.md), [détail](etape21-e-mails/README.md))

| Mesure | Résultat |
|---|---|
| Paiement → e-mail envoyé avec la facture jointe (20 commandes) | médiane 4,82 s, p95 5,89 s |
| Mailpit coupé 60 s pendant 5 paiements | 0 envoi pendant la panne, tous envoyés 2,3 s après le retour, un message par facture |

### Étape 22 : PC Builder et assistant ([ADR 0028](../ADR/0028-pc-builder-solveur.md), [ADR 0029](../ADR/0029-assistant-ia-qwen.md), [détail](etape22-pc-builder/README.md))

Le solveur compose un PC complet depuis un seul entrepôt, avec les prix publiés, le stock réel et une preuve Neo4j par compatibilité. Il ne dépasse jamais le budget et rend toujours le même résultat : 10 configurations et 2 refus expliqués sur 12 demandes, 0,64 s en médiane.

| Usage | Budget | Configuration | Premier appel |
|---|---|---|---|
| gaming | 300 € | aucune (minimum 379,92 €) | 1,17 s |
| gaming | 500 € | 483,74 € (reste 16,26 €) | 0,38 s |
| gaming | 800 € | 793,74 € (reste 6,26 €) | 0,60 s |
| gaming | 1 200 € | 1 178,00 € (reste 22,00 €) | 0,80 s |
| gaming | 2 000 € | 1 342,00 € (reste 658,00 €) | 0,65 s |
| gaming | 3 000 € | 2 910,83 € (reste 89,17 €) | 0,68 s |
| creation | 600 € | 585,74 € (reste 14,26 €) | 0,62 s |
| creation | 1 200 € | 1 141,92 € (reste 58,08 €) | 0,63 s |
| creation | 2 500 € | 2 480,83 € (reste 19,17 €) | 0,67 s |
| office | 300 € | aucune (minimum 346,83 €) | 0,63 s |
| office | 500 € | 485,66 € (reste 14,34 €) | 0,63 s |
| office | 800 € | 702,75 € (reste 97,25 €) | 0,70 s |

Assistant en langage naturel : 7 demandes sur 7 bien comprises avec Qwen (18,7 s en médiane), 7 sur 7 sans lui (0,8 s).

### Étape 23 : banc d'essai de l'assistant ([ADR 0030](../ADR/0030-choix-du-modele-assistant.md), [détail](etape23-banc-assistant/README.md))

**Problème.** Une IA qui invente une contrainte fausse toute la configuration. Mesure sur 60 phrases annotées et 20 phrases témoins jamais utilisées pour régler.

| Modèle | Mémoire au pic | Temps médian | Inventions brutes | Après garde-fou | Avec les règles |
|---|---|---|---|---|---|
| qwen2.5:1.5b | 1,5 Go | 5,2 s | 20 | 9 | 94,7 % |
| qwen2.5:3b | 2,4 Go | 15,4 s | 64 | 5 | 96 % |
| qwen3:1.7b | 2,3 Go | 6,8 s | 155 | 15 | 92 % |
| **Règles seules (après correction)** | — | instantané | — | **0** | **100 %** (témoins : 98 %) |

![Valeurs inventées par chaque modèle (60 phrases, 300 valeurs)](rapport/etape23-inventions.svg)

![Lecture des demandes par les règles](rapport/etape23-regles.svg)

Sur les 20 phrases témoins, mesurées seulement après correction, les règles lisent 98 % des valeurs (18 phrases sur 20 parfaites, 1 invention : un piège de manipulation).

**Décision** : les règles décident ; ce que seule l'IA a lu devient une suggestion que le client confirme. Le modèle qwen2.5:1.5b est conservé.
