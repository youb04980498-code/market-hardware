# ADR 0029 : assistant IA du PC Builder (Ollama et Qwen)

Statut : **implémentée et mesurée** (étape 22b). Elle complète l'[ADR 0028](0028-pc-builder-solveur.md), qui décrit le solveur.

## Contexte

Le cahier des charges V3 (§6.1 et §6.4) demande qu'on puisse écrire en langage naturel, par exemple « Compose un PC gaming complet, compatible, disponible et à moins de 1 200 €, pour jouer en 1440p, avec 32 Go de RAM ». La pile prévue est Ollama avec un modèle Qwen. Mais **le LLM n'est pas le solveur** : il interprète les préférences, invoque les outils autorisés et explique. Il ne choisit pas les prix et ne valide pas les compatibilités.

Contrainte : tout tourne sur la machine locale, sans carte graphique, donc sur le processeur.

## Décision

- **Ollama 0.9.6** (image épinglée par empreinte) avec **`qwen2.5:1.5b`** (986 Mo), dans un **profil Compose `ai` optionnel**, avec 4 Go de mémoire au plus. Le modèle est gardé sur le volume `ollamadata`. Options déterministes : température 0 et graine fixe.
- **`POST /api/ai/chat`** dans `ai-assistant`, réservé aux utilisateurs connectés. Corps : `message`, plus `context` (les contraintes du tour précédent) pour une relance comme « et avec 32 Go ? ».
  1. **Lecture de la demande** :
     - des règles lisent ce qui est sûr : montants, capacités, mots-clés d'usage et marques ;
     - Qwen, en JSON structuré (schéma imposé par Ollama), **complète seulement les trous**.
  2. **Ancrage** : tout nombre (budget, mémoire, stockage) et toute marque venant de Qwen doivent **figurer dans le message**. Sinon, la valeur est supprimée.
  3. **Sans budget**, l'assistant **pose la question** et ne compose rien.
  4. **Le solveur de l'ADR 0028** compose le PC : pièces, prix, stock et preuves.
  5. **Réponse** :
     - tous les chiffres (total, reste, pièces, entrepôt, BIOS inconnu) viennent d'un **résumé calculé** à partir du résultat du solveur ;
     - Qwen n'ajoute que 2 ou 3 phrases sur le *pourquoi* (processeur et carte graphique selon l'usage). Il ne reçoit **aucun montant** ;
     - une phrase qui cite un prix, un montant en euros ou des images par seconde est **rejetée**, et le résumé seul est renvoyé.
  6. **Repli** : si Ollama est absent ou en panne, les règles lisent la demande et le résumé répond. Un **disjoncteur** évite de réessayer pendant 30 s. La réponse indique toujours qui a lu la demande (`constraints_source`) et qui a rédigé l'explication (`explanation_source`).
- **Boutique** : une zone « Décrivez votre PC » au-dessus du formulaire. Elle remplit le formulaire avec ce qui a été compris, affiche la configuration avec ses preuves, et précise « demande lue par qwen2.5:1.5b, chiffres calculés par le solveur ».

## Ce que la mesure a fait changer

Première version : Qwen extrayait seul et rédigeait toute l'explication, montants compris.
- Il a mal lu un usage sur 7 : « streamer et faire de la 3D » compris comme bureautique.
- Ses explications contenaient des **contresens avec des montants réels**, par exemple « le budget restant de 28 € permet d'acheter un processeur… ». Elles passaient donc un contrôle qui ne vérifiait que les montants.
- Il fallait 30 à 40 s par explication.

Deux changements ont suivi :
- les règles sûres priment, et le LLM ne fait que compléter ;
- les chiffres sont retirés du LLM.

Un test a aussi montré que Qwen pouvait **inventer une marque de processeur** : la marque est désormais ancrée elle aussi.

## Options écartées

| Option | Pourquoi non |
|---|---|
| Un modèle plus gros (Qwen 7B et plus) | Trop lent et trop lourd sur le processeur, pour un gain inutile puisque le LLM ne décide rien. |
| Laisser Qwen appeler lui-même le solveur (tool calling) | Pour un seul outil, cela ajouterait une étape non déterministe sans valeur. L'appel reste dans le code, avec des paramètres validés. |
| Laisser Qwen écrire les montants et vérifier ensuite | Mesuré : les montants étaient justes mais les phrases fausses. Ne pas les lui donner est plus sûr que de les vérifier. |

## Conséquences

- **Mesuré** (`docs/evidence/etape22-pc-builder/assistant.json`, 7 demandes en français) :
  - **avec Qwen** : 7 demandes sur 7 bien comprises, 5 configurations, 1 question (pas de budget), 1 refus (300 €), jamais de dépassement ; 18,7 s en médiane et 23 s au plus, dont environ 6 s de lecture et 10 à 13 s d'explication ;
  - **Ollama arrêté** : 7 sur 7, 0,8 s en médiane, 5,1 s pour la première demande (le temps de constater la panne).
- **Tests** : 22 tests de l'assistant avec un faux LLM (ancrage, budget, marque ou capacité inventés supprimés, relance, contexte falsifié ignoré, explication avec prix rejetée, LLM jamais exposé à un montant, disjoncteur), 6 tests de bout en bout avec le vrai Qwen et 3 tests de la page.
- **Limites** : 20 s par réponse sur le processeur ; la qualité des explications est celle d'un modèle de 1,5 milliard de paramètres ; les règles de mots-clés ne couvrent que les tournures courantes.

## À faire valider par Youb

- Nouveau conteneur `ollama` (profil `ai`, image de 3,4 Go, modèle de 1 Go, 4 Go de mémoire au plus).
- Nouvelle route `/api/ai/chat`.
