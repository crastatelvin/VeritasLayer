# VeritasLayer v2 — Handoff

**Purpose:** the first file any human or coding provider/agent reads. It captures the exact state of the rebuild so work can resume without chat history. Update it in every session that changes the repository.

---

## 1. Current snapshot

| Field | Value |
|---|---|
| Date | 2026-12-21 |
| Branch | `master` (tracks `origin/master`) |
| Remote | `https://github.com/crastatelvin/VeritasLayer.git` |
| Last verified commit | see `git log -1` — M2.7 Python SDK core (`feat(sdk): ...`) |
| Design status | Approved — [`docs/DESIGN.md`](./DESIGN.md) v2.0 |
| Plan status | Active — [`docs/IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) v2.0 |
| Current milestone | **M2 — Explainability and Python SDK** (in progress: M2.1–M2.7 done) |
| Next task | **M2.8 — SDK auto-instrumentation** |
| In progress | none |
| Blockers | none |
| LLM keys | none set; zero-key mode is the default and required for all tests |
| Docker | absent; do not introduce a Docker requirement into dev/test |

**What is done:** complete v2 design + plan + continuity docs; M0.1 uv workspace (`apps/api`, `packages/verifier`, `packages/sdk-python`, `Makefile`, `.env.example`); M0.2 local Postgres helper (`scripts/pg.sh`, cluster at `.pgdata` on `127.0.0.1:55432`) and idempotent migration runner (`db/migrate.py`, `0001_identity.sql`); M0.3 API skeleton (`veritas_api`: typed settings with production validation, JSON logging, RFC 9457 errors, request-ID/security-header middleware, `/healthz`, `/readyz`, `/metrics`, `/v1/version`); M0.4 test harness (Postgres test-DB fixture resetting/migrating `veritas_test` per session, Hypothesis dev/ci profiles, branch coverage gate at 85% wired into `make check` via `make coverage`, sample integration + property tests); M0.7 verifier core (`packages/verifier/veritas_verify`: `canonical.py` RFC 8785 JCS + hash formatting, `events.py` `vl:event:v1` hash + chain checks, `merkle.py` RFC 6962/9162 tree + inclusion/consistency proofs, `checkpoints.py` Ed25519/ECDSA P-256 signing + checkpoint chain/trust verification, `bundle.py` manifest/key schema v1 + file digest verification; 79 tests incl. RFC vectors and Hypothesis mutation properties, 100% branch coverage on verifier); M0.5 web skeleton (`apps/web`: Vite 8 + React 19 + TS strict + Tailwind v4 "The Ledger" token layer with light/dark themes, TanStack Router/Query, app shell with sidebar/topbar, overview with honest empty/error states, login placeholder, 404 and `/design/tokens` token sheet; initial JS 140.87 kB gzip / CSS 5.62 kB gzip, under the 250 kB budget); M0.6 CI workflow (`.github/workflows/ci.yml` with backend Postgres 18 service + ruff/mypy/pytest/pip-audit, web npm ci/typecheck/build/npm audit, full-history gitleaks, docs link checker `scripts/check_docs_links.py`; actions pinned by SHA; required checks in CONVENTIONS §7.1); M0.8 security docs (`docs/security/THREAT_MODEL.md` — trust boundaries, STRIDE + supply chain review mapped to controls/verification/milestones, ledger abuse cases, preliminary OWASP LLM Top 10 mapping, residual risks, invariant verification map; `docs/security/DATA_MAP.md` — data subjects, inventory by category with storage/protection/retention/access, flows, encryption/key hierarchy, DSAR/legal hold/crypto-shredding, sub-processors/LLM/residency, open items; both linked from DESIGN §5.9/§11.1/§11.5); M0.9 legacy v1 removed (`backend/`, `frontend/`, `sdk/`, `tests/`, `docker-compose.yml`, legacy screenshots) and README rewritten for v2 (honest status, quickstart, docs/security links, legacy note); ruff/mypy legacy excludes and `.gitignore` legacy entries removed, workspace tests now linted.

**What is next (in order):** M2.8 → M2.10 (Explainability and Python SDK). Full breakdown in `IMPLEMENTATION_PLAN.md` §4 and `TRACKER.md`.

---

## 2. How to resume (any provider, any session)

1. Read, in order: this file → `docs/TRACKER.md` (current milestone + next task) → `docs/CONVENTIONS.md` → the relevant section of `docs/DESIGN.md` → `AGENTS.md`.
2. Run `git status` and `git log -3 --oneline`; the tree should be clean and match this handoff. If not, record the discrepancy before changing anything.
3. If the workspace is fresh: `make bootstrap`, `make db`, `make check` (these targets are created by M0.1–M0.4; until then follow the task's acceptance notes in the tracker).
4. Claim the first `[~]` task (or first `[ ]` in the current milestone): change it to `[~]` in `TRACKER.md`.
5. Implement exactly what the task and its DESIGN section specify; add the tests listed in the acceptance line.
6. Run the acceptance command; tick `[x]` only on pass; add verification evidence to the commit message (`Verify: ...`).
7. Update this file (section 3), commit with a conventional message (`Refs: <task-id>`), and push to `origin` (solo flow) or open/update a PR (parallel flow).
8. If you stop mid-task: commit to `wip/<task-id>-<slug>`, push the branch, and fill in section 3 with exactly what is done, what fails, and the next command.

**Parallel work:** one workstream per branch/worktree. Safe splits: (a) verifier + ledger/API, (b) web, (c) SDK, (d) docs/tests/scripts. Task IDs are unique so tracker merges are mechanical; never have two agents edit the same feature folder on separate branches without coordinating in `HANDOFF.md`.

---

## 3. Session log (newest first)

### 2026-12-21 — M2.10 provider-switch invariant E2E (M2 complete)

- **Done:** M2.10 — `apps/api/tests/test_provider_switch.py`: the same evidence pack is explained by the deterministic template and two different mock providers; asserts identical output keys, step keys, verification key sets, stored artifact columns, evidence-pack hash and supersede/current transitions, that only prose and provider metadata differ, that no provider-specific keys appear in stored output, that the governance explanation chain verifies, and that the OpenAPI schema contains no provider-specific fields.
- **Verified:** `make check` green — 492 tests, 1 skipped (live), 94.10% coverage; all three provider-switch tests pass.
- **Next task:** M3.1 — policy spec + CEL engine (YAML schema, compile/cache/evaluate, cost limits and timeout, deterministic ordering, actions, validation paths, sandbox tests; no Python `eval`).
- **Decisions:** the provider-switch check is enforced at the shape level (keys/columns/hashes/chain) rather than by diffing prose, since providers may write different text but must never change the contract; the OpenAPI check guards the UI contract.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M2.9 quickstart example + seed + smoke

- **Done:** M2.9 — `docs/quickstart.md` (install, database and roles, run the stack, register an account and API key, run the example, verify a bundle offline, seed demo data, environment checks, troubleshooting); `packages/sdk-python/examples/quickstart.py` (factory-built `@AuditTrace` agent with a tool span and a refund decision); `scripts/seed.py` (idempotent demo workspace: Acme AI org, owner, project/environment, admin ingest key, 25 traces × 8 decisions = 200 decisions spread over 30 days, prints credentials once); `scripts/smoke.py` (end-to-end against a running API: health/ready/version, register, key, ingest, decision read, explanation, proof export, download, offline verification with `veritas_verify`; injectable async client so it also runs in tests).
- **Verified:** `make check` green — 489 tests, 1 skipped (live), 94.10% coverage; seed test runs twice (second is a no-op); the smoke test runs the full flow inside pytest and reports the bundle verified; the SDK quickstart example delivers a tool span and a decision through a mock transport.
- **Next task:** M2.10 — provider-switch invariant E2E (same evidence pack through `none`, mock A and mock B; identical API/DB/UI shape and a valid chain).
- **Decisions:** the seed connects as the database owner (development tool, documented) and is idempotent by demo-org existence rather than by replaying batch receipts; the smoke script is a library function plus CLI so CI/tests can run it without a live server; the quickstart documents the current lack of a sign-up screen (onboarding is M5.4).
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M2.7 Python SDK core

- **Done:** M2.7 — `packages/sdk-python/veritaslayer/`: `config.py` (validated frozen `Config` with `from_env`), `context.py` (contextvars trace/span state shared safely across threads/tasks), `errors.py` (`VeritasError` hierarchy), `spool.py` (SQLite WAL spool with idempotency-key rows, attempts/next-attempt scheduling and bounded fail modes), `transport.py` (gzip POST with bearer token and `Idempotency-Key`, exponential backoff with jitter, 429 `Retry-After`, 5xx/network retries, 4xx drop), `client.py` (`VeritasClient` with trace/span/decision capture, local redaction, per-trace payload chunking, spooled enqueue, background flusher, `flush`/`async_flush`/`shutdown`), `decorators.py` (`@AuditTrace` for sync and async functions, nested calls as child spans, metadata capture mode), package exports and `README.md` quickstart.
- **Verified:** `make check` green — 476 tests, 1 skipped (live), 94.11% coverage; 26 SDK tests cover sync/async capture, nested spans with parent IDs, exception re-raise with error status, concurrent traces isolated by contextvars, outage → spool → redelivery with the same idempotency key (no duplicates), 4xx drop, 429 handling, spool fail modes, redaction of captured values, metadata capture, active-trace requirements, config validation/env, background flush, shutdown flush, transport retries and the README quickstart shape.
- **Next task:** M2.8 — SDK auto-instrumentation (OpenAI SDK wrapper, LangChain/LangGraph callback handler, opt-in `vl.instrument()`).
- **Decisions:** the SDK is sync-first with a background flusher thread (async code uses the same non-network path; `async_flush` offloads the blocking flush); one ingest payload per trace chunk with the trace repeated when a trace exceeds the server item limit (projection upserts keep the trace consistent); the spool row id doubles as the idempotency key so retries after a restart are deduplicated by the server; transport tests inject `httpx.MockTransport` instead of running a server.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M2.6 web explainability

- **Done:** M2.6 — `apps/web/src/features/explain/`: `api.ts` (Zod-typed explanation list/detail/generate clients with CSRF), `ReasoningTab.tsx` (versioned explanations with a version selector, regenerate, provenance badges for template/AI/abstained, citation chips that select and highlight evidence-panel entries, per-step structural/entailment verification badges, abstention banner, missing-evidence and caveats lists, injection flags, artifact/pack hashes), `EvidenceGraph.tsx` (`@xyflow/react` DAG of the evidence index with real parent/child span edges plus an accessible text alternative), `TraceWaterfall.tsx` (keyboard-accessible span waterfall with an inspector). The decision detail page gains a lazy-loaded Reasoning tab (xyflow stays out of the initial bundle) and the trace section uses the waterfall. API: verification records now include a content-free `evidence_index`, and abstained LLM artifacts are merged with the deterministic template skeleton.
- **Verified:** Playwright E2E passes (login → decision → Reasoning → generate → citation select → axe clean → Integrity proof) in ~13 s; `make check` green (450 tests, 1 skipped live, 94.25% coverage; web typecheck/build). Bundle: initial JS 165.52 kB gzip (within the 250 kB budget), Reasoning chunk 89.85 kB gzip loaded on demand.
- **Next task:** M2.7 — Python SDK core (config, sync/async decorator, spans, decisions, transport with batching/retries/spool, redaction, tests and packaging).
- **Decisions:** the Reasoning tab is route-lazy so the graph library never enters the initial bundle; the graph canvas is not aria-hidden (it contains focusable controls) and is complemented by a text alternative; the evidence panel is a labelled, focusable scroll region; the browser never claims to verify a proof cryptographically - it only checks the proof's root and size against the signed checkpoint and points to the offline CLI.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M2.5 eval harness

- **Done:** M2.5 — `veritas_api/eval/`: `dataset.py` (deterministic 312-case golden dataset, 6 domains x 52, ~10% abstention cases, injection cases carrying hostile text in span attributes, expected facts for groundedness, pure pack construction without a database), `injection_corpus.json` (52 labelled samples across 7 categories), `metrics.py` (citation validity/precision, groundedness, abstention accuracy, injection blocked, DESIGN gate thresholds, provider eligibility), `harness.py` (runs any provider chain over the dataset and produces a deterministic report), `scripts/eval_explanations.py` + `make eval` (template baseline plus optional providers, human or JSON report). Injection heuristics broadened to cover the full corpus.
- **Verified:** `make check` green — 450 tests, 1 skipped (live), 94.25% coverage; the eval report shows `template` passing every gate and eligible for `auto`, while `mock` fails groundedness/abstention and is excluded; dataset shape, corpus coverage (100% flagged), gate threshold edges, determinism, report serialization and the CLI are tested.
- **Next task:** M2.6 — web explainability (Reasoning tab with citation chips and evidence panel, verification states, abstention banner, regenerate/version selector, AI-generated provenance chip, Evidence Graph DAG, trace explorer waterfall + inspector).
- **Decisions:** the eval operates on pure evidence packs (the DB-backed pack builder has its own tests) so it is fast, deterministic and provider-agnostic; "groundedness" in template mode is measured as expected-fact recall, while judge-based groundedness arrives with live provider evaluation; a provider is only eligible for `auto` when every gate passes; injection "blocked" means flags were raised, no injected text reached a claim, and every step is cited.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M2.4 explanation pipeline

- **Done:** M2.4 — `explain/prompt.py` (prompt v1: analyst role, cite-only rules, untrusted evidence inside a random per-request nonce), `explain/schema.py` (output schema v1 + strict validator, no repair), `explain/injection.py` (heuristic categories recorded without dropping evidence), `explain/pipeline.py` (provider chain with recorded fallbacks, strict JSON parse, schema validation, structural verification that removes uncited/unknown-ID steps and computes citation coverage, optional entailment verification that drops non-supported steps, abstention when no steps survive or the model abstains, template fallback for every failure mode). The service now stores provider/model/prompt version/generation mode from the outcome; template summaries cite evidence IDs. `generate_with_fallback` returns the recorded attempt chain even on total failure.
- **Verified:** `make check` green — 442 tests, 1 skipped (live), 94.12% coverage; pipeline tests cover template mode, accepted cited output, removal of uncited/unknown refs with coverage, abstention when all steps are removed, model abstention, schema-invalid fallback, provider failure fallback with recorded chain, provider misconfiguration fallback, entailment contradiction/support, injection flags, validator edge cases and API-level mock-provider caching.
- **Next task:** M2.5 — eval harness (golden dataset, injection corpus, deterministic metrics + provider gate report, CI zero-key/mock suites).
- **Decisions:** flagged injection packs still run (flags are recorded, structural verification still removes unsupported claims); entailment is a separate provider call and its absence is disclosed as `llm_structural`, never presented as verified; steps stay when the verifier is unavailable (structural validity already holds) but the artifact is not labelled verified; citation coverage is computed from the pack, never self-reported; template fallback is always available and always recorded.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M2.3 provider adapters

- **Done:** M2.3 — `explain/providers/`: shared `HTTPProvider` plumbing (injected `httpx.AsyncClient` for tests, timeouts, status mapping, JSON parsing), `OpenAIProvider` (chat completions, `max_completion_tokens`, strict `json_schema` response format), `OpenAICompatibleProvider` (configurable base URL, `max_tokens`, no schema mode), `AnthropicProvider` (messages API, system prompt with schema instruction), `GoogleProvider` (generateContent with `responseSchema`), normalized usage, `pricing.py` estimate-only cost table, registry now constructs real adapters from `VERITAS_LLM_*` settings. Contract tests use `httpx.MockTransport` (no network, no keys) and an opt-in `@pytest.mark.live` smoke test.
- **Verified:** `make check` green — 425 tests, 1 skipped (live), 94.23% coverage; wire-format assertions for each adapter (URL, headers, body, schema handling), normalized usage, parsed strict JSON, error mapping for 429/5xx/4xx/timeout/malformed responses, cost estimates and the I7 neutral response shape.
- **Next task:** M2.4 — explanation pipeline (prompt v1 + schema v1, nonce-delimited untrusted evidence, injection heuristics, structural verification, optional entailment, abstention, caching/versioning, `explanation.generated`, fallback recording).
- **Decisions:** adapters receive an optional injected HTTP client so contract tests exercise the real adapter code against mock transports; model text is parsed strictly (no repair) and never executed; cost is a separate estimate because billing is authoritative (M5.2); provider-specific wire details stay inside each adapter.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M2.2 LLM provider abstraction

- **Done:** M2.2 — `veritas_api/explain/providers/`: provider-neutral `LLMProvider` protocol with `ProviderCapabilities`, `LLMMessage`/`LLMRequest`/`LLMResponse` (fixed field set, fallback chain recorded), `ProviderError` with retryability, `NoneProvider` (template only) and deterministic `MockProvider` (schema-shaped output, injectable failures), a registry/factory with `resolve_provider_chain` (`auto` → first provider with credentials, fallbacks deduplicated, always ends with `none`) and `generate_with_fallback`. `explain/tenant_llm.py`: per-tenant BYOK configuration encrypted with the tenant DEK (AAD binds org + provider), last-4 display, provider change clears the key. `explain/budget.py`: monthly non-template explanation budget. `0007_llm_settings.sql` (`tenant_llm_settings`, forced RLS) and role grants.
- **Verified:** `make check` green — 409 tests, 94.49% coverage; 15 provider tests (chain resolution for none/auto/explicit/fallbacks/dedupe, factory variants including honest "not implemented yet" for real adapters, shared none/mock contract, deterministic mock, template fallback, recorded failure chain, fixed neutral response shape for I7, adapter registration); 4 BYOK/budget tests (encrypted at rest with roundtrip, key cleared on provider change, tenant isolation, unknown provider rejected, budget counts only non-template artifacts).
- **Next task:** M2.3 — provider adapters (`openai`, `anthropic`, `google`, `openai_compatible`) with JSON-schema handling, normalized usage/cost, mock HTTP servers and contract tests, opt-in live smoke.
- **Decisions:** provider adapters are registered in one registry and selected by name; `auto` uses the first provider with credentials in a fixed order; the chain always ends with `none`, which means "use the deterministic template" rather than a failed call. BYOK keys are bound to a provider through AAD so they can never be reused after a provider change. The monthly budget counts only non-template explanation rows.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M2.1 evidence pack + template explainer

- **Done:** M2.1 — `db/migrations/0006_explanations.sql` (versioned explanation artifacts: pack hash, provider/model/prompt/schema versions, generation mode, output/verification JSON, artifact hash, current/superseded with one current per decision, RLS forced). `veritas_api/explain/`: `evidence.py` (deterministic pack from ledger projections: decision, agent, project, trace, spans, evidence index, trace ledger events, plus the decrypted redacted decision payload and an explicit payload-gap item; stable `ev_<12 hex>` IDs; pack hash = SHA-256(JCS(pack))), `template.py` (factual skeleton citing only pack IDs, caveats, missing-evidence notes, abstention; structural verification with citation coverage), `service.py` (cache by pack hash/provider/mode, supersede on regeneration, artifact hash, `explanation.generated` governance event, `explain.build` job), `schemas.py`/`routes.py` (`POST /v1/decisions/{id}/explain`, `GET /v1/decisions/{id}/explanations`, `GET /v1/explanations/{id}`). Also generalized inline-ledger events (`append_inline_event`) for access and governance streams, and fixed a real leak: ingest projections stored the raw summary/attributes/labels instead of their redacted forms.
- **Verified:** `make check` green — 390 tests, 94.42% coverage; zero-key template explanation with 100% citation coverage; deterministic pack hash and IDs; every cited ID resolves to a pack item; regeneration supersedes and is cached; abstention on a decision with no content; cross-tenant 404; read/write scope and role enforcement; `explain.build` worker path; governance event records the artifact hash but no prose; projections contain `[REDACTED:email]` and never the raw PII.
- **Next task:** M2.2 — LLM provider abstraction (protocol, capability registry, factory, config, `none` + `mock` adapters, fallback chain, budgets, BYOK schema).
- **Decisions:** the evidence pack includes decrypted redacted payload content (not raw plaintext) and marks gaps when a payload object is missing or its key was destroyed; the template is the complete explanation in zero-key mode and always cites pack IDs; explanations are immutable rows, regeneration creates a new current row and supersedes the old one; the governance event records hashes and metadata only; `POST /explain` runs inline while the `explain.build` job exists for auto-explain/regeneration (used by the LLM pipeline in M2.4).
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.13 web ledger flow (M1 complete)

- **Done:** M1.13 — `apps/web`: session library (login/logout, CSRF cookie reader, session query), root session guard (redirects to `/login?redirect=…` on 401), real login page, ledger/decision API clients with Zod schemas, decisions feed (`useInfiniteQuery` + `@tanstack/react-virtual`, URL-encoded risk/status/type filters, empty/loading/error states), decision detail with URL tabs Overview (facts, attributes, evidence, trace spans), Integrity (ledger event hashes, covering checkpoint, inclusion proof with a browser-side checkpoint match badge, trust anchors, copyable `veritas-verify` command) and Raw (envelope), integrity center (API status, streams with checkpoint lag, signed checkpoints, trust anchors), live overview status and recent decisions, app-shell session/workspace/sign-out, and Playwright + `@axe-core/playwright` E2E (`e2e/ledger.spec.ts`: API setup, UI login, decisions feed, decision integrity proof, axe on all three screens).
- **Verified:** Playwright E2E passes (`1 passed`, 9.4 s) against the real API + Postgres + Vite; axe reports zero violations on overview, decisions and decision detail; `npm run build` succeeds (163.89 kB gzip JS, 6.00 kB gzip CSS, under the 250 kB budget); `make check` green (381 Python tests, 94.72% coverage + web typecheck/build).
- **Next task:** M2.1 — evidence pack builder + deterministic template explainer (`explanations` table, explain/list/get endpoints, pack hash, citations).
- **Decisions:** route-level session guarding happens in the root `beforeLoad` with a path exception for `/login` (no pathless layout: it created duplicate route ids). The browser only checks that the proof root/tree size match the signed checkpoint; full cryptographic verification stays offline with `veritas-verify` (P0 design). Playwright E2E is local-only for now: wiring it into CI needs a Postgres service and a browser install, tracked with the M4.12 web-polish work.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.12 audit-of-auditors

- **Done:** M1.12 — `GET /v1/audit-log` (access/governance events with stream/type filters, keyset pagination, and an `audit_log.viewed` access event for every view); `AuditLogDep` (Owner/Admin/Auditor sessions or admin-scoped keys); `access.logged` events now accompany registration, login, logout, API-key creation/revocation, export creation/download and audit-log views, all within the same transaction as the action; shared `default_project_id` helper. Tests: privileged-route registry checked against the OpenAPI schema, behavioural coverage of every privileged action, access-stream chain verification, role/scope guards, filtering and pagination.
- **Verified:** `make check` green — 381 tests, 94.72% coverage; access stream verifies with `verify_event_chain`; read-scoped key gets 403 on the audit log while admin-scoped works; OpenAPI snapshot regenerated.
- **Next task:** M1.13 — web ledger flow (login + session handling, decisions feed, decision detail with integrity tab, basic trace view, ledger status strip).
- **Decisions:** failed logins are rate limited and logged with request IDs but are not written to the tenant ledger (there is no tenant context for an unknown account, and it would let an attacker flood a tenant's evidence stream); member-management and payload-reveal access events will be added when those routes exist (M3/M4), and the privileged-route registry test makes their absence visible. Every privileged route currently in the app emits an access event.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.11 tamper + fault suite

- **Done:** M1.11 — `scripts/tamper_sim.py` + `make tamper`: builds a valid bundle, applies eight tamper scenarios (event edit, reorder, truncation, checkpoint forgery, key substitution, payload swap, missing payload without tombstone, manifest digest) and exits non-zero if the verifier misses any; `--json` output. `apps/api/tests/test_tamper_suite.py`: app role cannot UPDATE/DELETE ledger rows, and an owner who disables the trigger and edits an event is still caught because the export builder self-verifies (export ends `failed`, never ready). `apps/api/tests/test_fault_injection.py`: object-store failure mid-batch returns 503 and leaves no ledger/key/receipt rows, retry with the same idempotency key yields exactly four unique events; a simulated DB connection loss mid-batch returns 500 with a full rollback and a clean retry; a crashed worker's lease is reclaimed and the handler runs exactly once; NOTIFY carries the documented `project:global_seq` payload and losing it changes nothing because clients replay from the cursor.
- **Verified:** `make check` green — 377 tests, 94.76% coverage; `make tamper` reports 8/8 scenarios detected; fault tests assert zero acknowledged loss and no duplicates after retries.
- **Next task:** M1.12 — audit-of-auditors (`access.logged` events for auth, key ops, member changes, exports, reveal; `GET /v1/audit-log`; privileged-route test).
- **Decisions:** the tamper script covers bundle-level attacks offline; database-level attacks and fault injection live in pytest because they need the test database and the app role. Detection for owner-level edits is proved end-to-end through the export self-verification path rather than a separate ad-hoc checker.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.10 export bundle v1

- **Done:** M1.10 — `db/migrations/0005_exports.sql`: `evidence_exports` (org/project, kind, params, status `queued|building|ready|failed|expired`, object ref, manifest hash, error, requester, timestamps, expiry) with forced RLS and status/artifact consistency checks. `veritas_api/export/`: request/response schemas, service (scope validation and count, sync build below `VERITAS_EXPORT_SYNC_MAX_EVENTS` or `export.build` job above it, per-stream checkpoint coverage, contiguous ranges, evidence bundles as full prefixes to a checkpoint and proof bundles as selected events with RFC 9162 inclusion proofs, keys.json, optional redacted plaintext payloads via tenant/event keys, manifest with per-file digests, mandatory self-verification with the offline verifier before `ready`, write-once zip in object storage, manifest hash recorded, idempotent rebuild, failure recorded and never marked ready) and routes (`POST/GET /v1/exports`, detail, download). Downloads append an `access.logged` event to the `access` stream (`ledger/access.py`). `export.build` registered in the worker handlers; tenant DEK helper moved to `ledger/keys.py`.
- **Verified:** `make check` green — 367 tests, 94.62% coverage; downloaded proof and evidence bundles verify with `veritas-verify`; payloads in evidence bundles are redacted plaintext (`decrypted_payloads: true`); download leaves one valid `access.logged` envelope chained in the access stream; a large export runs through the worker from `queued` to `ready`; a build with a missing payload object ends `failed` with no manifest hash and download returns 409; scope validation 422; cross-tenant 404; ingest-only key 403; expired export 409; export list pagination.
- **Next task:** M1.11 — tamper + fault suite (`scripts/tamper_sim.py` + tests: SQL update/delete as app role, trigger drop + edit as owner, object swap, checkpoint forgery, key substitution, truncation, reorder, missing tombstone; fault injection: DB rollback, object-store 503, worker kill, NOTIFY loss).
- **Decisions:** proof bundles export selected event ranges with per-event inclusion proofs; evidence bundles export complete stream prefixes up to the covering checkpoint so the offline verifier's full-mode root check passes. The export self-verifies with pinned org fingerprints before being stored; a failed build records the error but is never `ready`. Expiry is enforced on download (410 is planned for M3.9; 409 now). Decrypted (unredacted) exports remain for the data-lifecycle milestone because they need password-wrapped bundles.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.9 veritas-verify CLI + library

- **Done:** M1.9 — `veritas_verify/verify.py`: end-to-end offline bundle verification per DESIGN §5.7 (manifest schema + every listed file digest; required core files; trust-anchor pinning of manifest-required fingerprints with self-consistency-only mode unless `allow_unpinned`; per-event hash checks plus full-mode chain/seq/range continuity; per-stream checkpoint chain verification with signatures, trust, key validity windows and links; full-mode Merkle root vs stream prefix; proof-mode RFC 9162 inclusion proofs; anchor receipts bound to checkpoints with an explicit P1 unverified warning; ciphertext/plaintext payload hash checks and tombstone-covered missing payloads; safe zip extraction with traversal and size limits). `veritas_verify/cli.py` (`veritas-verify`, human + `--json` output, `--trust`, `--trust-file`, `--allow-unpinned`, `--require-anchors`, exit codes 0/1/2). Exports updated in `__init__.py`.
- **Verified:** `make check` green — 357 tests, 94.81% total coverage; the whole `veritas_verify` package is at 100% (no files listed in the coverage report); `test_verify.py` builds golden bundles and covers valid full/proof/zip bundles, unpinned and wrong-trust cases, manifest digest mismatch, tampered/reordered/truncated events, payload swap, forged checkpoint signature, key substitution, broken checkpoint chain, tombstone handling, tampered proofs, zip traversal/size guards, malformed manifests/keys/events/checkpoints/proofs/anchors, payload edge cases and CLI exit codes/output.
- **Next task:** M1.10 — export bundle v1 (proof/evidence export, `POST/GET /v1/exports`, download, manifest hash, `export.completed` event, ledgered download).
- **Decisions:** full-mode verification requires the stream from genesis (or warns that the first link is unanchored); proof bundles are anchored per event through signed checkpoints; payload hashes are only required when the bundle carries payloads (otherwise a warning), and a missing payload needs a later tombstone in the same stream; anchor receipts are structurally bound but not cryptographically verified yet (P1), and `--require-anchors` fails honestly instead of pretending. Zip bundles are extracted only after member-path and total-size validation.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.8 ledger + decision query API

- **Done:** M1.8 — `veritas_api/pagination.py` (opaque base64url keyset cursors); `veritas_api/ledger/queries.py` + `routes.py` (`GET /v1/ledger/events` with stream/type/project filters, event detail, streams aggregate, checkpoints, trust-anchor keys, and `GET /v1/ledger/proof` for inclusion or consistency proofs, each self-verified before returning); `veritas_api/decisions/` (list with filters + keyset pagination, detail with evidence and hashed subject ref, trace with spans and ledger events); `require_read` and `scoped_project_id` dependencies. ADR 0017 + DESIGN §5.5 update: checkpoint Merkle roots are cumulative prefix tree heads (`1..to_seq`) so RFC 9162 consistency proofs are valid; `from_seq`/`event_count` stay range metadata.
- **Verified:** `make check` green — 296 tests, 94.03% coverage; proof tests verify inclusion and consistency paths with the verifier library; pagination walks all pages while new events are inserted with no duplicates or gaps; cross-tenant event/decision reads return 404; API keys without the read scope get 403; project-bound keys are scoped (conflicting filter 422); bad cursors 422.
- **Next task:** M1.9 — `veritas-verify` CLI + library (full + proof bundle modes, trust-anchor pinning, payload hash checks, tombstone handling, anchors hook, human + JSON output, exit codes; golden valid/invalid bundles).
- **Decisions:** ADR 0017 resolves the DESIGN conflict between range-only Merkle trees and promised consistency proofs in favour of cumulative tree heads (standard transparency-log semantics). Full-mode bundle verification must rebuild the prefix tree; the frontier optimization is deferred to measured scale. Proof bundles remain verified against signed checkpoints and pinned keys.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.7 jobs, worker and checkpoints

- **Done:** M1.7 — `db/migrations/0004_jobs.sql` (`jobs` queue with statuses/attempts/lease fields and claim indexes; `vl_checkpoint_candidates` SECURITY DEFINER discovery with the 60 s/1,000-event policy); `veritas_api/jobs/queue.py` (`enqueue`, `enqueue_if_absent`, `claim` with `FOR UPDATE SKIP LOCKED` + expired-lease reclaim, `heartbeat`, `complete`, `fail` with exponential backoff and dead-lettering); `jobs/worker.py` (claim → handler → complete/fail, stop-aware loop, `vl-worker` entry point); `jobs/scheduler.py` (single leader via session advisory lock, periodic deduplicated enqueue); `jobs/handlers.py` (`checkpoint.scan`); `veritas_api/ledger/checkpoints.py` (per-stream advisory lock, Merkle root over event hashes, Ed25519 checkpoint signed with the org key registered in `signing_keys`, checkpoint chain via `prev_checkpoint_hash`, write-once object storage, idempotent per `to_seq`); checkpoint lag/age gauges and job counters; `vl-api`/`vl-worker` scripts; README quickstart includes `make db-roles`.
- **Verified:** `make check` green — 284 tests, 94.07% coverage; 13 job tests (claim/complete, SKIP LOCKED across workers, expired lease reclaim, backoff → dead letter, heartbeat/wrong worker, enqueue-if-absent, worker success/failure/unknown handler/stop, leader election, periodic dedupe, parameterized kind) and 4 checkpoint tests (signature verifies with the registered public key, Merkle root matches ledger hashes, row + object stored, idempotent rerun, second checkpoint chains from the first and the chain verifies, lag gauge recomputed to 0, candidate interval/event-threshold policy).
- **Next task:** M1.8 — ledger + decision query API (streams, events, event detail, checkpoints, keys/trust anchors, inclusion + consistency proofs, decisions list/detail/trace; keyset pagination + filters).
- **Decisions:** workers claim jobs on a plain connection and handlers open tenant-scoped connections themselves; the checkpoint stream lock is the same advisory key as ingest so a checkpoint never races a write; the checkpoint object is write-once and keyed by `sha256(stream_id)`; checkpoint signing keys are per-org files in `.data/keys/orgs/<org>/` registered in `signing_keys` with the DB id as the verifier key id; the scheduler holds a session advisory lock (released on connection close) and deduplicates periodic jobs with `enqueue_if_absent` rather than a schema change.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.6 ingest service + `POST /v1/ingest`

- **Done:** M1.6 — `veritas_api/ingest/`: strict Pydantic batch schema (agent, environment, trace, spans, decisions with evidence; duplicate ID and spans-without-trace checks), `POST /v1/ingest` requiring `ingest` scope (or Owner/Admin/Developer session) and an `Idempotency-Key`; service performs per-event server-side redaction, JCS canonicalization, AES-256-GCM encryption with AAD bound to `(event_id, org, stream, seq)`, write-once object storage before commit, advisory-locked per-stream hash chaining, ledger + projection inserts (agents/traces/spans/decisions/decision_evidence), idempotency receipt with canonical request hash (409 `idempotency_key_reused` on body mismatch), transactional `NOTIFY`, and tenant DEK creation under an advisory lock; `veritas_api/ids.py` prefixed ULIDs; shared async DB helpers; `BodySizeLimitMiddleware` (Content-Length + chunked bodies). Also fixed two super-linear redaction regexes (email local part, IPv6 candidate) found by the large-payload test, with a 200 KiB timing regression test.
- **Verified:** `make check` green — 267 tests, 95.61% coverage; ingest integration tests run as `veritas_app` with forced RLS: 4 chained envelopes verify with `verify_event_chain`, the payload decrypts end-to-end from object store → tenant DEK → event key → AES-GCM → zstd, PII is redacted, replay returns identical receipts with `Idempotent-Replayed`, wrong-body replay 409, failed batch is atomic and retryable with the same key, 6 concurrent same-stream requests yield contiguous seq 1..24 with unique IDs, scope/auth/422/limit/cross-tenant idempotency cases, chunked-body 413.
- **Next task:** M1.7 — jobs + worker + checkpoints (jobs table with leases, `FOR UPDATE SKIP LOCKED`, scheduler leader, checkpoint every 60 s or 1,000 events with Merkle root + signature + chain + object storage).
- **Decisions:** one transaction per ingest request (object writes inside it) keeps the chain, projections and receipt atomic; orphan objects are safe because existing objects are reused only after hash verification. Idempotency is serialized with a transaction-scoped advisory lock on `(org, key)`. `NOTIFY` is issued inside the transaction (Postgres delivers it on commit only). Ingest payload AAD uses NUL-separated fields. `subject_ref` is stored only as HMAC-SHA256 with the server pepper. Ingest rate limiting is deferred to M4.6, which owns per-key/IP/org limits.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.5 redaction engine v2

- **Done:** M1.5 — `packages/sdk-python/veritaslayer/redaction.py` (shared by the SDK locally and the API server-side): recursive walk over structured values (never parses serialized JSON), sensitive credential keys redacted regardless of value type, recognizers for email, E.164/NANP phone, IPv4, validated IPv6, Luhn cards, mod-97 IBANs, context-guarded SSN, JWT, PEM private keys, common API-key prefixes (OpenAI, GitHub, AWS, Slack, Google, GitLab, npm, PyPI, HuggingFace), Bearer/Basic credentials and custom regex rules; modes `redact`/`mask`/`hash` (HMAC-SHA256 with tenant pepper)/`allow`; presets `strict`/`balanced`/`off`; field-path allowlists; depth limit; findings counts without values. Labelled corpus `packages/sdk-python/tests/corpus/pii_corpus.json` and `test_redaction.py` (zero-leak gate over the corpus plus mode/preset/config/depth tests).
- **Verified:** `make check` green — 239 tests, 97.09% coverage; PII corpus zero leaks (including `"api_key": "sk-…"`, nested objects, arrays, headers, JWTs, PEM keys, IBAN, SSN, IPv4/IPv6); invalid Luhn number is not redacted.
- **Next task:** M1.6 — ingest service + `POST /v1/ingest` (validation/limits, server redaction, encryption, object write, advisory-locked chain transaction, projections, idempotency receipts, NOTIFY).
- **Decisions:** the redaction engine lives in the SDK package because DESIGN specifies it runs client-side first and again server-side; the API depends on the SDK and will reuse the same code in M1.6. Sensitive-key matching normalizes names and matches suffixes of at least five characters (catches `X-Api-Key`, `hashed_password`) while leaving `token_count`/`prompt_tokens` alone. Allow-listed paths exempt their whole subtree. Overlapping recognizer matches resolve longest-first so an IPv4-mapped IPv6 address is one match.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.4 identity + auth API

- **Done:** M1.4 — `veritas_api/db.py` (async tenant-scoped connections, optional `SET ROLE`, `app.org_id`); `veritas_api/identity/`: `passwords.py` (Argon2id + dummy verify for missing accounts), `tokens.py` (opaque session/CSRF tokens, `vl_live_<prefix>_<secret>` API keys, peppered SHA-256 hashes), `schemas.py` (strict request/response models), `service.py` (register with org/owner membership/default project + environment/session; login with org selection; session resolution with idle/absolute expiry and revocation; API-key resolution; login rate limiting; scoped key CRUD), `dependencies.py` (principal resolution for cookie or bearer, CSRF enforcement for cookie mutations, scope/role checks), `routes.py` (`POST /v1/auth/register|login|logout`, `GET /v1/auth/me`, `GET/POST /v1/api-keys`, `DELETE /v1/api-keys/{id}`). `db/migrations/0003_auth.sql` (rate_limits + narrow SECURITY DEFINER lookups); `scripts/db_roles.sql` grants and migrator BYPASSRLS for those lookups; `VERITAS_DB_ROLE` setting; OpenAPI snapshot (`docs/openapi.json`, `scripts/openapi.py`, `make openapi`, CI drift check).
- **Verified:** `make check` green — 184 tests, 97.5% coverage; auth tests run against the migrated test DB with `SET ROLE veritas_app` (real RLS): register bootstrap, duplicate email 409, input validation, login/logout/replay of revoked session, generic login failures, CSRF missing/wrong/bad-origin, key lifecycle + scopes (admin/read/ingest), cross-tenant 404, unknown scope, project validation, expiry validation, session/API-key expiry, disabled user, multi-org login selection, invalid DB role name, no secrets in logs, login 429 + Retry-After.
- **Next task:** M1.5 — redaction engine v2 (shared structured-JSON recursion, sensitive-key rules, value recognizers, modes, custom rules; labelled PII corpus with zero leaks).
- **Decisions:** authentication lookups before a tenant context use narrow SECURITY DEFINER functions owned by the schema-owner role (BYPASSRLS only there; `veritas_app` never bypasses RLS). CSRF is double-submit: a JS-readable `vl_csrf` cookie plus `X-VL-CSRF` header, hash-bound to the session, with Origin allowlist when present. Sessions are multi-device; login issues a new token but does not revoke other sessions. API keys are soft-revoked (`revoked_at`) to preserve audit attribution. An expired session is revoked and committed before returning 401. Routes open at most two short-lived connections per request (auth resolution + work) until pooling lands.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.3 ObjectStore LocalFS

- **Done:** M1.3 — `veritas_api/storage/object_store.py`: `ObjectStore` protocol; `LocalFSStore` rooted at `.data/objects` with write-once `O_CREAT|O_EXCL` writes, file and parent-directory `fsync`, final `0444` mode, owner-only directories, strict key validation (no empty/absolute/dot segments, NUL, or symlink escapes), `get`/`exists`, `read_verified(expected_sha256)` and `put_or_verify` (retry path after a failed DB transaction; identical orphan reused, mismatch is a hard failure). `S3ObjectStore` is an honest stub raising `NotImplementedError` until M4.9. Ruff `known-first-party` configured so workspace packages sort as first-party.
- **Verified:** `make check` green — 166 tests, 97.84% coverage; `test_object_store.py` covers overwrite refusal with unchanged content, orphan retry, hash mismatch, invalid/traversal keys, symlink escape, `0444` mode, S3 stub, missing objects.
- **Next task:** M1.4 — identity + auth API (register/login/logout/me, Argon2id, opaque session cookie + CSRF, org/project bootstrap, API key CRUD, login rate limiting).
- **Decisions:** write-once conflicts are an exception rather than silent overwrite, and the ingest retry path must explicitly verify content (`put_or_verify`) per DESIGN §5.4; no S3 dependency is added to the workspace until the production adapter.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.2 crypto module

- **Done:** M1.2 — `veritas_api/crypto/`: `keys.py` (`load_or_create_secret_file` atomic `0600` creation + permission/size enforcement, `generate_data_key`, `wrap_event_key`/`unwrap_event_key` via AES-256 key wrap, `LocalKeyProvider` master-KEK file with tenant-DEK wrapping bound to `org_id`), `payload.py` (AES-256-GCM with random 96-bit nonce, NUL-separated `event_id/org_id/stream_id/seq` AAD, bounded zstd compress/decompress against decompression bombs), `signing.py` (Ed25519 checkpoint signer from a `0600` seed file, delegating to `veritas_verify` so fingerprints match the offline verifier). Production refuses local keys unless explicitly opted in (defence in depth on top of settings validation). Added `py.typed` to `veritas_verify` and `veritaslayer`. Fixed a request-ID regex bug: `$` accepted a trailing newline; now `\Z` with regression tests.
- **Verified:** `make check` green — 150 tests, 98.05% coverage; crypto module 100% covered by `test_crypto.py` (wrap/unwrap, wrong org/KEK, destroyed key → unwrap fails and payload unreadable, AAD tamper for event/org/stream/seq, random nonces, compression limits, signer persistence + verifier interop, production guards, file permissions).
- **Next task:** M1.3 — `ObjectStore` LocalFS (write-once `O_EXCL`, fsync, `0444`, content path, read/verify hash, exists; S3 protocol stub).
- **Decisions:** AAD fields are NUL-separated because bare concatenation is ambiguous; AES key wrap is used at both wrapping levels (RFC 3394, deterministic, integrity-checked); the master KEK is a raw 32-byte file; local signer reuses the verifier's Ed25519 class instead of duplicating crypto; files with group/other permissions are rejected rather than silently fixed.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M1.1 ledger schema + roles

- **Done:** M1.1 — `db/migrations/0002_ledger.sql`: `ledger_events` (identity `global_seq`, per-stream `(org_id, stream_id, seq)` PK, unique `(org_id, event_id)`, 32-byte hash checks), `ledger_idempotency`, `ledger_checkpoints` (range/count consistency, unique checkpoint hash), `ledger_anchors`, `signing_keys`, `encryption_keys` (event 1:1 via `ledger_events.key_id`), and rebuildable projections `agents`, `traces`, `spans`, `decisions`, `decision_evidence`; RLS enabled + forced with `app.org_id` policies on all 18 tenant tables; `BEFORE UPDATE/DELETE/TRUNCATE` triggers on append-only tables; shredder-only guard trigger on `encryption_keys` (destroy once, no delete). `scripts/db_roles.sql`: idempotent `veritas_app` (NOLOGIN/NOBYPASSRLS) and `veritas_migrator` roles, membership for the operator, and least-privilege grants (append-only ledger INSERT/SELECT; column-scoped key destruction; projection DML). `make db-roles`; conftest applies the real roles script to `veritas_test` so tests run as the runtime role. Tests: `apps/api/tests/test_ledger_db.py` (role attributes, no UPDATE/DELETE/TRUNCATE as app role, triggers block the owner, RLS cross-org read/write, key-destroy-only, migration rerun no-op, checkpoint constraint).
- **Verified:** `make check` green — 125 tests, 97.76% coverage; migrations applied on dev and test DB; re-running `db/migrate.py` is a no-op; app role is non-superuser without BYPASSRLS; cross-org reads/writes rejected.
- **Next task:** M1.2 — crypto module (`KeyProvider` local master key, tenant DEK wrapping, per-event key wrap/unwrap/destroy/rotation, AES-256-GCM + AAD, zstd, production guardrails).
- **Decisions:** migrations stay owned by the connected role locally; `veritas_migrator` is the deployment schema-owner role and `veritas_app` the runtime role (local dev tests switch into it with `SET LOCAL ROLE`). `encryption_keys` is the only mutable ledger-family table and only for crypto-shredding, enforced by trigger. `ledger_events` is not partitioned yet: DESIGN’s PK omits `occurred_at`, so partitioning needs an ADR before scale work (noted in the migration).
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.9 legacy v1 removed + README v2 (M0 complete)

- **Done:** M0.9 — removed legacy v1 code (`backend/`, `frontend/`, `sdk/`, `tests/`, `docker-compose.yml`) and legacy v1 screenshots; rewrote `README.md` for v2 (honest status table, what the ledger proves/does not prove, quickstart, repository layout, documentation/security links, working protocol, Apache-2.0 note); removed legacy excludes from `pyproject.toml` (ruff now lints workspace tests; fixed import ordering and one unused variable in verifier tests) and legacy `.gitignore` entries; updated `AGENTS.md` and `DATA_MAP.md` to reflect removal. M0 exit gate verified.
- **Verified:** GitHub Actions run [50794472542](https://github.com/crastatelvin/VeritasLayer/actions/runs/50794472542) on `ffb8797` — all four jobs `success` (Backend, Web, Secret scan, Docs link check); `make bootstrap && make db && make migrate && make check` green (118 Python tests, 97.76% coverage + web typecheck/build, JS 140.87 kB gzip / CSS 5.62 kB gzip); docs link check 87 links in 11 files; gitleaks no leaks; no references/imports of deleted code. Tagged `milestone-M0`.
- **Next task:** M1.1 — ledger schema + roles (`db/migrations/0002_ledger.sql`: `ledger_events`, `ledger_idempotency`, `encryption_keys`, `ledger_checkpoints`, `ledger_anchors`, `signing_keys`, `agents`, `traces`, `spans`, `decisions`, `decision_evidence`; append-only triggers; separate app/migration roles + grants; `scripts/db_roles.sql`). Verify: app role UPDATE/DELETE on ledger fails; RLS cross-org read/write blocked; migrations idempotent.
- **Decisions:** M0.9 also removed the stale legacy v1 screenshots so the repo ships no misleading UI images; current screenshots will be generated from the seeded app at M5.8. Legacy v1 remains accessible only in git history.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.8 threat model + data map

- **Done:** M0.8 — `docs/security/THREAT_MODEL.md` (scope, what the ledger proves/does not prove, assets, actors and trust boundaries, assumptions, STRIDE tables S/T/R/I/D/E plus supply chain reviewed line-by-line against DESIGN §11.1 with controls, verification and honest M0 status, ledger-specific abuse cases, preliminary OWASP LLM Top 10 (2025) mapping, application security baseline, M0.8 control inventory, residual risks, invariant → test verification map, review record) and `docs/security/DATA_MAP.md` (controller/processor roles, classification, data subjects, inventory across identity/governance/ledger/payloads/explainability/keys/telemetry/browser/backups/test data with storage, protection, retention, access, data flows, storage map, encryption/key hierarchy, access control, retention/legal hold/DSAR/crypto-shredding, sub-processors/LLM/residency, synthetic test data, open items). Linked from `docs/DESIGN.md` §5.9, §11.1, §11.2 and §11.5.
- **Verified:** STRIDE + supply-chain table reviewed against DESIGN §11.1 controls and §5.10 abuse cases; every control mapped to verification and milestone; docs link check 88 links in 11 files; `make check` green (118 tests, 97.76% coverage + web build); gitleaks no leaks.
- **Next task:** M0.9 — remove legacy v1 (`backend/`, `frontend/`, `sdk/`, `tests/`, old `docker-compose.yml`), rewrite README for v2 (legacy note, quickstart, docs links), then tag `milestone-M0`.
- **Decisions:** docs describe the design target while stating M0 implementation status honestly (only foundations exist; most application controls are planned M1–M4); retention windows for logs/metrics/backups and legal artifacts recorded as open items before GA; no public security/privacy contact claimed until `security.txt`/policy drafts land in M4.10/M4.11.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.6 CI workflow

- **Done:** M0.6 — `.github/workflows/ci.yml`: `Backend (Python 3.14)` with `pgvector/pgvector:pg18` service on `127.0.0.1:55432`, uv 0.14 + Python 3.14, ruff check/format, mypy strict, pytest with coverage, pip-audit; `Web (Node 26)` with `npm ci`, typecheck, build, `npm audit --audit-level=high`; `Secret scan (gitleaks)` full history using `.gitleaks.toml` (allowlists only the design-doc `Idempotency-Key` example); `Docs link check` via `scripts/check_docs_links.py` (relative links + GitHub heading anchors, unit tested); all actions pinned by commit SHA; required checks documented in `docs/CONVENTIONS.md` §7.1. Also fixed `.gitignore`: Python `lib/` rule was hiding `apps/web/src/lib/` (now root-anchored `/lib/`, `/lib64/`), tracked the four missing web lib files, and added `scripts/dev.sh` + `make dev` wiring from M0.5.
- **Verified:** GitHub Actions run [50793064214](https://github.com/crastatelvin/VeritasLayer/actions/runs/50793064214) on `67d625d` — all four jobs `success` (Backend, Web, Secret scan, Docs link check); local `make check` green (118 Python tests, 97.76% coverage + web build); `actionlint` clean; local gitleaks scan no leaks; docs link check 71 links in 9 files. The first CI run (`89a75d2`) caught the missing `src/lib` files in the Web job; fixed in `67d625d`.
- **Next task:** M0.8 — threat model + data map (`docs/security/THREAT_MODEL.md`, `docs/security/DATA_MAP.md` derived from DESIGN §5.9/§11).
- **Decisions:** CI backend runs on Python 3.14 with uv 0.14.0 and Node 26 matching local toolchains; web dependency audit fails only on high/critical; docs link check does not fetch external URLs so CI has no third-party network dependency; workflow uses `push` to `master`, PRs and manual dispatch with concurrency cancel-in-progress.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.5 web skeleton

- **Done:** M0.5 — `apps/web` Vite 8 + React 19 + TypeScript strict (incl. `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`) + Tailwind v4 "The Ledger" token layer (`src/styles/tokens.css`: paper/graphite light/dark, Verdict Blue, verified/warning/blocked/inferred semantics, Inter/IBM Plex Mono/Newsreader stacks, radii/elevation/motion); TanStack Router code-based routes (`/`, `/login`, `/design/tokens`, 404) + TanStack Query client; app shell with sidebar/topbar, honest "not connected" states, theme toggle persisted in `localStorage`; design-system primitives (Button, Badge, ProvenanceChip, HashCopy, Input, Kbd, EmptyState, PageHeader); typed fetch wrapper with RFC 9457 parsing + Zod; `scripts/dev.sh` + `make dev` run API and web together.
- **Verified:** `npm run typecheck` clean; `npm run build` succeeds — initial JS 140.87 kB gzip, CSS 5.62 kB gzip (budget 250 kB); `make check` green (113 Python tests, 97.76% coverage + web typecheck/build); headless Chromium render check of `/`, `/login`, `/design/tokens`, unknown route, light/dark toggle and client navigation with no console errors.
- **Next task:** M0.6 — GitHub Actions CI (Postgres 18 service, uv/ruff/mypy/pytest, web typecheck/build, gitleaks, pip-audit/npm audit, docs link check).
- **Decisions:** the M0.5 skeleton shows only honest empty/not-connected states — no placeholder metrics or fake data; heavy web deps (`@xyflow/react`, uPlot, TanStack Table/Virtual, Radix primitives) are deferred until the features that use them (M1.13+); initial bundle stays under budget without code splitting.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.7 verifier core

- **Done:** M0.7 — `packages/verifier/veritas_verify/`: `canonical.py` (RFC 8785 JCS wrapper, `sha256:*` hash formatting/parsing), `events.py` (`vl:event:v1` hash formula, chain/seq verification), `merkle.py` (RFC 6962/9162 leaf/node hashing, tree, inclusion + consistency proof generation/verification), `checkpoints.py` (`vl:checkpoint:v1` hash, Ed25519 + ECDSA P-256 signers, fingerprint/trust-anchor pinning, key validity windows, checkpoint chain verification), `bundle.py` (bundle schema v1 manifest/keys Pydantic models + manifest file digest verification); pytest switched to `--import-mode=importlib` to avoid duplicate `tests` package names across workspace members.
- **Verified:** `pytest packages/verifier/tests` — 79 passed; verifier branch coverage 100%; `make check` green — 113 tests total, total coverage 97.76%, ruff/format/mypy clean.
- **Next task:** M0.5 — web skeleton in `apps/web` (Vite 8 + React 19 + TS strict + Tailwind v4 "The Ledger" tokens light/dark, TanStack Router/Query, app shell, login placeholder, 404, token sheet route).
- **Decisions:** checkpoint signatures sign the raw 32-byte `checkpoint_hash`; Ed25519 public keys are raw 32 bytes, ECDSA P-256 keys are X9.62 uncompressed points, signatures are lowercase hex; key fingerprint is `sha256(pubkey_bytes)` as `sha256:<hex>`; full bundle CLI verification remains M1.9.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.4 test harness

- **Done:** M0.4 — `apps/api/tests/conftest.py` (session-scoped `migrated_test_db` recreating `public` and applying migrations on `VERITAS_TEST_DATABASE_URL` default `postgresql://127.0.0.1:55432/veritas_test`, rollback-per-test `db_conn`, Hypothesis `dev`/`ci` profiles), DB integration tests (schema, forced RLS catalog check, join insert, unique constraint), Hypothesis property tests (migration splitter, request-ID regex), coverage config (`branch=true`, `fail_under=85`) and `make coverage`; `make check` now runs coverage.
- **Verified:** `make check` green — 34 tests, total coverage 94% (API 94%, errors 97%, log 98%, main 96%, middleware 90%, health 76%).
- **Next task:** M0.7 — verifier core in `packages/verifier` (test-first): RFC 8785 JCS vectors, event hash, RFC 6962/9162 Merkle tree + inclusion/consistency proofs, checkpoint verify, bundle schema v1, Hypothesis mutation tests.
- **Decisions:** tests fail (not skip) when the test DB is unreachable, with a message to run `make db`; CI (M0.6) provides PostgreSQL 18 as a service.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.3 API skeleton

- **Done:** M0.3 — `veritas_api` app factory + `settings.py` (all `VERITAS_*` fields, production validation refusing insecure defaults), `log.py` (JSON formatter + request-ID contextvar + scrub), `errors.py` (VeritasError hierarchy + RFC 9457 `problem+json` handlers), `middleware.py` (pure-ASGI RequestContext with request ID/access log/metrics and SecurityHeaders), `metrics.py` (Prometheus registry), `routes/health.py` (`/healthz`, `/readyz` with DB+migrations probe, `/metrics`, `/v1/version`), CORS from config.
- **Verified:** `make check` green (27 tests: health/readyz/version/metrics, CORS, security headers, request-ID propagation, problem+json for 404/405/409/422/429/500, production settings validation, JSON logging); uvicorn smoke on `:8000` returned 200 healthz, readyz `{"status":"ready","checks":{"database":"ok","migrations":"ok"}}` against local Postgres.
- **Next task:** M0.4 — test harness (Postgres fixture on `veritas_test`, Hypothesis profile, coverage config, `make test/lint/check` refinements).
- **Decisions:** unhandled exceptions are caught by `RequestContextMiddleware` (outside FastAPI's ExceptionMiddleware but inside SecurityHeaders) so 500 responses still carry `request_id` and security headers; middleware order is SecurityHeaders → RequestContext → CORS → router. `/metrics` is open in dev; access protection lands in M4.7.
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.2 local Postgres + migration runner

- **Done:** M0.2 — `scripts/pg.sh` (init/start/stop/status/reset-test/reset-dev/psql on `127.0.0.1:55432`, trust auth for local dev), `db/migrate.py` (idempotent, checksummed `schema_migrations`, `$$`/comment/string-aware statement splitter), `db/migrations/0001_identity.sql` (orgs, users, org_memberships, projects, environments, project_members, sessions, api_keys; RLS enabled + forced with `app.org_id` policies), splitter tests.
- **Verified:** `make db` initializes and starts cluster; `make migrate` applies `0001_identity`; second run reports up to date; `make db-test` recreates `veritas_test` and migrating it succeeds; RLS catalog check shows `relrowsecurity=t, relforcerowsecurity=t` on all 7 tenant tables; `make check` green (5 tests).
- **Next task:** M0.3 — API skeleton (typed settings, JSON logging, RFC 9457 problem+json, health/ready/metrics/version endpoints, CORS, security headers).
- **Decisions:** local cluster uses trust auth on 127.0.0.1 for dev; non-superuser app role + grants arrive in M1.1 (`scripts/db_roles.sql`).
- **Working tree:** clean on `master` after commit.

### 2026-12-21 — M0.1 monorepo workspace

- **Done:** M0.1 — root `pyproject.toml` uv workspace (`apps/api`, `packages/verifier`, `packages/sdk-python`), package skeletons, `uv.lock`, `Makefile`, `.env.example`, updated `.gitignore`, smoke test.
- **Verified:** `make check` green (ruff, ruff format, mypy strict, pytest 1 passed); imports of all three packages return `2.0.0`; `make help` lists targets. Note: `uv sync --all-packages` is required (Makefile `sync` does this).
- **Next task:** M0.2 — local Postgres helper (`scripts/pg.sh`), migration runner (`db/migrate.py`), `0001_identity.sql`, `make db/migrate/db-test`.
- **Decisions:** none new.

### 2026-12-21 — Baseline docs committed and pushed (`94bc90d`)

- **Done:** committed and pushed D0.1–D0.8 on `master` (`94bc90d`): `docs/DESIGN.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/TRACKER.md`, `docs/CONVENTIONS.md`, `docs/HANDOFF.md`, `docs/adr/README.md`, `AGENTS.md`, `LICENSE`, README v2 banner and license correction.
- **Verified:** `git push -u origin master` succeeded (`1596d6a..94bc90d`); relative-link check, fenced-code balance and Markdown table checks passed locally; no code/tests exist yet.
- **Next task:** M0.1 — monorepo workspace. First action: create root `pyproject.toml` (uv workspace with `apps/api`, `packages/verifier`, `packages/sdk-python`), `Makefile`, `.env.example`, and update `.gitignore` for `.pgdata/`, `.data/`, `.veritas/`.
- **Working tree:** clean on `master` after this docs-only handoff refresh.

### 2026-12-21 — Planning complete, implementation not started

- **Done:** wrote `DESIGN.md`, `IMPLEMENTATION_PLAN.md`, `TRACKER.md`, `CONVENTIONS.md`, `HANDOFF.md`, `docs/adr/README.md`, `AGENTS.md`; added Apache-2.0 `LICENSE`; corrected README license + added v2 rebuild banner.
- **Verified:** docs committed and pushed; legacy v1 untouched (still contains known defects; do not build on it — M0.9 deletes it after the new skeleton is green).
- **Next command after checkout:** start M0.1 (create root `pyproject.toml` uv workspace, `apps/api`, `packages/verifier`, `packages/sdk-python`, `Makefile`, `.env.example`, `.gitignore` updates). Acceptance: `uv sync` succeeds and `python -c "import veritas_api, veritas_verify, veritaslayer"` works.
- **Decisions made this session:** defaults D1–D10 in DESIGN §16.2 (Apache-2.0; React 19 + Vite SPA; no hard CE caps; AWS primary cloud; `none` LLM default; pricing hypothesis; keep name; Python verifier first; SOC 2 Type I readiness at GA). None require founder input before M0; D3/D4/D5/D7/D8 should be confirmed by their revisit milestones.
- **Known issues / cautions:**
  - Local Postgres server binaries exist (`/usr/bin/postgres`, `initdb`, `pg_ctl`) and `psql` is 18.7, but **no cluster is initialized or running yet**; M0.2 creates `.pgdata` on port `55432`.
  - `vector` 0.8.7, `pg_trgm`, `pgcrypto` are available; Docker/Podman are absent; pnpm/bun are absent (use npm).
  - Legacy v1 (`backend/`, `frontend/`, `sdk/`, `tests/`) is broken (e.g. `sqlite3` in requirements, MIT claim without LICENSE, unredacted JSON API keys). Do not run or extend it; delete at M0.9.
  - `docs/screenshots/` still contains legacy v1 screenshots until replaced in M5.8.

---

## 4. Locked technical quick reference

- **Product:** verifiable evidence ledger + evidence-grounded explainability + governance workflows for AI decisions. Three invariants to protect above all: durable chained acknowledgement (I1), offline tamper detection (I2), grounded/abstaining explanations (I3). Full list in DESIGN §1.3.
- **Stack:** Python 3.14 + FastAPI + Pydantic v2 + psycopg3 + PostgreSQL 18; React 19 + Vite 8 + TypeScript + Tailwind v4 + Radix + TanStack + `@xyflow/react`; uv workspace + npm; pytest/Hypothesis/Playwright; Postgres jobs (`SKIP LOCKED`) + LISTEN/NOTIFY; `ObjectStore` LocalFS/S3 Object Lock; `KeyProvider`/`Signer` local/KMS; provider-agnostic LLM adapters (`none` default).
- **Ports/DB:** Postgres `127.0.0.1:55432` (`veritas_dev`, `veritas_test`), API `:8000`, web `:5173`.
- **Do not add to v2.0:** Docker requirement for dev, Kafka/Redis/ClickHouse/microservices before measured thresholds, Next.js, ORM, LLM keys in tests, blockchain, fake metrics, provider-specific fields in schema/UI.
- **Commands:** `make bootstrap`, `make db`, `make migrate`, `make dev`, `make check`, `make test`, `make lint`, `make typecheck`, `make coverage`, `make help`. Targets for unbuilt features (`make seed`, `make e2e`, `make bench`, `make load`, `make smoke`, `make dev-worker`) print the milestone that adds them; until a target exists, the task's acceptance line is the command.

---

## 5. Session close template (copy into section 3)

```
### YYYY-MM-DD — <short session title>

- **Done:** <task IDs + summary>
- **Verified:** <commands/tests run and results>
- **Next task:** <task ID + first action>
- **Blockers / open questions:** <none or specifics>
- **Decisions made:** <if any; link ADR/design edit>
- **Working tree:** clean / branch wip/<task-id> pushed with <state>
- **Last commit:** <SHA> <subject>
```

## 6. Never do

- Never commit secrets, `.env`, real customer data, or private keys.
- Never tick a tracker box without running its acceptance check.
- Never push failing tests or broken migrations to `master`.
- Never change the canonical event schema, hash formula, bundle format, or verifier trust model without updating `DESIGN.md`, ADRs, verifier tests and the tracker together.
- Never let a provider-specific field, SDK, or prompt leak outside its adapter.
- Never weaken or skip a tamper, authz, cross-tenant, or security test to make CI pass.
- Never leave a session without updating this file and pushing.
