# Market Hardware : dossier de soutenance

Projet final du Bloc 1, Mastère Data & GenAI Engineering (EFREI). Plateforme data de bout en bout pour **Market**, un vendeur en ligne de matériel informatique.

Les preuves chiffrées sont dans [RAPPORT.md](evidence/RAPPORT.md), la couverture du sujet ligne par ligne dans [matrice-conformite.md](evidence/matrice-conformite.md), le déroulé de la démonstration dans [GUIDE-SOUTENANCE.md](evidence/GUIDE-SOUTENANCE.md), et chaque choix technique dans une fiche ADR ([docs/ADR](ADR)).

## 1. Le besoin et notre réponse

Market voyait ses chiffres avec un jour de retard, ses bases étaient cloisonnées, et il ne savait rien de sa plateforme en direct. Le sujet demande une plateforme capable de :
- ranger les données au bon endroit ;
- les exposer par des API documentées ;
- réagir presque en temps réel ;
- **tenir le Black Friday**.

Notre réponse est une plateforme de **44 services** qui démarre sur une seule machine (Docker Compose) :
- une boutique et une administration branchées sur de vraies API ;
- des commandes transactionnelles avec Saga et outbox ;
- un flux d'événements Kafka ;
- un lakehouse Delta sur MinIO, calculé par Spark ;
- de la surveillance (Prometheus, Grafana, traces) ;
- un configurateur PC dont **chaque compatibilité est prouvée par le graphe Neo4j**.

**Règle suivie partout : rien n'est affiché sans venir des bases, des API ou de Kafka, et chaque optimisation est mesurée avant et après.**

## 2. Architecture

```mermaid
flowchart LR
  C([Client / staff]) --> T[Traefik : porte d'entrée, limites d'appels]
  T --> W[Boutique et admin React]
  T --> S[Auth · Orders · Inventory · Payments]
  T --> G[Catalogue GraphQL]
  T --> AI[ai-assistant : configurateur PC]
  T --> AN[API analytique]
  S --> PG[(PostgreSQL : 4 schémas métier)]
  PIM[UnoPim : source de vérité du catalogue] --> PS[product-sync] --> M[(MongoDB)] & N[(Neo4j : compatibilités)]
  G --> M & N
  AI --> G & N
  AI -. lecture seule .-> S
  AI -. optionnel .-> OL[Ollama : Qwen local]
  PG -- outbox --> OP[outbox-publisher] --> K{{Kafka}}
  K --> IW[invoice-worker] --> MI[(MinIO : factures)]
  K --> NW[notification-worker] --> MP[Mailpit]
  K --> SP[Spark streaming] --> L[(Delta sur MinIO : raw, staging, curated, consumption)]
  L --> B[batch à la demande] --> SV[(market_analytics)] --> AN
  L --> D[DuckDB à la demande]
  L --> R[reverse ETL] --> PIM
```

| Brique | Rôle | Pourquoi ce choix | ADR |
|---|---|---|---|
| PostgreSQL | Commandes, stock, paiements, factures, colis, retours | L'argent et le stock doivent être exacts : transactions ACID, et règles en base qui refusent les cas interdits | 0007, 0011 |
| MongoDB | Catalogue publié | Fiches aux caractéristiques différentes selon la catégorie | 0007 |
| Neo4j | Compatibilités entre pièces (353 000 liens validés) | « Qu'est-ce qui va avec quoi » est naturel dans un graphe | 0002, 0028 |
| UnoPim | Rédaction et validation des fiches | La source de vérité du catalogue est un outil métier, pas la base de la boutique | 0002, 0020 |
| Kafka | Journal d'événements (commandes, paiements, colis, clics) | Découple les services, garde l'historique et permet de rejouer | 0003, 0023 |
| Outbox et Saga | Commande en plusieurs étapes, avec compensation | Pas de message perdu, pas de double débit (idempotence) | 0003 |
| Spark, Delta, MinIO | Lakehouse en 4 zones, streaming et batch | Écritures atomiques, historique des versions, stockage séparé du calcul | 0005, 0021 |
| DuckDB | Questions SQL à la demande sur les tables Delta | 5 s et 100 Mo, au lieu de démarrer Spark | 0021 |
| Redis | Cache du catalogue, compteur de stock, verrous | Absorbe les pics ; PostgreSQL reste la référence | 0013, 0015 |
| Traefik et JWT | Entrée unique, authentification, limite d'appels | Exigés par le sujet ; configuration simple | 0015 |
| Prometheus, Grafana, Jaeger | Métriques, tableaux de bord, alertes, traces | Exigés par le sujet (onglet 5) | 0006, 0016 |
| Ollama et Qwen | Assistant en langage naturel, local | Le sujet demande Qwen local ; l'IA ne décide jamais | 0029, 0030 |

## 3. Qui a fait quoi

**Ayoub, le socle (phases 1 à 8)** :
- infrastructure Docker ;
- migrations SQL vérifiées par empreinte ;
- catalogue UnoPim → MongoDB et Neo4j, API GraphQL ;
- Auth, Orders, Inventory et Payments, avec la Saga et l'outbox ;
- la boutique et l'administration React ;
- le lakehouse Spark et Delta, l'API analytique ;
- la surveillance et les outils de restauration ;
- la réorganisation du code par service.

**Notre branche, le renforcement (étapes 1 à 23)**. Chaque étape a un problème mesuré, une solution, une mesure après, des tests négatifs et une fiche ADR.

| Étape | Problème | Résultat mesuré |
|---|---|---|
| 1 | Impossible de mesurer avec 72 commandes | Jeu de données reproductible : 1 953 produits (1 825 réels), 200 000 commandes, scénario Black Friday |
| 2 | Triggers en coût quadratique, verrou par entrepôt | Factures **266,9 fois** plus rapides ; réservations 4,8 fois plus rapides |
| 3 | Codes promo | 5 000 essais concurrents sur un code limité à 1 000 : **exactement 1 000** acceptés |
| 4 | Stock sous la foule | **8,9 fois** plus de commandes par seconde ; 500 acheteurs pour 10 unités : 10 ventes, stock jamais négatif |
| 5 et 5b | Logistique absente, pas de frais de port | Colis avec machine à états contrôlée par la base, transporteur simulé, frais de port datés |
| 6 | Le site s'effondrait au niveau Black Friday | Rafale : **98,1 %** de réussite au lieu de 24 % ; médiane de 79 ms au lieu de 15 s |
| 7 | Logistique invisible | Page Logistique, suivi client, alertes « payée non expédiée » et « livraison en retard » |
| 8 | Paniers abandonnés absents (manque du sujet) | Flux de clics Kafka, fenêtre de session Spark de 30 min, alerte |
| 9 | Partitionnement et retours | Partitionnement **décidé sur mesure** (`orders` aurait été 12 fois plus lente) ; retours jusqu'au remboursement |
| 10 | Preuves | Rapport, matrice, démonstration scriptée |
| 11 | Pas de photos | Module DAM d'UnoPim, 978 vraies photos sous licence libre |
| 12 | Calcul qui réservait 2,5 Go en permanence | Batch à la demande (0 Mo au repos) ; DuckDB sur les mêmes tables |
| 13 | Qualité des données | Contrats de données : ils ont révélé que **5,91 %** seulement du chiffre d'affaires était classé ; 99,25 % après correction |
| 14 | Streaming lent | Une question sur les clics passe de **34 s à 0,25 s** |
| 15 | Mémoire du batch | Pic de 3,87 Go ramené à 2,87 Go, publication identique |
| 16 | Rejeu Kafka (architecture Kappa) | 68 279 événements relus, tables **identiques** ; journal sauvé d'une perte (il était hors du volume persistant) |
| 17 | Points uniques de défaillance | 13 composants arrêtés tour à tour : **0 commande perdue sur 226** ; une API tuée en boucle découverte et corrigée |
| 18 | Reverse ETL | Meilleures ventes calculées dans le lake, renvoyées au PIM, affichées en boutique en environ 32 s |
| 19 | Démo du volet données | Script de démonstration en lecture seule |
| 20 | Factures absentes | PDF automatique en **2,4 s** médian ; même événement rejoué 10 fois = 1 facture |
| 21 | E-mails absents | Confirmation avec facture jointe en **4,8 s** ; Mailpit coupé 60 s : rien de perdu |
| 22 | PC Builder vide | Solveur sous budget avec preuves Neo4j, jamais de dépassement, résultat reproductible ; assistant Qwen local |
| 25 | « Comment savoir que l'IA n'invente pas ? » | Chaque compatibilité est renvoyée avec **la requête Cypher, ses paramètres et les lignes trouvées**, rejouable dans la console Neo4j ; incompatible = 0 ligne = « non prouvé » |
| 23 | IA non évaluée | 80 phrases annotées : les IA inventent seules de 20 à 155 valeurs sur 300 → **les règles décident, l'IA suggère** ; 98 % sur les phrases témoins |

## 4. Les choix à défendre

- **Exactitude avant disponibilité pour l'argent et le stock.** PostgreSQL, des règles en base testées chacune par un test négatif, une réservation atomique. Le catalogue et l'analytique acceptent un léger retard.
- **Au moins une fois, avec dédoublonnage, plutôt qu'un « exactement une fois » promis.** Kafka livre au moins une fois. Chaque consommateur note l'identifiant de l'événement et a des effets idempotents (factures, e-mails, inbox). Résultat mesuré : le même événement rejoué 10 fois produit une seule facture et un seul e-mail.
- **Ne pas optimiser à l'aveugle.** PgBouncer, les répliques Docker et le partitionnement de `orders` ont été **mesurés, puis écartés**, parce qu'ils ne gagnaient rien ou faisaient perdre.
- **Stockage séparé du calcul.** Les données restent dans MinIO. Spark et DuckDB ne tournent que pour répondre, chacun avec un compte MinIO limité.
- **L'IA ne décide jamais.**
  - Le solveur Python choisit les pièces.
  - Neo4j prouve les compatibilités, en lecture seule.
  - Les règles lisent la demande ; l'IA ne fait que suggérer et expliquer, sans recevoir aucun prix.
  - Une contrainte inconnue n'est jamais « compatible » : le BIOS est toujours affiché « inconnu », faute de données.

## 5. Limites, dites franchement

- Mesures faites sur une seule machine. Le niveau « stress » du Black Friday (245 requêtes/s) dépasse la capacité du générateur de charge.
- La CI GitHub n'a jamais été vérifiée à distance. Les contrôles ont été passés en local avant chaque commit.
- `product-sync` garde son verrou 5 minutes s'il est tué en plein cycle. Ce n'est pas un défaut des règles testées.
- Paiements simulés. E-mails capturés par Mailpit, sans envoi réel.
- Assistant IA sur le processeur : environ 20 s par réponse. Il fonctionne aussi sans IA, en moins d'une seconde.

## 6. Questions probables du jury

| Question | Réponse courte | Preuve |
|---|---|---|
| Comment garantissez-vous qu'une commande n'est jamais payée deux fois ? | Clé d'idempotence par commande, Saga reprise par étapes, paiement unique par commande en base | ADR 0003, `test_phase4.py` |
| Et si Kafka tombe ? | Les commandes continuent : les événements attendent dans l'outbox, puis partent au retour | Étape 17, ADR 0024 |
| Pourquoi trois bases différentes ? | Exactitude pour l'argent, souplesse pour les fiches, graphe pour les compatibilités | ADR 0007 |
| Comment savez-vous que vos optimisations marchent ? | Chaque étape a sa mesure avant/après, rejouable par un script | RAPPORT.md |
| L'IA peut-elle inventer une compatibilité ? | Non. Les questions de compatibilité ne passent jamais par l'IA : la réponse est construite à partir des lignes d'une requête Cypher fixe, renvoyée avec ses paramètres et rejouable dans la console Neo4j | ADR 0028, 0030, 0031 |
| Pourquoi ne pas avoir partitionné `orders` ? | Mesuré : la recherche par numéro serait 12 fois plus lente ; seuls les journaux techniques sont partitionnés | ADR 0018 |
| Comment recalculer l'analytique après un bug ? | Rejeu du journal Kafka depuis l'offset 0, avec le même code que le streaming, sur un bucket jetable | ADR 0023 |
