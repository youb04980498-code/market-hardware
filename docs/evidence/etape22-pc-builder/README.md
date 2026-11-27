# Étape 22a : PC Builder, solveur déterministe

[ADR 0028](../../ADR/0028-pc-builder-solveur.md). Mesuré le 27/11/2026 sur le catalogue publié réel (1 916 produits, 7 entrepôts opérationnels), à travers la passerelle. Aucune réservation ni aucune commande n'est créée.

```powershell
python scripts/benchmark-pc-builder.py --out docs/evidence/etape22-pc-builder/run.json
```

| Usage | Budget | Résultat | Total | Reste | Contrôles validés | Inconnu |
|---|---|---|---|---|---|---|
| Jeu | 300 € | aucune configuration (minimum 379,92 €) | — | — | — | — |
| Jeu | 500 € | 8 pièces | 483,74 € | 16,26 € | 10 | BIOS |
| Jeu | 800 € | 8 pièces | 793,74 € | 6,26 € | 10 | BIOS |
| Jeu | 1 200 € | 8 pièces | 1 178,00 € | 22,00 € | 10 | BIOS |
| Jeu | 2 000 € | 8 pièces | 1 342,00 € | 658,00 € | 10 | BIOS |
| Jeu | 3 000 € | 8 pièces | 2 910,83 € | 89,17 € | 10 | BIOS |
| Création | 600 € | 8 pièces | 585,74 € | 14,26 € | 10 | BIOS |
| Création | 1 200 € | 8 pièces | 1 141,92 € | 58,08 € | 10 | BIOS |
| Création | 2 500 € | 8 pièces | 2 480,83 € | 19,17 € | 10 | BIOS |
| Bureautique | 300 € | aucune configuration (minimum 346,83 €) | — | — | — | — |
| Bureautique | 500 € | 7 pièces (puce graphique intégrée) | 485,66 € | 14,34 € | 8 | BIOS |
| Bureautique | 800 € | 7 pièces | 702,75 € | 97,25 € | 8 | BIOS |

Pour les 12 demandes :
- **jamais de dépassement du budget** ;
- **la même configuration à chaque appel** (même `build_id`, mêmes pièces) ;
- un temps de réponse de **0,64 s en médiane**, et de 1,17 s au plus au premier appel à froid.

Le jeu à 2 000 € laisse 658 € : aucun meilleur score n'existe avant 2 910 €. Le solveur ne dépense pas pour rien.

## Ce que prouvent les contrôles

- Les 8 liens Neo4j `RULE_VALIDATED` de chaque configuration sont relus avec leur preuve : règle, version, provenance, date.
- La puissance de l'alimentation est calculée avec une marge de 25 %.
- Les kits de mémoire ont 2 barrettes au plus.
- **BIOS : toujours inconnu.** Les fiches n'ont pas de version minimale, donc aucune configuration n'est déclarée entièrement validée.

## Tests

| Fichier | Ce qu'il prouve |
|---|---|
| `services/ai-assistant/tests/test_solver.py` (28) | Configuration complète au total exact, plusieurs budgets, budget insuffisant avec son minimum, reproductibilité quel que soit l'ordre, **un test négatif par contrainte** (socket, génération et capacité de mémoire, longueur de carte graphique, hauteur de ventirad, format de carte mère, dissipation, fixation, connecteurs, puissance, interface de stockage), lien manquant = inconnu, spécification manquante = pièce écartée, rupture de stock, entrepôt unique, puce graphique intégrée, exigences, BIOS inconnu |
| `tests/integration/test_pc_builder_api.py` (11) | 4 budgets réels avec le prix courant du catalogue ; stock dans l'entrepôt proposé ; 8 preuves Neo4j ; reproductibilité ; budget minimum réellement faisable ; **revalidation au paiement** (prix recalculés, stock refusé au-delà du disponible) ; 401 et 422 ; aucune écriture dans le graphe |
| `ui/src/storefront/pages/builder.test.tsx` (4) | Total, reste, entrepôt ; jamais « entièrement validée » si un contrôle est inconnu ; ajout au panier ; refus expliqué |

## Non-régression

- **Passent** : 628 tests unitaires, 61 tests du site, `test_stock_api`, `test_logistics_api`, `test_purchase_limits`, `test_invoices_api`. La route interne d'Inventory et le nouvel appelant d'Auth ne changent aucun comportement existant.
- **`test_phase4.py`** : les 15 tests qui exigent `COMMERCE_TESTING=1` échouent comme avant.
- **`test_live_pim_price_change_preserves_purchase_snapshot`** : il a passé deux fois le 27/11 au matin, puis échoué trois fois d'affilée. **Cause, antérieure à l'étape 22** (qui ne touche ni product-sync ni le catalogue) :
  - le test arrête `product-sync` (`docker stop`) ;
  - le worker n'intercepte pas SIGTERM : il est tué au bout de 10 s, pendant un passage qui dure environ 20 s sur les 1 996 produits ;
  - son verrou MongoDB de 5 minutes reste donc posé, et le passage unique du test est refusé (« Another product synchronization is running ») ;
  - le nettoyage du test remet bien le prix d'origine dans UnoPim, mais échoue au même endroit et ne relance pas `product-sync` ;
  - chaque nouvel essai dans les 5 minutes retombe sur le verrou.
- **Remise en état vérifiée** : `product-sync` relancé, prix de `MH-CPU-1001` identique dans UnoPim et la boutique (189,00 €, version 82), synchronisation de nouveau sans erreur, service `healthy`. Les tentatives refusées ont ajouté 37 718 lignes au journal technique `sync_errors` (rien n'a été supprimé).
- **Correction proposée à Youb**, non faite ici car c'est son worker : intercepter SIGTERM dans `product-sync` pour libérer le verrou entre deux produits avant de s'arrêter.

# Étape 22b : assistant IA (Ollama et Qwen)

[ADR 0029](../../ADR/0029-assistant-ia-qwen.md). Le modèle `qwen2.5:1.5b` tourne sur le processeur, dans le profil `ai`.

```powershell
docker compose --profile ai up -d ollama
docker compose exec ollama ollama pull qwen2.5:1.5b
python scripts/benchmark-pc-assistant.py --with-llm-down --out docs/evidence/etape22-pc-builder/assistant.json
```

| Passage | Demandes comprises | Résultats | Jamais au-dessus du budget | Temps médian (max) |
|---|---|---|---|---|
| Avec Qwen | 7 / 7 | 5 configurations, 1 question (pas de budget), 1 refus (300 €) | oui | 18,7 s (23,0 s) |
| Ollama arrêté (règles) | 7 / 7 | identiques | oui | 0,8 s (5,1 s au premier appel) |

Les chiffres de chaque réponse (total, reste, pièces) viennent du résultat du solveur. Qwen n'ajoute que 2 ou 3 phrases sur le choix du processeur et de la carte graphique : 5 explications sur 5 ont passé le contrôle « aucun prix, aucun nombre d'images par seconde ».

**Ce que la première mesure a fait corriger** :
- Qwen seul a mal lu « streamer et faire de la 3D », compris comme bureautique : les règles sûres priment maintenant ;
- ses explications citaient des montants réels dans des phrases fausses, en 30 à 40 s : il ne reçoit plus aucun montant ;
- un test a montré qu'il pouvait inventer une marque de processeur : elle est ancrée dans le message.

| Fichier | Ce qu'il prouve |
|---|---|
| `services/ai-assistant/tests/test_assistant.py` (22) | Ancrage des nombres et de la marque, règles prioritaires, repli sur les règles, question sans budget, relance, contexte falsifié, explication avec prix rejetée, aucun montant envoyé au LLM, disjoncteur |
| `tests/integration/test_pc_assistant_api.py` (6) | Avec le vrai Qwen : configuration et chiffres du solveur, question sans budget, relance, refus expliqué, contexte falsifié, 401 et 422 |
| `ui/src/storefront/pages/builder.test.tsx` (+3) | Réponse affichée avec sa source, relance avec le contexte, mention du repli |
