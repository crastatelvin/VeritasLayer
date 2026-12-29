# SOC 2 Type I control narratives (selected criteria)

**Draft for management, auditor and counsel review — not an audit report or a
certification.** This document describes how the shipped `soc2_subset`
framework controls are designed and operated, where the supporting code and
tests live, and what evidence the compliance center records. It covers only the
five controls in
[`apps/api/veritas_api/compliance/frameworks/soc2.yaml`](../../apps/api/veritas_api/compliance/frameworks/soc2.yaml);
a full SOC 2 Type I scope requires auditor scoping and additional organisational
controls.

## System description (summary)

VeritasLayer is a verifiable evidence layer for AI decisions. The runtime is a
modular monolith: a FastAPI API process, a worker process and PostgreSQL 18
(ledger, projections, jobs, governance tables), with write-once object storage
for encrypted payloads/exports and KMS/Vault or local key files for keys. The
web console is a Vite/React SPA; `packages/verifier` provides offline
verification; Python and TypeScript SDKs emit events. The default explanation
path uses a deterministic template with no external LLM.

Key architectural controls:

- Append-only, hash-chained ledger streams with signed Merkle checkpoints.
- Forced row-level security (RLS) on tenant tables and a runtime database role
  (`veritas_app`) without `BYPASSRLS`.
- A central RBAC/permission registry with fail-closed route enforcement.
- Default-on structured redaction; per-event encryption; crypto-shredding for
  erasure with verifiable tombstones.
- A compliance center that computes automated evidence observations for a
  requested period, stores signed manual attestations and produces
  hash-committed reports linked to governance ledger events.

## Control evidence model

| Mechanism | Location | What it produces |
|---|---|---|
| Framework pack | `apps/api/veritas_api/compliance/frameworks/soc2.yaml` | Five controls with automation keys and evidence expectations |
| Catalog sync | `apps/api/veritas_api/compliance/catalog.py` | Idempotent load of versioned framework packs at startup/test/seed |
| Automated checks | `apps/api/veritas_api/compliance/checks.py` | `met` / `partial` / `gap` observations with counts, freshness and references |
| Service | `apps/api/veritas_api/compliance/service.py` | Period assessment, persistence (`control_evidence`), signed attestations, report hashing, ledger/access events |
| Routes | `apps/api/veritas_api/compliance/routes.py` | `GET /v1/frameworks`, `GET /v1/compliance/controls`, `POST /v1/compliance/controls/{id}/attest`, `POST /v1/compliance/reports` |
| Schema | `db/migrations/0012_compliance.sql` | Global catalog tables; tenant-scoped forced-RLS `control_evidence` |
| UI | `/compliance` (web route) | Framework tabs, controls/gaps, evidence drawer, attestation form, report download |
| Tests | `apps/api/tests/test_compliance.py`, `test_compliance_checks.py`, `test_compliance_evidence.py`, web Playwright compliance spec | Catalog, checks, attestation signature/expiry, report hash, RBAC, tenant isolation, evidence script hash verification |

Automated checks run against the organization's own data and only observe
whether evidence exists in the requested period. A manual attestation is signed
by a human (Owner, Admin or Auditor session only; API keys cannot attest) over
the canonical payload with the organization's signing key, records the
narrative hash and expires after its `expires_at`. Automation status takes
precedence where a check exists; C1.2 has no automated check and depends on a
valid signed attestation. Reports include `report_hash` and the ledger event id
of `compliance.report_generated`; the evidence script independently recomputes
the hash.

---

## CC6.1 — Logical access and audit logging

**Criterion as shipped.** Logical access is restricted to authorized users and
privileged actions are recorded in a tamper-evident audit stream.

**Design and operation.**

- *Authentication.* Argon2id password hashes; opaque sessions stored hashed
  with CSRF protection, idle/absolute expiry, rotation and revoke-all; TOTP MFA
  with replay protection and one-time recovery codes; per-organization
  `mfa_required_roles` policy enforced as a restricted session that permits
  enrollment only; OIDC SSO with PKCE, state/nonce checks, RS256 verification,
  allowed-domain enforcement and JIT role mapping that never grants Owner.
  Login attempts are rate limited. See `apps/api/veritas_api/identity/`,
  `db/migrations/0017_mfa_sessions.sql` and `0018_sso.sql`/`0019_sso_org_lookup.sql`.
- *Authorization.* The central registry in
  `apps/api/veritas_api/identity/permissions.py` defines the permission enum,
  role-to-permission maps (Owner, Admin, Compliance Officer, Approver,
  Developer, Auditor, Viewer), project grants, API-key scope requirements and
  `ROUTE_PERMISSIONS` for every non-public route. An application dependency
  (`enforce_route_permission`, wired in `main.py`) fails closed on undeclared
  routes and enforces MFA restrictions. Human-only actions (approval decisions,
  compliance attestations) reject API keys. Tests:
  `apps/api/tests/test_rbac_matrix.py`.
- *Tenant isolation.* Forced RLS with `USING` and `WITH CHECK` policies on
  tenant tables; runtime role separation and grants in `scripts/db_roles.sql`;
  parameterized SQL only. Tests cover cross-tenant 404s and raw-SQL isolation in
  `test_rbac_matrix.py` and `test_db_integration.py`.
- *API keys.* Shown once, stored as peppered hashes with scopes, optional
  project binding, optional expiry and revocation (`identity/service.py`,
  `routes.py`, `PUT/DELETE /v1/api-keys`). Key management emits access events.
- *Audit logging.* Privileged actions append `access.logged` events to the
  `access` ledger stream (for example login/SSO, MFA policy, API-key lifecycle,
  sessions, invitations/members, exports, payload reveal, policy changes,
  compliance attestations/reports and data-subject actions). The audit log
  endpoint (`GET /v1/audit-log`) is itself audited (`audit-of-auditors`).

**Automated evidence (`access_audit`).** Counts `access.logged` events and
distinct actions in the `access` stream for the period, plus the most recent
event references. `met` when at least one access event exists; `gap` when none
exist.

**Manual evidence and review.** Run `scripts/access_review.py` quarterly and
before the observation date; have an Owner/Admin review and disposition
exceptions (see [Evidence collection](./EVIDENCE_COLLECTION.md)). The
compliance report captures the automated observation and any attestation; the
access-review packet and reviewer disposition are retained as supporting
evidence.

**Gaps / limitations.** There is no in-product member role-change or removal
endpoint; offboarding is an operator-assisted, reviewed change and is tracked as
a gap. Organizations must configure `mfa_required_roles`; the access review
flags `mfa_policy_not_configured` when privileged members exist without it.
The access-review script requires an operator read-only database connection and
does not replace human review.

---

## CC7.2 — System monitoring and anomaly evidence

**Criterion as shipped.** System components are monitored to detect anomalies
and evidence of operational activity is retained.

**Design and operation.**

- *Metrics and alerting.* Prometheus metrics cover ingest, batches, queue
  depth, webhook deliveries, verification failures, LLM fallback, SSE
  connections and policy evaluations; Grafana dashboard and Prometheus alert
  rules live in `ops/grafana/` and `ops/prometheus/` and are validated against
  exported metric names by `apps/api/tests/test_observability.py`. `/metrics`
  requires a bearer token in production and is disabled by default without one.
- *Health and logs.* `/healthz` and `/readyz` endpoints; structured JSON logs
  with secret-scrubbing tests (`test_log.py`, `test_hardening.py`); request IDs
  and RFC 9457 errors aid investigation.
- *Optional telemetry.* OpenTelemetry and Sentry hooks are off by default
  (`observability.py`) and are treated as vendors if enabled; the console sends
  no telemetry.
- *Operational evidence.* Decision, trace, explanation and policy-evaluation
  records persist in the database/ledger; compliance checks read them. The
  incident register records post-market incidents with EU AI Act deadline
  clocks for customers that use it.

**Automated evidence (`monitoring_metrics`).** For the period, counts decisions,
explanations, policy evaluations and error traces. `met` when decisions are
present and at least one explanation or policy evaluation exists; `partial` when
decisions exist without explanations/evaluations; `gap` when no decision
activity exists. Includes the freshest decision timestamp.

**Manual evidence and review.** Retain the compliance report, operational
dashboards/alerts configuration, incident records and, once available,
monitoring/on-call response records and review minutes.

**Gaps / limitations.** Production monitoring history, alert routing to an
on-call rotation and incident-response records from a live hosted environment
do not yet exist (GA readiness items in `docs/TRACKER.md`). The check measures
activity evidence, not uptime or whether alerts were acted on.

---

## CC8.1 — Change management for governance policies

**Criterion as shipped.** Changes to policies and governance logic are
authorized, tested and recorded through a versioned lifecycle.

**Design and operation.**

- *Governance policy lifecycle.* Policies and immutable versions live in
  `policies`/`policy_versions` (`db/migrations/0008_policies.sql`).
  `apps/api/veritas_api/policy/service.py` enforces versioning and a two-person
  activation rule: the activating user must differ from the version author, and
  activation, retire and rollback transitions are ledgered with access events,
  `policy.changed` notifications and transactional consistency. Simulation runs
  (`policy_simulations`, `0009_policy_simulations.sql`) allow dry runs against
  ad-hoc contexts or historical decisions without writing ledger events.
- *Policy engine safety.* The sandboxed CEL engine (`policy/`) enforces AST,
  size, depth, list, time and timeout limits with no Python `eval`.
- *Software change control.* All code/migrations are in Git with Conventional
  Commits and `Refs:` trailers, reviewed in pull requests where a second person
  is available, and gated by `.github/workflows/ci.yml` (ruff/mypy/pytest with
  coverage on Postgres 18, `pip-audit`, web typecheck/Vitest/build/npm audit,
  TypeScript SDK checks, gitleaks, docs link check). Migrations are numbered,
  forward-only and tested from an empty database; runtime grants are separate
  in `scripts/db_roles.sql`. Lockfiles, pinned action SHAs, SBOM generation,
  Semgrep and CodeQL configurations support the supply chain.
- *Compliance framework packs.* Versioned YAML packs sync idempotently through
  `compliance/catalog.py`; control changes follow the same code review path.

**Automated evidence (`policy_governance`).** Lists active policy versions;
counts policy evaluations, versions activated in the period and the latest
evaluation timestamp. `met` when an active policy version exists and at least
one evaluation is recorded in the period; `partial` when active versions exist
without a period evaluation; `gap` when no active version exists.

**Manual evidence and review.** The compliance report captures the automated
observation; supporting evidence includes policy version history/ledger events,
simulation results, CI check runs for the relevant commits, migration files and
release records. Attestation narrative should reference the review period's
governance changes.

**Gaps / limitations.** The automated check covers tenant governance policies,
not every application code change. CI gates and branch-protection settings must
be evidenced from GitHub settings/check runs; organisational review of changes
is a management process that is not fully automated.

---

## A1.2 — Availability and checkpoint coverage

**Criterion as shipped.** Ledger evidence is checkpointed and signed so
completeness and integrity can be verified for the period.

**Design and operation.**

- *Checkpointing.* The worker creates signed Merkle checkpoints per stream on
  the configured interval/threshold (`ledger/checkpoints.py`, jobs), linking
  checkpoints into a chain with Ed25519 or ECDSA P-256 signatures. Streams are
  hash-chained; exports and the offline verifier detect alteration, reorder,
  truncation, missing tombstones and forged checkpoints.
- *Availability operations.* Backup/restore scripts (`scripts/backup.sh`,
  `scripts/restore.sh`), restore drill (`scripts/restore_drill.py`), runbook
  (`docs/RUNBOOK.md`), deployment artifacts (compose, Helm, Terraform skeleton)
  and restore procedure that replays append-only key-destruction audit before
  serving traffic. Local drill evidence is recorded in the tracker/handoff.
- *Monitoring.* Checkpoint lag/staleness alerts, queue-depth and API error-burn
  alerts; jobs use leases with `FOR UPDATE SKIP LOCKED`; repeated checkpoint
  runs are idempotent.

**Automated evidence (`checkpoint_coverage`).** For every stream with events in
the period, compares the head sequence to the highest checkpointed sequence.
`met` when all such streams are covered; `partial` when some are covered; `gap`
when none are covered or there are no streams with period events. Reports
checkpoint counts and freshness.

**Manual evidence and review.** Retain the compliance report, executed
`restore_drill.py` output (row counts, chain/stream verification, key
destruction replay, RTO), backup/restore configuration and incident records.
The Business Continuity Policy (draft) defines RTO ≤ 1 hour and RPO ≤ 5
minutes targets for production.

**Gaps / limitations.** Local drill timings do not establish production
RTO/RPO. A production-reference restore drill, live WAL/PITR configuration
evidence and 30-day SLO history are required before GA. Checkpoint coverage
depends on the worker running; delays appear as stale/uncovered streams.

---

## C1.2 — Confidentiality and data handling review

**Criterion as shipped.** Confidential data handling practices are documented,
reviewed and supported by redaction and retention controls.

**Design and operation.**

- *Data governance.* [`docs/security/DATA_MAP.md`](../security/DATA_MAP.md)
  inventories data categories, flows, storage, retention, encryption and
  access; policies in [`docs/policies/`](../policies/README.md) define
  classification, retention, vendor review and acceptable use (drafts pending
  approval).
- *Encryption and isolation.* AES-256-GCM per-event payload encryption with
  tenant DEK/KEK wrapping, write-once object storage, TLS/cookie/security
  headers, forced RLS, redacted projections/search/live frames, secret scrubbing
  in logs.
- *Data lifecycle.* Per-event retention resolution (Free 30 days, Business 365
  days, Enterprise contract; 180-day high-risk floor when enabled), legal holds,
  DSAR access/erasure with two-person approval where configured, crypto-shredding
  with verifiable tombstones, restore replay of key destructions.
  (`data_lifecycle/`, `db/migrations/0013_data_lifecycle.sql`.)
- *Vendor and privacy controls.* No telemetry in the console; optional LLM
  providers require configuration and use redacted evidence; vendor register
  and review policy (draft); privacy/DPA drafts; DPIA template.

**Automated evidence (`automation_key: null`).** There is no automated check
for C1.2. It is `gap` unless a valid signed human attestation is recorded in the
compliance center (Owner, Admin or Auditor session). Attestation requires a
narrative, an active member owner and an expiry; expired attestations revert
the control to gap/stale.

**Manual evidence and review.** At each review, the attestor confirms the
data-handling practices remain accurate for the period, references the data map
version, access review outcome, vendor register status, retention/DSAR
configuration and encryption/key-custody exceptions, and records a narrative.
Supporting artefacts: data map, access review packet, vendor register,
restore-drill output, DSAR/retention tests (`test_data_lifecycle.py`) and
encryption tests (`test_crypto.py`).

**Gaps / limitations.** Vendor due diligence/DPAs, policy approvals and counsel
review of privacy/DPA are pending. Community Edition local key custody is
weaker than cloud KMS; production requires KMS/Vault and explicit local-key
opt-in otherwise. Retention windows for logs/metrics/backups and legal values
are pending finalisation. Attestation quality depends on the owner's review;
the system records the signed assertion, not the underlying truth.

---

## Criteria outside the in-product subset

The following SOC 2 common criteria are **not** implemented as in-product
control packs and must be covered by organizational policies/evidence and
auditor scoping:

- Governance, board/management oversight, code of conduct, HR onboarding and
  training, risk assessment, communication and vendor management (CC1–CC5, CC9).
- Logical/physical access to offices and infrastructure, environmental controls
  and infrastructure provisioning controls (operated by the cloud provider in a
  hosted deployment; not applicable to local CE in the same way).
- Full incident response evidence and business continuity test history.

The [readiness checklist](./SOC2_READINESS_CHECKLIST.md) records these as open
organisational items rather than treating the in-product pack as complete SOC 2
coverage.
