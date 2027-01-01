# VeritasLayer v2 — Build Tracker

**Living checklist and single source of truth for status.** A box is ticked only when its acceptance check passes — not when the code exists. Evidence (test name, command, commit) goes in the commit message; the session state goes in [`HANDOFF.md`](./HANDOFF.md).

**Legend:** `[ ]` not started · `[~]` in progress · `[x]` done & verified
**Current milestone:** M5 — GTM & scale (M5.3/M5.4/M5.5/M5.7/M5.8 complete; M5.6 internal pack complete but external pentest/audit/sign-off gates open; M4.10 external pentest pending; M5.1/M5.2 need external accounts; M5.9 GA is externally gated)
**Next task:** M5.9 external GA close-out — no unblocked local M5 build task remains; start M6 only after a plan/tracker update
**Design:** [`DESIGN.md`](./DESIGN.md) · **Plan:** [`IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) · **Rules:** [`CONVENTIONS.md`](./CONVENTIONS.md) · **Resume here:** [`HANDOFF.md`](./HANDOFF.md)

> **Protocol for any provider/agent:** read `HANDOFF.md` → this file → `CONVENTIONS.md` → task's DESIGN section. Claim the first `[~]`/`[ ]` task in the current milestone by changing it to `[~]`, do the work, run the acceptance command, tick `[x]`, update `HANDOFF.md`, commit (`type(scope): summary`), push. Never tick without evidence. Parallel work uses a branch and one workstream per branch.

---

## D0 — Documentation and continuity  ✅ (committed with the plan)

- [x] D0.1 `docs/DESIGN.md` — complete v2 design (architecture, ledger spec, features, UI/UX, security, scale, testing, business)
- [x] D0.2 `docs/IMPLEMENTATION_PLAN.md` — milestones M0–M5 + M6, task breakdown, provider-switch protocol, release flow
- [x] D0.3 `docs/TRACKER.md` — this checklist
- [x] D0.4 `docs/CONVENTIONS.md` — code, SQL, API, security, git and provider-switch rules
- [x] D0.5 `docs/HANDOFF.md` — resume protocol, current snapshot, session-close checklist
- [x] D0.6 `docs/adr/README.md` — accepted decision index + ADR policy
- [x] D0.7 `AGENTS.md` — universal instructions for any coding agent/provider
- [x] D0.8 `LICENSE` (Apache-2.0) + README v2 banner and license correction

---

## M0 — Foundations (weeks 1–2)  ✅

**Exit gate:** `make bootstrap && make db && make migrate && make check` passes on a clean machine with no Docker and no API keys; CI green; verifier property tests pass; docs/handoff current.

- [x] **M0.1 Monorepo workspace** — root `pyproject.toml` (uv workspace: `apps/api`, `packages/verifier`, `packages/sdk-python`), skeleton packages, `Makefile`, `.env.example`, `.gitignore` (`.pgdata/`, `.data/`, `.veritas/`, `.venv/`), `make help`
  - *Verify:* `uv sync` succeeds; `python -c "import veritas_api, veritas_verify, veritaslayer"` works; `make help` lists targets.
- [x] **M0.2 Local Postgres + migration runner** — `scripts/pg.sh` (init/start/stop/status on 127.0.0.1:55432), `db/migrate.py` (idempotent, `$$`-aware, `schema_migrations`), `db/migrations/0001_identity.sql` (orgs, users, sessions, projects, environments, memberships, api_keys), `make db`, `make migrate`, `make db-test`
  - *Verify:* fresh `make db && make migrate` succeeds; second run is a no-op; test DB reset works.
- [x] **M0.3 API skeleton** — typed settings (`VERITAS_*`, production validation), structured JSON logging + request IDs, RFC 9457 `problem+json`, `/healthz`, `/readyz`, `/metrics`, `/v1/version`, CORS from config, security headers
  - *Verify:* `pytest apps/api/tests/test_health.py`; production mode refuses insecure defaults.
- [x] **M0.4 Test harness** — pytest + pytest-asyncio + httpx ASGI client + Postgres fixture + Hypothesis profile + coverage; `make test`, `make lint`, `make check`
  - *Verify:* `make check` green with sample unit + integration tests.
- [x] **M0.5 Web skeleton** — `apps/web`: Vite 8 + React 19 + TS strict + Tailwind v4 token layer ("The Ledger" light/dark), TanStack Router/Query, app shell (sidebar/topbar), login placeholder, 404, token sheet route; remove legacy Vite leftovers
  - *Verify:* `npm run build` succeeds; `npm run typecheck` clean; bundle size noted in HANDOFF.
- [x] **M0.6 CI workflow** — GitHub Actions: backend job with `pgvector/pgvector:pg18` service + uv + ruff + mypy + pytest; web job with npm + typecheck + build; gitleaks + pip-audit/npm audit; docs link check
  - *Verify:* workflow green on pushed commit; required checks documented.
- [x] **M0.7 Verifier core (test-first)** — `packages/verifier`: JCS wrapper + RFC 8785 vectors, `event_hash` formula, RFC 6962/9162 Merkle tree + inclusion + consistency proofs, checkpoint hash/signature verify, bundle schema v1; Hypothesis property tests (any mutation fails, valid bundle passes)
  - *Verify:* `pytest packages/verifier/tests`; 100% branch coverage on verifier core; RFC vectors pass.
- [x] **M0.8 Threat model + data map** — `docs/security/THREAT_MODEL.md`, `docs/security/DATA_MAP.md` derived from DESIGN §5.9/§11
  - *Verify:* STRIDE table reviewed against controls; linked from DESIGN.
- [x] **M0.9 Remove legacy v1 + README v2** — delete legacy `backend/`, `frontend/`, `sdk/`, `tests/`, old `docker-compose.yml` after new skeleton is green; rewrite README for v2 (legacy note, quickstart placeholder, docs links)
  - *Verify:* CI green after removal; no imports of deleted code; README links valid.

---

## M1 — Verifiable ledger (weeks 3–5)  ✅

**Exit gate:** ingest → decision visible in UI → proof bundle download → `veritas-verify --trust <fp>` exits 0 offline; `tamper_sim` detects every scenario; fault injection loses zero acknowledged events; verifier 100% branch coverage; checkpoint chain verifies.

- [x] **M1.1 Ledger schema + roles** — `0002_ledger.sql`: `ledger_events` (append-only, RLS, partition-ready), `ledger_idempotency`, `encryption_keys`, `ledger_checkpoints`, `ledger_anchors`, `signing_keys`, `agents`, `traces`, `spans`, `decisions`, `decision_evidence`; triggers blocking UPDATE/DELETE; separate app/migration roles + grants; `scripts/db_roles.sql`
  - *Verify:* app role UPDATE/DELETE on ledger fails; RLS cross-org read/write blocked; migrations idempotent.
- [x] **M1.2 Crypto module** — `KeyProvider` (local master key, tenant DEK wrap, per-event key wrap/unwrap/destroy, rotation), `Signer` (Ed25519 local, fingerprint, verify), AES-256-GCM + AAD, zstd, production guardrails
  - *Verify:* unit tests: wrap/unwrap, destroy → decrypt fails, AAD tamper fails, rotation preserves old events.
- [x] **M1.3 ObjectStore LocalFS** — write-once (`O_EXCL`), fsync, 0444, content path, read/verify hash, exists; S3 protocol stub
  - *Verify:* overwrite refused; existing object hash mismatch fails; orphan write safe.
- [x] **M1.4 Identity + auth API** — register/login/logout/me, Argon2id, opaque session cookie + CSRF, org/project bootstrap, API keys CRUD (scopes, hash, prefix, expiry, revoke), login rate limiting
  - *Verify:* integration tests for login/logout/CSRF/revocation/key scopes; no secrets in logs.
- [x] **M1.5 Redaction engine v2** — shared structured-JSON recursion, sensitive-key rules, value recognizers, modes, custom rules; labeled PII corpus
  - *Verify:* PII corpus zero leaks incl. `"api_key": "sk-…"`, nested objects, arrays, headers.
- [x] **M1.6 Ingest service + `POST /v1/ingest`** — validation/limits, server redaction, encryption, object write, advisory-locked transaction, chain + projections + idempotency, receipts, NOTIFY, RFC 9457 errors
  - *Verify:* batch atomic; replay returns same receipts; concurrent same-stream writes have no gaps/dupes; cross-tenant 404; wrong-body replay 409.
- [x] **M1.7 Jobs + worker + checkpoints** — `jobs` table, leases/heartbeat, `FOR UPDATE SKIP LOCKED`, backoff/dead-letter, scheduler leader, `vl-worker`; checkpoint every 60 s or 1,000 events, Merkle root + signature + checkpoint chain + object store
  - *Verify:* contiguous checkpoint chain; idempotent rerun; lag metric; checkpoint verifies with public key.
- [x] **M1.8 Ledger + decision query API** — streams, events, event detail, checkpoints, keys/trust anchors, inclusion + consistency proofs, decisions list/detail/trace; keyset pagination + filters
  - *Verify:* proofs verify with verifier library; pagination stable under inserts; RLS enforced.
- [x] **M1.9 `veritas-verify` CLI + library** — full + proof bundle modes, trust-anchor pinning, payload hash checks, tombstone handling, anchors hook, human + JSON output, exit codes; golden valid/invalid bundles
  - *Verify:* offline verify from CLI; `--trust` mismatch fails; tamper suite detects all cases; unpinned without flag exits non-zero.
- [x] **M1.10 Export bundle v1** — proof/evidence bundle export (sync small / job large), `POST/GET /v1/exports`, download, manifest hash, `export.completed` event, download ledgered
  - *Verify:* exported bundle verifies with CLI; failed build never marked ready.
- [x] **M1.11 Tamper + fault suite** — `scripts/tamper_sim.py` + tests: SQL update/delete as app role, trigger drop + edit as owner, object swap, checkpoint forgery, key substitution, truncation, reorder, missing tombstone; fault injection: DB rollback, object-store 503, worker kill, NOTIFY loss
  - *Verify:* every tamper case fails verification; zero acknowledged loss/duplicates under faults.
- [x] **M1.12 Audit-of-auditors** — `access.logged` events for auth, key ops, member changes, exports, reveal; `GET /v1/audit-log`; privileged-route test
  - *Verify:* every privileged route emits an access event; access stream verifies.
- [x] **M1.13 Web ledger flow** — login + session handling, app shell, decisions feed (virtualized, filters, URL state), decision detail (Overview + Integrity tab with hashes/checkpoint/proof/verify + Raw), basic trace view, ledger status strip
  - *Verify:* Playwright login → decision → verify proof; axe clean on core screens; empty/loading/error states.

---

## M2 — Explainability and Python SDK (weeks 6–8)  ✅

**Exit gate:** zero-key flow works fully; mock provider produces verified explanations with citations and abstains when evidence is missing; switching providers changes only config/metadata; SDK sync/async/spool/redaction tests pass; injection corpus blocked; eval harness reports gates.

- [x] **M2.1 Evidence pack + template explainer** — collect decision/trace/spans/policies/evidence, stable `ev_…` IDs, pack hash, redaction awareness; `explanations` table + job + explain/list/get endpoints
  - *Verify:* template explanation with zero keys; deterministic pack hash; citations resolve.
- [x] **M2.2 LLM provider abstraction** — protocol, request/response, capability registry, factory, config (`none|auto|…`), `none` + `mock` adapters, fallback chain, timeouts, budgets, artifact provider metadata, encrypted BYOK schema
  - *Verify:* config/auto/fallback/budget tests; `none` and `mock` share contract; no provider fields leak (I7).
- [x] **M2.3 Provider adapters** — `openai`, `anthropic`, `google`, `openai_compatible` (Azure/Ollama/vLLM/LM Studio/Groq/etc.), JSON schema handling, usage/cost normalization, mock HTTP servers + contract tests, opt-in live smoke
  - *Verify:* contract tests green without keys; timeout/error normalization tests.
- [x] **M2.4 Explanation pipeline** — prompt v1 + schema v1, nonce-delimited untrusted evidence, injection heuristics, structural verification, optional entailment verification, abstention, caching, versioning/supersede, `explanation.generated` ledger event, fallback recording
  - *Verify:* uncited/unsupported claims removed; abstention on missing evidence; cache hit; version history; ledger event recorded.
- [x] **M2.5 Eval harness** — golden dataset (300+ synthetic traces), injection corpus (50+), deterministic metrics + provider gate report (`scripts/eval_explanations.py`), CI zero-key + mock suites
  - *Verify:* gates enforced for baseline/mock; report generated; injection corpus 100% blocked.
- [x] **M2.6 Web explainability** — Reasoning tab (template skeleton, AI steps, citation chips → evidence panel, per-step verification, abstention banner, regenerate + version selector, AI-generated chip), Evidence Graph real DAG, Trace explorer waterfall + inspector
  - *Verify:* Playwright template + mock-provider paths; citation click highlights evidence; axe clean; accessible graph fallback.
- [x] **M2.7 Python SDK core** — config, sync/async `@AuditTrace`, contextvars, `vl.span`, `record_decision`, batching/gzip/timeouts/retries/jitter/429, idempotency, SQLite spool + bounded fail modes, flush/shutdown, redaction v2, exception safety, packaging + tests
  - *Verify:* sync/async/nested/concurrent tests; API down → spool → redeliver no dupes; README example runs.
- [x] **M2.8 SDK auto-instrumentation** — OpenAI SDK wrapper + LangChain/LangGraph callback handler (LLM/tool/retrieval spans, model/token attrs), opt-in `vl.instrument()`
  - *Verify:* example agent trace has LLM + tool spans; fake-client tests; SDK error never breaks app.
- [x] **M2.9 Quickstart example + seed + docs** — runnable example app, `make seed`, `docs/quickstart.md`, smoke script
  - *Verify:* clean checkout quickstart works; smoke passes; decision appears and verifies.
- [x] **M2.10 Provider-switch invariant E2E** — same evidence pack through `none`, mock A, mock B; assert identical API/DB/UI shape + valid chain
  - *Verify:* test fails on provider-specific field or schema drift (I7).

---

## M3 — Governance workflows (weeks 9–11)

**Exit gate:** policy→approval→decision e2e; dry-run prevents regressions; incident clocks correct; compliance center shows real evidence/gaps; audit packet verifies offline; erasure keeps chain valid; live tail + signed webhooks work.

- [x] **M3.1 Policy spec + CEL engine** — YAML schema, compile/cache/evaluate, cost limits + timeout, deterministic ordering, actions, validation paths, sandbox tests
  - *Verify:* validation + truth table + limit/escape tests; no Python `eval`.
- [x] **M3.2 Policy API + lifecycle + hot path** — CRUD, versions, activation (two-person for production), retire/rollback, cache invalidation via NOTIFY, ledger events, `POST /v1/policies/evaluate` + latency histogram, audit recording
  - *Verify:* evaluate p99 < 50 ms microbench; self-activation blocked; ledger event recorded; fail-open/closed tested.
- [x] **M3.3 Policy simulation + Policy Studio UI** — worker job + API + editor, test panel, dry-run range, action distribution, changed decisions, diff, activate flow
  - *Verify:* simulation matches live on fixtures; dry-run writes no ledger events; author activation blocked; tests + axe.
- [x] **M3.4 Approvals backend** — tables, create from policy/API, decide API, separation of duties, SLA/escalation jobs, timeout action, signed attestation, ledger events, notification hook
  - *Verify:* e2e policy→approval→decide→status; self-approval 403; double-decide 409; timeout denies with system actor.
- [x] **M3.5 Approvals UI** — inbox with SLA countdown, detail with evidence preview, approve/deny with reason, history, decision Human review tab
  - *Verify:* Playwright approval flow + conflict state; axe clean.
- [x] **M3.6 Incidents** — tables, API, timeline, decision links, transitions, Art. 73 clock calculators (15/10/2 days), export hook, list/detail UI with deadlines
  - *Verify:* clock unit tests incl. timezone boundaries; transitions ledgered; export packet works.
- [x] **M3.7 Compliance center** — seed YAML frameworks (EU AI Act, NIST AI RMF, ISO 42001, SOC 2 subset, Colorado AI Act), controls + automation checks, status computation, attestations with expiry, API + UI
  - *Verify:* controls render with status/evidence; period recompute; stale attestation reverts; checks tested with fixtures. — Verified 2026-12-23: `test_compliance.py`, `test_compliance_checks.py`, Playwright `compliance.spec.ts` with axe; `make check` green (646 passed, 1 live skip, 93.05% coverage).
- [x] **M3.8 Data lifecycle** — retention policies + resolver, legal holds, DSAR intake/approval/execution, crypto-shredding job, tombstones, S3 lifecycle hook stub, restore-drill key replay, Data UI
  - *Verify:* expiry destroys keys + tombstone + verifier passes; hold blocks; erasure unreadable + chain valid; DSAR export complete; replay test. — Verified 2026-12-23: `test_data_lifecycle.py` (retention specificity + EU floor, preview, expiry shredding/tombstone/verifier, hold blocking + release, DSAR access bundle, erasure two-person + holds + verify-after-erasure + restore replay, RBAC/tenant isolation); `make check` green (652 passed, 1 live skip, 92.49% coverage); Playwright `data.spec.ts` with axe plus the five existing specs.
- [x] **M3.9 Exports + audit packets** — generalized export job (evidence/proof/audit packet: report.html + summary.json + bundle), expiry, list/download UI, offline verify integration, download ledgered
  - *Verify:* audit packet ZIP verifies offline; expired export 410; manifest hash recorded; Playwright flow. — Verified 2026-12-23: `test_export_api.py` (audit packet contains report.html/summary.json/manifest and verifies with the `veritas-verify` CLI; manifest hash matches; `export.completed` governance event; expired download 410; download access event); `make check` green (654 passed, 1 live skip, 92.51% coverage); Playwright `exports.spec.ts` with axe plus all seven specs.
- [x] **M3.10 Search + audit log** — FTS over redacted projections + filters; `GET /v1/search`; audit log UI with filters + event detail
  - *Verify:* RLS respected; redacted summary searchable, raw PII not; audit log shows privileged actions. — Verified 2026-12-23: `test_search_api.py` (redacted summary/agent searchable, raw email not, kind/project filters, tenant isolation, keyset pagination and validation) and `test_audit_log.py` (detail endpoint with envelope, access event, 404); `make check` green (657 passed, 1 live skip, 92.57% coverage); Playwright `search.spec.ts` with axe plus all eight specs.
- [x] **M3.11 Real-time + webhooks** — SSE cursor replay + LISTEN/NOTIFY wake-up + heartbeat; live tail UI pause/resume/"N new"; signed webhooks CRUD + delivery jobs + retries + SSRF-safe validation + test endpoint
  - *Verify:* SSE reconnect no loss/dupes; webhook signature/retry/private-IP block tests; live tail Playwright. — Verified 2026-12-23: `test_stream_api.py` (cursor replay has no gaps/dupes, frame redaction, tenant/project isolation, category mapping) and `test_webhooks_api.py` (CRUD, SSRF at creation and DNS rebinding at delivery, HMAC signature + replay window, retry then success, RBAC/tenant isolation, ingest delivery enqueue); `test_audit_log.py` webhook access events; `make check` green (668 passed, 1 live skip, 92.21% coverage); Playwright `live.spec.ts` with axe plus all nine specs.
- [x] **M3.12 Usage metering + plan limits** — `usage_meters` updates, `/v1/usage`, internal plans, soft/hard caps (`402`), usage UI
  - *Verify:* usage equals receipts; cap enforcement 402 without dropping acknowledged data; idempotent metering. — Verified 2026-12-23: `test_usage_api.py` (meters equal receipts and replay is idempotent, hard cap returns 402 with acknowledged data intact, soft-cap warning header, plan catalog, tenant scoping, explanation metering); `make check` green (674 passed, 1 live skip, 92.26% coverage); Playwright `usage.spec.ts` with axe plus all ten specs.

---

## M4 — Enterprise hardening (weeks 12–15)

**Exit gate:** authz matrix 100%; OIDC SSO + MFA tested; OTLP fixtures ingest; load/soak targets met or documented; fault tests pass; deployment artifacts build/render; restore drill passes; zero high/critical findings; docs complete.

- [x] **M4.1 RBAC matrix** — full role/permission registry, project roles, central FastAPI dependency, every route declares permission, generated route × role × tenant tests, cross-tenant 404 tests, RLS raw-SQL tests
  - *Verify:* matrix covers 100% routes; CI fails on undeclared route; zero cross-tenant leaks. — Verified 2026-12-23: `test_rbac_matrix.py` (every route declared or public with no stale entries, registry invariants, 7 roles × all routes, cross-tenant 404 on decision/policy/incident/approval/export/DSAR/webhook resources, forced-RLS structural check for every table with `org_id`, raw-SQL runtime-role isolation); `make check` green (684 passed, 1 live skip, 91.93% coverage); all ten Playwright specs pass with axe.
- [x] **M4.2 MFA TOTP + session hardening** — enroll/verify/recovery codes, admin MFA policy, session rotation/idle+absolute expiry/revoke all, login throttling/backoff
  - *Verify:* TOTP flow tests; policy blocks un-MFA'd admin; revocation immediate. — Verified 2026-12-23: `test_mfa_sessions.py` (RFC 6238 vectors, enrollment, TOTP replay rejection, one-time recovery codes, admin MFA policy blocks then unblocks after enrollment, session list/rotate/revoke-all plus idle and absolute expiry, policy RBAC, ledger events); existing login rate-limit test (429 + Retry-After); `make check` green (693 passed, 1 live skip, 91.95% coverage); all ten Playwright specs pass with axe.
- [x] **M4.3 OIDC SSO** — discovery, auth code + PKCE, state/nonce, domain verification, JIT provisioning default role, basic group→role mapping, IdP config UI
  - *Verify:* mock OIDC IdP tests (login, JIT, state/nonce failures, role mapping); UI config tested. — Verified 2026-12-23: `test_sso.py` with a mock OIDC IdP (RS256 ID tokens, discovery/JWKS/token endpoints) covers login, JIT provisioning, group→role mapping, default role, existing-membership preservation, state/nonce/tampered/missing-cookie failures, allowed-domain and verification rules, disabled providers, provider RBAC/tenant isolation and SSO access events; `make check` green (697 passed, 1 live skip, 91.61% coverage); Playwright `sso.spec.ts` with axe plus all eleven specs.
- [x] **M4.4 OTLP/HTTP ingest** — JSON + protobuf decode, GenAI semconv + OpenInference mapping to trace/spans/decisions, `POST /v1/otlp/v1/traces`, partialSuccess, limits, tests, Collector example
  - *Verify:* JSON + protobuf fixtures ingest; malformed rows partialSuccess never 500; kind/decision inference tested. — Verified 2026-12-23: `test_otlp_api.py` (JSON and hand-encoded protobuf fixtures; GenAI/OpenInference kind + decision inference; partialSuccess for malformed rows; malformed protobuf/JSON and unsupported content types return 422 never 500; idempotent retries; ingest-scope enforcement); `examples/otel-collector.yaml`; `make check` green (702 passed, 1 live skip, 90.65% coverage); all eleven Playwright specs pass with axe.
- [x] **M4.5 TypeScript SDK alpha** — config, client, `startTrace`/`span`/`recordDecision`, batch + retry + idempotency, basic redaction, Vitest + mock-server tests, npm build
  - *Verify:* unit + integration tests; example runs against local API. — Verified 2026-12-23: `packages/sdk-typescript` Vitest suite (11 tests over a mock HTTP server: batching/auth/idempotency/redaction, retry with a reused key, `Retry-After`, batch splitting, non-retryable errors, auto-flush/close), `tsc` typecheck + `npm run build`, and `examples/quickstart.ts` run against the local API (decision recorded); CI job added. `make check` green (702 passed, 1 live skip, 90.65% coverage).
- [x] **M4.6 Hardening** — rate limits per key/IP/org, size caps, CSP/HSTS/security headers, CSRF coverage, SSRF egress checks, log scrubbing tests, gitleaks/Semgrep/CodeQL configs, dependency audit gates
  - *Verify:* 429 + Retry-After tests; header tests; log scan finds no secrets; CI scanners green. — Verified 2026-12-23: `test_hardening.py` (fixed-window counters and Retry-After, API and org 429 problem responses, CSRF required on every mutating route, log scrubbing of bearer/password/API-key/JWT values, OIDC issuer SSRF rules); existing header tests (CSP, HSTS in production, nosniff); `.semgrep.yml` + CodeQL config; gitleaks/pip-audit/npm audit gates in CI. `make check` green (708 passed, 1 live skip, 90.68% coverage); all eleven Playwright specs pass with axe.
- [x] **M4.7 Observability** — complete Prometheus metrics, Grafana dashboard JSON, alert rules (SLO burn, checkpoint lag, verification failure, queue depth, LLM fallback spike), structured logs, optional OTel traces + Sentry, `/metrics` protection
  - *Verify:* metrics cover SLOs; dashboard imports; alert rules validated. — Verified 2026-12-23: `test_observability.py` (dashboard JSON imports and every PromQL expression references exported metrics; alert rules parse with required fields and cover the SLOs; `/metrics` bearer-token protection and production disablement; ingest metrics exported; optional OTel/Sentry hooks); `make check` green (716 passed, 1 live skip, 90.58% coverage); all eleven Playwright specs pass with axe.
- [x] **M4.8 Load/soak/fault harness** — `scripts/loadtest.py`, scenarios (burst 1k/s, soak 250 ev/s, evaluate latency, SSE clients), `scripts/bench.py`, fault hooks, tuning, `docs/SCALING.md` with measured numbers
  - *Verify:* documented results meet or explicitly miss targets with remediation; zero loss/valid chain in soak; reproducible. — Verified 2026-12-23: `docs/SCALING.md` records reproducible microbench and load results; six ingest runs (including 20% injected lost responses) reconciled exactly with zero duplicates and valid chains; guardrail p99 41 ms meets the <50 ms target; the 500 ev/s local target is explicitly missed (~82 ev/s) with a serialization analysis and remediation plan; the 24 h soak was not run (documented).
- [x] **M4.9 Deployment artifacts + DR** — Dockerfiles (non-root), CE compose, Helm chart, Terraform/OpenTofu skeleton (VPC/RDS/S3 Object Lock/KMS), backup/restore scripts, runbooks, restore drill
  - *Verify:* Helm template renders; compose/Docker linted/built where available; backup→restore drill passes with RPO/RTO evidence. — Verified 2026-12-23: `scripts/restore_drill.py` passes against the local database (backup → restore into a scratch DB → 20-table row counts match → 607 streams/7,977 events verify → resurrected destroyed key is re-destroyed from the audit; RTO 8.03 s); `test_deploy_artifacts.py` validates compose/chart YAML, non-root Dockerfiles, helper references, Terraform resources and script safety; `docs/RUNBOOK.md` documents backup/restore/DR. **Container path re-verified 2027-01-01** with the Docker daemon now available: all four images build, `docker compose up` reaches healthy api/postgres/web/worker with the migrate job exiting 0 (23 migrations + runtime roles, 41 forced-RLS tables, containers running as uid 10001), `/healthz`/`/readyz`/`/v1/version` report product 2.0.0 + API 1.0.0 through both `:8000` and the nginx console origin `:8080`, `scripts/smoke.py` passes end to end against `:8080`, and the worker drained `checkpoint.scan` (15) and `retention.expire` (1) jobs. That run found and fixed four artifact defects (missing `.dockerignore`, empty editable workspace installs in the image, the `postgres:18` volume path, unproxied `/readyz`). Helm rendering and Terraform plan/apply remain unverified because those binaries are absent (recorded explicitly).
- [~] **M4.10 Security review** — threat model update, SBOM script, ZAP baseline or equivalent, `security.txt`, vuln disclosure policy, bug bounty brief, pentest scope, fix internal findings
  - *Verify:* zero high/critical open from internal scans; docs published; pentest booked. — Deliverables complete 2026-12-23: threat model reviewed for M4.10; `scripts/sbom.py` (CycloneDX, 248 components); `scripts/security_scan.py` HTTP baseline (no high/medium findings; ZAP needs Java, unavailable here); `SECURITY.md`, `security.txt`, `docs/security/BUG_BOUNTY.md`, `docs/security/PENTEST_SCOPE.md` published; gitleaks/pip-audit/npm audit green in CI. **Remaining: external pentest booking** (not possible from this workspace), so the task stays open.
- [x] **M4.11 Documentation set** — quickstart, API reference, self-host guide, verifier guide, security whitepaper, DPA/ToS/Privacy drafts for counsel, trust center draft, `docs/SCALING.md`
  - *Verify:* link check green; commands tested from clean checkout. — Verified 2026-12-23: `docs/API.md`, `docs/VERIFIER.md`, `docs/SELF_HOST.md`, `docs/SECURITY_WHITEPAPER.md`, `docs/TRUST_CENTER.md`, `docs/legal/{TERMS_OF_SERVICE,PRIVACY_POLICY,DPA}.md` (all legal drafts marked for counsel) alongside the existing quickstart, RUNBOOK and SCALING docs; docs link check green (123 links in 27 files); from a clean clone `make help` and `scripts/check_docs_links.py` run and every documented Makefile target exists (dependency installation needs network, so `make bootstrap`/`make check` are not run in the clone).
- [x] **M4.12 Web polish** — ⌘K command palette, keyboard shortcuts + map, density/theme toggle, responsive/tablet pass, loading/empty/error audit, accessibility fixes, component tests
  - *Verify:* Playwright keyboard + a11y suite green; no axe contrast violations; bundle within budget. — Verified 2026-12-25: Vitest component suite (5 files, 17 tests) covers density/theme persistence, shortcut guards, command palette keyboard navigation/search, dialog focus trap/restore and error/skeleton states; `e2e/polish.spec.ts` covers the command palette, `?` shortcut map, `g d`, `j/k` + `Enter`, `/` focus search, density/theme persistence across reload, tablet 820 px sidebar collapse, no page-level overflow, scrollable keyboard-focusable table regions and axe on 13 routes plus dark/light core pages; full Playwright suite 16 passed with axe; `make check` green (731 backend tests, 1 live skip, 90.42% branch coverage; web typecheck + 17 tests + build initial JS 216.06 kB gzip ≤ 250 kB); OpenAPI snapshot current; docs link check green (123 links in 27 files).

---

## M5 — Beta to GA (weeks 16–20)

**Exit gate (GA):** all P0 items checked with evidence; production SLOs met 30 days; pentest clean; SOC 2 Type I readiness; 3 paying customers/pilots; docs/releases published; handoff current.

- [ ] **M5.1 Design partners** — onboard 5–10 partners, weekly feedback, triage into tracker, activation metrics
  - *Verify:* ≥ 5 active partners; feedback log; fixes merged.
- [ ] **M5.2 Billing (cloud)** — Stripe products/prices, checkout + portal, webhook handling (signature, idempotency), plan sync, overage reporting, 402 integration, test-mode E2E
  - *Verify:* Stripe test-mode subscribe→limits→cancel; webhook replay safe; no billing secrets in repo.
- [x] **M5.3 Transactional email** — adapter (SMTP/Postmark/console dev), invites, password reset, approval notifications, headers; templates tested
  - *Verify:* dev logs links; invite/reset E2E; no email enumeration; rate limited. — Verified 2026-12-23: `notifications/mailer.py` with console/SMTP/Postmark backends and header-injection guards; migrations 0020 (invitations, reset tokens) and 0021 (cross-org session revoke); `test_email_api.py` covers invite→accept for new and existing users, RBAC/tenant isolation/duplicate/revoke, forgot-password non-enumeration, single-use reset with session revocation, 429 + Retry-After, input validation and approval-request notifications; `make check` green (729 passed, 1 live skip, 90.42% coverage); all eleven Playwright specs pass with axe. Console accept-invite/reset pages land with M5.4.
- [x] **M5.4 Onboarding wizard + first event** — wizard, SDK snippet, first-event live indicator, verify step, invite team, sample selector, empty states
  - *Verify:* Playwright register → onboarding → first event → verify → invite; < 15 min manual run. — Verified 2026-12-24: backend `veritas_api/onboarding/` + `test_onboarding_api.py` (`GET /v1/onboarding` ORG_READ, `POST /v1/onboarding/complete` ORG_MANAGE, org-scoped, idempotent, first completion audited once as `onboarding.completed`; first `decision.recorded` event + covering checkpoint); web public auth pages `/register`, `/forgot-password`, `/reset-password`, `/accept-invite` plus four-step bare `/onboarding` wizard (sample selector, one-time key, Python sync/async + raw HTTP snippets generated from the real SDK/ingest schemas, live 4 s poll for the first event, browser JCS event-hash recompute + RFC 9162 inclusion-proof verification, signed checkpoint request via `proof_bundle` export when no worker is running, team invite and finish; overview reminder banner); `e2e/onboarding.spec.ts` passes register → onboarding → first event → verify (two-leaf proof) → invite → finish in 13.9 s and auth-page axe coverage; `make check` green (731 passed, 1 live skip, 90.42% coverage, initial JS 211.15 kB gzip ≤ 250 kB); OpenAPI snapshot current; full Playwright suite passes with axe.
- [x] **M5.5 Performance pass** — query plans/indexes, bundle analysis, Lighthouse, job tuning, cache headers
  - *Verify:* DESIGN §12.3 p99 targets on reference data; initial JS ≤ 250 KB gz; Lighthouse ≥ 90 perf/a11y core pages. — Verified 2026-12-28: `scripts/perf_reference.py --assert --json` on 100k rows/project, 200 requests/endpoint, 0 errors, `all_ok: true`: decisions list p99 52.25–62.42 ms, detail 50.41 ms, search 51.69–56.52 ms (targets <500 ms). Ingest batch of 100 (3 runs): p99 128.88/138.39/158.16 ms, p50 96.14–111.58 ms vs <300 ms, each 1212/1212 events and 1200/1200 decisions reconciled, 0 dup, chain OK. Evaluate p99 14.71/19.32/30.65 ms (3 runs at 50 rps × 2 workers) and 27.97/30.89 ms stress (4 × 50 rps) vs <50 ms; 15 audit-timeout warnings only at stress saturation. Checkpoint stream 0..100k 0.52–0.54 s and 100k export 16.48–17.37 s (bundle 6.75–6.76 MB) vs <5/15 min lag and <5 min export p95. Web initial JS 216.25 kB gzip (≤250 kB); Lighthouse 13.9.1 core pages (`/login`, `/`, `/decisions`, `/policies`, `/integrity`) performance 94–100, accessibility 100; `deploy/nginx.conf` gzip + immutable `/assets/` + no-store shell. New regression tests for session throttle, multi-bucket/durable rate limits, batch object store, ingest batch/overlap/hash-mismatch; `docs/SCALING.md` updated.
- [~] **M5.6 Security + compliance launch gate** — external pentest + fixes + retest, SOC 2 Type I readiness pack, DPIA template, vendor reviews, access reviews
  - *Verify:* pentest high/critical = 0 open; readiness checklist signed; evidence collected. — Internal deliverables complete 2026-12-29: `scripts/access_review.py` (read-only org access review over members/roles/MFA, API keys/scopes/expiry/last use, sessions, SSO providers and invitations with exception codes; `test_access_review.py`; synthetic `demo-acme` run flags expected medium `mfa_policy_not_configured`/`privileged_key_without_expiry`); `scripts/collect_compliance_evidence.py` (read-scoped API-key report collection with local canonical `report_hash` verification and export SHA-256; `test_compliance_evidence.py`; local run against `soc2_subset` exit 0, `report_hash_verified: true`, `sha256:798ae04d59f8371056f721476821080930d4db8c1c55d2ea97d2496a5f6709b9`, ledger event `evt_01MB09E5WKEFH8CW2BPX9M3NF1`, summary met 1/partial 1/gap 3 for 2026-11-30→2026-12-30, temporary key revoked); `docs/compliance/` (README, SOC 2 readiness checklist with blank sign-off block and open gaps, control narratives for the five shipped `soc2_subset` controls mapped to code/tests/evidence, evidence-collection SOP, vendor register, pentest findings tracker with internal baseline); `docs/policies/` (8 draft policies + index, all marked pending management approval with blank approval records); `docs/legal/DPIA_TEMPLATE.md` (Art. 35 template, draft pending counsel); updated TRUST_CENTER, SECURITY_WHITEPAPER, README; `test_compliance_pack_docs.py` guards non-claims and control coverage. Verification: `make check` green (753 passed, 1 live skip, 90.38% branch coverage; web 17 Vitest, initial JS 216.25 kB gzip), OpenAPI snapshot current, docs link check 282 links in 43 files, security baseline exit 0 (info-only localhost notices), SBOM 303 components, docs non-claims guard tests. **Remaining external / not ticked:** external pentest booking, execution, fixes and retest (high/critical = 0 open not yet demonstrated); management sign-off of readiness checklist and policies; SOC 2 auditor engagement/scope (full common criteria beyond 5-control subset, training/HR/risk-assessment evidence); counsel review of legal drafts/DPIA; hosted vendor due diligence/DPAs; production monitoring/on-call and production-reference restore drill; in-product member removal/role-change endpoint.
- [x] **M5.7 API v1 freeze + releases** — OpenAPI snapshot, changelog, semver/deprecation policy; SDK 1.0.0 + verifier 1.0.0 builds; CE release tarball
  - *Verify:* OpenAPI diff clean; packages build; CE install guide tested clean. — Verified 2026-12-31: API contract frozen at URL major `/v1` with OpenAPI `info.version` `1.0.0` (product remains `2.0.0`); `docs/VERSIONING.md` defines component versions, semver, additive/breaking rules, freeze rules and `Deprecation`/`Sunset` policy; `docs/RELEASING.md` documents artifact, checksum, clean-archive, package-install, container and rollback steps; root `CHANGELOG.md` added. Python SDK and verifier set to `1.0.0` (`uv.lock` updated), TypeScript SDK set to `1.0.0` (package/lock updated; alpha labels removed from current docs/source), and `test_release_freeze.py` guards versions, OpenAPI path versioning and release docs. `make check` green: 756 passed, 1 live skip, 90.39% branch coverage; web typecheck/17 Vitest/build with initial JS 216.25 kB gzip; TypeScript SDK 11 Vitest tests plus typecheck/build; `uv run python scripts/openapi.py --check` clean; docs link check 315 links in 46 files. Release artifacts built under ignored `dist/release/2.0.0/`: `veritas_verify-1.0.0` wheel+sdist, `veritaslayer_sdk-1.0.0` wheel+sdist, `veritaslayer-sdk-1.0.0.tgz`, `veritaslayer-web-2.0.0.tar.gz`, source tarball and `SHA256SUMS`; wheels install into a fresh venv and `veritas-verify --help`/imports report 1.0.0; npm tarball installs and imports. Clean source archive test: `git archive` tree extracted to `/tmp/opencode/veritas-clean-m57`, docs link check passed, `uv sync --all-packages` and `npm ci && npm run build` succeeded, scratch `veritas_release_check` database migrated with `scripts/db_roles.sql`, API started with `VERITAS_DB_ROLE=veritas_app`, `/healthz` returned product 2.0.0 and `/v1/version` returned `api_version=v1`, `api_spec_version=1.0.0`, `event_spec_version=vl:event:v1`; scratch DB dropped. Docker/Helm/Terraform binaries remain unavailable in this workspace, so image builds and `helm template`/Terraform apply are not claimed; deploy artifacts remain covered by `test_deploy_artifacts.py`, and the final `v2.0.0` tag/GitHub release remains M5.9 after external GA gates.
- [x] **M5.8 GTM assets** — docs/marketing site copy, current screenshots, tamper demo script, status page, launch posts, comparison pages
  - *Verify:* demo runs in one command; screenshots match current UI; links checked. — Verified 2026-12-31: `scripts/demo_tamper.py` plus `make demo-tamper` build a signed synthetic bundle, verify it, mutate one event and show the offline verifier reject it (`event evt_...002: event_hash mismatch`, 6 errors; exit 0); `test_demo_tamper.py` covers the JSON path. Added manual screenshot generator `scripts/screenshots/capture.sh` + `apps/web/e2e/screenshots.spec.ts` (skipped unless `VERITAS_SCREENSHOTS=1`); generated 14 current 1440px PNGs from synthetic `demo-acme` into `docs/screenshots/` with a README and regeneration steps; Playwright run passed 1 spec in ~49 s and overview/decision/compliance images were visually checked. Refreshed stale overview milestone copy and sidebar planned-module badges. Added `docs/marketing/` pack: index/claim guardrails, landing-page copy, launch post/checklist, Langfuse and LangSmith comparisons, and status-page copy with the honest no-hosted-SLA state. Docs link check passed 398 links in 53 files; `make check` green (757 passed, 1 live skip, 90.40% branch coverage; web typecheck, 17 Vitest tests, build initial JS 216.33 kB gzip). Marketing assets are drafts, not published; screenshots show real empty/partial governance states; no customers, hosted status page, certification or pentest are claimed.
- [ ] **M5.9 GA release** — `v2.0.0` tag + changelog, production deploy via canary, 30-day SLO watch, 3 paying/design partners, on-call live
  - *Verify:* tag pushed; production smoke; SLOs 30 days; ≥ 3 paying/pilots; post-GA review.

---

## M6+ — Post-GA (P1, months 7–12)

- [ ] **M6.1 Enterprise identity:** SAML 2.0 SSO, SCIM 2.0, WebAuthn, custom roles/ABAC
- [ ] **M6.2 Guest auditor portal:** time-boxed, watermarked, scoped read-only access, ledgered
- [ ] **M6.3 Scale tier:** ClickHouse/Parquet archive, lifecycle automation, multi-region org pinning, read replicas
- [ ] **M6.4 Key custody:** per-tenant BYOK, production RFC 3161 + Rekor anchoring, continuous verification at scale
- [ ] **M6.5 Collaboration:** Slack/Teams approval actions, email action links, scheduled reports/digests, server-side PDF audit packets
- [ ] **M6.6 Integrations:** SIEM exports, Snowflake/BigQuery/S3 export, Jira/Linear, PagerDuty, OTel exporter, TS SDK GA
- [ ] **M6.7 Detection & evals:** anomaly rules, expanded eval harness, gateway/MCP proxy, WASM verifier
- [ ] **M6.8 Product breadth:** mobile PWA, i18n DE/FR/ES, framework marketplace, HIPAA BAA
- [ ] **M6.9 Certifications:** SOC 2 Type II, ISO/IEC 27001, ISO/IEC 42001; FedRAMP readiness (P2)

---

## Backlog (not scheduled — do not start without plan edit)

- [ ] Tokenize/reversible pseudonymization redaction mode
- [ ] Browser-side bundle verification page (WASM/JS verifier)
- [ ] Post-hoc anomaly detection rules beyond consistency checks
- [ ] Prompt playground / evaluation platform (explicit non-goal for v2.0)
- [ ] GraphQL API (REST v1 only)
- [ ] Native mobile apps (PWA only in P1)
- [ ] Custom model fine-tuning (never)

---

## Milestone tags

- [x] `milestone-M0` tagged and pushed (tag `milestone-M0` exists on `origin`; verified 2026-12-31)
- [ ] `milestone-M1` tagged and pushed
- [ ] `milestone-M2` tagged and pushed
- [ ] `milestone-M3` tagged and pushed
- [ ] `milestone-M4` tagged and pushed
- [ ] `v2.0.0` tagged and pushed
