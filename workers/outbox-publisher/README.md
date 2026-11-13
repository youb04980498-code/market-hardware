# outbox-publisher

- Entry: `python workers/outbox-publisher/main.py` with the repository root on PYTHONPATH (set by the image).
- Implementation: `market_commerce.outbox`; ownership: market_outbox_worker; delivery columns only; Kafka acknowledgements required.
- [Architecture and ownership](../../docs/ARCHITECTURE.md), [operation and recovery](../../docs/OPERATIONS.md).
