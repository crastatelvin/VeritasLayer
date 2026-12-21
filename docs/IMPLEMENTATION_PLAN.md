# VeritasLayer v2 — Implementation Plan

**Status:** Active · **Version:** 2.0 · **Date:** 2026-12-21
**Companion documents:** [`DESIGN.md`](./DESIGN.md) (what we build) · [`TRACKER.md`](./TRACKER.md) (living checklist and status) · [`CONVENTIONS.md`](./CONVENTIONS.md) (how we write code) · [`HANDOFF.md`](./HANDOFF.md) (how any provider/agent resumes)

---

## 1. How this plan is executed

1. **The tracker is the source of truth.** Every task below has an ID (`M1.5`) and a checkbox in `TRACKER.md`. A box is ticked only when its acceptance check has passed and the evidence is named in the commit message.
2. **Vertical slices, always demoable.** Each milestone ends with a working flow through API + worker + web + verifier, not a layer cake of unfinished modules.
3. **Local-first, zero-key, no-Docker.** Every milestone must be runnable with `uv`, `npm`, local PostgreSQL 18 and no LLM keys (DESIGN §2). Cloud artifacts come after the native path is green.
4. **Commit and push continuously.** One logical change per commit, conventional message, tests run before commit, `git push origin master` immediately after each green commit (or feature branch + PR when working in parallel). No long-lived uncommitted work.
5. **Provider switching is a first-class requirement (I7, I8).** Work must be resumable by any coding provider/agent from repository state alone, and the product must switch LLM providers by configuration only. Protocols are in §2.
6. **No silent scope creep.** New ideas are appended to `TRACKER.md` under "Backlog (not scheduled)" and only pulled into a milestone by an explicit plan edit. P0 features are frozen at M5 API freeze.
7. **Fail loudly, never fake green.** Skipped tests are reported as skipped; live-provider tests never count toward gates; demo/seed data is always labelled.

---

## 2. Provider-switching continuity protocol

### 2.1 Coding providers / agents (how work stays consistent)

The repository is designed so that Claude Code, Codex, OpenCode, Cursor, Gemini CLI, a human engineer, or any future provider produces the same result from the same state.

**Required reading at the start of every session (in order):**
1. `docs/HANDOFF.md` — current snapshot, last commit, next task, known issues.
2. `docs/TRACKER.md` — current milestone, first `[~]` then first `[ ]` task.
3. `docs/CONVENTIONS.md` — code, test, commit and security rules.
4. The relevant section of `docs/DESIGN.md` for the task.
5. `AGENTS.md` — the short universal instruction file at repo root.

**Work selection.** Take the first `[~]` task; if none, take the first `[ ]` task in the current milestone. If a task is too large for one session, split it in the tracker into `a/b/c` sub-items before starting. Do not start a later milestone while the current milestone's exit criteria are unmet unless the human explicitly reprioritizes and `HANDOFF.md` records it.

**Claiming and committing.**
- Solo flow (default): mark the task `[~]` in `TRACKER.md`, implement, run acceptance, mark `[x]` with the verification command/evidence in the commit message, update `HANDOFF.md` in the same commit or a paired docs commit, commit and push.
- Parallel flow (multiple agents/providers or humans): create a branch `feat/<milestone>-<task>-<slug>` (or a git worktree), claim the task in `TRACKER.md` on that branch, open a PR, and merge only after `make check` + relevant acceptance. The integrator resolves tracker conflicts; task IDs are unique so merges are mechanical.
- **Never** leave the working tree dirty across sessions. If a task is partially done and tests fail, commit on a `wip/<task>` branch and record the state in `HANDOFF.md` (what works, what fails, exact next command). Do not push broken code to `master`.

**Session close checklist (any provider):**
- [ ] `make check` (or the task-specific acceptance command) passes locally.
- [ ] `TRACKER.md` reflects reality (`[ ]`/`[~]`/`[x]` + evidence).
- [ ] `HANDOFF.md` has current date, last commit SHA, current milestone, next task ID, blockers, and any decisions made this session.
- [ ] Commit(s) pushed to `origin`.
- [ ] No secrets, `.env`, `.pgdata`, `.data`, spool files or real PII in the commit (`git status` clean).

**What makes a handoff provider-neutral:** no provider-specific prompt files are the source of truth; `AGENTS.md` is the only agent instruction file and points to the docs; all commands are in `Makefile`; all config is in `.env.example`; decisions are in the repo (docs/ADRs), not chat history; every task has explicit acceptance criteria and verification commands. Provider-specific artifacts (if any) are git-ignored and never required to build or test.

**Drift detection (P1 script, manual until then):** `scripts/check_continuity.py` compares the last commit SHA in `HANDOFF.md` with `git rev-parse HEAD`, fails if stale, and checks that every `[x]` item references a test/command. Run in CI on `master`.

### 2.2 LLM providers (how the product stays consistent)

- **One interface, many adapters.** Business logic depends only on `LLMProvider.generate(LLMRequest) -> LLMResponse`; adapters (`none`, `openai`, `anthropic`, `google`, `openai_compatible`, `bedrock` P1) are the only provider-specific code.
- **One schema, one prompt contract.** `prompt_version` + `schema_version` identify the contract; every adapter returns the same normalized JSON. Provider-specific fields live only in `LLMResponse.metadata` and are never stored in ledger events or exposed as API fields.
- **Switch = configuration.** `VERITAS_LLM_PROVIDER` / `VERITAS_LLM_FALLBACKS` change routing. Stored explanations are immutable artifacts with `provider`/`model` metadata; regeneration creates a new version; nothing is migrated.
- **Always a zero-provider path.** `none` → deterministic template explainer. CI runs the full explanation E2E with `none` and with mock provider A/B, asserting identical API/DB shape (I7 test).
- **Gate before default.** A provider adapter must pass the conformance suite (mock wire tests) and, when keys are available, the golden eval gates (DESIGN §9.3). A provider failing gates is marked `eval_status=failed` and is skipped by `auto`.
- **Explicit fallback chain.** On timeout/429/5xx/schema failure/context overflow, try the next provider in `VERITAS_LLM_FALLBACKS`, then template/abstain. Every fallback is recorded and visible in artifact metadata; failures never block ingest or decisions.
- **No key leakage.** Provider keys are read from env/secret manager (CE) or encrypted with the tenant KEK (BYOK, P1); logs and API responses never include keys.

---

## 3. Schedule and milestones

**Calendar assumption:** a team of 4–5 (2 backend, 1 frontend/design, 1 AI/ML, founder/DevRel) reaches GA in **20 weeks**. A solo engineer with AI coding agents should plan ~2× (32–40 weeks) with the same order; milestones M0–M3 are parallelizable across providers by workstream.

| Milestone | Weeks | Theme | Exit gate (summary) |
|---|---|---|---|
| **M0** | 1–2 | Foundations & verifier spec | `make check` green; local Postgres + migrations + API skeleton + web shell + CI; verifier property tests pass |
| **M1** | 3–5 | Verifiable ledger end-to-end | Ingest → chain → checkpoint → offline verify; tamper simulations detected; zero acknowledged loss under fault injection |
| **M2** | 6–8 | Explainability & Python SDK | Zero-key template + mock-provider explanations with citations/verification/abstention; SDK sync/async/spool/redaction; provider-switch invariant test |
| **M3** | 9–11 | Governance workflows | Policy → approval → decision e2e; incidents + clocks; compliance center + audit packet verified offline; DSAR erasure preserves chain; SSE + webhooks |
| **M4** | 12–15 | Enterprise hardening | RBAC matrix 100%, OIDC SSO + MFA, OTLP ingest, TS SDK alpha, load/soak/chaos targets met, deployment artifacts, restore drill, 0 high/critical findings |
| **M5** | 16–20 | Beta → GA | 3+ paying/design partners, billing + plans live, docs/security pack, pentest clean, SOC 2 Type I readiness, API v1 freeze, `v2.0.0` |
| **M6+** | 7–12 mo | Scale & enterprise P1 | SAML/SCIM, WebAuthn, guest auditor, ClickHouse/archive, SIEM/Slack, gateway/MCP, multi-region, SOC 2 Type II, ISO 27001/42001 |

**Critical path:** M0.7 verifier core → M1.1–M1.5 ledger/ingest → M1.7–M1.9 checkpoints + verifier → M1.11 tamper/fault tests → M2.1–M2.4 explanations → M2.7 SDK → M3.1–M3.4 policies/approvals → M3.6–M3.8 compliance/exports → M4.7–M4.8 load/deploy → M5.6–M5.9 security/GA. Web work and docs run in parallel; no milestone is "done" until its web flow works.

---

## 4. Milestone work breakdown

Task IDs match `TRACKER.md`. "Depends" lists task IDs; "Acceptance" is the minimum proof before ticking.

### M0 — Foundations (weeks 1–2)

**Goal:** a clean, tested skeleton that any provider can build on, plus the verifier core written test-first (it is the trust anchor).

| ID | Task | Depends | Acceptance |
|---|---|---|---|
| M0.1 | Restructure into monorepo: root `pyproject.toml` uv workspace, `apps/api` skeleton package, `packages/verifier`, `packages/sdk-python`, `Makefile`, `.env.example`, updated `.gitignore` (`.pgdata/`, `.data/`, `.veritas/`) | — | `uv sync` works; `make help` lists targets; imports succeed |
| M0.2 | Local Postgres helper `scripts/pg.sh` + `db/migrate.py` (idempotent, `$$`-aware) + migration `0001_identity.sql` (orgs, users, sessions, projects, envs, memberships, api_keys) + `make db`, `make migrate`, `make db-test` | M0.1 | fresh `make db && make migrate` succeeds twice; tables + RLS enabled; test DB resets |
| M0.3 | API skeleton: typed settings (`VERITAS_*`, prod validation), structured JSON logging + request IDs, RFC 9457 problem+json, `/healthz`, `/readyz`, `/metrics`, `/v1/version`, CORS from config, security headers | M0.1 | tests for health/ready/error format; prod refuses insecure defaults |
| M0.4 | Test harness: pytest + pytest-asyncio + httpx ASGI client + Postgres fixture + Hypothesis profile + coverage config; `make test`, `make lint`, `make check` | M0.2, M0.3 | `make check` green with sample tests |
| M0.5 | Web skeleton in `apps/web`: Vite 8 + React 19 + TS strict + Tailwind v4 token layer (The Ledger light/dark), TanStack Router/Query, app shell (sidebar/topbar), login placeholder, 404; remove legacy Vite template leftovers | M0.1 | `npm run build` succeeds; token sheet page renders; bundle budget noted |
| M0.6 | CI workflow (GitHub Actions): backend job with `pgvector/pgvector:pg18` service + uv + ruff + mypy + pytest; web job with npm + typecheck + build; gitleaks + pip-audit/npm audit; docs link check | M0.4, M0.5 | workflow green on push; branch protection recommended |
| M0.7 | Verifier core library (`packages/verifier`): JCS wrapper with RFC 8785 vectors, `event_hash` formula, RFC 6962/9162 Merkle tree + inclusion + consistency proofs, checkpoint hash/signature verify, bundle schema v1; Hypothesis property tests (mutation always fails, valid always passes) | M0.1 | property tests + RFC vectors pass; 100% branch coverage on verifier core |
| M0.8 | Threat model + data map docs (`docs/security/THREAT_MODEL.md`, `docs/security/DATA_MAP.md`) derived from DESIGN §5.9/§11 | — | reviewed against STRIDE table; linked from DESIGN |
| M0.9 | Remove legacy v1 code (`backend/`, `frontend/`, `sdk/`, `tests/`, old `docker-compose.yml`) once new skeleton is green; add Apache-2.0 `LICENSE`; rewrite README for v2 with legacy note + quickstart placeholder | M0.5, M0.6 | no broken imports; CI green; README links to docs |

**Exit criteria M0:** `make bootstrap && make db && make migrate && make check` passes on a clean machine with no Docker and no API keys; CI green; verifier property tests pass; the tracker and handoff are current.

### M1 — Verifiable ledger (weeks 3–5)

**Goal:** an event can be ingested, durably chained, checkpointed, exported and verified offline; tampering is always detected.

| ID | Task | Depends | Acceptance |
|---|---|---|---|
| M1.1 | Migration `0002_ledger.sql`: ledger_events (append-only, RLS, monthly partition ready), ledger_idempotency, encryption_keys, ledger_checkpoints, ledger_anchors, signing_keys, agents, traces, spans, decisions, decision_evidence; triggers + role grants + separate migration role; `scripts/db_roles.sql` | M0.2 | app role cannot UPDATE/DELETE ledger (tests); RLS cross-org read/write blocked; migrations idempotent |
| M1.2 | Crypto module: `KeyProvider` (local master key, tenant DEK wrap, per-event key generate/wrap/unwrap/destroy, rotation), `Signer` (Ed25519 local, fingerprint, verify), AES-256-GCM payload encrypt/decrypt with AAD, zstd; production guardrails | M0.1 | unit tests: wrap/unwrap, destroy makes decrypt fail, tampered AAD fails, rotation works |
| M1.3 | `ObjectStore` LocalFS: write-once (`O_EXCL`), fsync, 0444, content path, read/verify hash, exists; S3 interface stubbed behind same protocol | M0.1 | tests: overwrite refused, existing object hash verified, orphan safe |
| M1.4 | Identity module + auth API: register/login/logout/me, Argon2id, opaque session cookie + CSRF, org/project bootstrap, API keys CRUD (scopes, hash, prefix, expiry, revoke), rate-limited login; tests | M1.1 | auth integration tests incl. CSRF, revocation, key scopes; secrets never logged |
| M1.5 | Redaction engine v2 (shared package used by API and SDK): structured JSON recursion, sensitive-key rules, value recognizers, modes, custom rules; labeled PII corpus tests incl. `"api_key": "sk-…"` | M0.1 | corpus gate: zero leaks; JSON-context regression tests pass |
| M1.6 | Ingest service + `POST /v1/ingest`: validation/limits, server redaction, encryption, object write, advisory-locked transaction, chain + projections + idempotency, receipts, `NOTIFY`; RFC 9457 errors; concurrency test | M1.1–M1.5 | batch atomic; retry returns same receipts; concurrent streams chain correctly; same-stream concurrency has no gaps/dupes; cross-tenant 404 |
| M1.7 | Jobs + worker skeleton: `jobs` table, leases/heartbeat, `FOR UPDATE SKIP LOCKED`, backoff/dead-letter, scheduler leader, `vl-worker` entrypoint; checkpoint job every 60 s or 1,000 events, Merkle root + signature + checkpoint chain + object store | M1.1, M1.2, M1.6 | checkpoints form contiguous chain; idempotent rerun; lag metric exposed; checkpoint verifies with public key |
| M1.8 | Ledger query API: streams, events, event detail, checkpoints, keys/trust anchors, inclusion + consistency proofs, decisions list/detail/trace (projections); keyset pagination + filters | M1.6, M1.7 | proofs verify with verifier library; pagination stable; RLS enforced |
| M1.9 | `veritas-verify` CLI + library: full bundle + proof bundle modes, trust-anchor pinning, payload hash checks, tombstone handling, anchors hook, human + JSON output, exit codes; golden valid/invalid bundles | M0.7, M1.7, M1.8 | CLI verifies exported bundle offline; `--trust` mismatch fails; mutation/tamper suite detects all cases |
| M1.10 | Proof/evidence bundle export (sync small / job large) + `POST/GET /v1/exports` + download; export manifest hash + `export.completed` ledger event; download ledgered | M1.8, M1.9 | exported bundle from API verifies with CLI; export failure never produces "ready" |
| M1.11 | Tamper simulation script + tests (`scripts/tamper_sim.py`): SQL update/delete as app role, trigger drop + edit as owner, object swap, checkpoint forgery, key substitution, truncation, reorder, missing tombstone; fault injection: DB rollback, object-store 503, worker kill mid-checkpoint, NOTIFY loss | M1.6–M1.10 | every tamper case fails verification; zero acknowledged loss/duplicates under fault tests |
| M1.12 | Audit-of-auditors middleware/service: `access.logged` events for auth, key ops, member changes, exports, reveal; `GET /v1/audit-log`; tests enumerating privileged routes | M1.4, M1.10 | every privileged route emits an access event; chain verifies |
| M1.13 | Web: login page + session handling, app shell, decisions feed (virtualized, filters, URL state), decision detail (Overview + Integrity tab with hashes/checkpoint/proof/verify + Raw), basic trace view, ledger status strip on overview | M0.5, M1.8, M1.10 | Playwright: login → decision → verify proof; axe clean on core screens; empty/loading/error states |

**Exit criteria M1:** `POST /v1/ingest` → decision visible in UI → download proof bundle → `veritas-verify --trust <fp>` exits 0 with no network; `tamper_sim` detects every scenario; fault injection loses zero acknowledged events; verifier 100% branch coverage; checkpoint chain verifies.

### M2 — Explainability and Python SDK (weeks 6–8)

**Goal:** every decision can be explained with evidence citations or an explicit abstention — with zero LLM keys, and with any provider switched by configuration.

| ID | Task | Depends | Acceptance |
|---|---|---|---|
| M2.1 | Evidence pack builder + deterministic template explainer: collect decision/trace/spans/policies/evidence, stable `ev_…` IDs, pack hash, redaction awareness; `explanations` table + job + `POST /v1/decisions/{id}/explain`, `GET /v1/decisions/{id}/explanations`, `GET /v1/explanations/{id}` | M1.8 | template explanation generated with zero keys; pack hash deterministic; citations resolve to evidence items |
| M2.2 | LLM provider abstraction: `LLMProvider` protocol, `LLMRequest/Response`, capability registry, registry/factory, config parsing, `none` + `mock` adapters, fallback chain, timeouts, budgets/caps, provider metadata in artifact; encrypted BYOK storage schema (UI P1) | M2.1 | unit tests for config/auto/fallback/budget; `none` and `mock` pass same contract; no provider fields leak into API/DB |
| M2.3 | Provider adapters: `openai`, `anthropic`, `google`, `openai_compatible` (OpenAI/Azure/Ollama/vLLM/LM Studio/Groq/etc.); JSON-schema/JSON-object handling per provider; usage/cost normalization; mock HTTP servers + contract tests; live smoke tests opt-in | M2.2 | contract tests green without keys; live smoke script documented; errors/timeouts map to normalized failures |
| M2.4 | Explanation generation pipeline: prompt v1 + output schema v1, untrusted-evidence delimiters + injection heuristics, structural verification, optional entailment verification, abstention, caching by pack+provider+model+prompt, versioning/supersede, `explanation.generated` ledger event, fallback recording | M2.2, M2.3 | unsupported/uncited claims removed in tests; abstention on missing evidence; cached regeneration works; ledger event hash stored; version history correct |
| M2.5 | Eval harness: golden dataset (300+ synthetic traces with reference points), injection corpus (50+ samples), deterministic metrics (citation validity/precision, coverage, abstention), optional LLM-judge script, provider gate report (`scripts/eval_explanations.py`); CI runs zero-key + mock suites | M2.4 | gates enforced for mock/baseline; report artifact generated; injection corpus 100% blocked; CI green without keys |
| M2.6 | Web: Reasoning tab (template skeleton, AI steps, citation chips → evidence side panel, verification per step, abstention banner, regenerate + version selector, AI-generated chip), Evidence Graph real DAG (`@xyflow/react`), Trace explorer waterfall + span inspector | M2.1, M2.4 | Playwright: decision → explain (template) → citation click; mock provider path shows verified steps; axe clean; graph accessible list fallback |
| M2.7 | Python SDK core (`veritaslayer`): config, sync/async `@AuditTrace`, contextvars trace/span, `vl.span`, `record_decision`, batching/gzip/timeouts/retries/jitter/429, idempotency, SQLite spool + bounded fail modes, flush/shutdown, redaction v2 reuse, exceptions never masked; packaging + tests | M1.5, M1.6 | SDK unit + integration tests: sync & async, nested spans, concurrent tasks, API down → spool → redeliver with no dupes; README example runs |
| M2.8 | SDK auto-instrumentation: OpenAI SDK wrapper + LangChain/LangGraph callback handler capturing LLM/tool/retrieval spans and model/token attributes; opt-in `vl.instrument()`; no monkeypatching by default | M2.7 | example agent produces trace with LLM + tool spans; tests with fake clients; instrumentation never breaks app on SDK error |
| M2.9 | Quickstart example app (`examples/claims_triage` or similar) + `make seed` demo data + docs/quickstart.md; SDK + API smoke script | M2.6–M2.8 | clean checkout: `make bootstrap db migrate seed dev`, run example, decision appears and verifies; smoke script passes |
| M2.10 | Provider-switch invariant E2E: run same evidence pack through `none`, mock provider A, mock provider B; assert identical API response schema, DB columns, ledger chain validity, UI rendering; only provider/model/mode/prose differ | M2.2–M2.6 | test fails on any provider-specific field or schema drift (I7) |

**Exit criteria M2:** zero-key flow fully works in UI; mock provider produces verified explanations with citations and abstains when evidence is missing; switching providers changes only configuration and artifact metadata; SDK sync/async/spool/redaction tests pass; injection corpus blocked; eval harness reports gates; `make check` green.

### M3 — Governance workflows (weeks 9–11)

**Goal:** policies, approvals, incidents, compliance, retention/erasure and real-time operation work end to end and are ledgered.

| ID | Task | Depends | Acceptance |
|---|---|---|---|
| M3.1 | Policy spec + CEL engine: YAML schema (Pydantic), CEL compile/cache/evaluate with cost limits and timeout, deterministic ordering, action schema (`allow/deny/require_approval/redact`), validation errors with paths; unit tests incl. error cases | M0.1 | spec validation + CEL truth table + limits tests pass; no Python `eval`; sandbox escapes tested |
| M3.2 | Policy API + lifecycle: tables, CRUD, new versions, activation (two-person for production), retire/rollback, cache invalidation via NOTIFY, ledger events (`policy.activated`), `POST /v1/policies/evaluate` hot path with latency histogram, audit recording | M3.1, M1.7 | evaluate p99 < 50 ms in microbenchmark; self-activation blocked; evaluate records ledger event; fail-open/closed tested when DB unavailable |
| M3.3 | Policy simulation: worker job + API + Policy Studio UI (editor, test panel, dry-run range, action distribution, changed decisions, version diff, activate flow) | M3.1, M3.2, M2.6 | simulation matches live evaluation on same fixtures; dry-run writes no ledger events; UI activate blocked for author (two-person); tests |
| M3.4 | Approvals backend: tables, create from policy/API, decide API, separation of duties, SLA/escalation jobs, timeout action, signed attestation, ledger events (`approval.requested/decided`), notifications hook | M3.2, M1.7 | e2e policy → approval → decide → decision status; self-approval 403; double-decide 409; timeout denies and records system actor |
| M3.5 | Approvals UI: inbox with SLA countdown, detail with evidence preview, approve/deny dialog with reason validation, history; decision detail Human review tab | M3.4, M2.6 | Playwright approval flow incl. conflict error state; axe clean |
| M3.6 | Incidents: tables, API, timeline events, links to decisions, status transitions, regulatory clock calculators (Art. 73 15/10/2 days), export hook, UI list/detail with deadline clocks | M3.4, M1.8 | clock unit tests incl. timezone boundaries; transitions ledgered; export produces packet |
| M3.7 | Compliance center: framework seed YAML (EU AI Act, NIST AI RMF, ISO 42001, SOC 2 subset, Colorado AI Act), controls + automation checks, status computation, attestations with expiry, API + UI (controls table, drawer, gaps, attest) | M3.6, M1.8 | seeded controls render with status/evidence; period recompute; stale attestation reverts; automation checks tested with fixtures |
| M3.8 | Data lifecycle: retention policies + resolver, legal holds, DSAR intake/approval/execution, crypto-shredding job, tombstones (`retention.expired`, `data.erased`), S3 lifecycle hook stub, restore-drill key replay, Data UI (retention, holds, DSAR) | M1.2, M1.7, M1.9 | expiry destroys keys + tombstone + verifier passes; hold blocks shredding; erasure unreadable payload + chain valid; access DSAR export complete; replay test passes |
| M3.9 | Exports/audit packets: generalized export job (evidence/proof/audit packet with report.html + summary.json + bundle), expiry, export list/download UI, offline verify integration, download ledgered | M3.7, M1.10 | audit packet ZIP verifies offline via CLI; expired export 410; manifest hash recorded; UI flow Playwright |
| M3.10 | Search + audit log: FTS over redacted projections (decisions, traces, agents) + structured filters; `GET /v1/search`; audit log UI with filters and event detail | M1.12, M1.8 | FTS results respect RLS; search finds redacted summary not raw PII; audit log shows privileged actions |
| M3.11 | Real-time + webhooks: SSE endpoint with cursor replay/LISTEN-NOTIFY wake-up/heartbeat; live tail UI with pause/resume/"N new"; signed webhooks CRUD + delivery jobs + retries + SSRF-safe URL validation + test endpoint | M1.6, M1.7, M2.6 | SSE reconnect replays without loss/dupes; webhook signature + retry + private-IP block tests; UI live tail Playwright |
| M3.12 | Usage metering + plan limits: `usage_meters` updates on ingest/explanations/storage rollups, `/v1/usage`, internal plan definitions, soft/hard cap enforcement (`402`), UI usage page | M1.6, M2.4 | usage equals receipts in test; cap enforcement returns 402 and never drops acknowledged data; idempotent metering |

**Exit criteria M3:** policy→approval→decision flow works in UI and is ledgered; dry-run prevents regressions; incident clocks correct; compliance center shows real evidence and gaps; audit packet verifies offline; erasure keeps the chain valid; live tail and signed webhooks work; `make check` + E2E green.

### M4 — Enterprise hardening (weeks 12–15)

**Goal:** security, scale, interoperability and deployability proven by tests, not claims.

| ID | Task | Depends | Acceptance |
|---|---|---|---|
| M4.1 | RBAC completion: full role/permission registry, project roles, central FastAPI dependency, every route declares permission, generated route × role × tenant matrix tests, cross-tenant 404 tests, RLS raw-SQL tests | M1.4, M3.2 | matrix covers 100% of routes; CI fails on undeclared route; zero cross-tenant leaks |
| M4.2 | MFA TOTP (enroll/verify/recovery codes), org policy requiring MFA for admins, session hardening (rotation, idle/absolute expiry, revoke all), login throttling/backoff | M1.4 | TOTP flow tests; policy blocks un-MFA'd admin; session revocation immediate |
| M4.3 | OIDC SSO: discovery, auth code + PKCE, state/nonce, domain verification, JIT provisioning with default role, group-to-role mapping (basic), IdP config UI | M4.1, M4.2 | mock OIDC IdP integration test (login, JIT, state/nonce failures, role mapping); UI config tested |
| M4.4 | OTLP/HTTP ingest (JSON + protobuf): decode `ExportTraceServiceRequest`, map GenAI semconv + OpenInference attributes to trace/spans/decisions, `POST /v1/otlp/v1/traces`, partial success, limits, tests + OTel Collector example | M1.6 | OTLP JSON and protobuf fixtures ingest correctly; malformed rows produce partialSuccess, never 500; span kind/decision inference tested |
| M4.5 | TypeScript SDK alpha: config, `Veritas` client, `startTrace`/`span`/`recordDecision`, batch + retry + idempotency, basic redaction, tests (Vitest + mock server); npm package build | M1.6, M2.7 | unit + integration tests pass; example runs against local API; alpha labelled in README |
| M4.6 | Hardening: per-key/IP/org rate limits, request/event size caps, CSP/HSTS/security headers, CSRF coverage, SSRF egress checks, log scrubbing tests, gitleaks/Semgrep/CodeQL configs, dependency audit gates | M1.4, M3.11 | limit tests (429 + Retry-After); security header tests; log scan finds no secrets in test corpus; CI scanners green |
| M4.7 | Observability: complete Prometheus metrics, Grafana dashboard JSON, alert rules (SLO burn, checkpoint lag, verification failure, queue depth, LLM fallback spike), structured log fields, optional OTel traces + Sentry init, `/metrics` access control | M1.7, M3.11 | `/metrics` exposes all SLO metrics; dashboard imports; alert rules unit-tested with `promtool` if available or JSON validated |
| M4.8 | Load/soak/fault harness: `scripts/loadtest.py` (async httpx), scenarios (burst 1k/s, soak 250 ev/s, evaluate latency, SSE clients), `scripts/bench.py`, fault injection hooks, tune bottlenecks, write `docs/SCALING.md` with measured numbers | M1.11, M3.2, M3.11 | documented results meet or explicitly miss targets with remediation; zero loss/chain valid in soak; numbers reproducible |
| M4.9 | Deployment artifacts + DR: Dockerfiles (api/worker/web, non-root), compose (CE), Helm chart, Terraform/OpenTofu module skeleton (VPC/RDS/S3 Object Lock/KMS), backup/restore scripts, runbooks, restore drill executed in staging or local simulation | M4.7 | `docker build` where Docker exists (CI) or linted; Helm template renders; backup→restore drill passes with RPO/RTO evidence; runbook written |
| M4.10 | Security review: update threat model, SBOM generation script, ZAP baseline (if available) or equivalent checks, `security.txt`, vulnerability disclosure policy, bug bounty brief, pentest scoping doc, fix findings from internal review | M4.6 | 0 high/critical open from internal scans; docs published; pentest booked |
| M4.11 | Documentation set: quickstart, API reference (from OpenAPI), self-host guide, verifier guide, security whitepaper, DPA/ToS/Privacy drafts for counsel, trust center content draft, `docs/SCALING.md` | M4.4–M4.9 | docs build/link check green; commands tested from clean checkout |
| M4.12 | Web polish: ⌘K command palette, keyboard shortcuts + map, density/theme toggle, responsive/tablet pass, loading/empty/error audit, accessibility fixes, component tests | M2.6, M3.5–M3.11 | Playwright keyboard + a11y suite green; no contrast violations in axe; bundle within budget |

**Exit criteria M4:** authz matrix 100%; OIDC SSO + MFA tested; OTLP fixtures ingest; load/soak targets met or documented; chaos/fault tests pass; deployment artifacts build/render; restore drill passes; zero high/critical security findings; docs complete.

### M5 — Beta to GA (weeks 16–20)

**Goal:** real customers, real money, real operational evidence, and a clean v2.0.0 release.

| ID | Task | Depends | Acceptance |
|---|---|---|---|
| M5.1 | Design-partner program: onboard 5–10 partners, weekly feedback, issue triage into tracker, success metrics (first verified decision < 15 min, first audit packet < 7 days) | M4 exit | ≥ 5 active partners; feedback log; prioritized fixes merged |
| M5.2 | Billing (cloud): Stripe products/prices, checkout + customer portal, webhook handling (signature, idempotency), plan sync, overage reporting, 402 enforcement integration, test-mode E2E | M3.12, M4.1 | Stripe test-mode E2E: subscribe → limits update → cancel; webhook replay safe; no billing secrets in repo |
| M5.3 | Transactional email: adapter (SMTP/Postmark/console in dev), invites, password reset, approval notifications (P0: invite + reset; approval links P1), unsubscribe/headers; templates tested | M1.4, M3.4 | dev mode logs links; invite/reset E2E; no email enumeration; rate limits |
| M5.4 | Onboarding wizard + first-event flow + invite team + sample app selector; honest empty states; onboarding E2E | M2.6, M5.3 | Playwright: register → onboarding → SDK snippet → first event → verify → invite; under 15 minutes manual test |
| M5.5 | Performance pass: query plans/indexes for decision list/search, frontend bundle analysis, Lighthouse run, checkpoint/export job tuning, cache headers | M4.8, M4.12 | p99 targets in DESIGN §12.3 met on reference data; bundle ≤ 250 KB gz initial; Lighthouse ≥ 90 perf/accessibility on core pages |
| M5.6 | Security & compliance launch gate: external pentest + fixes + retest, SOC 2 Type I readiness pack (control narratives, evidence collection via compliance center, vendor reviews, policy docs, access reviews), DPIA template | M4.10, M5.1 | pentest high/critical = 0 open; readiness checklist signed off; evidence collected |
| M5.7 | API v1 freeze: OpenAPI snapshot committed, changelog, semver policy, deprecation policy; SDK `0.1.0`/`1.0.0` and verifier `1.0.0` builds; Community Edition release tarball/image | M4.11 | OpenAPI diff clean; packages build; CE install guide tested from clean machine |
| M5.8 | GTM assets: docs site/marketing page, current screenshots from seeded app, tamper-demo script (`scripts/demo_tamper.py`), status page, launch posts, comparison pages | M5.4, M5.7 | demo runs in one command and shows detection; screenshots match current UI; links checked |
| M5.9 | GA release: `v2.0.0` tag + changelog, production deploy via canary, 30-day SLO watch, 3 paying/design partners converted, incident/on-call rota live | M5.1–M5.8 | tag pushed; production smoke passes; SLOs met for 30 days; ≥ 3 paying customers or signed paid pilots; post-GA review held |

**Exit criteria M5 (GA):** all P0 tracker items checked with evidence; production SLOs met for 30 days; pentest clean; SOC 2 Type I readiness; 3 paying customers/pilots; docs and releases published; handoff current.

### M6+ — Post-GA scale and enterprise (months 7–12, P1)

Ordered by expected customer pull; each becomes its own detailed milestone when scheduled:

1. **Enterprise identity:** SAML 2.0 SSO, SCIM 2.0 provisioning, WebAuthn, custom roles/ABAC, guest auditor portal (time-boxed, watermarked, ledgered).
2. **Scale:** ClickHouse analytics or Parquet archive tier, hot/warm/cold lifecycle automation, multi-region org pinning (EU/US), read replicas, KMS BYOK per tenant, production RFC 3161 + Rekor anchoring, continuous verification at scale.
3. **Collaboration:** Slack/Teams approval actions, email action links, scheduled reports and weekly digests, server-side PDF audit packets.
4. **Integrations:** SIEM exports (Splunk/Sentinel/Datadog), Snowflake/BigQuery/S3 export, Jira/Linear, PagerDuty, OTel exporter package, TypeScript SDK GA, OTel auto-instrumentation.
5. **AI quality & security:** anomaly detection rules (denial-rate, volume, policy violation, cost spikes), expanded eval harness, gateway/MCP proxy for zero-code capture (separate service), WASM/JS verifier in browser.
6. **Product breadth:** mobile PWA (read/approve/digest), i18n (DE/FR/ES), framework template marketplace, HIPAA BAA, SOC 2 Type II, ISO/IEC 27001 + ISO/IEC 42001 certification, FedRAMP readiness (P2).

---

## 5. Environments, CI/CD and release flow

1. **Branches:** `master` always green; feature branches `feat/…`, fixes `fix/…`, docs `docs/…`, releases tagged `vX.Y.Z`. Parallel agents use branches + PRs; solo flow commits directly to `master` after `make check`.
2. **Commit sequence per task:** (a) code + tests + docs; (b) tracker + handoff update; push. If a task spans multiple commits, keep the tracker `[~]` until the final commit.
3. **CI:** PR fast job + integration job (Postgres 18 + pgvector service); nightly load/fault/E2E; release job builds Python packages, web bundle, container images (when Docker/registry configured), SBOM, changelog. Required checks block merge.
4. **Migrations:** numbered SQL, forward-only; expand/contract for breaking changes; every migration tested from an empty DB and from the previous release snapshot; no destructive migration without backup + explicit approval.
5. **Release:** `v2.0.0-rc.N` to staging → smoke + E2E → canary 5% → 25% → 100% with SLO-burn rollback; API version `/v1` frozen at GA; verifier/bundle spec versioned independently; SDK versions semver.
6. **Hotfixes:** branch from tag, minimal fix + test, patch release, backport to `master`, postmortem if customer-impacting.

---

## 6. Team, effort and contingency

- **Effort estimate (team-weeks):** M0 ≈ 8, M1 ≈ 12, M2 ≈ 10, M3 ≈ 12, M4 ≈ 14, M5 ≈ 12 → ~68 team-weeks of focused engineering. With 4 engineers + founder over 20 weeks (≈ 80–100 available team-weeks including QA/docs/design partner work) the schedule has ~20–30% buffer.
- **Solo/agent-assisted estimate:** 32–40 calendar weeks at 30–40 focused hours/week, with M0–M3 parallelizable across providers by workstream (e.g., one agent on verifier/ledger, one on web, one on SDK) using branches and tracker task IDs.
- **Buffer policy:** each milestone reserves 20% for defects found by its own exit tests; if a milestone slips, cut P1 scope first, never weaken an invariant or skip a tamper/security test.
- **Dependencies on external parties:** LLM provider keys (only for live eval, never for CI), Stripe test account (M5), email provider (M5.3, console mode in dev), external pentest firm (book by M4.6), SOC 2 auditor (engage by M5.6), legal counsel (review docs M5.6). None block M0–M4.

---

## 7. Change control

- Design changes require editing `DESIGN.md` and adding/updating an entry in `docs/adr/README.md` (or a new ADR file) in the same PR.
- Scope changes require editing this plan and `TRACKER.md` together, with the reason in `HANDOFF.md`.
- New invariants or security controls must add a corresponding test in the invariant→test mapping (DESIGN §13.2) before the task can be ticked.
- At every milestone exit, run the exit criteria verbatim, record the evidence commit SHA in `HANDOFF.md`, and tag `milestone-Mn` (annotated) pushed to origin.

---

## 8. First 10 actions after this plan is committed

1. M0.1 — workspace restructure + Makefile + `.env.example` + `.gitignore`; commit and push.
2. M0.2 — local Postgres helper + migration runner + `0001_identity.sql`; commit and push.
3. M0.3 — API skeleton (settings/logging/problem+json/health/metrics); commit and push.
4. M0.4 — test harness + `make check`; commit and push.
5. M0.7 — verifier core with RFC 8785/6962/9162 vectors + Hypothesis property tests; commit and push.
6. M0.5 — web skeleton + design tokens + app shell; commit and push.
7. M0.6 — CI workflow green; commit and push.
8. M0.8 — threat model + data map docs; commit and push.
9. M0.9 — remove legacy v1 code, add LICENSE, rewrite README for v2; commit and push; tag `milestone-M0`.
10. M1.1 — ledger schema + triggers + grants + RLS tests; commit and push. Then proceed through M1.2–M1.13 in tracker order.

---

*End of IMPLEMENTATION_PLAN.md.*

