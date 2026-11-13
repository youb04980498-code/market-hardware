# ADR 0010: deterministic PC solver with optional OpenRouter

2026-11-13, feature/recommendation-engine. V3 sections 6 and AC-23 through AC-27 remain the governing requirements; this prototype is not a claim of complete acceptance.

Add a separate service under services/recommendation-service. All authoritative selection uses deterministic Python over public published catalogue/validated graph APIs and authenticated Inventory reads. Auth verifies the active session. No database ownership, SQL/Cypher execution, writes, Kafka consumer or new backend storage is required. Shared telemetry is reused. Search is bounded and fails closed on unknown critical specifications. Complete synthetic test fixtures are never published as real compatibility evidence.

At the user's explicit request, OpenRouter replaces V3's local Qwen/Ollama choice for interpretation and explanation. This is an explained architecture exception, not a silent edit of V3: the provider is external, requires network/key, receives the user's submitted description or public product facts, and may be rate limited. Only currently zero-priced `:free` models are allowed, with zero provider price caps and no fallback. Model output cannot select the BOM or validate compatibility. Interpreted constraints require user confirmation. Structured requests work without any provider.

The first iteration minimizes cost under explicit component/quantity constraints. It does not claim benchmark optimization, complete physical system simulation, motherboard lane sharing, persisted build IDs or stock allocation. No new inference is made from absent firmware, slots or connectors. Current live products lack critical evidence and correctly yield no_feasible_build. Further product enrichment belongs in the existing PIM approval workflow, not invented values in seed fixtures or this service.

Feature isolation uses a standalone Compose API on loopback8091 and UI development on5174, attached to existing services. The root optional profile and gateway source changes support eventual integration but do not authorize overwriting a concurrent worktree's live platform. All work remains on the separate feature branch.

See [service guide](../../services/recommendation-service/README.md) for contracts, limits and dated verification.
