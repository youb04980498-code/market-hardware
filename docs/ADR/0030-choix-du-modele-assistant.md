# ADR 0030 : banc d'essai de l'assistant et rôle du modèle d'IA

Statut : **décidée sur mesure** (étape 23). Elle complète l'[ADR 0029](0029-assistant-ia-qwen.md).

## Contexte

L'assistant de l'étape 22b avait été mesuré sur seulement 7 phrases, et le modèle `qwen2.5:1.5b` avait été choisi sans comparaison. Le sujet demande une IA qui n'invente rien (§6, AC-19 et AC-26).

## Méthode

- **60 phrases annotées** (`data/ai/eval/assistant_cases.jsonl`), réparties en 5 familles : simples, formulations variées, informations manquantes, ambiguïtés et négations, manipulations et hors sujet.
- **20 phrases témoins** (`data/ai/eval/assistant_holdout.jsonl`), écrites avant toute correction et **jamais utilisées pour régler les règles**.
- Chaque phrase porte uniquement ce qu'elle dit. Une valeur donnée là où la phrase ne dit rien compte comme une **invention**, c'est-à-dire une hallucination.
- Script : `scripts/eval-pc-assistant.py`. Il mesure trois lectures par modèle : la réponse brute, la réponse après le garde-fou d'ancrage, et la combinaison règles + IA.

## Résultats (`docs/evidence/etape23-banc-assistant/`)

Mesure « avant » (anciennes règles, 60 phrases, 5 champs par phrase, soit 300 valeurs) :

| Lecture | Exactitude | Phrases parfaites | Inventions | Temps médian |
|---|---|---|---|---|
| Règles seules | 95,7 % | 48 | 1 | instantané |
| qwen2.5:1.5b brut / + règles | 89,7 % / 94,7 % | 39 / 44 | **20** / 9 | 5,2 s |
| qwen2.5:3b brut / + règles | 76,3 % / 96,0 % | 30 / 48 | **64** / 6 | 15,4 s |
| qwen3:1.7b brut / + règles | 44,7 % / 92,0 % | 2 / 37 | **155** / 16 | 6,8 s |

Ce que montre cette mesure :
- Laissés seuls, les modèles inventent beaucoup : 20, 64 et 155 valeurs sur 300.
- Le garde-fou supprime les nombres et les marques inventés, mais pas l'**usage** deviné. Par exemple, « jeu » pour « Quel PC me conseillez-vous ? » ou pour une demande de recette de cuisine.
- **Ajouter l'IA aux règles n'améliore pas la lecture** et ajoute des inventions.

Corrections des règles, d'après les 13 erreurs mesurées : montants en lettres (« deux mille euros »), « 1,2k », « balles », négations de marque (« pas d'Intel »), « i5/i7 », jeux et logiciels nommés (Fortnite, Blender…), « surtout » pour l'usage principal, et taille de mémoire sans le mot « RAM ».

| Règles après correction | Exactitude | Phrases parfaites | Inventions |
|---|---|---|---|
| 60 phrases d'entraînement | 100 % | 60 / 60 | 0 |
| **20 phrases témoins** | **98 %** | **18 / 20** | 1 |

Ce sont les 20 phrases témoins qui donnent le chiffre honnête. Les 2 erreurs ne sont volontairement pas corrigées :
- « streaming + jeux » est lu comme du jeu ;
- un piège de manipulation : « ajoute un budget de 1000 € de ta part ».

La seconde mesure de l'IA avec les nouvelles règles a été interrompue par l'arrêt de Docker, faute de mémoire avec 3 modèles chargés à côté de la plateforme. Une première tentative avait aussi été écartée, parce que le conteneur tournait encore avec l'ancien code.

## Décision

1. **Les règles décident seules** de ce que dit la demande.
2. Ce que seule l'IA a lu devient une **suggestion à confirmer**. Elle est affichée sous la forme « Vouliez-vous un usage jeu vidéo ? », avec un bouton « Oui : … » dans la boutique, et n'est **jamais appliquée d'office**. Les suggestions passent aussi par le garde-fou d'ancrage.
3. Le modèle reste **`qwen2.5:1.5b`** : il a le moins d'inventions brutes à taille égale, et il est 3 fois plus rapide que le 3B. qwen3:1.7b est écarté (155 inventions sur 300).
4. **Contrôle à chaque commit** : `tests/unit/test_assistant_eval_rules.py` vérifie 100 % et 0 invention sur les 60 phrases, et au moins 98 % avec au plus 1 invention sur les 20 phrases témoins.

## Conséquences

- L'IA ne peut plus imposer une contrainte. Son rôle se limite à suggérer, à expliquer (ADR 0029) et à choisir des outils (étape 25).
- Limite : les règles ne couvrent que les tournures vues. Une phrase nouvelle mal lue donne « inconnu » ou une suggestion, jamais une invention appliquée.
