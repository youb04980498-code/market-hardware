# Mesures du premier générateur (biaisées)

Ces fichiers ont été produits par la première version de `scripts/load-test.py` : un seul client `httpx` asynchrone, lancé depuis l'hôte. Au-delà de quelques centaines de requêtes en vol, ce client faisait lui-même la queue. En burst, il annonçait 49 req/s envoyées, mais Traefik n'en recevait qu'environ 15. Ses latences en burst (30 à 75 s) mesurent donc surtout le générateur.

Ils restent ici pour la traçabilité. Les chiffres qui font foi sont dans le [README de l'étape](../README.md) : générateur multiprocessus exécuté dans le réseau Docker, comparaisons alternées.
