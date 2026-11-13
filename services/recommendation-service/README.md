# PC Build Solver

Read-only FastAPI service (`recommendation_service.main:app`) with a deterministic bounded Python solver. It owns no database, migrations, schema or database role. It verifies active sessions through Auth, reads published products through GraphQL, validated graph provenance through the existing compatibility API, and available quantities through Inventory. No SQL/Cypher generation, reservations, order mutations or catalogue enrichment occurs.

## Run alongside the existing local platform

From the repository root, set `OPENROUTER_API_KEY` directly in your ignored `.env`. Never use a `VITE_*` variable for it. Optional `OPENROUTER_MODEL` defaults to `google/gemma-4-26b-a4b-it:free`. The structured solver also works without a key.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-recommendations.ps1
cd ui
npm ci
npm run dev -- --port 5174 --strictPort
```

Open http://localhost:5174/pc-builder and sign in with an existing local account. Vite proxies only the new recommendation routes to 8091; Auth, catalogue and commerce continue through 8080. The standalone Compose file attaches only this API to the existing `market-hardware_default` network (override `MARKET_DOCKER_NETWORK` if needed). It does not recreate other containers. Stop with `docker compose -f compose.recommendations.yml stop`.

For a later integrated deployment, root Compose has an optional `recommendations` profile and Traefik routes. The root gateway changes are source changes only during isolated feature development; do not overwrite another worktree's running gateway configuration. The existing Docker frontend must be rebuilt deliberately to display this feature; the development URL above runs this branch immediately.

## Contract and behavior

Authenticated endpoints:

- `POST /api/ai/builds`: confirmed budget/requirements to deterministic solver.
- `POST /api/ai/chat`: free-model interpretation into a draft; returns `confirmation_required`, never executes the build. The description is sent to OpenRouter; do not enter personal information.
- `POST /api/recommendations`: optional individual-category shortlist; explicitly not a complete PC.
- `/health`: process readiness only; it does not claim catalogue/provider availability. `/metrics` uses shared telemetry.

Request example (integer cents, not euros):

```json
{"budget_cents":120000,"usage":"gaming","requirements":{"min_ram_gb":32,"min_storage_gb":1000,"ram_kits":1,"storage_units":1,"gpu_required":true},"preferences":{"cpu_brand":null},"fees_cents":0,"explain":false}
```

The solver chooses the lowest-cost verified combination meeting declared requirements, with deterministic price/ID tie-breaking. `usage` describes the request; it does not invent performance targets. A dedicated GPU is required by default; explicitly disable it only when integrated graphics suffice. RAM kits and storage units are identical-product quantities, not mixed models. CPU, board, RAM, SSD, case, cooler and PSU are always required. Money includes explicit fees. OS/peripherals are outside the BOM. No FPS claims or benchmark optimization exists.

Graph relations must be `RULE_VALIDATED` with rule version and provenance. Contextual checks additionally cover socket/memory generation, RAM capacity/count/frequency, storage ports, board and PSU forms, cooler mounting/thermal capacity/height, GPU length/slot count/interface, CPU/GPU connectors and 25% PSU headroom over CPU + GPU + published system overhead. Firmware requires a published CPU-specific support record, source, verified status and comparable integer revision ordinals. They are not parsed or guessed from marketing BIOS names. Unknown critical information blocks a candidate.

A second authoritative snapshot revalidates prices, publication versions, attributes, active/approval state, stock and graph proof before returning `ready`. A changed selection returns `requote_required`. This is not an atomic distributed snapshot or reservation; prices and stock can change afterwards and checkout must revalidate. Inventory's existing endpoint reports aggregate availability across warehouses, including classified test stock; this solver does not promise warehouse allocation or shared-lane/connector adapters/thermal simulation. Builds are not persisted, and do not include automatic add-to-cart or checkout.

Search is bounded to 500 catalogue products, 100,000 search nodes, eight concurrent upstream reads and a 60-second solver/snapshot request budget. `search_limit_reached` differs from an exhaustively proven infeasible result. `ready` reports whether its minimum-cost objective was proven. Exhaustive `no_feasible_build` provides observed rejection codes, not a mathematical minimal conflict set. Alternatives remain empty when nothing can be proven; no fabricated fallback BOM is returned.

OpenRouter interprets confirmed input and explains public component facts. It cannot choose products, execute tools or change constraints during solving. Requests verify current zero prompt/completion pricing, require a `:free` model and enforce zero prompt/completion/request provider prices with no endpoint fallback. There is no paid fallback. Free availability/rate limits are not guaranteed. Model failure leaves deterministic results intact. Do not treat model prose as compatibility evidence. Store no prompts, conversations or user tokens. The supplied API key must be rotated because it was shared in chat.

## Required published metadata

Original seed fixtures and V3 requirements are unchanged. Current basic published products are insufficient for a strict full build. Enrich and approve these fields in UnoPim; test fixtures are not production evidence:

| Category | Critical additional metadata used by this solver |
| --- | --- |
| Motherboard | `memory_slots`, `max_memory_speed_mhz`, `gpu_interfaces`, `pcie_x16_slots`, `system_overhead_w`, `cpu_power_connectors`, `installed_bios_revision`, `firmware_support` |
| RAM | `speed_mhz` |
| GPU | `slots_required`, `interface` |
| Case | `expansion_slots`, `psu_forms` |
| PSU | `form_factor`, `cpu_connectors` |

`firmware_support` rows have `cpu_id`, `source`, `validation_status` (`VERIFIED` or `RULE_VALIDATED`) and integer `minimum_revision`. Connector maps use explicit connector labels to nonnegative integer counts. Product dimensions/power/capacities must be positive integers. Existing approved fields and validated edges remain required. Further hardware constraints such as motherboard lane sharing require an extended evidence model before a broader compliance claim.

## Validate

```powershell
.\.venv\Scripts\python.exe -m pytest .\services\recommendation-service\tests -q
.\.venv\Scripts\python.exe -m ruff check .\services\recommendation-service
.\.venv\Scripts\python.exe .\scripts\verify-recommendations.py
cd ui
npm run lint
npm test
npm run build
```

The live verifier uses `DEV_CUSTOMER_EMAIL/PASSWORD` from ignored `.env`. In an isolated worktree pass `--platform-env C:\market-hardware\.env`; credentials and tokens are never printed. It checks a real authenticated request and optional LLM availability, creates no business data, and treats a truthful infeasible result separately from a successful build. Login creates a normal authentication session.

## Evidence - 2026-11-13

- 60 new backend checks pass, including complete verified synthetic BOM, negative constraints, missing evidence, stock/budget/quantities, bounded search, provider isolation, JSON validation and live-snapshot mutation tests. Synthetic success is not live compatibility evidence.
- 34 frontend tests pass (30 existing plus four configurator checks); TypeScript/build and ESLint pass.
- New container is healthy; the final host verifier passed. Initial upstream 503 responses recovered on retry; availability is not guaranteed. Real internal-network authentication, catalogue/graph/stock retrieval and `/api/ai/builds` succeeded; actual result: `no_feasible_build`, with missing verified BIOS, slot and connector metadata. No live ready BOM is claimed.
- OpenRouter connection returned HTTP 429. A successful real interpretation/explanation remains unverified; structured constraints remain available. Paid routing was not attempted.
- The first gateway login probe returned 502; a later retry succeeded without changing the existing platform. Actual browser sign-in, calculation and a truthful live infeasible result were verified. A browser refresh did not restore the session during this probe; signing in again remains necessary in that environment. Signed-out users receive a clickable sign-in action rather than a disabled calculate button.
- Main, source fixtures and existing service code are unchanged. The original worktree's uncommitted layout changes are preserved.
