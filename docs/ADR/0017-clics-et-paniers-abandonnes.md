# ADR 0017 : flux de clics et paniers abandonnés

Statut : implémenté (contrat, réception, boutique, générateur, Spark Structured Streaming, migration analytique 005, API et interface staff), mesuré.

**À valider par le propriétaire du dépôt** :
- le **nouveau topic** `market.clickstream.v1` et son contrat `contracts/events/market.clickstream.v1.schema.json` ;
- une **route d'écriture** dans le service analytique, `POST /api/analytics/events`, publique, qui publie dans Kafka ;
- deux **nouveaux conteneurs** du profil `analytics` : `clickstream-worker` (même image que l'analytics-worker) et `click-generator` ;
- la **migration analytique 005**, qui ajoute deux types d'alerte à `operational_alerts` ;
- l'**instrumentation de la boutique** (fiche produit, panier, commande) ;
- un panneau ajouté à la page Analytics, et des libellés d'alerte ;
- dans `market_lakehouse/spark.py`, `session()` accepte maintenant un nom et un nombre de cœurs, avec les mêmes valeurs par défaut qu'avant ;
- dans `ui/tests/market.spec.ts`, le compte des entrées du menu d'administration passe de 6 à 8 (« Codes promo » et « Logistique »).

## Contexte

Le sujet EFREI demande que Kafka reçoive « les événements (clics, commandes) au fur et à mesure » et qu'au moins un cas d'usage parmi rupture de stock, pic de fraude ou **panier abandonné** produise une alerte visible dans le tableau de bord. Le dépôt avait les commandes, mais aucun clic : c'était un manque explicite (`docs/phase8-compliance-matrix.md`).

Le worker Spark existant (analytics-worker) lit déjà Kafka en continu, mais il commence par un rafraîchissement complet de la base, qui ne se termine pas avec le volume chargé. Un traitement des clics placé dans ce processus ne démarrerait jamais.

## Décision

1. **Contrat `market.clickstream.v1`.**
   - Les types d'événement sont `product_view`, `cart_add`, `cart_remove` (avec quantité et prix affiché), `checkout_start` et `checkout_complete` (avec le numéro de commande).
   - Les champs requis dépendent du type, et aucun champ supplémentaire n'est accepté.
   - **Pas de donnée personnelle.** L'identifiant de session est aléatoire, et l'identifiant interne du compte est ajouté par le serveur à partir d'un jeton valide (signature vérifiée localement), jamais pris du navigateur.
2. **Réception au mieux**, `POST /api/analytics/events`.
   - Elle accepte des lots de 1 à 50 événements, datés de moins de 24 h (10 min d'avance tolérée).
   - Les messages partent dans Kafka (clé : la session) sans attendre l'accusé de réception.
   - Si Kafka est indisponible ou la file pleine, les événements sont comptés comme perdus et la réponse reste `202`. L'analytique ne doit jamais ralentir ni casser un achat.
   - Une métrique Prometheus compte les événements reçus et perdus.
3. **Boutique** (`ui/src/shared/clickstream.ts`).
   - Elle envoie ses lots toutes les 5 s ou par 20 événements, et en quittant la page via `sendBeacon`.
   - Une session expire après 30 min d'inactivité, la même règle que dans Spark.
   - Les événements sont émis à un seul endroit pour le panier (le magasin Zustand), à l'affichage pour la fiche produit, et à l'entrée puis au succès pour la commande.
4. **`clickstream-worker`, Spark Structured Streaming**, dans son propre conteneur (1 cœur, 768 Mo de pilote) :
   - **zone raw** : tous les événements sont ajoutés en Delta sur MinIO (`raw/clickstream`), partitionnés par jour ;
   - **sessions** : une fenêtre de session par `session_id` (`session_window`, 30 min d'inactivité par défaut, tolérance de 10 min, doublons retirés par `event_id`). Chaque session close est classée par une règle pure et testée (`market_lakehouse/sessions.py`). Le panier est le net des ajouts et retraits, au dernier prix affiché ; ce qui est ajouté après une commande passée peut encore être abandonné ;
   - les résultats vont dans la base analytique : `clickstream_sessions`, `abandoned_cart_items`, et deux alertes, **CART_ABANDONED** (panier de plus de 500 € par défaut) et **CART_ABANDONMENT_SPIKE** (au moins 85 % d'abandon sur 20 paniers ou plus en 5 minutes).
5. **Générateur** (`workers/click-generator`) : des sessions réalistes émises en temps réel, aux prix du catalogue publié. Environ 3 paniers sur 4 sont abandonnés, l'ordre de grandeur habituel en e-commerce. Le débit est réglable, et `CLICK_BURST_FACTOR` simule une rafale de Black Friday.
6. **Historique** : un an d'événements bruts représenterait des dizaines de millions de lignes. Le générateur de volume produit donc l'**entonnoir journalier** (`clickstream_daily`, 365 jours), cohérent avec les commandes générées : ces commandes sont les sessions converties, à 2,5 % de conversion. On obtient 8 millions de sessions et 70,8 % d'abandon. `verify` contrôle ces données.
7. **Lecture staff** : `GET /api/analytics/clickstream` renvoie l'entonnoir par jour (l'historique, puis les jours réels calculés à partir des sessions), les totaux et les derniers paniers abandonnés. La page Analytics les affiche, et les alertes apparaissent dans le bloc d'alertes existant.

## Alternatives écartées

- **Clics passés par l'outbox PostgreSQL**, comme les événements métier. Ce sont des données de comportement volumineuses et non transactionnelles : les écrire dans PostgreSQL chargerait la base critique pour rien, et la perte d'un clic est acceptable.
- **Détection dans l'analytics-worker existant.** Elle serait bloquée tant que son rafraîchissement complet n'est pas rendu incrémental.
- **Une alerte par panier abandonné.** Environ 70 % des paniers le sont, ce qui noierait les alertes. Seuls les paniers de forte valeur et les pics d'abandon en lèvent.
- **Événements bruts sur 12 mois dans le générateur de volume.** C'est trop volumineux pour la machine. L'entonnoir journalier suffit pour les tableaux de bord, et les événements réels arrivent par le flux.

## Conséquences et mesures

Détail : `docs/evidence/etape8-clics/`.

- **Réception, à travers la passerelle** : environ 970 événements/s avec un client (p50 de 12 ms), et 540 à 870 événements/s avec 8 à 16 clients, sans aucune perte. Le service analytique est limité à 0,5 cœur. Le pic du scénario Black Friday représente environ 30 événements/s.
- **Détection** : une session close est enregistrée **213 s (médiane) après la dernière action**, avec la configuration de démonstration (2 min d'inactivité, 1 min de tolérance, lots de 20 s). Avec les valeurs de production (30 + 10 min), il faut environ 41 minutes. Une fenêtre se ferme quand le watermark avance, donc tant que des événements arrivent : en production, le trafic de la boutique suffit.
- **Flux réel** : 1 128 sessions closes, dont 390 avec un panier et 290 abandonnées (74 %), plus 100 commandes. Des alertes de panier de forte valeur sont actives.
- **Ressources** : le `clickstream-worker` consomme environ 1 Go de mémoire. La zone raw écrit un fichier par lot de 20 s ; un compactage Delta (`OPTIMIZE`) sera à planifier.
