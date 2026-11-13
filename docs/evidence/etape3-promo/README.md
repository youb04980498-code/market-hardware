# Étape 3 : preuves des codes promo

PostgreSQL 16.16 sous Docker Desktop (Windows). Décision et règles : [ADR 0012](../../ADR/0012-codes-promo.md).

## 1. Aucun dépassement de limite sous forte concurrence

`python scripts/benchmark-promo.py` crée une base jetable (`market_volume_promo`) à partir des migrations suivies. Elle contient 5 000 clients et un code `BENCH1000` limité à 1 000 utilisations, avec une utilisation par client. 50 connexions lancent ensuite **5 000 commandes simultanées**, toutes libérées en même temps par une barrière. Chaque commande s'écrit dans une transaction (commande, ligne, utilisation du code), comme le fait le service Orders. Résultat brut : [`promo-race.json`](promo-race.json).

| Mesure | Sans code (référence) | Avec le code limité à 1 000 |
|---|---|---|
| Commandes acceptées | 5 000 | **1 000** |
| Refusées « Promo code unavailable » | 0 | **4 000** |
| Autres erreurs | 0 | 0 |
| Compteur `used_count` final | — | **1 000** |
| Utilisations actives / clients distincts / commandes remisées | — | 1 000 / 1 000 / 1 000 |
| Débit | 665 commandes/s | 277 commandes/s |
| Latence p50 / p95 / max | 63 / 112 / 481 ms | 94 / 641 / 3 066 ms |

**Lecture.**
- La limite tient exactement : le verrou pris par la mise à jour conditionnelle du compteur empêche deux transactions de consommer la même dernière utilisation.
- Le prix de cette garantie : les commandes qui utilisent le même code se sérialisent sur sa ligne (débit divisé par 2,4, p95 multiplié par 6). C'est le pire cas, car ici chaque tentative atteint la base.
- Dans l'application, la vérification préalable du service refuse un code épuisé **avant** d'ouvrir la transaction. Seules les tentatives faites avant l'épuisement touchent donc la ligne chaude.

## 2. Coût des nouveaux triggers sur le chargement de l'historique

`python scripts/benchmark-triggers.py run --label step3` charge l'historique complet avec ses codes : 200 000 commandes, dont 11 424 remisées, et 189 588 factures. Résultat brut : [`load-with-promotions.json`](load-with-promotions.json).

Temps passé dans les fonctions de trigger pendant ce même chargement (`pg_stat_user_functions`) :

| Fonction | Appels | Temps | Part du temps des triggers |
|---|---|---|---|
| `orders.check_order_total` | 568 212 | 62,2 s | 42,8 % |
| `orders.guard_item_snapshot` | 368 212 | 26,1 s | 18,0 % |
| `orders.validate_line_snapshot` | 368 212 | 20,6 s | 14,2 % |
| `monitoring.audit_change` | 402 810 | 17,9 s | 12,3 % |
| **`orders.check_order_discount`** (nouveau) | 22 848 | 9,4 s | **6,5 %** |
| **`orders.consume_promo`** (nouveau) | 11 424 | 3,8 s | **2,6 %** |

**Optimisation appliquée pendant la mesure.** La première version déclenchait `check_order_discount` pour **chaque** commande insérée : 211 424 appels, 49 s. Restreinte aux commandes qui ont une remise (`WHEN (NEW.discount_cents <> 0)`), elle tombe à 22 848 appels et 9,4 s, sans perdre de cas. Une commande sans remise qui aurait quand même une utilisation reste détectée par le déclencheur de `promo_redemptions`.

**Variabilité de la machine.** Le même chargement a pris de 131 s à 385 s d'une mesure à l'autre, selon l'activité des autres conteneurs : Spark, MongoDB, contrôles de santé. Les fonctions **inchangées** varient dans les mêmes proportions. Les comparaisons ci-dessus se font donc **au sein d'une même mesure** (part du temps des triggers), pas entre deux mesures.

## 3. Règles métier : un test négatif par règle

- `tests/integration/test_promo_rules.py` (22 tests) couvre :
  - la limite totale et l'utilisation unique par client ;
  - les codes inactifs, expirés ou pas encore valides ;
  - le panier minimum ;
  - une remise supérieure au code ou au panier ;
  - une remise sans utilisation ou différente de l'utilisation ;
  - le cumul de codes et l'utilisation d'un autre client ;
  - le compteur modifié à la main, les conditions modifiées et la réactivation d'une utilisation rendue ;
  - la remise d'une commande confirmée ;
  - la restitution après un échec, une annulation ou un remboursement ;
  - une course de 20 acheteurs pour 5 utilisations.
- `services/orders-service/tests/test_promotions.py` couvre le calcul côté serveur : arrondi, plafond, ciblage, motifs de refus, et le fait qu'aucune remise ne vient du client.
- `tests/integration/test_promo_api.py` passe par la vraie passerelle :
  - administration par le staff uniquement ;
  - prévisualisation sans consommation ;
  - commande remisée payée au bon montant ;
  - réutilisation refusée et code épuisé ;
  - utilisation rendue après remboursement et après refus de paiement.
- `tests/unit/test_volume_dataset.py` vérifie que les 11 424 utilisations historiques respectent toutes les règles.
