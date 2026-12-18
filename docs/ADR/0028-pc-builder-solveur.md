# ADR 0028 : PC Builder, solveur déterministe sous budget

Statut : **implémentée et mesurée** pour le solveur et la page (étape 22a). L'assistant conversationnel (Ollama et Qwen, `POST /api/ai/chat`) est l'étape 22b.

## Contexte

Le cahier des charges V3 (§6, AC-23 à AC-27) demande un configurateur :
- il compose un PC **complet**, au **total exact**, sans **jamais dépasser le budget** ;
- il est **reproductible** ;
- chaque compatibilité est **prouvée**, et une contrainte inconnue n'est jamais déclarée compatible ;
- les prix viennent du catalogue publié, le stock d'Inventory, jamais de Neo4j ;
- une proposition n'est pas une réservation ;
- le LLM **n'est pas le solveur**.

Ce qui existait :
- la page `/pc-builder`, qui était vide (« Phase 7 · à venir ») ;
- le graphe Neo4j du socle : 8 règles et 353 000 liens `COMPATIBLE` `RULE_VALIDATED`, revalidés par product-sync à chaque publication ;
- les fiches produits, avec leurs attributs techniques.

## Décision

Un service **`ai-assistant`** (`services/ai-assistant`, paquet `ai_service`, profil `commerce`), derrière Traefik à `/api/ai`. Il n'a **aucune base de données** et ne réserve rien.

**`POST /api/ai/builds`**, réservé aux utilisateurs connectés, prend `budget_cents`, `usage` (jeu, création, bureautique), `requirements` (mémoire et stockage minimaux, entrepôt) et `preferences` (marque du processeur). Il appelle quatre outils, dans l'ordre :
1. **Catalog GraphQL** : prix publiés et attributs approuvés des 8 catégories, gardés 30 s en cache ;
2. **Inventory**, nouvelle route interne `POST /internal/stock/operational` : stock vendable par entrepôt `OPERATIONAL`, en une requête ;
3. **Neo4j en lecture seule** : requêtes Cypher fixes et paramétrées, dans des transactions `Access-Mode: READ`. Neo4j Community n'a pas de rôle en lecture seule, mais le serveur refuse toute écriture dans ce mode (vérifié). Un lien ne compte que si les deux produits sont encore à la version publiée pour laquelle il a été validé ;
4. **Le solveur** (`services/solver.py`), en Python pur et sans entrée-sortie :
   - toutes les pièces viennent d'**un seul entrepôt**, puisqu'une commande part d'un entrepôt ;
   - chaque contrainte entre deux pièces exige un lien validé ; **pas de lien = inconnu = rejet** ;
   - puissance : (TDP du processeur + puissance de la carte graphique + 100 W) × 1,25 ≤ puissance de l'alimentation. C'est une règle nouvelle, qui manquait au graphe ;
   - kits de 2 barrettes au plus, le minimum de toute carte mère ; le nombre exact d'emplacements n'est pas dans les fiches ;
   - **BIOS : toujours « inconnu »**. Les fiches n'ont pas de version minimale, et `bios_generation` est tiré au hasard par le générateur. La configuration n'est donc **jamais déclarée entièrement validée**, conformément au §6.4 ;
   - objectif : le meilleur score selon l'usage (jeu : 7 × carte graphique + 3 × processeur ; création : 5 × processeur + 4 × carte graphique ; bureautique : processeur, avec la puce graphique intégrée si elle existe), puis le total le plus bas, puis les identifiants les plus bas. Les mêmes entrées donnent toujours la même configuration ;
   - présélection bornée et déterministe : pour chaque profil technique, les meilleurs rapports performance/prix (processeurs et cartes graphiques) et les moins chers (autres pièces). Elle réduit les liens lus de 47 000 à 19 000 sans changer le résultat sur les budgets testés ;
   - le résultat est revérifié avant d'être renvoyé (somme = total ≤ budget, chaque lien relu avec sa preuve).

La réponse contient `items` (pièce, prix, justification), `total_cents`, `remaining_cents`, `compatibility_checks` (règle, preuve, statut), `price_checked_at`, `stock_checked_at`, `warnings`, `alternatives`, et, sans solution, `adjustments` avec le budget minimum. Elle porte aussi un `build_id` reproductible.

**Boutique** : formulaire, résultat avec ses preuves, bouton « Tout ajouter au panier », puis paiement avec l'entrepôt proposé.

**AC-27** : au paiement, Orders recalcule les prix d'après le catalogue (le navigateur n'envoie que les quantités) et Inventory réserve. C'est le mécanisme existant du socle, vérifié ici sur une configuration réelle.

## Options écartées

| Option | Pourquoi non |
|---|---|
| Laisser le LLM choisir les pièces | Interdit par le §6.4 : ni reproductible, ni prouvable. Le LLM viendra seulement interpréter et expliquer (22b). |
| Refaire le graphe avec les nœuds typés du §6.2 (`Socket`, `MemoryType`…) | Le modèle du socle (liens `COMPATIBLE` revalidés par règle et par version) porte déjà la preuve. Refaire le graphe ne changerait pas les décisions. C'est un **écart assumé**. |
| Appeler `compatibleProducts` en GraphQL pour chaque produit | Il y aurait des centaines d'appels, limités à 100 résultats chacun. |
| Lire le stock produit par produit | Il y aurait 1 916 appels : la route interne en lot répond en un seul. |
| Programmation linéaire en nombres entiers | Elle serait exacte, mais ajouterait une dépendance. La décomposition retenue (meilleur processeur et carte graphique, complément le moins cher) est exacte sur l'ensemble présélectionné, et instantanée. |

## Conséquences

- **Mesuré** (`docs/evidence/etape22-pc-builder/run.json`, 12 demandes de 300 € à 3 000 €) :
  - 10 configurations et 2 refus explicites, avec le budget minimum ;
  - jamais de dépassement, et la même configuration à chaque appel ;
  - 0,64 s en médiane par réponse, 1,17 s au maximum à froid.
- **Tests** :
  - 28 tests du solveur, avec les liens produits par la vraie fonction de règles du catalogue, dont un test négatif par contrainte (AC-24) ;
  - 11 tests de bout en bout (AC-23, 25, 26 et 27, accès, aucune écriture dans le graphe) ;
  - 4 tests de la page.
- **Limites** :
  - BIOS inconnu ;
  - présélection heuristique : la meilleure configuration parmi les candidats retenus, sans démonstration d'optimalité sur tout le catalogue ;
  - scores relatifs au catalogue, sans promesse d'images par seconde ;
  - périphériques et système d'exploitation hors périmètre.

## À faire valider par Youb

- Nouveau service `ai-assistant` et route `/api/ai` dans Traefik. Le fichier de routes est relu au redémarrage de Traefik.
- `ai` ajouté aux appelants de confiance d'Auth (validation des jetons).
- Nouvelle route interne d'Inventory `/internal/stock/operational`, en lecture seule, pour l'appelant `ai`.
- Lecture de Neo4j avec le compte `neo4j` en mode `READ`, faute de rôle en lecture seule dans l'édition Community.
- Modèle de graphe conservé au lieu des nœuds typés du §6.2.
