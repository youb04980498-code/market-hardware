# Étape 21 : e-mails de confirmation avec la facture

[ADR 0027](../../ADR/0027-e-mails-de-confirmation.md). Mesuré le 27/11/2026 sur la plateforme réelle, dans un entrepôt de test créé par le script. Le serveur SMTP est Mailpit (http://localhost:8025) : il garde les messages et n'en relaie aucun. Les adresses des destinataires ne sont jamais écrites dans les résultats.

```powershell
python scripts/benchmark-notifications.py --orders 20 --recovery 5 --outage-seconds 60 --out docs/evidence/etape21-e-mails/run.json
```

## Délais (20 commandes, horloges de la base)

| Mesure | Médiane | p95 | Max |
|---|---|---|---|
| Paiement → e-mail envoyé | 4,82 s | 5,89 s | 6,18 s |
| `invoice.ready` → e-mail envoyé | 2,63 s | 3,25 s | 3,49 s |

Pour les 20 commandes :
- une livraison chacune ;
- envoi au premier essai ;
- un seul message par facture dans Mailpit, avec `FA-….pdf` en pièce jointe.

## Panne SMTP (Mailpit en pause 60 s)

| Commandes payées pendant la panne | Envoyés pendant la panne | Échecs notés | Délai d'envoi après le retour | Messages par facture |
|---|---|---|---|---|
| 5 | 0 | 5 | 2,3 s | 1 (PDF joint) |

Après le retour, les tentatives vont de 1 à 3 selon le moment où chaque facture a été émise.

## Tests

| Fichier | Ce qu'il prouve |
|---|---|
| `tests/integration/test_notification_rules.py` (6) | Pas d'envoi si la facture n'est pas émise ; une notification par facture, même avec une autre adresse ; `SENT` exige une date et une tentative ; `SENT` est définitif ; les tentatives ne baissent jamais |
| `tests/integration/test_notifications_api.py` (5) | Commande réelle : une livraison `SENT` au client ; un message dans Mailpit, avec le bon destinataire, le `Message-ID` dérivé de la facture et une pièce jointe identique au PDF téléchargé ; date d'envoi visible dans l'API ; **`invoice.ready` rejoué 10 fois = 1 e-mail** ; panne SMTP, nouveaux essais, puis un seul message |
| `services/payment-service/tests/test_notifications.py` (10) | Contenu (lignes, remise, port, total, lien), HTML échappé, `Message-ID` stable, nouvel essai et abandon après 10 essais, jamais d'envoi sans PDF |
| `tests/unit/test_notification_worker.py` (4) | Seul `invoice.ready` est traité ; offset validé après l'écriture ; relecture si Orders est en panne |
| `ui/src/features/invoices/invoice.test.tsx` (5) | « Envoyée par e-mail le … » sur la page de la commande |

## Limites

- Au moins une fois : un plantage entre l'acceptation SMTP et l'écriture `SENT` renverrait le message, avec le même `Message-ID`. Ce cas n'a pas été provoqué.
- Les factures émises avant le premier démarrage du worker ne sont pas envoyées.
