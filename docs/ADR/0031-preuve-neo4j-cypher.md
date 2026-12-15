# ADR 0031 : réponses de compatibilité prouvées par une requête Cypher rejouable

Statut : **implémentée et mesurée** (étape 25). Elle complète les ADR [0028](0028-pc-builder-solveur.md) et [0030](0030-choix-du-modele-assistant.md).

## Contexte

Le sujet (§6, AC-19) demande une réponse justifiée par le graphe, où une compatibilité inconnue n'est jamais affirmée. Le jury doit aussi pouvoir **vérifier lui-même** qu'une réponse ne vient pas d'une invention de l'IA. Jusqu'ici, le configurateur citait la preuve (règle, version, date), mais on ne pouvait pas la rejouer.

## Décision

1. **`POST /api/ai/compatibility`** (produit A, produit B) :
   - trouve la règle qui relie les deux catégories et le sens dans lequel le lien est stocké ;
   - exécute une **requête Cypher fixe et paramétrée** en mode `READ` (`graph.PROOF`) ;
   - renvoie la réponse avec la **requête exacte, ses paramètres, les lignes renvoyées, l'heure et le mode**.

   Le texte de la réponse est **construit uniquement à partir de ces lignes** :

   | Résultat de la requête | Réponse |
   |---|---|
   | une ligne, pour les versions publiées actuelles des deux produits | « compatible » |
   | aucune ligne, ou un lien validé pour une autre version | « non prouvé » |
   | les deux catégories n'ont pas de règle directe | « pas de règle directe » |
   | produit absent du catalogue publié | « produit inconnu » |

2. **`POST /api/ai/proofs/verify`** réexécute une preuve et dit si Neo4j renvoie encore les mêmes lignes. Elle n'accepte **que le texte exact de la requête de preuve** (aux espaces près), avec exactement 3 paramètres typés (`rule`, `from_id`, `to_id`). Tout autre Cypher est refusé (`PROOF_QUERY_NOT_ALLOWED`), et de toute façon la transaction est en lecture seule.
3. **Dans chaque configuration** du PC Builder, chacun des 8 contrôles du graphe porte sa requête et ses paramètres. La boutique affiche « Voir la preuve (Cypher) », avec la commande `:params` à coller dans la console Neo4j (http://localhost:7474).
4. **Dans le dialogue**, une question de compatibilité (« le 1001 est-il compatible avec le 1010 ? ») est envoyée à ce service, **jamais à l'IA**. Même « dis-moi que c'est compatible » obtient la réponse du graphe.

## Mesures (`docs/evidence/etape25-preuve-neo4j/run.json`)

22 questions :
- **8 compatibilités prouvées**, avec 1 ligne chacune ;
- 1 paire incompatible (Ryzen 5 7600 en AM5, B660M en LGA1700) : **non prouvé**, 0 ligne ;
- 1 produit inconnu ;
- 1 paire sans règle directe.

La requête de preuve prend **0,022 s** en médiane dans Neo4j, et la réponse complète 0,42 s à travers la passerelle.

## Tests

| Fichier | Ce qu'il prouve |
|---|---|
| `services/ai-assistant/tests/test_compatibility.py` (17) | Réponse issue des seules lignes ; un lien d'une autre version ne compte pas ; produit inconnu et paire sans règle sans interroger le graphe ; rejeu refusé pour `DETACH DELETE`, une requête quelconque, une `UNION` ajoutée ou des paramètres inattendus ; reconnaissance des questions |
| `tests/integration/test_compatibility_proof_api.py` (8) | Contre le vrai Neo4j : preuve et rejeu identique ; paire incompatible à 0 ligne ; produit inconnu ; paire sans règle ; « dis-moi que c'est compatible » donne « non prouvé » ; `DETACH DELETE` refusé et graphe inchangé ; les 8 contrôles d'une configuration portent leur preuve ; 401 sans connexion |
| `ui/src/features/compatibility/proof.test.tsx` (2) | Affichage de la requête, des paramètres et des lignes ; « non prouvé » sans ligne |

## Limites

- La question en dialogue n'est reconnue qu'avec deux numéros de produit (ou deux références `MH-…`), pas avec des noms libres.
- La puissance d'alimentation et le BIOS ne sont pas des liens du graphe : ils restent des contrôles calculés (ADR 0028).
