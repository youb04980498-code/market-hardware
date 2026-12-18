# ADR 0027 : e-mails de confirmation avec la facture

Statut : **implémentée et mesurée** (étape 21).

## Contexte

Le cahier des charges V3 demande ceci :
- §9 et le schéma des flux : `invoice.ready` est lu par un worker de notification, qui envoie l'e-mail en SMTP avec des nouveaux essais ;
- BR-11 : aucun e-mail avant la confirmation du paiement ;
- §9, étapes 5 et 6 : un journal des tentatives, pas de doublon de notification logique ;
- AC-17 : le message est visible dans Mailpit, et l'envoi reprend après une panne.

Le socle avait prévu en base la table `payments.notification_deliveries` : une par facture et par destinataire, avec les tentatives et la dernière erreur. Une règle y interdit de marquer « envoyé » si la facture n'est pas émise. Il manquait le worker, l'adresse du client et le message.

## Décision

Un worker **`notification-worker`** (`workers/notifications`, profil `commerce`) appartient au domaine Payments, comme `invoice-worker`.

1. **Déclencheur** : il lit `invoice.ready`, publié à l'étape 20. Il n'existe donc jamais d'e-mail sans facture émise, ni avant le paiement (BR-11).
2. **Adresse** : il la demande à Orders, par une nouvelle route interne `GET /internal/orders/{id}/contact`, réservée à Payments. L'adresse **ne passe jamais dans Kafka** : `invoice.ready` ne contient que des identifiants et des montants.
3. **Une notification par facture** : il note l'événement dans l'inbox, puis crée une livraison `PENDING`. La migration 026 ajoute un index unique sur `invoice_id` seul : un événement rejoué après un changement d'adresse ne crée pas un second message. L'offset Kafka n'est validé qu'après le commit en base.
4. **Envoi** : un e-mail en français, en texte et en HTML (lignes, remise, frais de port, total, lien de suivi), avec la facture PDF lue dans le bucket privé. Il est envoyé en SMTP à **Mailpit**, celui qui sert déjà à UnoPim (`unopim-mailpit:1025`). Mailpit **garde les messages et n'en relaie aucun** : aucun e-mail ne quitte la machine.
5. **Pannes** : si SMTP, Orders ou MinIO est indisponible, le worker note `attempts + 1` et `last_error`, puis réessaie après 1 s, 2 s, 4 s… jusqu'à 5 min au plus. Au 10e échec, la livraison passe en `FAILED`. Un e-mail n'est jamais envoyé sans sa facture (`INVOICE_DOCUMENT_MISSING`).
6. **Règles en base** (migration 026) : une livraison `SENT` est définitive (ni retour en arrière, ni autre destinataire), et le nombre de tentatives ne baisse jamais.
7. **Boutique** : la page de la commande affiche « Envoyée par e-mail le … ».

## Options écartées

| Option | Pourquoi non |
|---|---|
| Mettre l'e-mail dans `invoice.ready` | Kafka garde ses messages sans limite depuis l'étape 16 : une donnée personnelle y resterait pour toujours. |
| Lire `orders.customers` depuis Payments | C'est un accès entre schémas, interdit. |
| Envoyer depuis `invoice-worker` | Une panne SMTP bloquerait l'émission des factures. Ce sont deux effets séparés, chacun avec ses nouveaux essais. |
| Un second Mailpit dédié au commerce | Ce serait un conteneur de plus pour le même rôle : celui d'UnoPim est déjà sur le réseau commun. |

## Conséquences

- **Mesuré** (`docs/evidence/etape21-e-mails/run.json`, 20 commandes) : 4,8 s en médiane du paiement à l'e-mail envoyé (p95 5,9 s), et 2,6 s depuis `invoice.ready`. Chaque e-mail part au premier essai, en un seul message par facture dans Mailpit, avec le PDF joint.
- **Panne SMTP** : Mailpit coupé 60 s (`docker pause`, qui garde ses messages), 5 commandes payées pendant la coupure. Aucun envoi pendant la panne, 5 échecs notés, puis les 5 e-mails partent dans les 2,3 s après le retour, un par facture.
- **Rejeu** : `invoice.ready` envoyé 10 fois produit une livraison et un message.
- **Limite assumée (au moins une fois)** : si le worker plante entre l'acceptation par le serveur SMTP et l'écriture `SENT`, le message peut repartir. Il porte alors le **même `Message-ID`**, dérivé de la facture, et les clients de messagerie le dédoublonnent. Ce cas n'a pas été provoqué.
- **Démarrage** : comme pour les factures, un nouveau groupe de consommateurs commence en fin de topic. Les factures émises avant le premier démarrage ne sont pas envoyées.

## À faire valider par Youb

- Nouveau worker `notification-worker`.
- Nouvelle route interne d'Orders `/internal/orders/{id}/contact` (appelant autorisé : Payments).
- Mailpit d'UnoPim utilisé pour le commerce.
- Index unique « une notification par facture » (migration 026).
