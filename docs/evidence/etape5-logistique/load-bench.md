# Chargement du volume sur `market_volume` (étape 5)

Commande : `python data/seeds/volume.py load --target bench`. Les commandes, paiements et factures étaient déjà chargés (0 ligne insérée) : seules les migrations 017 et 018 et l'historique logistique sont nouveaux. Sortie brute :

```text
Loading market-hardware-volume-v1 (seed 20261127) into target 'bench'
  COPY into staging tables            3761628 rows     39.2 s
  insert warehouses                         0 rows      0.1 s
  insert customers                          0 rows      0.4 s
  insert promo_codes                        0 rows      0.0 s
  insert stock (capacity trigger)           0 rows      0.0 s
    2025-11: orders+lines+payments in 7.2 s
    2025-11: parcels+picking+tracking in 40.0 s
    2025-12: orders+lines+payments in 1.2 s
    2025-12: parcels+picking+tracking in 39.6 s
    2026-01: orders+lines+payments in 1.2 s
    2026-01: parcels+picking+tracking in 35.7 s
    2026-02: orders+lines+payments in 1.6 s
    2026-02: parcels+picking+tracking in 31.0 s
    2026-03: orders+lines+payments in 1.5 s
    2026-03: parcels+picking+tracking in 30.8 s
    2026-04: orders+lines+payments in 1.1 s
    2026-04: parcels+picking+tracking in 25.8 s
    2026-05: orders+lines+payments in 1.0 s
    2026-05: parcels+picking+tracking in 30.5 s
    2026-06: orders+lines+payments in 2.1 s
    2026-06: parcels+picking+tracking in 39.1 s
    2026-07: orders+lines+payments in 0.9 s
    2026-07: parcels+picking+tracking in 40.8 s
    2026-08: orders+lines+payments in 2.3 s
    2026-08: parcels+picking+tracking in 27.0 s
    2026-09: orders+lines+payments in 1.4 s
    2026-09: parcels+picking+tracking in 35.0 s
    2026-10: orders+lines+payments in 1.1 s
    2026-10: parcels+picking+tracking in 15.5 s
  insert orders + lines + payments + codes        0 rows     22.7 s
  insert parcels + picking + tracking  2950646 rows    390.9 s
  ANALYZE                                   0 rows      3.3 s
Done in 456.7 s (report: data\volume\reports\load-bench.json)
Verification:
  [OK] customers count 25000 / 25000
  [OK] orders count 200000 / 200000
  [OK] order_items count 368212 / 368212
  [OK] payments count 202810 / 202810
  [OK] invoices count 189588 / 189588
  [OK] stock count 3527 / 3527
  [OK] warehouses count 4 / 4
  [OK] promo_codes count 5 / 5
  [OK] promo_redemptions count 11424 / 11424
  [OK] shipments count 279378 / 279378
  [OK] shipment_items count 348879 / 348879
  [OK] picking_tasks count 348879 / 348879
  [OK] shipment_events count 1973510 / 1973510
  [OK] order totals equal their lines minus the promotion discount 0 mismatches
  [OK] order status distribution {"CANCELLED": 2966, "DELIVERED": 183917, "PAID": 514, "PAYMENT_FAILED": 7446, "REFUNDED": 4165, "SHIPPED": 992}
  [OK] recognised revenue 93,654,459.78 EUR
  [OK] promotion code usage (used_count = active uses) BIENVENUE10 4623, BLACKFRIDAY2025 1957, CYBERMONDAY2025 235, SOLDESETE2026 1891, SOLDESHIVER2026 1842
  [OK] every paid order has its parcels 0 orders without parcel
  [OK] parcels hold exactly the paid lines 0 mismatches
  [OK] parcel status distribution {"DELIVERED": 275671, "IN_TRANSIT": 902, "OUT_FOR_DELIVERY": 415, "PACKED": 563, "PENDING": 20, "PICKING": 193, "RETURNED": 1540, "SHIPPED": 74}
  [..] delivered parcels late against their promise: 5.6 %
  [OK] peak day 2025-11-28 (Black Friday) 3756 orders
  [..] Lille Lesquin          utilisation 64.0 %
  [..] Lyon Saint-Exupery     utilisation 76.0 %
  [..] Bordeaux Merignac      utilisation 83.0 %
  [..] Strasbourg Entzheim    utilisation 91.5 %
```
