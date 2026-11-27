# Étape 20 : factures PDF automatiques

[ADR 0026](../../ADR/0026-factures-pdf-automatiques.md). Mesuré le 27/11/2026 sur la plateforme réelle, à travers la passerelle, dans un entrepôt de test créé par le script (les données de démo V3 ne sont pas touchées).

```powershell
python scripts/benchmark-invoices.py --orders 20 --recovery 5 --out docs/evidence/etape20-factures/run.json
```

## Délai entre le paiement et la facture

Mesure faite avec les horloges de la base : de l'événement `payment.succeeded` à `invoice.ready`. Le délai de lecture du script n'est pas compté.

| Commandes | Une facture chacune | Médiane | p95 | Max |
|---|---|---|---|---|
| 20 | oui | 2,43 s | 3,35 s | 4,09 s |

Ce délai comprend :
- la publication de l'outbox (cycle de 2 s) ;
- la lecture Kafka ;
- l'appel à Orders ;
- le rendu du PDF ;
- l'écriture dans MinIO.

## Reprise après l'arrêt du worker

| Commandes payées pendant l'arrêt | Factures pendant l'arrêt | Après redémarrage | Délai de rattrapage |
|---|---|---|---|
| 5 | 0 | 5, une par paiement | 24 s (dont le démarrage du conteneur) |

Le worker n'avait pas validé ces offsets Kafka : il relit les événements à son retour.

## Tests

| Fichier | Ce qu'il prouve |
|---|---|
| `tests/integration/test_invoice_rules.py` (8) | Un seul `invoice.ready`, conforme au contrat et sans e-mail ; refus d'une seconde facture pour un paiement, d'un paiement échoué, d'un total différent, d'un retour en arrière et d'une modification d'une facture émise ; droits minimaux du rôle Payments |
| `tests/integration/test_invoices_api.py` (8) | Commande réelle : facture émise, `invoice.ready` dans la même corrélation que le paiement, PDF téléchargé par le propriétaire et le staff, 404 pour un autre client, 401 anonyme, bucket non public, **même événement rejoué 10 fois = 1 facture** |
| `services/payment-service/tests/test_invoices.py` (21) | Montants (lignes − remise + port), refus d'un total incohérent, PDF déterministe et sur plusieurs pages, nouvel essai si MinIO est en panne, accès |
| `tests/unit/test_invoice_worker.py` (4) | Offset Kafka validé seulement après l'écriture en base, relecture après une panne de base, message mal formé ignoré |
| `ui/src/features/invoices/invoice.test.tsx` (4) | Aucune facture demandée avant le paiement, attente pendant la génération, bouton de téléchargement une fois émise |

## Non-régression

- **Passent** (96 tests) : les tests unitaires (586), les règles en base existantes (`test_trigger_rules`, `test_promo_rules`, `test_shipping_rules`, `test_return_rules`) et les parcours `test_returns_api`, `test_shipping_api`.
- **Révélé par `test_phase4.py` et corrigé** : `invoice.ready` portait d'abord l'identifiant de corrélation du worker. Tous les événements d'une commande doivent partager celui de l'achat : c'est maintenant le cas, et `causation_id` désigne le `payment.succeeded` d'origine.
- **Non concluants sur cette plateforme** : 16 tests de `test_phase4.py` sont des injections de pannes.
  - 15 exigent `COMMERCE_TESTING=1` (route `/api/orders/testing/plans`), désactivé ici pour la démonstration.
  - Le test d'indisponibilité de Kafka suppose l'outbox en pause, comme le fait `scripts/test-commerce.ps1`.
  - Ils échouent de la même façon quand le worker de factures est arrêté : l'étape 20 n'en est pas la cause.

## Limites

- Les 189 588 factures du volume historique n'ont pas de PDF : elles affichent « aucun document stocké ».
- Paiements antérieurs au premier démarrage du worker : rattrapage seulement à la demande (`--catch-up-since`).
