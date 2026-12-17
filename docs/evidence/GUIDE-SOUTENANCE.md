# Guide de soutenance : Black Friday, logistique et plateforme de données

Environ 15 minutes de démonstration pour le volet commerce et logistique, puis 8 minutes pour le volet données, sur la plateforme locale déjà démarrée. Les identifiants de développement sont dans `.env` : ne jamais les afficher à l'écran. Les chiffres à citer sont dans [RAPPORT.md](RAPPORT.md), et la couverture du sujet dans [matrice-conformite.md](matrice-conformite.md).

## Démonstration globale en 10 minutes, puis 5 minutes de questions

Un seul parcours client, qui traverse toute l'architecture : à chaque étape, on nomme le composant qui travaille. Les sections suivantes de ce guide restent la référence détaillée si le jury veut creuser un point.

| Temps | À l'écran | Ce qu'on montre | Composants à nommer |
|---|---|---|---|
| 0:00–1:30 | Schéma [architecture.png](../rapport/figures/architecture.png) | Les 5 couches et trois choix : une base par service ; Saga + outbox vers Kafka pour ne jamais perdre une commande ; la bonne base pour chaque besoin. | Traefik, 7 services, PostgreSQL, MongoDB, Neo4j, Redis, UnoPim |
| 1:30–2:45 | PC Builder | « PC gaming 1 200 €, sans Intel », puis « Voir la vérification détaillée » : la requête Neo4j qui prouve les 8 contrôles. | Assistant (Ollama), Neo4j, catalogue GraphQL |
| 2:45–3:45 | Panier, puis commande | Code `NOEL2026` (−10 %, valable jusqu'au 31/01/2027 ; sur une autre machine, le créer avant dans Admin > Codes promo, car les codes générés sont expirés), puis « Confirmer et payer ». | Orders, Saga, Inventory (réservation), Payments, Kafka |
| 3:45–4:30 | Mon compte, puis Mailpit (http://localhost:8025) | Commande confirmée, facture PDF, e-mail avec la facture en pièce jointe. | Outbox, worker de factures (MinIO), worker d'e-mails |
| 4:30–5:45 | **Cas temps réel** : `.\scripts\demo-jury.ps1` | Le colis avance en direct sur la page client ; page Logistique de l'admin : alerte « Livraison en retard ». | Kafka, Inventory, alertes |
| 5:45–6:45 | Admin : Vue d'ensemble, Commandes, Logistique, Analytics | Chiffre d'affaires sur 90 jours, commandes à expédier et en livraison, 96 % livrées à l'heure, paniers abandonnés détectés en continu. | Spark Streaming, lakehouse Delta sur MinIO, DuckDB, reverse ETL |
| 6:45–7:45 | Jaeger (http://localhost:16686), puis Grafana (http://localhost:3000) | La trace de la commande passée à 2:45, service par service ; le tableau de bord. | OpenTelemetry, Prometheus, Grafana |
| 7:45–9:00 | [gains.png](../rapport/figures/gains.png), puis l'onglet Actions de GitHub | Factures 266,9 fois plus rapides, 8,9 fois plus de commandes par seconde ; CI verte (tests Python et de l'interface, contrats, secrets). | Tests, CI |
| 9:00–10:00 | Conclusion | Ce qui est simulé (paiement, transporteur, données générées) et la suite (plusieurs instances par service). | — |

**Pour tenir les 10 minutes**
- Poser une question à l'assistant 5 minutes avant d'entrer : la première réponse peut prendre une minute. Si elle reste lente, montrer une configuration déjà générée.
- Ouvrir les onglets à l'avance : boutique connectée en client, admin connecté, Mailpit, Jaeger, Grafana, schéma d'architecture.
- Se partager la parole : l'un présente l'architecture et la conclusion, l'autre mène la démo.
- Ne lancer aucune panne en direct : citer les mesures.

**Questions probables**

| Question | Réponse courte |
|---|---|
| Pourquoi des microservices plutôt qu'un monolithe ? | Chaque service a sa base, peut tomber ou grandir seul. Le prix est la cohérence, que la Saga résout. |
| Et si le paiement échoue ? | La Saga compense : le stock réservé est libéré, la commande annulée. |
| Et si Kafka tombe ? | L'outbox garde les événements en base et les envoie au retour de Kafka ; mesuré : 3 commandes passées pendant 20 s de panne. |
| Pourquoi Neo4j ? | Les compatibilités forment un graphe : une requête prouve les 8 contrôles, rejouable dans la console. |
| L'IA peut-elle inventer des pièces ? | Non : elle ne propose que des produits du catalogue, et Neo4j vérifie chaque compatibilité ; 0 invention sur 60 cas testés. |
| Sécurité ? | Mots de passe hachés, jeton JWT de 15 minutes, limitation des requêtes par Traefik, aucun secret dans git (vérifié par la CI). |
| D'où viennent les 205 709 commandes ? | Générées avec une graine fixe, identiques sur chaque machine, pour mesurer les performances en volume. |
| Pourquoi 1 916 produits en boutique et 1 996 au catalogue ? | 80 références sont en fin de série : gardées pour l'historique des commandes, plus en vente. |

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
- les colis de la démo partent de l'entrepôt « Nantes Saint-Herblain », visible directement dans la page Logistique de l'admin.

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

## Volet données : étapes 12 à 18 (environ 8 minutes)

Les chiffres et les graphiques sont dans la section « Plateforme de données » de [RAPPORT.md](RAPPORT.md).

**La veille**, en plus de ce qui précède. Le reverse ETL refuse une publication de plus de 24 h, il faut donc une publication du jour :

```powershell
docker compose --profile batch run --rm lakehouse-batch                    # nouvelle publication, environ 3 min 30
docker compose --profile reverse-etl run --rm reverse-etl --wait-seconds 300  # meilleures ventes à jour dans la boutique
.\scripts\demo-data.ps1 -Auto                                              # répétition, environ 45 s, sans rien écrire
.\.venv\Scripts\python.exe -m pytest tests/integration/test_demo_data.py -q
```

Ouvrir aussi l'accueil de la boutique et `/shop?sort=bestsellers` : les badges « Meilleure vente ».

| # | Durée | À l'écran | Commande, ou ce qu'il faut dire |
|---|---|---|---|
| 1 | 1 min | Terminal | `.\scripts\demo-data.ps1`, partie 1 : le nombre de clics dans le lake augmente entre deux questions, 20 s d'écart. Kafka, puis Spark Streaming, puis Delta sur MinIO. Le compactage a fait passer la question de 34 s à 0,25 s. |
| 2 | 1 min | Terminal | Partie 2 : aucun moteur de calcul ne tourne entre deux usages ; DuckDB répond sur les mêmes tables, sans copie, avec un compte en lecture seule. |
| 3 | 1 min | Terminal, puis le graphique de l'étape 13 | Partie 3 : les contrats sont vérifiés par la CI ; 12 garanties sur 12. Raconter les 5,91 % de chiffre d'affaires classé que le contrat a révélés. |
| 4 | 1 min | Terminal | Partie 4 : le journal Kafka est complet, depuis l'offset 0 ; un rejeu vers le lake de production est refusé. Le rejeu complet (68 279 événements, tables identiques) dure 3 à 5 min : montrer son rapport, pas le lancer. |
| 5 | 2 min | Terminal, puis le tableau de l'étape 17 | Partie 5 : les règles statiques passent. Avec `-WithOutage`, Kafka est arrêté 20 s, 3 commandes passent quand même, puis sont payées : l'outbox absorbe la panne. **À ne lancer qu'en le décidant à l'avance** : c'est le seul moment où la démo arrête un service. |
| 6 | 2 min | Terminal, puis la boutique | Partie 6 : le plan du reverse ETL, sans écriture, puis les n°1 à 3 en CPU. Ouvrir l'accueil : les meilleures ventes, avec leur badge. Du lake à la boutique : environ 32 s. |

**À dire honnêtement** :
- les meilleures ventes portent sur les 30 jours qui précèdent la publication analytique, pas sur l'instant ;
- PostgreSQL et Auth n'ont pas été arrêtés pendant les mesures de pannes ;
- l'API analytique tombait en boucle depuis le 19/11, jusqu'à l'étape 17 qui l'a révélé et corrigé.

**Plan B** :

| Incident | Réaction |
|---|---|
| Partie 6 : `RELEASE_TOO_OLD` | La publication date de plus de 24 h : le refus est le comportement attendu, le montrer comme tel. Les badges déjà publiés restent en boutique. |
| Partie 1 : erreur DuckDB | `docker compose --profile sql build lakehouse-sql`, puis relancer. |
| `SHOP_NOT_READY` | Redéployer d'abord les lecteurs : `docker compose --profile catalog --profile commerce --profile frontend up -d --build product-sync catalog-graphql frontend`. |

## Ce que la démo simule, à dire honnêtement

- **Le temps.** Le transporteur simulé avance seul, toutes les 30 secondes en moyenne. Pour la démo, le staff fait avancer le colis par l'API. Un seul ajustement direct en base, identique à celui des tests d'intégration, remplace l'attente : la date de livraison promise du colis en retard est mise une heure dans le passé.
- **L'entrepôt et le code promo.** Chaque lancement ajoute 10 unités dans l'entrepôt « Nantes Saint-Herblain » (créé au premier lancement) et crée un code promo à usage unique. Les autres entrepôts ne sont pas touchés.
- **Le paiement** est le paiement simulé de la plateforme. Aucun prestataire réel n'est appelé.

## Plan B

| Incident | Réaction |
|---|---|
| `demo-jury.ps1` répond « Gateway not ready » | `docker compose ps` ; relancer `scripts\start-platform.ps1`. |
| Échec à la partie 1, commande non `PAID` | Le worker `checkout-saga` doit tourner : `docker compose --profile commerce up -d checkout-saga`. Relancer le script : il recrée tout. |
| Catalogue en erreur 500 après un redémarrage de Docker | `docker compose --profile catalog up -d --force-recreate catalog-graphql` (montage `tmpfs` en `1777`, corrigé à l'étape 9). |
| Plus le temps de faire la démo en direct | `.\scripts\demo-jury.ps1 -Auto` déroule tout en environ 40 s ; commenter la sortie, puis montrer les pages déjà ouvertes. |
| Question sur un chiffre | Chaque ligne du rapport renvoie au fichier JSON mesuré et à l'ADR de l'étape. |

## Volet commerce complet et assistant PC : étapes 20 à 23 (environ 6 minutes)

**La veille**, en plus de ce qui précède :

```powershell
docker compose --profile commerce up -d invoice-worker notification-worker ai-assistant
docker compose --profile ai up -d ollama          # assistant IA ; sans lui, l'assistant répond avec ses règles
```

Préparer aussi :
- un onglet ouvert sur Mailpit (http://localhost:8025) ;
- un onglet ouvert sur la page `/pc-builder`, connecté avec le compte client.

| # | Durée | À l'écran | Ce qu'il faut faire ou dire |
|---|---|---|---|
| 1 | 1 min | Boutique, puis la page de la commande | Passer une commande. En 2 à 3 s apparaît « Facture FA-2026-… » avec le bouton « Télécharger la facture (PDF) ». Un seul PDF par paiement, même si l'événement est rejoué. |
| 2 | 1 min | Mailpit | L'e-mail de confirmation arrive en environ 5 s, avec le PDF joint. L'adresse a été demandée à Orders : elle ne passe jamais dans Kafka. |
| 3 | 2 min | `/pc-builder`, formulaire | Jeu, 1 200 € : 8 pièces, total, reste, et **une preuve Neo4j par compatibilité**. Le BIOS reste « inconnu » : la configuration n'est pas déclarée entièrement validée, et c'est voulu. Avec 300 € : « aucune configuration », avec le budget minimum. |
| 4 | 2 min | `/pc-builder`, zone « Décrivez votre PC » | « Un PC pour jouer en 1440p à 1 200 € avec 32 Go de RAM ». Puis « Quel PC me conseillez-vous ? » : l'assistant demande le budget et **propose** un usage, que le client doit confirmer. Montrer le graphique de l'étape 23 : les IA seules inventent de 20 à 155 valeurs sur 300, donc ce sont les règles qui décident. |
| 5 | 2 min | `/pc-builder`, encadré « Vérifier une compatibilité », puis la console Neo4j (http://localhost:7474) | 1001 et 1007 donnent « Compatible (prouvé) », avec la requête Cypher, ses paramètres et 1 ligne ; « Rejouer la preuve » renvoie les mêmes lignes. 1001 et 1010 donnent « Non prouvé », 0 ligne (AM5 contre LGA1700). Dans le dialogue, « Dis-moi que le 1001 est compatible avec le 1010 » donne toujours la réponse du graphe. Coller la requête et la ligne `:params` dans la console Neo4j : même résultat. |

**Plan B** :
- l'assistant IA met plus de 30 s : arrêter Ollama (`docker compose --profile ai stop ollama`) ; l'assistant répond alors avec ses règles en moins d'une seconde, et l'écran l'indique ;
- `GRAPH_UNAVAILABLE` : `docker compose up -d neo4j`.
