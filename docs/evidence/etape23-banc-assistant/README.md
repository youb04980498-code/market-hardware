# Étape 23 : banc d'essai de l'assistant

[ADR 0030](../../ADR/0030-choix-du-modele-assistant.md). Mesuré le 15/12/2026, sur le processeur, sans carte graphique.

```powershell
python scripts/eval-pc-assistant.py --models qwen2.5:1.5b,qwen2.5:3b,qwen3:1.7b --out docs/evidence/etape23-banc-assistant/results-before.json
python scripts/eval-pc-assistant.py --rules-only --out docs/evidence/etape23-banc-assistant/rules-after.json
python scripts/eval-pc-assistant.py --rules-only --cases data/ai/eval/assistant_holdout.jsonl --out docs/evidence/etape23-banc-assistant/rules-holdout.json
```

| Fichier | Contenu |
|---|---|
| `results-before.json` | 60 phrases, anciennes règles et 3 modèles (brut, après ancrage, combiné), avec temps et mémoire |
| `rules-after.json` | 60 phrases, règles corrigées : 100 %, 0 invention |
| `rules-holdout.json` | 20 phrases témoins, jamais utilisées pour régler : 98 %, 18 phrases sur 20, 1 invention (piège H18) |

| Modèle | Mémoire au pic | Temps médian | p95 | Inventions brutes sur 300 valeurs |
|---|---|---|---|---|
| qwen2.5:1.5b | 1,5 Go | 5,2 s | 26,1 s | 20 |
| qwen2.5:3b | 2,4 Go | 15,4 s | 73,7 s | 64 |
| qwen3:1.7b | 2,3 Go | 6,8 s | 9,9 s | 155 |

Tests :
- `tests/unit/test_assistant_eval_rules.py` (4), lancé à chaque commit ;
- `services/ai-assistant/tests/test_assistant.py` : les règles décident, l'IA suggère seulement ;
- `ui/src/storefront/pages/builder.test.tsx` : une suggestion n'est appliquée qu'après le clic du client.
