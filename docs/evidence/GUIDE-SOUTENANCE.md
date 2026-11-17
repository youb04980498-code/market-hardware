# Guide de soutenance : Black Friday et logistique

Environ 15 minutes de démonstration, sur la plateforme locale déjà démarrée. Les identifiants de développement sont dans `.env` : ne jamais les afficher à l'écran. Les chiffres à citer sont dans [RAPPORT.md](RAPPORT.md), et la couverture du sujet dans [matrice-conformite.md](matrice-conformite.md).

## La veille

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-platform.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-platform.ps1
.\scripts\demo-jury.ps1 -Auto                       # répétition complète, environ 40 s
.\.venv\Scripts\python.exe -m pytest tests/integration/test_demo_jury.py -q
.\.venv\Scripts\python.exe scripts/build-evidence-report.py
```

Ensuite :
- vérifier que `COMMERCE_TESTING` vaut `0` ;
- lancer le worker des clics en configuration de démonstration, sinon un panier abandonné n'apparaît qu'après 40 minutes : `$env:CLICKSTREAM_SESSION_GAP='2 minutes'; $env:CLICKSTREAM_WATERMARK='1 minute'; docker compose --profile analytics up -d --no-deps clickstream-worker` ;
- ouvrir à l'avance deux onglets connectés : la boutique (compte client) et l'admin (compte staff) ;
- dans la page Logistique de l'admin, cocher « Inclure les entrepôts de test » : les colis de la démo sont dans un entrepôt de test.

## Déroulé

| # | Durée | À l'écran | Commande, ou ce qu'il faut dire |
|---|---|---|---|
| 1 | 2 min | [RAPPORT.md](RAPPORT.md), graphiques des étapes 2 et 4 | Le problème venait des triggers et des verrous. Mesuré au volume (200 000 commandes) : factures 266,9 fois plus rapides, et 8,9 fois plus de commandes par seconde à 50 clients. |
| 2 | 1 min | Terminal | `python scripts/black-friday-mode.py on` : l'analytique s'arrête d'abord, le cache du catalogue est préchauffé. |
| 3 | 2 min | Terminal, puis la commande dans la boutique | `.\scripts\demo-jury.ps1`, partie 1 : 2 unités avec un code promo de 10 % ; la Saga réserve, paie et confirme. Ouvrir le lien « client » affiché. |
| 4 | 3 min | Page client de la commande, frise de suivi | Partie 2 : le colis avance d'une étape toutes les 4 secondes, jusqu'à « livré ». Orders passe `DELIVERED` avec le dernier colis. Montrer qu'une étape ne peut pas être sautée (la base la refuse, voir `test_logistics_rules.py`). |
| 5 | 2 min | Admin, page Logistique | Partie 3 : un second colis part, puis sa promesse de livraison est dépassée. Il apparaît en alerte « Livraison en retard », et le tableau par entrepôt se met à jour. |
| 6 | 2 min | Admin, panneau « Retours produits », puis la page client | Partie 4 : retour d'une unité, accepté, reçu et remis en stock, puis remboursé au prix payé, remise déduite en proportion. Un second remboursement serait refusé. |
| 7 | 2 min | Admin, page Analytics, panneau « Parcours d'achat et paniers abandonnés » | Clics dans Kafka, fenêtre de session Spark de 30 minutes, alerte `CART_ABANDONED`. Le générateur `click-generator` tourne avec le profil `commerce`. |
| 8 | 1 min | Graphiques de l'étape 9 | Un partitionnement décidé sur mesure : `orders` aurait été 12 fois plus lente à la recherche ; seuls les journaux techniques sont partitionnés. |
| 9 | — | Terminal | `python scripts/black-friday-mode.py off` |

Pour une question sur les pannes (circuit breaker, arrêt de Spark ou de Kafka, reprise sur checkpoint), les démonstrations de la phase 8 restent valables : [phase8-jury-demo.md](../archive/phase8-jury-demo.md).

## Ce que la démo simule, à dire honnêtement

- **Le temps.** Le transporteur simulé avance seul, toutes les 30 secondes en moyenne. Pour la démo, le staff fait avancer le colis par l'API. Un seul ajustement direct en base, identique à celui des tests d'intégration, remplace l'attente : la date de livraison promise du colis en retard est mise une heure dans le passé.
- **L'entrepôt et le code promo.** Chaque lancement crée son propre entrepôt de test, avec 10 unités, et un code à usage unique. Les données de démonstration V3 et les vrais entrepôts ne sont jamais touchés.
- **Le paiement** est le paiement simulé de la plateforme. Aucun prestataire réel n'est appelé.

## Plan B

| Incident | Réaction |
|---|---|
| `demo-jury.ps1` répond « Gateway not ready » | `docker compose ps` ; relancer `scripts\start-platform.ps1`. |
| Échec à la partie 1, commande non `PAID` | Le worker `checkout-saga` doit tourner : `docker compose --profile commerce up -d checkout-saga`. Relancer le script : il recrée tout. |
| Catalogue en erreur 500 après un redémarrage de Docker | `docker compose --profile catalog up -d --force-recreate catalog-graphql` (montage `tmpfs` en `1777`, corrigé à l'étape 9). |
| Plus le temps de faire la démo en direct | `.\scripts\demo-jury.ps1 -Auto` déroule tout en environ 40 s ; commenter la sortie, puis montrer les pages déjà ouvertes. |
| Question sur un chiffre | Chaque ligne du rapport renvoie au fichier JSON mesuré et à l'ADR de l'étape. |
