# Notification worker

Étape 21, [ADR 0027](../../docs/ADR/0027-e-mails-de-confirmation.md). C'est un processus du domaine Payments (rôle `market_payments_api`).

1. Il lit `invoice.ready` dans `market.payments.v1`. Ce message n'existe qu'une fois la facture émise, donc jamais avant la confirmation du paiement (BR-11).
2. Il demande le nom et l'e-mail du client à Orders par son API interne, `GET /internal/orders/{id}/contact`. L'adresse ne passe jamais par Kafka.
3. Il enregistre **une** livraison par facture dans `payments.notification_deliveries`. Un événement rejoué ne crée ni seconde livraison ni second e-mail.
4. Il envoie l'e-mail en SMTP à Mailpit (`unopim-mailpit:1025`), avec la facture PDF en pièce jointe, puis marque la livraison `SENT`.

Si Mailpit, Orders ou MinIO est indisponible :
- le worker note `attempts + 1` et `last_error` ;
- il réessaie après 1 s, 2 s, 4 s… jusqu'à 5 min au plus ;
- après 10 essais, la livraison passe en `FAILED`.

Mailpit garde tous les messages et n'en relaie aucun : aucun e-mail ne quitte la machine (http://localhost:8025).

```powershell
docker compose --profile commerce up -d --build notification-worker
```
