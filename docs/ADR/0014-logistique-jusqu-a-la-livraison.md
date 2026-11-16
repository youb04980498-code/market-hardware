# ADR 0014 : logistique, du paiement à la livraison

Statut : implémenté (migrations `018_logistics.sql` et `019_logistics_open_parcels.sql`, stock-service, service Orders, worker checkout-saga), mesuré. **À valider par le propriétaire du dépôt** : les migrations 018 et 019 ; la création du colis dans la confirmation des réservations ; la nouvelle route interne d'Orders `/internal/orders/{id}/fulfilment` ; l'appel de maintenance `/internal/logistics/tick` ajouté à la boucle de checkout-saga ; les nouveaux types d'événements `shipment.*` sur le topic existant `market.inventory.v1`.

## Contexte

Le sujet EFREI demande le suivi d'une commande jusqu'à la livraison. Avant cette étape :
- une commande s'arrêtait à `PAID`. Les statuts `SHIPPED` et `DELIVERED` existaient dans la machine à états d'Orders (migration 002), mais rien ne les atteignait hors de l'import historique ;
- aucune table ne décrivait un colis, sa préparation ou son suivi ;
- les 189 588 commandes historiques payées du volume n'avaient aucune expédition.

Contraintes du dépôt :
- 4 schémas métier, et aucun accès d'un service aux tables d'un autre ;
- des triggers qui n'appellent jamais de service externe ;
- des migrations uniquement additives.

**Constat sur l'architecture existante.** La Saga de commande est orchestrée **par HTTP** (`orders → inventory/payments`), avec un état persistant et des reprises. Kafka ne sert qu'à **publier** l'outbox, et seul le lakehouse le consomme : aucun service ne lit Kafka. Le plan initial (`OrderPaid` lu dans Kafka par le stock, puis inbox côté Orders) aurait introduit le premier consommateur Kafka transactionnel du projet. Ce choix a été écarté (voir plus bas).

## Décision

1. **Tables dans le schéma `inventory`** (pas de 5ᵉ schéma) :
   - `carriers` : trois transporteurs **simulés**, comme les paiements simulés, aucun nom de société réelle. Chacun a sa promesse de délai (1, 3 ou 4 jours) et son taux d'échec de livraison ;
   - `shipments` : un colis par couple (commande, entrepôt). Une commande dont les lignes viennent de deux entrepôts part en deux colis ;
   - `shipment_items` : le contenu du colis ;
   - `picking_tasks` : une tâche de préparation par ligne ;
   - `shipment_events` : l'historique de suivi.
2. **Machine à états contrôlée par trigger** : `PENDING → PICKING → PACKED → SHIPPED → IN_TRANSIT → OUT_FOR_DELIVERY → DELIVERED`, plus les branches `DELIVERY_FAILED → OUT_FOR_DELIVERY` (nouvelle tentative) ou `RETURNED`, et `CANCELLED` avant le départ. Règles en base, chacune couverte par un test négatif :
   - un colis naît `PENDING` ;
   - aucune étape ne peut être sautée ni rejouée à l'envers ;
   - un colis n'est emballé que si toutes ses lignes sont préparées ;
   - son contenu est figé dès l'emballage ;
   - il ne peut plus être annulé une fois parti ;
   - un colis expédié a un numéro de suivi ;
   - son identité, son numéro de suivi et (après le départ) son transporteur sont figés ;
   - l'historique de suivi n'accepte que des ajouts.
3. **Une commande non payée ne peut pas partir**, et l'on n'expédie jamais plus que ce qui a été payé. Une ligne de colis est refusée si elle dépasse la quantité des réservations **`COMMITTED`** de la commande dans cet entrepôt, colis existants compris. Une réservation n'est confirmée qu'à l'étape FINALIZE de la Saga, une fois le paiement capturé. Un verrou consultatif par commande fait passer les écritures concurrentes l'une après l'autre. La règle reste dans le schéma `inventory`, sans lire `orders`.
4. **Ouverture du colis dans la transaction qui confirme les réservations** (`reservations.transition(COMMITTED)`). Le paiement capturé et la création du colis sont donc atomiques : pas de commande payée sans colis, et pas de colis sans paiement. L'opération est idempotente (`UNIQUE (order_id, warehouse_id)`), car la Saga peut rejouer FINALIZE.
5. **Suivi écrit par la base.** Chaque changement de statut insère un événement de suivi et un événement outbox (`shipment.picking`, `shipment.shipped`, `shipment.delivered`…). Le lieu et le détail viennent de paramètres de transaction. Aucune étape ne peut être oubliée ni inventée par le code. Les événements partent sur le topic **existant** `market.inventory.v1`, avec l'enveloppe du contrat `market.commerce.v1` (`aggregate_type: shipment`), si bien qu'il n'y a pas de nouveau topic.
6. **Orders suit la logistique par son API.** Quand un colis part, ou quand le dernier colis d'une commande est livré, le trigger enregistre `order_sync = SHIPPED | DELIVERED` sur le colis. Le service de stock appelle ensuite `POST /internal/orders/{id}/fulfilment` :
   - juste après l'action, puis à chaque passage de maintenance tant qu'Orders est indisponible ;
   - la notification est effacée seulement si elle n'a pas changé entre-temps.

   Côté Orders, l'appel est idempotent et ne fait jamais reculer une commande : `PAID → SHIPPED → DELIVERED`, avec passage par `SHIPPED` si la livraison est annoncée la première. Une commande sortie du parcours (remboursée, par exemple) répond `409 ORDER_NOT_FULFILLABLE`. Le refus est alors noté sur le colis, sans nouvel essai.
7. **Entrepôt et transporteur simulés** (`LOGISTICS_SIMULATION=1` par défaut). Chaque colis a une échéance (`next_step_at`). Le service de stock fait avancer les colis échus dans `POST /internal/logistics/tick`, qu'appelle la boucle de maintenance existante de checkout-saga, comme l'expiration des réservations. Le délai moyen entre deux étapes vaut `LOGISTICS_STEP_SECONDS` (30 s par défaut, pour une démonstration en quelques minutes), et le transit dure autant d'étapes que la promesse en jours. Le tirage est déterministe par état du colis. Les échecs de livraison suivent le taux du transporteur : une seconde tentative, puis le retour à l'entrepôt. Le staff peut aussi faire avancer un colis à la main (`/api/inventory/shipments/{id}/advance`, `/pick`).
8. **Historique du volume.** Le générateur crée les colis, la préparation et le suivi des 189 588 commandes payées. Leurs dates aboutissent exactement au statut de la commande, et les retards et échecs sont plus fréquents au Black Friday et à Noël. Ils sont importés tels quels, en mode d'import audité. `verify` contrôle que chaque commande payée a ses colis et que ceux-ci contiennent exactement les lignes payées.

## Alternatives écartées

- **Événement `OrderPaid` lu dans Kafka par le stock, et inbox dans Orders.** Ce serait le premier consommateur Kafka transactionnel des services : groupe de consommateurs, offsets, inbox par service, rejeu, nouvelle dépendance au démarrage. Le reste de la plateforme coordonne par HTTP, avec des états persistants et des reprises. L'ouverture du colis dans la transaction de confirmation donne la même garantie sans nouvelle pièce. Les événements `shipment.*` restent publiés dans Kafka pour l'analytique et pour de futurs consommateurs.
- **Nouveau topic `market.logistics.v1`.** Le publieur nomme les topics par schéma propriétaire, et la logistique appartient au schéma `inventory`.
- **Nouveau conteneur pour le transporteur simulé.** Un appel de maintenance de plus dans checkout-saga suffit, et la règle « le stock possède ses données » est respectée : c'est le service de stock qui écrit.
- **Statuts du colis recopiés par le service, sans trigger.** Un développeur pourrait sauter une étape, ou oublier l'événement de suivi ou l'événement outbox.

## Conséquences et mesures

Détail et données brutes : `docs/evidence/etape5-logistique/`.

- **Règles** : 21 tests négatifs sur les règles en base, 4 tests de bout en bout à travers la passerelle (staff, simulation, commande remboursée) et des tests unitaires (simulation, notification d'Orders, statut de commande uniquement vers l'avant).
- **Historique** : 279 378 colis, 348 879 lignes et tâches de préparation, et 1 973 510 événements de suivi, importés en 391 s. Les contrôles de `verify` sont tous `[OK]`, dont « les colis contiennent exactement les lignes payées ». Les retards, paramétrés, valent 4,0 % en temps normal, 12,2 % à Noël et 19,6 % au Black Friday. L'import passe 83 % de son temps dans la vérification de la clé étrangère des événements de suivi (un verrou `FOR KEY SHARE` par ligne). C'est un coût ponctuel, accepté pour garder l'intégrité, et à revoir avec le partitionnement de l'étape 9.
- **Coût en fonctionnement**, sur une copie du volume avec le SQL même du service :
  - ouvrir le colis dans la confirmation coûte +10 ms à un client, et −23 % de débit de confirmation à 20 clients (93,5 → 71,9 par seconde, médianes de 3 tours alternés). Aucune attente de verrou n'apparaît : c'est le travail ajouté, borné par l'écriture du journal au commit. L'hypothèse de lignes « chaudes » (transporteur, entrepôt) a été testée puis réfutée ;
  - 416 changements de statut par seconde à 20 clients, avec exactement un événement de suivi et un événement outbox par changement ;
  - lectures client et staff en moins de 1,2 ms au volume.
- **Correction mesurée** (migration additive 019) : le comptage staff des colis par statut parcourait les 279 378 colis (94 ms). Un index partiel sur les colis en cours le ramène à 4 ms.
- **Points ouverts** :
  - la page Logistique (staff) et la frise de suivi (client) relèvent de l'étape 7 ; l'API est prête ;
  - les retours produits (RMA) relèvent de l'étape 9 ;
  - les frais de port et la livraison offerte (étape 5b) modifieraient encore la formule du total de commande, à valider avec le propriétaire du dépôt ;
  - un colis `RETURNED` laisse sa commande `SHIPPED` jusqu'au remboursement par le staff.
