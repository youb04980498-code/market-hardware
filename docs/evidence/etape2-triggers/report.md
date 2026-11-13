# Étape 2 — mesures avant/après des triggers

Généré par `scripts/benchmark-triggers.py compare` à partir de `before.json` (2026-11-13T16:23) et `after.json` (2026-11-13T17:02).
PostgreSQL 16.16, jeu `market-hardware-volume-v1` (graine 20261127), base isolée par variante (`market_volume_<label>`).

## Chargement

| Mesure | Avant | Après | Gain |
|---|---|---|---|
| Commandes + lignes + paiements (771022 lignes) | 138.8 s | 130.83 s | x1.1 |
| Factures chargées (budget 600 s) | 56760 / 189588 en 2093.5 s | 189588 / 189588 en 26.2 s | — |
| Débit factures | 27 /s | 7236 /s | x266.9 |

Factures, mois par mois (le coût « avant » croît avec le nombre de factures déjà présentes) :

| Mois | Avant (s) | Après (s) |
|---|---|---|
| 2025-11 | 216.83 | 2.0 |
| 2025-12 | 319.64 | 1.69 |
| 2026-01 | 1557.04 | 1.7 |
| 2026-02 | non chargé | 1.86 |
| 2026-03 | non chargé | 4.04 |
| 2026-04 | non chargé | 2.17 |
| 2026-05 | non chargé | 1.77 |
| 2026-06 | non chargé | 2.38 |
| 2026-07 | non chargé | 2.47 |
| 2026-08 | non chargé | 2.02 |
| 2026-09 | non chargé | 2.11 |
| 2026-10 | non chargé | 1.98 |

## Réservations concurrentes (entrepôt 104, un produit distinct par client)

| Clients | Cycles/s avant | Cycles/s après | p95 avant | p95 après | Attentes de verrou max avant | après | Erreurs avant / après |
|---|---|---|---|---|---|---|---|
| 1 | 56.2 | 58.7 | 24.7 ms | 26.3 ms | 0 | 0 | 0 / 0 |
| 10 | 82.8 | 238.3 | 144.9 ms | 73.4 ms | 9 | 0 | 0 / 0 |
| 50 | 81.3 | 389.4 | 1024.5 ms | 234.2 ms | 49 | 12 | 0 / 0 |

## Temps passé dans les fonctions de trigger

### Chargement des commandes, lignes et paiements

| Fonction | Appels avant | Total avant (ms) | Appels après | Total après (ms) |
|---|---|---|---|---|
| `orders.check_order_total` | 568212 | 47767.8 | 568212 | 38886.0 |
| `orders.guard_item_snapshot` | 368212 | 20819.5 | 368212 | 22481.5 |
| `monitoring.audit_change` | 402810 | 13755.9 | 402810 | 10851.9 |
| `orders.validate_line_snapshot` | 368212 | 12315.2 | 368212 | 13244.3 |
| `monitoring.emit_event` | 402810 | 5536.1 | 402810 | 5097.8 |
| `monitoring.guard_initial_status` | 402810 | 3934.3 | 402810 | 3530.1 |
| `inventory.guard_capacity` | 3527 | 337.7 | 3527 | 819.7 |
| `inventory.check_reserved` | 3527 | 137.8 | 3527 | 420.3 |

### Chargement des factures

| Fonction | Appels avant | Total avant (ms) | Appels après | Total après (ms) |
|---|---|---|---|---|
| `payments.check_invoice` | 56760 | 2088365.3 | 189588 | 10493.3 |
| `monitoring.audit_change` | 56760 | 1872.8 | 189588 | 5376.5 |

### Réservations, 50 clients

| Fonction | Appels avant | Total avant (ms) | Appels après | Total après (ms) |
|---|---|---|---|---|
| `inventory.reserve_stock` | 3374 | 1000179.9 | 15770 | 25216.3 |
| `inventory.guard_capacity` | 3374 | 999004.1 | 0 | 0.0 |
| `monitoring.emit_event` | 3374 | 2669.9 | 15770 | 57440.9 |
| `inventory.check_reserved` | 6748 | 1669.1 | 31540 | 31883.5 |
| `monitoring.audit_change` | 3374 | 408.8 | 15770 | 15384.2 |
| `inventory.touch_stock` | 0 | 0 | 15770 | 1021.7 |

## Plans d'exécution (après chargement)

`invoice_check_global` est la requête que l'ancien trigger exécutait **pour chaque facture** écrite ; `invoice_check_targeted` est celle de la migration 015. Les deux sont exécutées sur chaque base : « avant » ne contient que les factures chargées dans le budget, « après » contient l'année complète, ce qui montre le coût par ligne qu'aurait l'ancien contrôle à pleine échelle.

### `invoice_check_global`

Avant :

```
Result  (cost=0.87..0.88 rows=1 width=1) (actual time=37.167..37.169 rows=1 loops=1)
  Buffers: shared hit=2358
  InitPlan 1 (returns $0)
    ->  Merge Join  (cost=0.76..6384.60 rows=56760 width=0) (actual time=37.164..37.165 rows=0 loops=1)
          Merge Cond: (i.payment_id = p.payment_id)
          Join Filter: ((p.status <> ALL ('{SUCCEEDED,REFUNDED}'::text[])) OR (i.order_id <> p.order_id) OR (i.total_cents <> p.amount_cents))
          Rows Removed by Join Filter: 56760
          Buffers: shared hit=2358
          ->  Index Scan using invoices_payment_id_key on invoices i  (cost=0.29..2461.69 rows=56760 width=24) (actual time=0.011..8.444 rows=56760 loops=1)
                Buffers: shared hit=1135
          ->  Index Scan using payments_pkey on payments p  (cost=0.42..8778.57 rows=202810 width=33) (actual time=0.010..10.653 rows=60997 loops=1)
                Buffers: shared hit=1223
Planning:
  Buffers: shared hit=151
Planning Time: 1.647 ms
Execution Time: 37.221 ms
```

Après :

```
Result  (cost=0.99..1.00 rows=1 width=1) (actual time=594.520..594.523 rows=1 loops=1)
  Buffers: shared hit=756139 read=5482 written=4200
  InitPlan 1 (returns $3)
    ->  Nested Loop  (cost=0.42..107651.30 rows=189588 width=0) (actual time=594.516..594.517 rows=0 loops=1)
          Buffers: shared hit=756139 read=5482 written=4200
          ->  Seq Scan on invoices i  (cost=0.00..5164.88 rows=189588 width=24) (actual time=0.009..44.547 rows=189588 loops=1)
                Buffers: shared hit=1805 read=1464 written=1261
          ->  Index Scan using payments_pkey on payments p  (cost=0.42..0.53 rows=1 width=33) (actual time=0.003..0.003 rows=0 loops=189588)
                Index Cond: (payment_id = i.payment_id)
                Filter: ((status <> ALL ('{SUCCEEDED,REFUNDED}'::text[])) OR (i.order_id <> order_id) OR (i.total_cents <> amount_cents))
                Rows Removed by Filter: 1
                Buffers: shared hit=754334 read=4018 written=2939
Planning:
  Buffers: shared hit=136 read=13
Planning Time: 2.258 ms
Execution Time: 594.608 ms
```

### `invoice_check_targeted`

Avant :

```
Result  (cost=17.10..17.11 rows=1 width=1) (actual time=0.114..0.115 rows=1 loops=1)
  Buffers: shared hit=10
  InitPlan 3 (returns $2)
    ->  Nested Loop  (cost=1.04..17.10 rows=1 width=0) (actual time=0.113..0.114 rows=0 loops=1)
          Join Filter: ((p.status <> ALL ('{SUCCEEDED,REFUNDED}'::text[])) OR (i.order_id <> p.order_id) OR (i.total_cents <> p.amount_cents))
          Rows Removed by Join Filter: 1
          Buffers: shared hit=10
          InitPlan 2 (returns $1)
            ->  Result  (cost=0.32..0.33 rows=1 width=8) (actual time=0.076..0.076 rows=1 loops=1)
                  Buffers: shared hit=3
                  InitPlan 1 (returns $0)
                    ->  Limit  (cost=0.29..0.32 rows=1 width=8) (actual time=0.074..0.075 rows=1 loops=1)
                          Buffers: shared hit=3
                          ->  Index Only Scan using invoices_payment_id_key on invoices  (cost=0.29..1953.59 rows=56760 width=8) (actual time=0.074..0.074 rows=1 loops=1)
                                Index Cond: (payment_id IS NOT NULL)
                                Heap Fetches: 0
                                Buffers: shared hit=3
          ->  Index Scan using invoices_payment_id_key on invoices i  (cost=0.29..8.31 rows=1 width=24) (actual time=0.088..0.088 rows=1 loops=1)
                Index Cond: (payment_id = $1)
                Buffers: shared hit=6
          ->  Index Scan using payments_pkey on payments p  (cost=0.42..8.44 rows=1 width=33) (actual time=0.015..0.015 rows=1 loops=1)
                Index Cond: (payment_id = $1)
                Buffers: shared hit=4
Planning:
  Buffers: shared hit=4
Planning Time: 0.399 ms
Execution Time: 0.198 ms
```

Après :

```
Result  (cost=17.37..17.38 rows=1 width=1) (actual time=0.280..0.284 rows=1 loops=1)
  Buffers: shared hit=10 read=2
  InitPlan 3 (returns $2)
    ->  Nested Loop  (cost=1.32..17.37 rows=1 width=0) (actual time=0.277..0.280 rows=0 loops=1)
          Join Filter: ((p.status <> ALL ('{SUCCEEDED,REFUNDED}'::text[])) OR (i.order_id <> p.order_id) OR (i.total_cents <> p.amount_cents))
          Rows Removed by Join Filter: 1
          Buffers: shared hit=10 read=2
          InitPlan 2 (returns $1)
            ->  Result  (cost=0.47..0.48 rows=1 width=8) (actual time=0.076..0.077 rows=1 loops=1)
                  Buffers: shared hit=2 read=2
                  InitPlan 1 (returns $0)
                    ->  Limit  (cost=0.42..0.47 rows=1 width=8) (actual time=0.073..0.074 rows=1 loops=1)
                          Buffers: shared hit=2 read=2
                          ->  Index Only Scan using invoices_payment_id_key on invoices  (cost=0.42..8678.21 rows=189588 width=8) (actual time=0.072..0.072 rows=1 loops=1)
                                Index Cond: (payment_id IS NOT NULL)
                                Heap Fetches: 1
                                Buffers: shared hit=2 read=2
          ->  Index Scan using invoices_payment_id_key on invoices i  (cost=0.42..8.44 rows=1 width=24) (actual time=0.091..0.092 rows=1 loops=1)
                Index Cond: (payment_id = $1)
                Buffers: shared hit=6 read=2
          ->  Index Scan using payments_pkey on payments p  (cost=0.42..8.44 rows=1 width=33) (actual time=0.113..0.114 rows=1 loops=1)
                Index Cond: (payment_id = $1)
                Buffers: shared hit=4
Planning:
  Buffers: shared hit=2 read=2
Planning Time: 0.669 ms
Execution Time: 0.398 ms
```

### `capacity_sum_per_warehouse`

Avant :

```
Aggregate  (cost=47.44..47.45 rows=1 width=8) (actual time=0.451..0.452 rows=1 loops=1)
  Buffers: shared hit=63
  ->  Index Scan using stock_warehouse_idx on stock  (cost=0.28..45.30 rows=858 width=4) (actual time=0.082..0.377 rows=858 loops=1)
        Index Cond: (warehouse_id = 104)
        Buffers: shared hit=63
Planning:
  Buffers: shared hit=21
Planning Time: 0.416 ms
Execution Time: 0.499 ms
```

Après :

```
Aggregate  (cost=41.44..41.45 rows=1 width=8) (actual time=0.597..0.599 rows=1 loops=1)
  Buffers: shared hit=32 read=5
  ->  Index Scan using stock_warehouse_idx on stock  (cost=0.28..39.30 rows=858 width=4) (actual time=0.092..0.497 rows=858 loops=1)
        Index Cond: (warehouse_id = 104)
        Buffers: shared hit=32 read=5
Planning:
  Buffers: shared hit=27
Planning Time: 0.528 ms
Execution Time: 0.662 ms
```

### `active_reservations_sum`

Avant :

```
Aggregate  (cost=7.54..7.55 rows=1 width=8) (actual time=0.059..0.060 rows=1 loops=1)
  Buffers: shared hit=8
  InitPlan 2 (returns $1)
    ->  Result  (cost=0.68..0.69 rows=1 width=8) (actual time=0.034..0.035 rows=1 loops=1)
          Buffers: shared hit=4
          InitPlan 1 (returns $0)
            ->  Limit  (cost=0.28..0.68 rows=1 width=8) (actual time=0.033..0.033 rows=1 loops=1)
                  Buffers: shared hit=4
                  ->  Index Only Scan using stock_pkey on stock  (cost=0.28..339.20 rows=858 width=8) (actual time=0.032..0.032 rows=1 loops=1)
                        Index Cond: ((product_id IS NOT NULL) AND (warehouse_id = 104))
                        Heap Fetches: 1
                        Buffers: shared hit=4
  ->  Index Scan using reservations_stock_idx on reservations  (cost=0.28..6.85 rows=1 width=4) (actual time=0.057..0.057 rows=0 loops=1)
        Index Cond: ((product_id = $1) AND (warehouse_id = 104) AND (status = 'ACTIVE'::text))
        Buffers: shared hit=8
Planning:
  Buffers: shared hit=54
Planning Time: 0.503 ms
Execution Time: 0.117 ms
```

Après :

```
Aggregate  (cost=7.54..7.55 rows=1 width=8) (actual time=0.136..0.137 rows=1 loops=1)
  Buffers: shared hit=6 read=1
  InitPlan 2 (returns $1)
    ->  Result  (cost=0.55..0.56 rows=1 width=8) (actual time=0.088..0.089 rows=1 loops=1)
          Buffers: shared hit=3 read=1
          InitPlan 1 (returns $0)
            ->  Limit  (cost=0.28..0.55 rows=1 width=8) (actual time=0.084..0.085 rows=1 loops=1)
                  Buffers: shared hit=3 read=1
                  ->  Index Only Scan using stock_pkey on stock  (cost=0.28..229.75 rows=858 width=8) (actual time=0.083..0.083 rows=1 loops=1)
                        Index Cond: ((product_id IS NOT NULL) AND (warehouse_id = 104))
                        Heap Fetches: 1
                        Buffers: shared hit=3 read=1
  ->  Index Only Scan using reservations_active_stock_idx on reservations  (cost=0.12..6.98 rows=1 width=4) (actual time=0.132..0.132 rows=0 loops=1)
        Index Cond: ((product_id = $1) AND (warehouse_id = 104))
        Heap Fetches: 1
        Buffers: shared hit=6 read=1
Planning:
  Buffers: shared hit=50
Planning Time: 0.991 ms
Execution Time: 0.243 ms
```

