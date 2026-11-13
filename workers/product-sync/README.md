# Product synchronization

Entry point: `python workers/product-sync/main.py` (poll) or the same command with `--once`, with the repository root on PYTHONPATH (set by the Docker image).
The shared market_catalog/pim.py, sync.py and graph.py implement UnoPim REST mapping, approval checks,
durable jobs, stale-revision rejection, retries and explicit compatibility predicates.
The root Compose catalog profile runs this worker locally; it does not need Kafka.
See ../../docs/phase3-catalogue.md for authoring, approval, recovery and verification commands.

Runtime entry: `workers/product-sync/main.py` (Python). Implementation: `market_catalog.sync`. Ownership: MongoDB/Neo4j publication roles; no commerce schema.
