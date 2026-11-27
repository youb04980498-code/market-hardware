# ADR 0026 : factures PDF automatiques

Statut : **implémentée et mesurée** (étape 20).

## Contexte

Le cahier des charges V3 demande une facture PDF après chaque paiement réussi :
- BR-10 : une seule facture par paiement éligible ;
- §9 : le traitement passe par `payment.succeeded`, l'outbox, Kafka puis un worker de facturation, et le PDF est rangé dans MinIO ;
- AC-16 : un paiement réussi produit un PDF et un seul enregistrement ;
- AC-18 : rejouer le paiement ou l'événement ne crée pas de seconde facture.

Ayoub avait posé le socle en base : `payments.invoices` (unique par `payment_id`), le contrôle facture ↔ paiement (`check_invoice`) et l'immuabilité d'une facture émise (`guard_invoice`). Il n'y avait ni worker, ni document, ni accès client.

Ce worker est aussi le **premier consommateur métier de Kafka** du projet : jusqu'ici, seul Spark lisait les topics.

## Décision

Un worker **`invoice-worker`** (`workers/invoice`, profil `commerce`) appartient au domaine Payments. Il utilise le rôle `market_payments_api`, comme `checkout-saga` utilise celui d'Orders.

1. **Consommation** : il lit `payment.succeeded` dans `market.payments.v1`. Il note chaque `event_id` dans `monitoring.consumer_inbox` et crée au plus une facture `PENDING` par paiement (verrou par paiement, puis `UNIQUE(payment_id)`). L'offset Kafka n'est validé qu'**après** le commit en base : un crash fait relire l'événement, sans effet de bord.
2. **Document** : il lit la commande figée par Orders par son API interne (`GET /internal/orders/{id}`, déjà ouverte à Payments), jamais ses tables. Il vérifie que `lignes − remise + frais de port` = total de la commande = montant payé, puis produit le PDF avec ReportLab, la bibliothèque citée par le cahier des charges.
   - Le PDF contient le numéro, l'identité marchande fictive, la date, les lignes, les quantités, les prix, la remise, les frais de port, le total et la TVA incluse.
   - Le rendu est déterministe : la même facture produit les mêmes octets.
3. **Stockage** : le PDF va dans un bucket MinIO **privé**, `market-invoices`, sous `invoices/<année>/<numéro>.pdf`. Un compte dédié, `invoice-store`, n'a que la lecture et l'écriture sous `invoices/*` (`scripts/configure-invoices.py`).
4. **Émission** : la facture passe en `ISSUED`. Dans la même transaction, un trigger écrit `invoice.ready` dans l'outbox Payments. Le payload ne contient ni e-mail ni nom (`contracts/events/invoice.ready.v1.schema.json`).
5. **Accès** :
   - `GET /api/payments/orders/{order_id}/invoice` et `GET /api/payments/invoices/{id}/pdf` sont réservés au propriétaire du paiement et au staff ;
   - pour un autre client, la facture est « introuvable » (404), comme une commande qui ne lui appartient pas ;
   - un appel anonyme reçoit 401.
6. **Pannes** : si Orders ou MinIO est indisponible, la facture reste `PENDING` et le worker réessaie après 1 s, 2 s, 4 s… jusqu'à 5 min au plus. Un total incohérent n'est **jamais** émis : la facture reste `PENDING` avec `INVOICE_TOTAL_MISMATCH`.

Numérotation : `FA-<année>-<séquence>`. Le volume historique utilise `MHV-<année>-…`, donc les deux séries ne peuvent pas entrer en collision.

## Options écartées

| Option | Pourquoi non |
|---|---|
| Générer le PDF dans le trigger ou dans la Saga de paiement | Un trigger n'appelle jamais de service externe (règle du projet). Dans la Saga, une panne de MinIO bloquerait l'encaissement : la facture doit rester un effet secondaire. |
| Lire `orders.order_items` directement depuis Payments | C'est un accès entre schémas, interdit. L'API interne d'Orders existe déjà pour Payments. |
| Bucket public ou lien pré-signé | Une facture est un document financier personnel : le contrôle du propriétaire passe par l'API Payments. |
| Régénérer les 189 588 factures historiques du volume | Ce serait un effet massif et sans valeur de démonstration. Elles gardent leur clé sans document (`INVOICE_DOCUMENT_MISSING`). |

## Conséquences

- **Mesuré** (`docs/evidence/etape20-factures/run.json`, 20 commandes) : le délai entre `payment.succeeded` et `invoice.ready` est de 2,4 s en médiane, avec un p95 de 3,4 s et un maximum de 4,1 s. Chaque paiement a exactement une facture.
- **Reprise** : worker arrêté, 5 commandes payées pendant l'arrêt. Aucune facture n'apparaît pendant la panne, puis les 5 sont émises 24 s après le redémarrage, une par paiement.
- **Rejeu** : le même événement envoyé 10 fois dans Kafka produit une facture et un `invoice.ready`.
- **Premier démarrage** : un nouveau groupe de consommateurs commence en fin de topic (`INVOICE_START_OFFSET=latest`). Les paiements antérieurs ne sont facturés qu'avec `--catch-up-since`, pour éviter des milliers de PDF et d'e-mails issus des tests de charge.
- **Numérotation** : la séquence PostgreSQL ne revient pas en arrière. Un trou n'apparaît que si une transaction échoue après l'attribution du numéro. Une numérotation légale stricte demanderait un compteur verrouillé.

## À faire valider par Youb

- Nouveau worker (`invoice-worker`) et nouveau type d'événement `invoice.ready`, dans le topic existant `market.payments.v1`.
- Nouveau bucket MinIO privé avec son compte, et dépendance `minio` ajoutée au service Payments.
- Droits `INSERT` sur `monitoring.consumer_inbox` et `monitoring.worker_status` pour le rôle Payments (migration 025).
