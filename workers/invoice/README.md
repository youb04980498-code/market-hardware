# Invoice worker

Étape 20, [ADR 0026](../../docs/ADR/0026-factures-pdf-automatiques.md). Processus du domaine Payments (rôle `market_payments_api`).

1. Il lit `payment.succeeded` dans `market.payments.v1` et crée au plus une facture `PENDING` par paiement. L'événement est noté dans `monitoring.consumer_inbox`, et `payments.invoices.payment_id` est unique : un événement rejoué ne crée jamais une seconde facture.
2. Il lit la commande figée par Orders, par son API interne (`GET /internal/orders/{id}`, jamais ses tables), produit le PDF avec ReportLab et le range dans le bucket privé MinIO `market-invoices`, sous `invoices/<année>/<numéro>.pdf`.
3. Il passe la facture en `ISSUED`. Dans la même transaction, la base écrit `invoice.ready` dans l'outbox Payments, et ce message est publié dans Kafka.

Si Orders ou MinIO est indisponible, la facture reste `PENDING` et le worker réessaie avec un délai croissant, au plus 5 minutes. Un montant incohérent n'est jamais émis : la facture reste `PENDING`, avec `last_error = INVOICE_TOTAL_MISMATCH`.

```powershell
python scripts/configure-invoices.py                       # bucket privé + compte MinIO, secrets dans .env
docker compose --profile commerce up -d --build invoice-worker
docker compose --profile commerce run --rm invoice-worker python -m invoice_worker.main --catch-up-since 2026-11-27
```

Un nouveau groupe de consommateurs commence à la fin du topic (`INVOICE_START_OFFSET=latest`). Les paiements antérieurs au premier démarrage ne sont facturés que par `--catch-up-since`.
