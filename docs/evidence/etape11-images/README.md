# Étape 11 : preuves, images produits par le DAM

Décision : [ADR 0020](../../ADR/0020-images-produits-par-le-dam.md).

## 11a : module DAM dans UnoPim

**Avant**
- UnoPim officiel, sans DAM. Il ne reste dans `public/themes/dam` que des fichiers d'interface, sans le code du module.
- MongoDB : 1 996 produits publiés, tous `source_system: UnoPim` et `validation_status: APPROVED`. 1 916 sont actifs, et aucun n'est sans révision PIM.

**Installation**
- `docker compose build unopim unopim-queue` : `Lock file operations: 1 install, 0 updates, 0 removals`. Seul `unopim/dam` v3.1.1 entre dans `composer.lock`.
- Au démarrage, l'entrypoint applique uniquement des migrations `dam_*`, de `create_dam_*` à `add_performance_indexes_to_dam_tables`.
- `scripts/configure-dam.py`, lancé deux fois, ne crée qu'un seul dossier `Root`.

**Après**

| Contrôle | Résultat |
|---|---|
| `GET /up` | 200 |
| `GET /admin/dam` sans session | 302 vers la connexion |
| Types d'attribut | `asset` ajouté aux types existants (`image`, `gallery`…) |
| API REST du DAM | `/api/v1/rest/assets`, `/directories`, `/linked-resource` présentes |
| Catalogue publié | 1 996 `READY`, **0 republié**, 0 tâche `ERROR`, 0 `PENDING` |
| `product-sync` | cycles complets en 200, `failures: 0` ; `--once` se termine avec le code 0 |

**Tests**
- `tests/integration/test_phase3.py` (PIM, publication, GraphQL) : tous réussis.
- `tests/integration/test_phase4.py`, routes de test activées le temps de la campagne (`COMMERCE_TESTING=1`, remis à `0` ensuite) : 43 réussis, 3 échecs sans lien avec le DAM.
  - `test_live_pim_price_change_preserves_purchase_snapshot` : c'est la limite déjà notée dans la matrice de conformité.
    - Le test arrête `product-sync` en plein cycle. Le verrou du catalogue (`sync_locks`) reste alors à l'ancien propriétaire pendant 5 minutes : constaté, expiration à 14 h 12 pour un arrêt vers 14 h 07.
    - Le `--once` du test est donc refusé.
    - Avec 1 996 produits, le worker est presque toujours en plein cycle, d'où un échec systématique. Lancé hors de ce délai, `--once` réussit.
    - Le test a bien remis le prix d'origine : 189 €.
  - `test_kafka_unavailable_then_restored_keeps_durable_event` et `test_crash_after_kafka_ack_redelivers_and_inbox_deduplicates` : course avec le `outbox-publisher`, qui tourne en continu. Ces tests ne passent ni par UnoPim ni par le catalogue.
- CI : ruff, 82 tests unitaires, `docker compose config`, recherche de secrets.
