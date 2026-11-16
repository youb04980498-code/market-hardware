# click-generator

Runtime : `python -m click_generator.main`. Ce worker génère des sessions de boutique réalistes : vues de produits, panier, début de commande, puis commande passée ou panier abandonné. Il les publie dans le topic `market.clickstream.v1` (contrat `contracts/events/market.clickstream.v1.schema.json`, `source: generator`). Voir l'[ADR 0017](../../docs/ADR/0017-clics-et-paniers-abandonnes.md).

Réglages :
- `CLICK_SESSIONS_PER_SECOND` : 0,5 par défaut ;
- `CLICK_BURST_FACTOR` : multiplicateur pour une rafale de type Black Friday ;
- `CLICK_DURATION_SECONDS` : 0 par défaut, c'est-à-dire sans fin ;
- `CLICK_SEED` : graine du tirage aléatoire.
