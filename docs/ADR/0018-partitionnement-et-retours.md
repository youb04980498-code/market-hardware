# ADR 0018 : partitionnement mesuré et retours produits

Statut : implémenté (migrations `021_partitioned_technical_logs.sql` et `022_product_returns.sql`, stock-service, autorisation dans payment-service, interface client et staff, historique du volume), mesuré.

**À valider par le propriétaire du dépôt** :
- **la table `monitoring.application_logs` est partitionnée par jour** (migration 021). `monitoring.purge_technical_logs()` garde sa signature, ses droits et son sens (les journaux de plus de 7 jours sont supprimés), mais supprime désormais des partitions entières. Une nouvelle fonction, `monitoring.ensure_log_partitions(jours_avant, jours_après)`, prépare les partitions ;
- **le test d'empreinte de `tests/integration/test_phase2.py`** lit les partitions à travers leur table parente : sans ce changement, il relirait chaque partition comme une table de plus ;
- **le service de paiement accepte le service de stock** comme appelant de `/internal/payments/order/{id}` et `/internal/payments/{id}/refund`, pour rembourser les retours ;
- **les nouvelles routes `/api/inventory/returns…`**, et l'interface correspondante ;
- **un défaut de l'étape 6b est corrigé** : le `tmpfs` des métriques du catalogue doit être monté en mode `1777` (voir plus bas).

## Partie A : partitionnement, décidé sur mesures

Le plan prévoyait un partitionnement mensuel de `orders`, `payments` et `shipment_events`. Avant de toucher au schéma, chaque candidat a été reproduit sur la base de mesure : copie normale contre copie partitionnée, mêmes données (`scripts/benchmark-partitioning.py`, `docs/evidence/etape9-partitionnement-retours/`).

| Opération | Normale | Partitionnée | Lecture |
|---|---|---|---|
| Commandes : recherche par numéro | 0,09 ms | 1,14 ms | **12 fois plus lent** : un numéro de commande n'indique pas sa partition |
| Commandes : chiffre d'affaires d'un mois | 10,1 ms | 6,3 ms | gain faible |
| Commandes : chiffre d'affaires mensuel sur un an | 81 ms | 88 ms | aucun gain |
| Suivi d'un colis (événements) | 0,09 ms | 0,54 ms (0,21 ms borné par la date du colis) | plus lent |
| Suppression d'un mois d'événements de suivi | 0,25 s | 0,02 s | gain, mais rien ne le demande aujourd'hui |
| **Purge des journaux techniques (7 jours gardés, 30 j × 60 000)** | **1,8 s, 218 Mo de journal** | **0,26 s, 0,8 Mo de journal** | **7 fois plus rapide, 270 fois moins de journal, pas de lignes mortes** |

Décision :
1. **Ne pas partitionner `orders` ni `payments`.** Il faudrait ajouter la date à leur clé primaire et refaire 8 clés étrangères et 10 triggers, et la requête la plus fréquente, la recherche par numéro, serait 12 fois plus lente. Avec 200 000 lignes, le gain sur les rapports par période est négligeable, et les index existants suffisent.
2. **Ne pas partitionner `shipment_events`** à ce volume (2 millions de lignes, 290 Mo). Le seul gain est l'archivage d'un mois, que rien ne demande, et le suivi des colis ralentirait.
3. **Partitionner `monitoring.application_logs` par jour**, le seul cas nettement gagnant : une table temporelle purgée chaque semaine.
   - Partitions quotidiennes (jours UTC), plus une partition par défaut pour les dates hors plage (fixtures, ou partition non créée à temps).
   - La purge supprime les partitions entièrement antérieures à la limite, puis supprime ligne par ligne ce qui reste avant la limite (partition par défaut, jour à cheval), et prépare les 14 jours suivants. La création d'une partition déplace d'abord les lignes du même jour déjà tombées dans la partition par défaut.
   - La clé primaire devient `(log_id, created_at)`. Les droits sont recréés à l'identique.
   - Les 167 694 journaux existants ont été recopiés pendant la migration.

## Partie B : retours produits (RMA)

Les retours sont placés dans le schéma `inventory`, propriétaire des colis dont ils reviennent et du stock où ils retournent.

1. **Tables** `returns` (un retour par colis) et `return_items` (prix payé par ligne, puis décision : remise en stock ou rebut).
2. **Règles en base**, chacune couverte par un test négatif (`tests/integration/test_return_rules.py`, 15 tests) :
   - seul un colis **livré** de la même commande peut faire l'objet d'un retour ;
   - la demande doit être faite **dans les 14 jours** suivant la livraison (droit de rétractation) ;
   - on ne retourne jamais plus que ce qui a été livré, retours précédents compris ; les retours refusés ne comptent pas ;
   - les lignes sont figées dès la décision ;
   - machine à états : `REQUESTED → APPROVED | REJECTED`, `APPROVED → RECEIVED`, `RECEIVED → REFUNDED`. Un refus exige son motif. Un retour vide ne peut pas être accepté. La réception exige une décision pour chaque ligne. Le remboursement ne peut pas dépasser la valeur des lignes retournées. Un retour remboursé ou refusé est définitif.
3. **Remise en stock dans la transaction de réception** : les lignes « remise en stock » augmentent le stock de l'entrepôt du colis, avec un ajustement qui garde la trace du retour. Les règles de capacité de l'entrepôt continuent de s'appliquer, et le cache de disponibilité est mis à jour.
4. **Remboursement** par l'API interne du paiement, avec la clé d'idempotence `return:<id>` : un remboursement relancé ne paie jamais deux fois.
   - Le montant est la valeur des lignes au prix payé, diminuée de la remise de commande en proportion. Deux retours partiels qui couvrent toute la commande remboursent exactement le montant payé.
   - Un remboursement partiel laisse la commande `DELIVERED`. Une fois tout remboursé, le paiement passe `REFUNDED` et la commande suit, par la réconciliation existante.
   - Si le paiement est indisponible, le retour reste `RECEIVED`, avec l'erreur notée : le staff relance.
5. **Interface** :
   - côté client, une section « Retours » dans le détail d'une commande, avec un formulaire tant que des articles livrés depuis moins de 14 jours peuvent être retournés ;
   - côté staff, un panneau « Retours produits » dans la page Logistique : accepter, refuser avec un motif, réceptionner ligne par ligne, rembourser.
6. **Historique** : le générateur crée 4 617 retours pour les 3 132 commandes remboursées dont les colis avaient été livrés. Les commandes jamais livrées (colis retournés après deux échecs) n'ont pas de retour produit. Les dates respectent la fenêtre de 14 jours, et la somme des remboursements de chaque commande égale exactement ce qui a été payé. `verify` contrôle les deux points.

## Défaut corrigé : métriques du catalogue après un redémarrage (étape 6b)

Après un redémarrage de Docker, le répertoire `tmpfs` des métriques multiprocessus du catalogue (`/tmp/prometheus`) appartenait à `root`. Le service, qui tourne sous l'utilisateur `market`, ne pouvait plus y écrire : **chaque requête GraphQL échouait en 500**, et la création de commande renvoyait `CATALOGUE_UNAVAILABLE`. Le healthcheck restait vert, parce que `/health` n'écrit pas de métrique. Le montage est maintenant `/tmp/prometheus:mode=1777`, et la correction a été vérifiée par un redémarrage du conteneur. Un healthcheck qui passe par une vraie requête GraphQL l'aurait détecté ; c'est à décider avec le propriétaire du dépôt.

## Alternatives écartées

- **Partitionnement par hachage de `shipment_events` par colis.** La recherche par colis resterait rapide, mais on perdrait le seul bénéfice recherché, l'archivage par date.
- **Retours dans le schéma `orders`.** Ils reviennent d'un colis et retournent dans un stock : `inventory` possède les deux. Orders reste la source des prix payés et de la propriété, lus par son API.
- **Remboursement déclenché par Orders.** Il faudrait un aller-retour de plus, alors que le service de paiement offre déjà un remboursement idempotent par clé.
