# VeritasLayer v2 — Detailed Design

**Status:** Approved for implementation · **Version:** 2.0 · **Date:** 2026-12-21
**Owner:** Crasta Telvin · **License:** Apache-2.0
**Companions:** [`IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) · [`TRACKER.md`](./TRACKER.md) · [`CONVENTIONS.md`](./CONVENTIONS.md) · [`HANDOFF.md`](./HANDOFF.md) · [`adr/README.md`](./adr/README.md)

> This document is the authoritative design for rebuilding VeritasLayer from the legacy v1
> prototype (`master@1596d6a`) into a production-grade evidence layer for AI decisions.
> Where this document and the legacy README disagree, this document wins.

---

## Table of contents

1. [Overview and goals](#1-overview-and-goals)
2. [Ground truth: the target environment](#2-ground-truth-the-target-environment)
3. [Users, roles and permissions](#3-users-roles-and-permissions)
4. [Domain model and database schema](#4-domain-model-and-database-schema)
5. [Canonical model, hashing and the verifiable ledger](#5-canonical-model-hashing-and-the-verifiable-ledger)
6. [System architecture](#6-system-architecture)
7. [Technology stack](#7-technology-stack)
8. [API contract](#8-api-contract)
9. [Feature specifications](#9-feature-specifications)
10. [UI/UX design](#10-uiux-design)
11. [Security and privacy model](#11-security-and-privacy-model)
12. [Performance, reliability and scale](#12-performance-reliability-and-scale)
13. [Testing and verification](#13-testing-and-verification)
14. [Operability and deployment](#14-operability-and-deployment)
15. [Business model summary](#15-business-model-summary)
16. [Risks and open decisions](#16-risks-and-open-decisions)
17. [Definition of done and glossary](#17-definition-of-done-and-glossary)

---

## 1. Overview and goals

### 1.1 What v1 was, and why it is being replaced

v1 (`master@1596d6a`) is a 500-line demo: a FastAPI backend with SQLite + ChromaDB + Gemini, a Python decorator SDK, and one React page. It proves the idea and nothing else. Verified defects that motivate the rebuild:

| # | v1 defect | Evidence |
|---|---|---|
| 1 | PII redaction runs regex over serialized JSON; the API-key pattern cannot match quoted JSON keys | verified: `"api_key": "sk-…"` passes through unredacted |
| 2 | SDK decorator only works on async functions; the README example is sync and raises `TypeError` | `sdk/logger.py` vs `README.md` |
| 3 | `sqlite3` is listed in `backend/requirements.txt`; it is not a PyPI package, so install fails | `pip install -r backend/requirements.txt` |
| 4 | "Immutability" is SQLite triggers only; DB owner can drop them, no hashes, no checkpoints, no proofs, no external verification | `backend/main.py` |
| 5 | "Reasoning reconstruction" invents an explanation from an LLM and returns a hard-coded `faithfulness_score: 0.95` | `backend/main.py` |
| 6 | No authentication, CORS `*`, unauthenticated `/logs`, `/explain`, and no tenant isolation | `backend/main.py` |
| 7 | Fire-and-forget HTTP from SDK; no spool, retries, idempotency, or delivery guarantee | `sdk/logger.py` |
| 8 | Frontend uses a hard-coded API base, three static graph nodes, client-side filtering only, and leftover Vite template files | `frontend/src/App.jsx` |
| 9 | README claims Gemini 1.5 Flash and 2.5 Flash, "hardware-level triggers", "semantic search", and an MIT license with no `LICENSE` file | `README.md` |
| 10 | `docker-compose.yml` mounts `./backend/data:/app/data` but the app never writes there; no migrations, no backups | repo |

The rebuild keeps the name and the mission — **make AI decisions explainable and provable** — and replaces every component, claim and workflow with something that survives an auditor, a penetration test and a production incident.

### 1.2 What v2 is

**VeritasLayer is the verifiable evidence layer for AI decisions.** It records consequential agent decisions, proves the record has not been altered, explains decisions with citations to recorded evidence, and gives risk, compliance and audit teams the workflows and exportable proof they need.

Three pillars, in build order:

1. **Verifiable Ledger** — append-only events, per-stream hash chain, Merkle checkpoints, signed with keys the application cannot silently replace, WORM-backed payloads in production, and an open-source offline verifier that trusts no VeritasLayer server.
2. **Evidence-Grounded Explainability** — every explanation is built from an evidence pack, cites evidence IDs, is verified against the cited evidence, abstains when evidence is insufficient, and is labelled as observed, inferred or attested. A deterministic template explainer works with **zero LLM keys**.
3. **Governance Workflows** — policy-as-code guardrails, human approvals, incident management with regulatory clocks, framework-to-control evidence mapping, retention, legal hold, DSAR and crypto-shredding, audit-of-auditors, and verifiable audit packets.

**Positioning.** LLM observability tools (Langfuse, LangSmith, Arize, Braintrust, Galileo) answer *"what happened and how is my app performing?"*. GRC platforms (Credo AI, Holistic AI, IBM watsonx.governance, OneTrust) collect policy paperwork. VeritasLayer answers *"can you prove what the AI decided, why, who approved it, and that nobody changed the record?"* — and interoperates with observability through OpenTelemetry rather than competing on tracing UI.

**Business shape.** Open-core: SDKs, OTel exporter, verifier CLI, policy DSL spec and single-node Community Edition are Apache-2.0; the hosted multi-tenant platform and enterprise governance features (SSO/SAML/SCIM, compliance packs, HA, support, BYOK, VPC) are commercial.

### 1.3 No-loophole invariants

These are system properties, not aspirations. Each has a named automated test family (Section 13).

| ID | Invariant | Enforced by | Fails CI if |
|---|---|---|---|
| **I1** | An event is acknowledged (`2xx`) only after it is durably chained in Postgres and its encrypted payload exists in object storage; no acknowledged event is lost or silently mutated | Ingest transaction + object store write-before-commit + idempotency keys | kill/failover fault injection loses or duplicates an acknowledged event |
| **I2** | Any modification, deletion, reordering, truncation or forgery of ledger events, checkpoints, payloads or bundles is detected by the offline verifier without trusting VeritasLayer servers | Hash chain, Merkle proofs, pinned signing keys, WORM payload hashes | any tamper mutation passes verification |
| **I3** | No explanation is presented as fact without evidence references; unsupported claims are removed or the system abstains | Evidence-pack citation check + entailment/structural verification + abstention state | uncited claim reaches a stored explanation |
| **I4** | Every privileged action — login, read of sensitive payload, export, decrypt/reveal, policy activation, key rotation/destruction, membership/role change, break-glass — is appended to the ledger | `access` and `governance` streams + middleware/service hooks | privileged route performs no access event |
| **I5** | Erasure or retention expiry never breaks the chain: per-event payload keys are destroyed and a tombstone is appended; metadata and hashes remain | Per-event DEK wrapped by tenant KEK + `data.erased` / `retention.expired` events | erased subject leaves undecryptable payload without tombstone, or chain verification fails |
| **I6** | Every authorization decision is enforced server-side and covered by a route × role × tenant test matrix | Central permission dependency + RLS + generated matrix tests | any route lacks a test or leaks across tenants |
| **I7** | Switching LLM provider or running with no provider never changes the canonical schema, API, stored ledger, or UI contract; every explanation records its actual provider/model/mode | Provider adapter interface + normalized output schema + conformance suite | provider-specific field leaks into API/DB or zero-key mode breaks explain flow |
| **I8** | Any coding agent or human can resume from repository state alone: docs, tracker, handoff and tests are the only source of truth | `AGENTS.md` + `HANDOFF.md` + `TRACKER.md` + commit protocol | handoff is stale vs last commit, or a checked box has no passing test |

### 1.4 Scope

**In scope for v2.0 (GA):** multi-tenant ledger, SDK capture, redaction, verifier, evidence-grounded explanations, policies, approvals, incidents, compliance center, retention/legal hold/DSAR, RBAC, MFA, OIDC SSO, audit log, search, real-time live tail, exports, signed webhooks, usage metering, Community Edition, deployment artifacts.

**Explicit non-goals for v2.0:** general APM/observability UI, prompt playground, model training/fine-tuning, full GRC replacement, content-moderation classifier, blockchain/token, mobile native apps, on-prem hardware appliance, FedRAMP. Each is revisited only after GA.

---

## 2. Ground truth: the target environment

Verified on the build machine on 2026-12-21 before any design choice was locked:

| Capability | Verified state | Consequence |
|---|---|---|
| PostgreSQL | 18.7 server and client binaries at `/usr/bin`; `vector` 0.8.7, `pg_trgm`, `pgcrypto` available | Postgres is the system of record, queue, rate limiter and search index; no broker required |
| Docker / Podman | **absent** | dev, tests and Community Edition must run natively; container/Helm artifacts are optional deployment outputs |
| Python | 3.14.10; `uv` 0.14.0 | single Python workspace, locked, editable installs |
| Node | 26.15.0; npm 12.2.3; no pnpm/bun | npm workspaces/plain npm only |
| Playwright | Chromium 1255/1260 cached | real browser E2E and screenshots are available |
| LLM API keys | **not set** | the product must be fully useful with zero keys; deterministic explainer is the default |
| Hardware | 6 cores, 23 GB RAM, ~151 GB free on `/home` | benchmarks up to 1,000 events/s are testable locally |
| Remote | `origin` = `github.com/crastatelvin/VeritasLayer`, default branch `master`, `gh` authenticated | commits are pushed continuously |

**The rule this creates.** Every feature must be provable on a clean machine with **no Docker, no broker and no API key**. Production adds managed object storage, KMS and horizontal scale; none of those may be required to run, test or demo the product locally.

**Storage abstraction.** `ObjectStore` has two implementations: `LocalFSStore` (content-addressed files under `.data/objects`, write-once semantics via `O_CREAT|O_EXCL`, fsync and read-only permissions) and `S3Store` (S3-compatible with Object Lock Compliance mode, versioning and lifecycle rules). `LocalFSStore` is tamper-**evident** through hashes and checkpoints, not tamper-**proof** against the host root; production WORM is what provides the stronger guarantee, and the design says so in the UI and docs.

**Crypto abstraction.** `KeyProvider` and `Signer` have local file implementations (keys under `.data/keys`, mode `0600`, generated on first run) and production KMS/Vault implementations. Local keys are for dev/CE; production requires external key custody.

---

## 3. Users, roles and permissions

### 3.1 Personas and primary surfaces

| Persona | Job to be done | Primary surfaces |
|---|---|---|
| AI / backend engineer | Instrument an agent in minutes; debug decisions; keep observability tools | SDK, quickstart, decisions feed, decision detail, trace explorer |
| ML platform / MLOps | Standardize agent registry, capture policy, sampling, budgets, exports | Agents, settings, usage, API |
| Compliance / risk officer | Map controls to evidence, find gaps, own attestations, export audit packets | Compliance center, reports, retention, incidents |
| Internal auditor | Independently verify records, search, download proofs | Decisions, Integrity center, verifier CLI, audit log |
| External auditor / regulator | Review a scoped set of decisions without a full account | Time-boxed guest portal, watermarked read-only view, offline bundle |
| Human approver / reviewer | Decide with full context and an SLA, from web or Slack/email | Approvals inbox, decision detail, signed action links |
| Security engineer | SSO, roles, keys, audit-of-auditors, SIEM export, break-glass | Admin, audit log, keys, integrations |
| General counsel / executive | Know posture, open incidents, deadlines | Overview, incidents, weekly digest |
| DPO | Handle access/erasure requests without breaking the audit trail | DSAR workflow, legal holds, retention |
| SRE / operator | Keep ingest, checkpoints, jobs and storage healthy | Ops console, `/metrics`, status page, runbooks |

### 3.2 Role model

Roles are **org-scoped** with optional project grants. Effective permission = org role permissions ∪ project role permissions. Owner is unique per org and cannot be removed while it is the last Owner. All checks are server-side; the UI only hides what the API already denies.

| Capability | Owner | Admin | Auditor | Approver | Developer | Viewer | Guest Auditor |
|---|---|---|---|---|---|---|---|
| Manage org, billing, delete org | ✓ | — | — | — | — | — | — |
| Manage members, roles, SSO, API keys | ✓ | ✓ | — | — | — | — | — |
| Read decisions, traces, explanations | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | scoped |
| Ingest events / manage agents | ✓ | ✓ | — | — | ✓ | — | — |
| Reveal unredacted payloads | ✓ | ✓ | — | ✓* | — | — | — |
| Request explanations | ✓ | ✓ | ✓ | ✓ | ✓ | — | — |
| Author / activate policies | ✓ | ✓ | — | — | author only | — | — |
| Decide approvals | —† | ✓ | — | ✓ | — | — | — |
| Manage incidents | ✓ | ✓ | view | — | ✓ | — | — |
| Manage compliance controls / attestations | ✓ | ✓ | attest | — | — | — | — |
| Export bundles / audit packets | ✓ | ✓ | ✓ | — | ✓ | — | — |
| Manage retention, legal hold, DSAR | ✓ | ✓ | view | — | — | — | — |
| View audit log | ✓ | ✓ | ✓ | — | — | — | — |
| Break-glass (two-person) | ✓ | ✓ | — | — | — | — | — |

\* Only for decisions they are assigned to review. † Owner can decide only if also granted an approver project role; separation of duties is enforced in code, not by convention. Guest Auditor is a time-boxed, read-only, watermarked grant scoped to specific projects/decisions; every view is ledgered.

**Separation of duties.** A requester cannot approve their own request; a policy author cannot activate a production policy version without a second Admin/Owner (configurable; enforced server-side); DSAR erasure requires DPO/Admin + Owner approval when the tenant enables four-eyes.

---

## 4. Domain model and database schema

### 4.1 Tenancy hierarchy

`organizations` (tenant + billing boundary) → `projects` (data boundary; RLS scope) → `environments` (`production`, `staging`, or custom). Every tenant-owned row carries `org_id` and, where applicable, `project_id`. The application connects as a non-superuser role without `BYPASSRLS`; each transaction sets `app.org_id` via `set_config('app.org_id', $1, true)`. RLS policies filter on `org_id = current_setting('app.org_id')::uuid`; a query-layer repository always scopes by org as defense in depth. Migrations run under a separate owner role.

### 4.2 Table groups (PostgreSQL 18)

**Identity & tenancy**
- `orgs(id, name, slug, region, plan, settings jsonb, created_at)`
- `users(id, email citext unique, password_hash, name, mfa_secret_enc, mfa_enabled, status, created_at)`
- `org_memberships(org_id, user_id, role, created_at, pk(org_id,user_id))`
- `project_members(project_id, user_id, role, pk(project_id,user_id))`
- `projects(id, org_id, name, slug, retention_days, capture_default, settings jsonb)`
- `environments(id, project_id, org_id, name, is_production)`
- `sessions(id, user_id, org_id, token_hash unique, csrf_hash, expires_at, last_used_at, ip, user_agent, revoked_at)`
- `api_keys(id, org_id, project_id nullable, name, key_prefix, key_hash unique, scopes text[], created_by, expires_at, last_used_at, revoked_at)`
- `signing_keys(id, org_id, algorithm, public_key, fingerprint unique, status, created_at, retired_at)`
- `encryption_keys(id, org_id, kind ('tenant'|'event'), algorithm, wrapped_key bytea, kek_id, status, created_at, destroyed_at, destroy_reason)` — `event` rows are 1:1 with ledger events and are mutable only by the shredder; destroying `wrapped_key` crypto-shreds that payload.
- `auth_events(...)` or ledger `access` stream (security-sensitive auth events go to the ledger).

**Ledger (append-only; app role has INSERT/SELECT only; `BEFORE UPDATE OR DELETE` triggers raise)**
- `ledger_events(global_seq bigint generated always as identity, org_id, project_id, stream_id text, seq bigint, event_id text, event_type text, occurred_at timestamptz, received_at timestamptz, trace_id text, span_id text, idempotency_key text, prev_hash bytea, event_hash bytea, payload_ref text, plaintext_hash bytea, ciphertext_hash bytea, key_id uuid, envelope jsonb, actor jsonb, created_at timestamptz, primary key (org_id, stream_id, seq), unique (org_id, event_id), unique (org_id, global_seq))` — partitioned by `RANGE (occurred_at)` monthly at scale; RLS on `org_id`.
- `ledger_idempotency(org_id, idempotency_key, request_hash, response jsonb, created_at, primary key (org_id, idempotency_key))` — lets retries return the original receipts; `request_hash` rejects key reuse with a different body (`409`).
- `ledger_checkpoints(org_id, stream_id, to_seq, from_seq, event_count, merkle_root bytea, head_event_hash bytea, prev_checkpoint_hash bytea, checkpoint_hash bytea, signing_key_id uuid, algorithm text, signature bytea, created_at, primary key (org_id, stream_id, to_seq))` — append-only.
- `ledger_anchors(id, org_id, checkpoint_hash bytea, kind ('rfc3161'|'rekor'), payload jsonb, created_at)` — append-only; anchor proofs live outside the checkpoint row so checkpoints are never updated.
- `ledger_chain_heads` is **not** stored: sequence assignment takes `pg_advisory_xact_lock(hashtextextended(org_id || ':' || stream_id, 0))` and reads `MAX(seq)` + its `event_hash` from `ledger_events`. No mutable head row exists.

**Capture & projections (rebuildable from ledger, except where noted)**
- `agents(id, org_id, project_id, name, version, framework, owner, risk_class, capture_policy jsonb, metadata jsonb, created_at, unique(org_id, project_id, name, version))`
- `traces(id, org_id, project_id, agent_id, trace_id, name, status, started_at, ended_at, attributes jsonb, unique(org_id, trace_id))`
- `spans(id, org_id, project_id, trace_id, span_id, parent_span_id, kind, name, started_at, ended_at, status, attributes jsonb, unique(org_id, trace_id, span_id))`
- `decisions(id, org_id, project_id, environment_id, agent_id, decision_id, trace_id, decision_type, subject_ref_hash bytea, outcome, risk, status, summary text, attributes jsonb, ledger_event_id, occurred_at, created_at, unique(org_id, decision_id))`
- `decision_evidence(id, org_id, decision_id, kind, label, content_ref, content_hash, source_event_id, created_at)` — evidence pack index; content stored in payloads or redacted projection.
- `explanations(id, org_id, decision_id, evidence_pack_hash bytea, provider, model, prompt_version, schema_version, generation_mode, output jsonb, verification jsonb, artifact_hash bytea, status, created_by, created_at)` — derived, versioned, never authoritative.
- `embeddings` (pgvector, P1, derived, rebuildable) and `search` via `tsvector` on redacted `decisions.summary` / `traces.name`.

**Governance**
- `policies(id, org_id, project_id, name, current_version, created_by, created_at)`; `policy_versions(id, policy_id, version, spec jsonb, compiled_ast jsonb, status ('draft'|'active'|'retired'), created_by, activated_by, activated_at, unique(policy_id, version))` — versions immutable once activated; edits create a new version.
- `policy_evaluations(id, org_id, project_id, decision_id, policy_version_id, action, result jsonb, latency_ms, ledger_event_id, created_at)`.
- `approvals(id, org_id, project_id, decision_id, policy_version_id, status, required_role, requested_by, requested_at, due_at, decided_by, decided_at, reason, attestation_event_id, escalated_at, created_at)`; `approval_actions(id, approval_id, actor_id, action, reason, created_at)`.
- `incidents(id, org_id, project_id, title, description, severity, reportable, awareness_at, deadline_at, status, owner_id, created_at, resolved_at, closed_at)`; `incident_events(id, incident_id, actor_id, kind, body, created_at)`; `incident_links(incident_id, decision_id)`.
- `frameworks(id, key unique, name, version, authority, source_url)`; `controls(id, framework_id, ref, title, description, automation_key, sort_order)`; `control_evidence(id, org_id, control_id, period_start, period_end, status ('met'|'partial'|'gap'), evidence jsonb, computed_at, attestation jsonb, owner_id, expires_at)`.
- `evidence_exports(id, org_id, project_id, kind, params jsonb, status, object_ref, manifest_hash, error, requested_by, created_at, completed_at)`.
- `retention_policies(id, org_id, project_id nullable, data_class, retention_days, legal_basis, created_at)`; `legal_holds(id, org_id, project_id, scope jsonb, reason, created_by, created_at, released_by, released_at)`; `data_subjects(id, org_id, subject_ref_hash bytea unique, display_ref_enc bytea, created_at)`; `dsar_requests(id, org_id, kind ('access'|'erasure'), subject_id, status, requested_by, approved_by, legal_basis, result jsonb, created_at, completed_at)`.
- `webhooks(id, org_id, project_id, url, secret_enc, events text[], enabled, created_at)`; `webhook_deliveries(id, webhook_id, event_id, status, attempts, last_error, next_attempt_at, delivered_at)`.

**Jobs & metering**
- `jobs(id, kind, payload jsonb, status ('queued'|'running'|'done'|'failed'|'dead'), run_at, attempts, max_attempts, locked_by, locked_at, lease_expires_at, last_error, created_at, updated_at)` — `FOR UPDATE SKIP LOCKED`, lease + heartbeat, exponential backoff, dead-letter state.
- `usage_meters(org_id, period_start, metric, quantity, updated_at, pk(org_id, period_start, metric))`.
- `rate_limits(key text, window_start timestamptz, count int, pk(key, window_start))` — fixed-window Postgres limiter; in-process cache optional.
- `schema_migrations(version, applied_at)`.

### 4.3 State machines

- **Approval:** `pending → approved | denied | expired | cancelled`; `pending → pending` on escalation (records action). Terminal states are final. `on_timeout` applies at `due_at` via a durable job; a late decision returns `409`.
- **Incident:** `open → investigating → contained → resolved → closed`; reopening from `resolved/closed` is a new transition recorded in `incident_events` and the ledger.
- **DSAR:** `received → verifying → approved | rejected → executing → completed | partially_completed`; erasure requires legal-hold check at execution time, not only at approval time.
- **Export:** `queued → building → ready | failed | expired`; ready bundles are immutable objects with a manifest hash; downloads are ledgered.
- **Decision:** append-only facts; status projection is derived from ledger events (`recorded → pending_review → approved|denied → executed|not_executed`, or `recorded → executed`).

### 4.4 Database invariants

- Every table with `org_id` has RLS enabled and forced (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`); policies cover `USING` and `WITH CHECK`.
- Ledger tables have no `UPDATE`/`DELETE` grants for the app role and triggers that raise `insufficient_privilege`; the migration/owner role is separate and not used at runtime.
- `event_id` is a ULID with a type prefix (`evt_…`, `dec_…`, `trc_…`, `spn_…`); timestamps are UTC `timestamptz`; API renders ISO-8601 with `Z`.
- No payload plaintext is stored in Postgres. Searchable projections contain only redacted text.
- `ledger_events` uniqueness `(org_id, stream_id, seq)` and `(org_id, event_id)` makes duplicate insertion impossible; `ledger_idempotency` makes retries return the original receipt.

---

## 5. Canonical model, hashing and the verifiable ledger

### 5.1 Canonical event envelope

Every ledger row has a canonical JSON envelope. The envelope is what gets hashed; the payload is encrypted separately and referenced by hash. CloudEvents-compatible field names are used where natural.

```json
{
  "spec_version": "1.0",
  "event_id": "evt_01JFG8Z9K4V7M2Q1T6R3X5B8NC",
  "org_id": "org_01JFG8...",
  "project_id": "prj_01JFG8...",
  "environment": "production",
  "stream_id": "agent:claims-triage:production",
  "seq": 184223,
  "event_type": "decision.recorded",
  "occurred_at": "2026-12-21T10:15:33.123Z",
  "received_at": "2026-12-21T10:15:33.456Z",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "span_id": "00f067aa0ba902b7",
  "actor": { "type": "api_key", "id": "key_01JFG..." },
  "agent": { "name": "claims-triage", "version": "2.3.1", "framework": "langgraph" },
  "decision": {
    "id": "dec_01JFG...",
    "type": "claim_denial",
    "outcome": "deny",
    "risk": "high"
  },
  "payload_meta": {
    "content_type": "application/json",
    "encoding": "zstd",
    "encryption": "AES-256-GCM",
    "key_id": "key_01JFG...",
    "plaintext_hash": "sha256:…",
    "ciphertext_hash": "sha256:…",
    "plaintext_bytes": 1843,
    "redaction_version": "2"
  },
  "prev_hash": "sha256:…",
  "event_hash": "sha256:…"
}
```

- `event_type` values (v1): `trace.recorded`, `span.recorded`, `decision.recorded`, `decision.status_changed`, `policy.evaluated`, `policy.activated`, `approval.requested`, `approval.decided`, `explanation.generated`, `incident.opened`, `incident.updated`, `export.completed`, `data.erased`, `retention.expired`, `access.logged`, `key.created`, `key.rotated`, `key.destroyed`, `member.changed`, `breakglass.used`.
- `payload_meta` fields are present for payload-bearing events. `access.logged` and key lifecycle events may carry an inline small payload instead (`payload_inline`), hashed the same way; no plaintext secrets ever appear in any envelope.
- Hashes are stored as 32-byte `bytea` in Postgres and rendered as lowercase hex with a `sha256:` prefix in JSON and UI. `prev_hash` for `seq = 1` is 32 zero bytes.

### 5.2 Canonicalization and event hash

- **Canonicalization:** RFC 8785 JSON Canonicalization Scheme (JCS) over the event object **excluding** `event_hash` (and excluding nothing else). Use an audited JCS implementation plus the RFC test vectors and property tests. In the JSON envelope `prev_hash` and `event_hash` are lowercase hex with a `sha256:` prefix; inside the hash formula, `prev_hash_bytes` is the 32-byte decoding of `prev_hash`.
- **Hash formula:**

```
event_hash = SHA-256( "vl:event:v1\n" || prev_hash_bytes || JCS(event_without_event_hash) )
```

Domain separation prevents cross-protocol reuse; the newline and version make the formula unambiguous. The hash is over the exact envelope bytes the server constructs, not over client-supplied JSON ordering.

- **Payload hashing:** the payload is canonicalized with JCS, compressed with zstd, then encrypted. `plaintext_hash = SHA-256(JCS(payload))` is computed before compression/encryption; `ciphertext_hash = SHA-256(ciphertext_bytes)` is computed after encryption. Both are committed in the envelope. This lets a verifier check exported plaintext or stored ciphertext without needing a decryption key.
- **Idempotency:** the ingest request carries an `Idempotency-Key` header (or body field). The server stores `SHA-256(canonical request body)` in `ledger_idempotency` with the response. Replay with the same key and body returns the original `2xx` receipt; replay with a different body returns `409 idempotency_key_reused`. Event IDs are also unique per org, so a retry that bypasses the key cannot create a duplicate event.

### 5.3 Payload encryption and key hierarchy

```
KMS master key (per tenant, per region; external custody in prod)
  └── tenant data-encryption key (DEK, 32 bytes; stored wrapped by KMS; rotated yearly)
        └── per-event key (32 bytes random; wrapped with tenant DEK via AES-256 Key Wrap)
              └── payload ciphertext (AES-256-GCM, AAD = event_id || org_id || stream_id || seq)
```

- Per-event keys (rather than per-subject keys) make retention and erasure exact: destroying one event's wrapped key makes exactly that payload undecryptable, with no collateral damage to other events and no shared-key complications.
- `encryption_keys` stores `(id, org_id, kind, wrapped_key, kek_id, status, destroyed_at, destroy_reason)`. Shredding overwrites `wrapped_key` with `NULL`, sets `status='destroyed'`, and records a tombstone event. The ledger event still contains `key_id`, `ciphertext_hash` and `plaintext_hash`.
- Key rotation creates a new tenant DEK version; old events keep their `key_id`. Re-wrapping active event keys under a new tenant DEK is a background job that never changes payload ciphertext or ledger hashes.
- Local dev/CE uses a master key file at `.data/keys/master.key` (`0600`, generated on first boot, never committed). Production refuses to start in `VERITAS_ENV=production` with the local provider unless `VERITAS_ALLOW_LOCAL_KEYS=true` is explicitly set for single-tenant self-hosting.
- Encryption does not protect against an attacker who holds both the database and the live KMS/tenant DEK; it protects data at rest, enables crypto-shredding, and lets keys live outside the database. This is stated in the trust model.

### 5.4 Streams, sequencing and the ingest durability protocol

A **stream** is an ordered, independently verifiable chain. Streams: `agent:<agent_name>:<environment>` for agent events, `governance` for policies/approvals/incidents/explanations, `access` for audit-of-auditors, `lifecycle` for key/data lifecycle events. `seq` starts at 1 per `(org_id, stream_id)` and increments by 1 with no gaps.

**Write path (acknowledgement means chained and durable):**

1. Authenticate API key, enforce scopes, rate limit and body size limit; validate payload with Pydantic; reject unknown fields where strictness is required.
2. Server-side redaction pass (defense in depth; SDK already redacted). Compute redacted payload, `plaintext_hash`.
3. Ensure tenant DEK is loaded; generate per-event key; compress (zstd) and encrypt (AES-256-GCM with AAD); compute `ciphertext_hash`.
4. Write ciphertext to object storage at `orgs/<org_id>/payloads/<event_id>.json.zst.enc` using write-once semantics. If the object already exists, read it back and verify `ciphertext_hash`; a mismatch is a hard failure (`500`, alert). Orphan objects from failed DB transactions are harmless and garbage-collected later only if no ledger event references them.
5. In **one Postgres transaction**: insert `encryption_keys` row (wrapped per-event key); acquire `pg_advisory_xact_lock` for each stream in the batch in sorted stream order; read the current head (`MAX(seq)`, its `event_hash`); compute `seq`, `prev_hash`, `event_hash` for each event; insert `ledger_events` rows; insert projection rows (`traces`, `spans`, `decisions`, `decision_evidence`); insert `ledger_idempotency` receipt; enqueue any follow-up jobs. Commit.
6. Return `201` with per-event receipts: `{event_id, stream_id, seq, event_hash, occurred_at}`. A `207`-style partial failure is never returned for a batch: batches are atomic per request.
7. After commit, `NOTIFY vl_events, '<project_id>:<global_seq>'` wakes SSE listeners. Notification loss is harmless: clients reconnect using `Last-Event-ID` and query the table.

**Why this shape.** A sequencer worker between acknowledgement and chaining creates a window where an acknowledged event is not yet in the ledger; this design removes that window. Per-stream advisory locks serialize only writers to the same stream; different agents/streams chain in parallel. Batches amortize lock and commit cost. At 1,000 events/s across 20+ streams with batches of 50–200, this is comfortably within Postgres capacity; a single hot stream is still bounded by one transaction at a time, which is the price of a strict total order and is measured in the load tests.

**Failures.** Object-store failure before DB commit → `503`, nothing acknowledged; SDK retries with the same idempotency key. DB failure before commit → nothing acknowledged; object may be orphaned. Crash after commit before response → client retry gets the stored receipt. Clock skew affects `occurred_at` (client-supplied) but never `seq` or hash order; `received_at` is server time and the UI labels both.

### 5.5 Merkle checkpoints and signing

Every stream is checkpointed by a durable worker every **60 seconds or 1,000 events**, whichever comes first.

- **Tree:** RFC 6962-style binary Merkle tree over `event_hash` leaves in `seq` order for the stream prefix `1..to_seq` (a cumulative tree head, as in transparency logs), so inclusion and consistency proofs are standard RFC 9162 proofs; `from_seq..to_seq` identifies the events added since the previous checkpoint and `event_count = to_seq - from_seq` counts them. Leaf hash = `SHA-256(0x00 || event_hash)`; node hash = `SHA-256(0x01 || left || right)`; the split is at the largest power of two strictly less than the number of leaves (so inclusion and consistency proofs follow RFC 9162 algorithms). One-event tree root = leaf hash. See [ADR 0017](adr/0017-checkpoint-tree-heads.md).
- **Checkpoint fields:** `org_id`, `stream_id`, `from_seq` (previous checkpoint `to_seq`, 0 for genesis), `to_seq`, `event_count`, `merkle_root`, `head_event_hash` (event hash at `to_seq`), `prev_checkpoint_hash` (32 zero bytes for genesis), `created_at`, `signing_key_id`, `algorithm`.
- **Hashing and signing:** `checkpoint_hash = SHA-256("vl:checkpoint:v1\n" || JCS(checkpoint_without_signature))`; signature = Ed25519 (default) or ECDSA P-256 (KMS-backed production option) over `checkpoint_hash`. The signature and `signing_key_id` are stored with the checkpoint.
- **Chaining checkpoints:** `prev_checkpoint_hash` makes checkpoint omission or reordering detectable: a verifier checks that checkpoints for a stream form a contiguous chain starting from `from_seq = 0`, `prev_checkpoint_hash = 0…0`, and that `from_seq` of each equals `to_seq` of the previous one.
- **Storage:** checkpoint JSON (including signature) is appended to `ledger_checkpoints` and written to object storage at `orgs/<org_id>/checkpoints/<stream_hash>/<to_seq>.json`. Both are write-once. The worker is idempotent: re-running for the same `to_seq` sees the existing row and skips.
- **Proofs:** the ledger service computes inclusion proofs (`event_hash` → checkpoint root) and consistency proofs (checkpoint A root → checkpoint B root) on demand using RFC 9162 algorithms; proofs are verified in tests and embedded in exports.

### 5.6 Trust anchors, anchoring and key custody

A signature only proves as much as the key it is verified against. The design closes that gap explicitly:

- **Key pinning.** On org creation a checkpoint signing key is generated in the `Signer` (local file or KMS). Its fingerprint `SHA-256(public_key_bytes)` is shown in **Integrity → Trust anchors** and in the org onboarding kit. The offline verifier takes `--trust <fingerprint>` (repeatable) or a trust file. If no trust anchor is supplied, it prints a prominent warning that it is only checking self-consistency, and exits non-zero unless `--allow-unpinned` is passed. Keys are rotated with overlap; old public keys remain published and trusted for the checkpoints they signed.
- **External anchoring (optional, configurable per org).** The anchor worker submits each checkpoint hash to (a) an RFC 3161 timestamp authority and/or (b) a Sigstore Rekor transparency log. Anchor receipts are stored in `ledger_anchors` (append-only) and in exports. This proves the checkpoint existed at a point in time even if the tenant's KMS and VeritasLayer both collude later. The verifier validates RFC 3161 tokens offline against the pinned TSA certificate and Rekor entries against the pinned Rekor public key (P1 for Rekor; RFC 3161 in P0/P1 depending on provider availability). Anchoring failure never blocks ingest or checkpoints; it raises an integrity alert and is visible in the UI.
- **KMS options (production):** AWS KMS / GCP KMS / Azure Key Vault / HashiCorp Vault Transit for tenant KEK wrapping and checkpoint signing; BYOK for Enterprise. KMS key policies deny deletion and require two-person approval for rotation/destruction where the KMS supports it.

### 5.7 Offline verifier and bundle format

`veritas-verify` is a standalone Python package and CLI with no network calls and no VeritasLayer server dependency. It shares the canonicalization/hash/Merkle code with the server through the `veritas-verify` library package, which is the only code both sides import; property tests exercise it directly.

**Bundle layout (directory or zip):**

```
bundle/
  manifest.json        # bundle_version, org_id, generated_at, tool_version, mode ("full"|"proof"),
                       # streams [{stream_id, from_seq, to_seq, event_count, checkpoint_to_seq}],
                       # files {path: sha256}, key_fingerprints_required
  events.jsonl         # canonical event envelopes in seq order (full mode)
  checkpoints.jsonl    # signed checkpoints, contiguous chain
  keys.json            # public signing keys (id, algorithm, public_key, fingerprint, status)
  proofs.jsonl         # inclusion/consistency proofs (proof mode and optional full mode)
  anchors.json         # RFC 3161 / Rekor receipts (optional)
  payloads/            # optional: ciphertext blobs and/or decrypted plaintext payloads (hash-verified)
  README.txt           # exact verify command and what it proves
```

**Verifier checks (all must pass):**

1. Manifest schema and every listed file's SHA-256 matches.
2. Key fingerprints are in the caller's trust set; expired/retired keys are accepted only for checkpoints created during their validity window recorded in `keys.json` (and cross-checked against the signed checkpoint `created_at`).
3. For each event: recompute `event_hash` from JCS(event) and `prev_hash`; verify chain continuity and `seq` contiguity from `from_seq` (genesis or checkpoint boundary).
4. For each checkpoint: recompute `checkpoint_hash`, verify signature with the referenced key, verify `prev_checkpoint_hash` chain, verify `from_seq`/`to_seq` continuity, verify the Merkle root over the stream prefix up to `to_seq` (full mode) or verify inclusion proofs (proof mode).
5. If anchors are present and `--require-anchors` is set, verify RFC 3161 token imprint/message and Rekor inclusion.
6. Payloads: if ciphertext blobs are present, `SHA-256(ciphertext) == ciphertext_hash`; if plaintext payloads are present, `SHA-256(JCS(plaintext)) == plaintext_hash` and `manifest` marks them as decrypted. Missing payload is a failure unless a `data.erased` or `retention.expired` tombstone covers that event/range.
7. Tombstones: `data.erased` / `retention.expired` events are valid ledger events; they are reported in the summary as expected erasures, not errors.
8. Output: human-readable report, `--json` machine output, exit code `0` valid, `1` invalid, `2` usage/IO error.

**Proof bundles** let an org export selected decisions without shipping entire streams: events + inclusion proofs against signed checkpoints + checkpoint chain + keys + manifest. The verifier checks each proof against the pinned key and checkpoint root; the checkpoint chain proves the checkpoint belongs to the stream's history.

### 5.8 Erasure, retention, legal hold and crypto-shredding

- **Retention policy** is resolved per event at write time from project/agent/data-class policy (most specific wins) and stored as `retention_until` in the projection (not in the canonical envelope; retention is operational, not evidence). Defaults: Free 30 days, Business 365 days, Enterprise custom; EU AI Act high-risk minimum 6 months is enforced as a floor when the framework pack is enabled.
- **Expiry job** runs hourly: for events past `retention_until` with no active legal hold, destroy the `encryption_keys` row (overwrite `wrapped_key`, `status='destroyed'`), append a `retention.expired` event per stream listing the affected `(seq, event_id, key_id)` in the payload, and update the object-store lifecycle (S3) to delete ciphertext after WORM retention. The original ledger events are untouched.
- **Legal hold** matches by project, agent, subject hash, decision or date range. The shredder checks holds inside the same transaction as key destruction; a hold added concurrently wins (`SELECT … FOR SHARE` on matching holds). S3 Object Lock legal hold is applied to matching objects in production. Release requires Owner/Admin and is ledgered.
- **DSAR access:** DPO records a subject by hashed reference, the system locates all events with that `subject_ref_hash`, decrypts payloads with permission (`payload:reveal`, ledgered), builds an export bundle, and records completion.
- **DSAR erasure:** two-person approval → hold check → for every matching event key: destroy wrapped key → append `data.erased` tombstone per affected stream (payload contains `subject_ref_hash`, affected `event_id`s, key IDs, legal basis, approver IDs, timestamp; tombstone itself is not encrypted with destroyed keys) → mark request `completed` or `partially_completed` with held items listed. The chain remains valid; the verifier reports tombstones.
- **Object storage reality:** WORM prevents deleting ciphertext before its retention; crypto-shredding makes it unreadable immediately. If the tenant later restores an old database backup containing a destroyed key row, the backup copy of the wrapped key could decrypt payloads. Mitigation: backup retention is bounded and documented, and the shredder appends an immutable `key.destroyed` record to a separate append-only key-audit table that restore procedures must replay before serving traffic. This residual risk is documented in the DPA/security docs rather than hidden.

### 5.9 What the ledger proves — and what it does not

**It proves:** the recorded event existed in this exact form at or before the checkpoint time (with RFC 3161/Rekor anchoring, independently of VeritasLayer); the sequence of events in a stream has not been altered, reordered, removed or truncated since; the checkpoint was signed by the pinned key; included payloads match their committed hashes; tombstones correspond to destroyed keys.

**It does not prove:** that the agent actually did what the payload says (capture is only as honest as the SDK/host), that an LLM explanation is true, or that a human attestation was wise. Those are addressed by SDK provenance, optional runtime enforcement (policies/guardrails), evidence-grounded explanations with verification and abstention, signed human attestations, and audit-of-auditors. The product must never imply stronger guarantees than these.

**Companion documents:** trust boundaries, STRIDE review, ledger abuse-case verification, AI-specific threats and residual risks are maintained in [`docs/security/THREAT_MODEL.md`](security/THREAT_MODEL.md); data categories, storage locations, encryption, retention and data-subject rights are inventoried in [`docs/security/DATA_MAP.md`](security/DATA_MAP.md). Both are living documents reviewed at M0.8 and updated at M4.10/M4.11.

### 5.10 Ledger-specific abuse cases and controls

| Attack | Control |
|---|---|
| App-level SQL `UPDATE`/`DELETE` on ledger | No grants + triggers + RLS; migration role separate |
| Insider rewrites history with owner role | Hash chain + checkpoints signed by KMS key the DBA does not control + offline verification + WORM |
| Replace signing key and re-sign history | Pinned fingerprints distributed at onboarding; key rotation ledgered; external anchor (RFC 3161/Rekor) |
| Delete a checkpoint to hide events | Checkpoint chain `prev_checkpoint_hash` + contiguous `from_seq`; missing checkpoint breaks chain |
| Swap payload object | `ciphertext_hash` / `plaintext_hash` in signed event envelope; verifier checks |
| Truncate bundle | Manifest stream ranges + checkpoint `to_seq` + chain checks; verifier fails |
| Forge an explanation as fact | Derived artifact separate from ledger; citations verified; provenance labels; `explanation.generated` event records artifact hash |
| Erase and hide | Tombstone required; key destruction ledgered; missing payload without tombstone fails verification |

---

## 6. System architecture

### 6.1 Topology

```
┌──────────────────────┐        ┌─────────────────────────────┐
│ Agent process        │        │  VeritasLayer API (FastAPI) │
│  Python SDK / OTel   │──HTTPS─▶  /v1/ingest  /v1/...       │
│  local redaction     │        │  auth · RBAC · rate limit   │
│  SQLite spool        │        │  ingest · ledger · queries  │
└──────────────────────┘        └───────┬──────────────┬──────┘
                                        │              │
                       ┌────────────────▼───┐   ┌──────▼──────────────┐
                       │ PostgreSQL 18      │   │ ObjectStore         │
                       │ ledger (append-only│   │ LocalFS (dev/CE)    │
                       │ + RLS) · projections│  │ S3 Object Lock(prod)│
                       │ jobs · outbox ·    │   │ payloads · ckpts    │
                       │ rate limits · FTS  │   │ exports             │
                       └────────┬───────────┘   └─────────────────────┘
                                │ LISTEN/NOTIFY + jobs
                       ┌────────▼───────────┐   ┌─────────────────────┐
                       │ Worker (vl-worker) │──▶│ KeyProvider/Signer  │
                       │ checkpoints · jobs │   │ local files (dev)   │
                       │ explain · policy   │   │ KMS/Vault (prod)    │
                       │ sim · exports ·    │   └─────────────────────┘
                       │ shred · webhooks   │──▶│ LLMProvider         │
                       │ anchors · alerts   │   │ none/template first │
                       └────────────────────┘   │ openai/anthropic/…  │
                                                └─────────────────────┘
┌──────────────────────┐        ┌─────────────────────────────┐
│ Web app (React SPA)  │──HTTP──▶ API (cookie session + CSRF) │
│ Vite static build    │◀──SSE─── /v1/stream (live tail)      │
└──────────────────────┘        └─────────────────────────────┘
```

**Modular monolith first.** One Python codebase with explicit modules: `identity`, `tenancy`, `ledger`, `ingest`, `capture`, `explain`, `policy`, `workflow`, `compliance`, `export`, `verify`, `billing`, `jobs`, `api`. Two process entry points: `vl-api` (uvicorn) and `vl-worker` (durable job loop). The web app is a static SPA served by the API in Community Edition (or a CDN/nginx in production). No microservices, no Kafka, no Redis, no ClickHouse in v2.0; each is added only when a measured threshold in Section 12 is crossed.

### 6.2 Process responsibilities

- **API process:** synchronous request/response only; never calls LLM providers; never builds large exports in-request; appends ledger events for privileged actions; sets `app.org_id` per transaction; emits Prometheus metrics and structured logs.
- **Worker process:** consumes `jobs` with leases; runs checkpointing every 60 s per active stream, explanations, policy simulations, exports, retention/shredding, webhook delivery, usage rollups, continuous verification, anchor submission, SLA timers, notifications. Idempotent by job kind + payload key. Scales horizontally; `FOR UPDATE SKIP LOCKED` prevents double-claiming.
- **SSE:** API streams new events for a project using a cursor (`global_seq`); LISTEN/NOTIFY is only a wake-up signal, rows are always read from Postgres, so notifications are not a durability mechanism.
- **Scheduler:** a single worker leader (advisory lock) enqueues periodic jobs (checkpoint scan, retention, verification, rollups) idempotently; if the leader dies, another worker takes over at lease expiry.

### 6.3 Real-time flow

1. Client opens `GET /v1/stream?project_id=…&after=<global_seq>` with session cookie or API key (fetch/ReadableStream; no secrets in query strings).
2. Server replays up to 500 events after the cursor, then listens on `vl_events`; on notification it queries `ledger_events WHERE global_seq > cursor AND project_id = … ORDER BY global_seq LIMIT 500`.
3. Frames: `id: <global_seq>`, `event: decision|trace|approval|incident|checkpoint|job`, JSON data containing only redacted projection fields (no payload plaintext).
4. Heartbeat comment every 15 s; client reconnect uses `Last-Event-ID`; UI dedupes by `event_id` and coalesces bursts into an "N new" pill unless live-follow is on.
5. SSE is best-effort for freshness; all state remains queryable via REST.

### 6.4 Object storage layout

```
orgs/<org_id>/payloads/<event_id>.json.zst.enc
orgs/<org_id>/checkpoints/<stream_hash>/<to_seq>.json
orgs/<org_id>/exports/<export_id>/bundle.zip
orgs/<org_id>/anchors/<checkpoint_hash>.json
```

Write-once (`If-None-Match: *` in S3; `O_CREAT|O_EXCL` locally). No object is overwritten. Export bundles are content-addressed by manifest hash and expire by lifecycle policy, not by mutation.

### 6.5 Local and production profiles

| Concern | Local / Community Edition | Production Cloud |
|---|---|---|
| Database | local Postgres 18 cluster on 55432, role = OS user | managed Postgres 18 (Multi-AZ, PITR, read replicas) |
| Objects | `LocalFSStore` under `.data/objects` | S3 with Object Lock Compliance + versioning + lifecycle |
| Keys | files under `.data/keys` (`0600`) | KMS/Vault Transit, per-tenant KEK, BYOK option |
| Jobs / SSE | Postgres jobs + LISTEN/NOTIFY | same, multiple workers/API pods |
| Web | `npm run build`, served by API or Vite preview | static assets via CDN/API |
| Rate limits | Postgres fixed window | same + edge/WAF limits |
| LLM | none/template by default; any configured provider | tenant BYOK or platform keys with budgets |
| TLS | local HTTP | TLS 1.3 at edge, HSTS, secure cookies |

---

## 7. Technology stack

### 7.1 Decisions

| Layer | Choice | Why | Rejected |
|---|---|---|---|
| API language | Python 3.14, FastAPI, Pydantic v2, psycopg3 async, uvicorn | AI/verification ecosystem, typed schemas, async Postgres, velocity | Go-first (slower product iteration; revisit ingest gateway only above measured threshold), Node (weaker data/crypto tooling) |
| DB access | Raw SQL migrations + psycopg3 + repository layer | Explicit control of RLS, advisory locks, partitions, `SKIP LOCKED`, `COPY`; no ORM surprises in the ledger path | SQLAlchemy ORM (hidden queries around RLS/partitioning) |
| OLTP | PostgreSQL 18: RLS, partitioning, JSONB, FTS, `pg_trgm`, `pgvector` 0.8.7, `pgcrypto` | one engine for ledger, projections, jobs, search, rate limits | separate vector/search/broker systems on day 1 |
| Queue/jobs | Postgres `jobs` table + `FOR UPDATE SKIP LOCKED` + LISTEN/NOTIFY | durable, no broker, works in CE | Kafka/Redpanda/RabbitMQ/Celery day 1 |
| Object store | `ObjectStore` interface: LocalFS (dev/CE) + S3-compatible with Object Lock (prod) | WORM without vendor lock-in; MinIO optional | DB blobs, unversioned buckets |
| Cache | in-process LRU; Postgres for shared state; Redis optional at scale | fewer moving parts | Redis as hard dependency |
| Analytics (P1) | ClickHouse (or Parquet on S3 + DuckDB for smaller deployments) | billions of rows, columnar | Snowflake (cost), Druid |
| Frontend | React 19 + Vite 8 + TypeScript + Tailwind v4 + Radix primitives + own design system + TanStack Router/Query/Table/Virtual + `@xyflow/react` + uPlot + SSE | fast static build, simple self-hosting, accessible primitives, excellent table/graph tooling; matches verified Node 26 toolchain | Next.js (extra Node server, SSR not needed for an authenticated console, heavier self-host footprint), SvelteKit/Remix (team familiarity), heavy component kits |
| Auth | own identity module: Argon2id (`argon2-cffi`), opaque server-side sessions, hashed scoped API keys, TOTP (`pyotp`), OIDC federation (P0, M4), WebAuthn P1, SAML/SCIM P1 | self-hostable, no per-MAU tax, full control of audit events | Clerk/Auth0-only (breaks CE), Keycloak as default (ops weight) |
| Policy engine | CEL expression language via `cel-python`, compiled + cached, YAML policy spec | deterministic, sandboxed, testable, familiar | Python `eval` (unsafe), OPA sidecar (latency/ops) |
| LLM access | provider-agnostic `LLMProvider` interface + adapters (`openai`, `anthropic`, `google`, `openai_compatible` covering Azure/Ollama/vLLM/Groq/etc.), no SDK lock-in | switching providers is configuration, not code | direct provider SDK calls scattered through business logic |
| Redaction | Presidio optional + built-in deterministic structured-JSON recognizers + custom regex + HMAC hashing | works with zero heavy models; extensible | regex over serialized JSON (v1 bug) |
| Crypto/verifier | `cryptography` (Ed25519/ECDSA, AES-GCM, AES-KW), `rfc8785` JCS, zstd (`zstandard`), own RFC 6962/9162 Merkle implementation | audited primitives, zero server dependency in verifier | hand-rolled crypto, blockchain |
| Observability | OpenTelemetry SDK → Prometheus `/metrics`, structured JSON logs, Sentry (prod), PostHog (web, prod) | standard, vendor-neutral | proprietary agents |
| Testing | pytest, pytest-asyncio, Hypothesis, httpx, Playwright, axe-core, Vitest, custom async load generator, Schemathesis | covers unit/property/integration/E2E/load/contract | manual QA |
| Packaging | uv workspace (Python), npm (web), Dockerfiles + Compose + Helm + Terraform (deploy artifacts), GitHub Actions | reproducible; no Docker needed for dev | pnpm/bun (not installed), Nx/Turbo (unneeded) |
| Billing (cloud) | Stripe subscriptions + metered usage from internal `usage_meters` | proven metered billing | custom payments |

### 7.2 Python workspace

Root `pyproject.toml` declares a `uv` workspace with members `apps/api`, `packages/sdk-python`, `packages/verifier`. Single `uv.lock`. Runtime dependencies (pinned ranges, exact versions in lock): `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `psycopg[binary,pool]`, `argon2-cffi`, `cryptography`, `pyotp`, `httpx`, `rfc8785`, `zstandard`, `cel-python`, `prometheus-client`, `pyyaml`, `python-multipart` (only if needed), `ulid-py` or small internal ULID. Dev: `pytest`, `pytest-asyncio`, `hypothesis`, `schemathesis`, `ruff`, `mypy`, `pip-audit`. Optional extras: `presidio-analyzer` + `presidio-anonymizer` (redaction pack), `playwright` (E2E via npm instead). No `sqlite3` package; no `google-generativeai`; no ChromaDB.

### 7.3 Frontend workspace

`apps/web` is an npm project: React 19, React DOM, TypeScript strict, Vite 8, Tailwind CSS v4 (CSS-first token layer), Radix UI primitives, TanStack Router + Query + Table + Virtual, `@xyflow/react`, `uPlot`, `lucide-react`, `zod` (response validation at boundaries), `date-fns` or `Intl` wrappers. Tests: Vitest + Testing Library, Playwright + `@axe-core/playwright`. No axios (use typed `fetch` wrapper with CSRF header and RFC 9457 error parsing). No leftover Vite template assets.

### 7.4 Repository layout

```
veritaslayer/
  AGENTS.md                  # universal instructions for any coding agent/provider
  LICENSE                    # Apache-2.0
  README.md                  # v2 status, quickstart, docs links and legacy note
  Makefile                   # install, db, migrate, dev, test, lint, check, build, e2e, bench, smoke, reset
  pyproject.toml             # uv workspace
  uv.lock
  apps/
    api/                     # veritas_api package + tests
    web/                     # React SPA + tests + e2e
  packages/
    sdk-python/              # veritaslayer Python SDK + tests
    verifier/                # veritas-verify CLI + library + tests
    sdk-typescript/          # P1
  db/
    migrations/0001_*.sql ...
    migrate.py
  scripts/                   # pg.sh, seed.py, smoke.py, bench.py, loadtest.py, tamper_sim.py, screenshots
  deploy/                    # compose, helm, terraform (P1/prod)
  docs/
    DESIGN.md IMPLEMENTATION_PLAN.md TRACKER.md CONVENTIONS.md HANDOFF.md
    adr/README.md
    runbooks/                # P1
    screenshots/
```

### 7.5 Configuration

All settings come from environment variables prefixed `VERITAS_` and are parsed by a typed settings model; `.env.example` documents every variable and contains no secrets. Required production settings are validated at boot; the API refuses to start with insecure defaults when `VERITAS_ENV=production` (no default session secret, no `*` CORS, no local keys unless explicitly allowed, no debug). LLM provider configuration is documented in Section 9.3 and `CONVENTIONS.md`.

---

## 8. API contract

Base path `/v1`. JSON UTF-8. Auth via `Authorization: Bearer vl_...` API key or `vl_session` HttpOnly cookie; cookie-authenticated mutations require `X-VL-CSRF` matching the session CSRF token and same-origin `Origin`. Errors use RFC 9457 `application/problem+json` with `type`, `title`, `status`, `detail`, `code`, `request_id`, optional `errors[]`. List endpoints use keyset pagination (`limit`, `cursor`) and return `{items, next_cursor}`. Timestamps are UTC ISO-8601. IDs are prefixed ULIDs. OpenAPI 3.1 is generated and checked in CI.

### 8.1 Endpoint map

| Area | Method & path | Purpose |
|---|---|---|
| Health | `GET /healthz`, `GET /readyz`, `GET /metrics`, `GET /v1/version` | liveness, readiness (DB + object store + migrations), Prometheus, version |
| Auth | `POST /v1/auth/register`, `POST /v1/auth/login`, `POST /v1/auth/logout`, `GET /v1/auth/me`, `POST /v1/auth/mfa/enroll`, `POST /v1/auth/mfa/verify` | account, session, MFA |
| Orgs/projects | `GET/POST /v1/orgs`, `GET /v1/orgs/{id}`, `PATCH /v1/orgs/{id}`, `GET/POST /v1/projects`, `GET/PATCH /v1/projects/{id}`, `POST /v1/projects/{id}/environments` | tenancy |
| Members | `GET /v1/members`, `POST /v1/members/invite`, `PATCH /v1/members/{user_id}`, `DELETE /v1/members/{user_id}` | membership + roles |
| API keys | `GET/POST /v1/api-keys`, `DELETE /v1/api-keys/{id}` | scoped keys (secret shown once) |
| Ingest | `POST /v1/ingest` | atomic batch: trace + spans + decisions (idempotent) |
| Events/ledger | `GET /v1/ledger/events`, `GET /v1/ledger/events/{event_id}`, `GET /v1/ledger/streams`, `GET /v1/ledger/checkpoints`, `GET /v1/ledger/keys`, `GET /v1/ledger/proof?event_id=` | inspect ledger, proofs, trust anchors |
| Decisions | `GET /v1/decisions`, `GET /v1/decisions/{id}`, `GET /v1/decisions/{id}/trace`, `POST /v1/decisions/{id}/reveal` | list/detail (redacted by default); reveal requires permission and is ledgered |
| Agents | `GET/POST /v1/agents`, `GET/PATCH /v1/agents/{id}` | registry, capture policy, risk class |
| Explain | `POST /v1/decisions/{id}/explain`, `GET /v1/decisions/{id}/explanations`, `GET /v1/explanations/{id}` | request/read versioned explanations |
| Jobs | `GET /v1/jobs/{id}` | async job status |
| Policies | `GET/POST /v1/policies`, `GET/PATCH /v1/policies/{id}`, `POST /v1/policies/{id}/versions`, `POST /v1/policies/{id}/simulate`, `POST /v1/policies/{id}/activate`, `POST /v1/policies/evaluate` | authoring, dry-run, activation, hot-path evaluation |
| Approvals | `GET /v1/approvals`, `GET /v1/approvals/{id}`, `POST /v1/approvals/{id}/decide` | human oversight queue |
| Incidents | `GET/POST /v1/incidents`, `GET/PATCH /v1/incidents/{id}`, `POST /v1/incidents/{id}/events`, `POST /v1/incidents/{id}/links`, `POST /v1/incidents/{id}/export` | incident lifecycle + clocks |
| Compliance | `GET /v1/frameworks`, `GET /v1/compliance/controls`, `POST /v1/compliance/controls/{id}/attest`, `POST /v1/compliance/reports` | control status + evidence |
| Exports | `POST /v1/exports`, `GET /v1/exports`, `GET /v1/exports/{id}`, `GET /v1/exports/{id}/download` | verifiable bundles, audit packets |
| Data lifecycle | `GET/POST /v1/retention-policies`, `GET/POST /v1/legal-holds`, `POST /v1/legal-holds/{id}/release`, `GET/POST /v1/dsar`, `POST /v1/dsar/{id}/execute` | retention, holds, DSAR |
| Search | `GET /v1/search?q=&project_id=&kind=` | redacted projection FTS + filters |
| Real-time | `GET /v1/stream?project_id=&after=` | SSE live tail |
| Webhooks | `GET/POST /v1/webhooks`, `PATCH/DELETE /v1/webhooks/{id}`, `POST /v1/webhooks/{id}/test` | signed event delivery |
| Audit log | `GET /v1/audit-log` | access/governance events for the org |
| Usage/billing | `GET /v1/usage`, `GET /v1/plan`, `POST /v1/billing/checkout` (cloud) | metering, limits |
| OIDC SSO (P0) / SAML/SCIM (P1) | `/v1/sso/*` (OIDC), `/v1/scim/v2/*` (P1) | enterprise identity federation and provisioning |
| OTLP (P1) | `POST /v1/otlp/v1/traces` | OTLP/HTTP JSON + protobuf ingest |

### 8.2 Ingest example

```http
POST /v1/ingest
Authorization: Bearer vl_live_...
Idempotency-Key: 01JFG8Z9K4V7M2Q1T6R3X5B8NC
Content-Type: application/json
```

```json
{
  "agent": {"name": "claims-triage", "version": "2.3.1", "framework": "langgraph", "risk_class": "high"},
  "environment": "production",
  "trace": {
    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
    "name": "evaluate_claim",
    "status": "ok",
    "started_at": "2026-12-21T10:15:32.900Z",
    "ended_at": "2026-12-21T10:15:33.400Z"
  },
  "spans": [
    {"span_id": "a1", "parent_span_id": null, "kind": "retrieval", "name": "policy_docs", "started_at": "…", "ended_at": "…", "attributes": {"doc_ids": ["pol-17", "pol-42"]}},
    {"span_id": "a2", "parent_span_id": "a1", "kind": "llm", "name": "reason", "started_at": "…", "ended_at": "…", "attributes": {"model": "…", "input_tokens": 912, "output_tokens": 144}}
  ],
  "decisions": [
    {
      "decision_id": "dec_01JFG...",
      "decision_type": "claim_denial",
      "subject_ref": "customer:9f2c…",
      "outcome": "deny",
      "risk": "high",
      "summary": "Denied claim CLM-8841 under policy exclusion 4.2 (pre-existing condition).",
      "rationale": "Policy 17 section 4.2 excludes conditions documented within 12 months before coverage.",
      "evidence": [
        {"kind": "document", "label": "Policy 17 §4.2", "content": "…", "source_uri": "kb://policies/17#4.2"},
        {"kind": "record", "label": "Claim CLM-8841", "content": "…", "source_uri": "crm://claims/CLM-8841"}
      ],
      "attributes": {"amount_usd": 4200}
    }
  ]
}
```

Response `201`:

```json
{
  "receipts": [
    {"event_id": "evt_…", "event_type": "trace.recorded", "stream_id": "agent:claims-triage:production", "seq": 184220, "event_hash": "sha256:…"},
    {"event_id": "evt_…", "event_type": "span.recorded", "stream_id": "agent:claims-triage:production", "seq": 184221, "event_hash": "sha256:…"},
    {"event_id": "evt_…", "event_type": "decision.recorded", "stream_id": "agent:claims-triage:production", "seq": 184223, "event_hash": "sha256:…"}
  ]
}
```

### 8.3 Error codes (excerpt)

`unauthenticated` (401) · `forbidden` (403) · `not_found` (404, also used to avoid cross-tenant existence leaks) · `conflict` / `idempotency_key_reused` / `approval_already_decided` (409) · `validation_failed` (422) · `rate_limited` (429 with `Retry-After`) · `payload_too_large` (413) · `plan_limit_exceeded` (402) · `provider_unavailable` (503 for guardrail when fail-closed) · `internal_error` (500 with `request_id` only, no internals).

---

## 9. Feature specifications

Each feature lists behavior, edge cases and "done when" acceptance criteria. P0 = required for GA; P1 = after GA.

### 9.1 F1 — Capture SDK and ingest (P0)

**Python SDK (`veritaslayer`)** works with sync and async functions and supports:

- `@AuditTrace(vl, agent=..., agent_version=..., decision_type=..., capture="full"|"metadata")` on sync or async functions, detected via `inspect.iscoroutinefunction` (and async generators rejected with a clear error). It opens a trace, creates a span, captures return value/exception, and never changes the function's return value or exception semantics. SDK errors follow `fail_mode` and never mask application errors.
- `with vl.span(kind, name, **attrs) as s: s.record(output=..., input=..., attributes=...)` for manual spans; context-local trace propagation via `contextvars`; nested spans get parent IDs automatically.
- `vl.record_decision(decision_type, outcome, rationale=None, evidence=None, subject_ref=None, risk="medium", attributes=None, decision_id=None)`; multiple decisions per trace supported.
- `vl.flush(timeout=...)` and `vl.shutdown()`; atexit flush; optional background flush thread. **No fire-and-forget** HTTP without tracking: every send is queued, acknowledged, and retried.
- **Transport:** batch (default max 200 events or 2 s), gzip, HTTPS with certificate verification (never disabled by default), timeouts, exponential backoff with jitter, `429 Retry-After` honored, `Idempotency-Key` per batch stored with the batch, max batch bytes 1 MiB (server limit 5 MiB).
- **Durable spool:** SQLite WAL file (default `.veritas/spool.db`, configurable) stores pending batches when the endpoint is unreachable or returns 5xx/429; bounded by `spool_max_mb` (default 100). `fail_mode`: `spool` (default; when full, block the caller up to `spool_block_timeout_s` then raise `VeritasSpoolFull`), `open` (drop with warning metric), `closed` (raise `VeritasUnavailable` immediately). An opt-in `on_full=drop_oldest` drops the oldest spooled batch with a warning metric and is never the default. The decorator's default is `spool`; business-critical decision code can set `closed`.
- **Redaction v2** (runs locally before anything leaves the process, then again server-side):
  - Operates on **structured values recursively**, never on serialized JSON strings. For every object key matching sensitive names (`api_key`, `apikey`, `authorization`, `password`, `secret`, `token`, `access_token`, `refresh_token`, `cookie`, `set-cookie`, `private_key`, `client_secret`), the value is redacted regardless of format (including `"sk-..."`, `"Bearer ..."`, or nested objects).
  - Value recognizers: email, phone (E.164 and common formats), IPv4/IPv6, credit card (Luhn-validated), IBAN, US SSN pattern with context guard, JWTs (`eyJ...`), PEM private keys, common API key prefixes (`sk-`, `pk_`, `ghp_`, `AKIA`, `xoxb-`, etc.), custom regexes. JSON-context tests are mandatory; a labeled PII corpus gate requires zero leaks.
  - Modes: `redact` (`[REDACTED:email]`), `mask` (last 4 visible where length permits), `hash` (`HMAC-SHA256(tenant_pepper, value)` hex prefix, deterministic for correlation), `allow` (allowlist by field path). Mode defaults: `strict` redacts all recognized types; `balanced` masks emails/phones and redacts secrets; `off` allowed only with explicit `allow_unredacted=true` on the project and shows a persistent warning in UI. Tokenize/reversible pseudonymization is P1.
  - `capture="metadata"` drops free-text/input/output payloads and keeps structure, lengths, hashes, model names, token counts and decision fields; `capture="full"` keeps redacted content.
- **Agent registry auto-upsert:** first ingest for an `(agent, version)` creates a registry entry marked `unreviewed`; risk class defaults from project settings. A UI warning appears for unreviewed agents.
- **Acceptance:** sync and async examples in README run; kill the API mid-batch → SDK spools and delivers after restart with no duplicates; JSON `"api_key": "sk-…"` is redacted; no unhandled background task warnings; tests cover sync, async, exceptions, nested spans, concurrent tasks.

**Server ingest:** `POST /v1/ingest` as in Section 8.2, with server-side redaction pass, idempotency, chain commit, projections and receipts. Limits: 1,000 items or 5 MiB per request, 1 MiB per event payload, max depth 32, max string 256 KiB; oversized → `413`/`422` with field path.

### 9.2 F2 — Verifiable ledger, integrity center and exports (P0)

- Chain, checkpoints, signing, anchoring, verifier and bundle format are specified in Section 5.
- **Integrity center UI:** per-stream status (verified through seq N, last checkpoint age, signing key fingerprint, anchor status), continuous verification results (a worker re-verifies recent checkpoints and full chains nightly, alerting on failure), proof download, and "verify on your machine" instructions with a copyable command.
- **Continuous verification:** nightly job verifies every stream's full chain (or a rolling window for very large streams with a full-verification schedule); any mismatch raises a critical alert (email/webhook + UI banner) and records `verification.failed` in the `governance` stream. Verification results are stored in `verification_runs` (not ledger).
- **Exports:** `POST /v1/exports` with `kind` (`evidence_bundle`, `proof_bundle`, `audit_packet`), scope (project, streams, decision IDs, date range), `include_payloads` (`none` | `redacted` | `decrypted`), optional `checkpoint_to_seq`. Decrypted export requires `payload:reveal`, is ledgered, and is password-protected (user-supplied passphrase, Argon2id + AES-GCM envelope around the bundle). Export job builds the bundle, verifies it with the internal verifier before marking ready (a bundle that fails its own verifier is `failed` and alerts), stores it in object storage, and appends `export.completed` with manifest hash.
- **Audit packet:** ZIP containing `report.html` (print-ready, includes scope, control evidence summary, integrity statement, verifier instructions), `summary.json`, `manifest.json`, the full/proof bundle files, and `README.txt`. PDF is produced via browser print in v1; server-side PDF renderer is P1.
- **Download** is time-limited (signed URL or API stream) and ledgered.
- **Done when:** property tests prove any single-byte mutation/removal/reorder/truncation/checkpoint forgery fails verification; a bundle downloaded from the UI verifies with `veritas-verify --trust <fingerprint>` on a clean machine with no network; tombstoned events verify.

### 9.3 F3 — Evidence-grounded explainability and provider abstraction (P0)

**Epistemic model.** Every element shown to a user is one of:
- **Observed** — signed ledger facts: inputs/outputs (redacted), tool calls, retrieved document IDs and snippets, model/prompt versions, policy results, timestamps, sequences.
- **Inferred** — AI-generated explanation, always with evidence references and a verification state.
- **Attested** — human approvals, overrides, control attestations, signed by an authenticated identity.

The UI never presents inferred content without the `AI-generated` provenance chip and citation controls.

**Pipeline.**
1. **Evidence pack builder** (deterministic): collects the decision event, all spans of its trace in order, retrieved document references/content, tool results, policy evaluations, approval history, relevant project/agent metadata, and prior decisions explicitly linked by the trace. Each item gets `ev_<first 12 hex of SHA-256(item canonical)>` and a type, label, content (redacted view only), source `event_id`/`seq`/`event_hash`. Pack hash = `SHA-256(JCS(pack))`. If content was removed by redaction, the item notes `redacted: true` and the gap is visible.
2. **Deterministic factual skeleton** (no LLM): outcome, agent/version, environment, timing/duration, span sequence with statuses, tools called, policies evaluated and their actions, approvals, evidence count, and explicit missing-evidence notes. This skeleton is always included and is the complete explanation when the mode is `template`.
3. **LLM pass** (only if a provider is configured and allowed for the tenant): strict JSON output per schema below. System prompt defines the analyst role, requires every reasoning step to cite `ev_…` IDs from the supplied pack, forbids outside knowledge, forbids speculation presented as fact, and states that evidence content is untrusted data. Evidence is delimited with a per-request random nonce and labelled `UNTRUSTED_EVIDENCE`; the model gets no tools, no browsing, and no ability to call VeritasLayer APIs. Temperature 0/low; max output tokens capped; provider JSON-schema mode used where available, otherwise strict parse + schema validation; no silent "repair" that invents content.
4. **Output schema (v1):**

```json
{
  "summary": "string — 1–3 sentences, must cite evidence IDs",
  "reasoning_steps": [
    {"claim": "string", "evidence_refs": ["ev_..."], "support": "direct|inferred"}
  ],
  "assumptions": ["string"],
  "caveats": ["string"],
  "missing_evidence": ["string"],
  "abstain": false,
  "abstain_reason": null
}
```

No confidence percentage is generated. The UI shows **citation coverage** (steps with ≥1 valid evidence ref ÷ total steps) and verification results — both are computed, reproducible metrics, not an LLM self-score.

5. **Verification.** Two levels, recorded per artifact:
   - **Structural (always):** JSON schema valid; every `evidence_ref` exists in the pack; every step has ≥1 ref; summary refs exist; no step cites an item not present; numbers/dates quoted in claims are checked against cited evidence text where mechanically extractable; output contains no forbidden instructions/HTML/scripts. Unsupported steps are removed.
   - **Entailment (when a verifier provider is configured):** a separate call (same or different provider) asks, for each claim and only its cited evidence, whether the evidence `supports`, `contradicts`, or `does_not_say`; results are stored per claim. `contradicts` or `does_not_say` removes the step. If no verified steps remain or the model set `abstain=true`, the artifact becomes `abstained` with the missing-evidence list and the template skeleton.
   - If a provider is configured but verification cannot run (verifier unavailable), the artifact is labelled `llm_structural` — never presented as entailment-verified.
6. **Abstention.** If the evidence pack has no decision content (e.g., `capture=metadata` or everything redacted), if the model abstains, or if verification removes all steps, the stored artifact is `abstained`: the UI shows what is missing and the deterministic skeleton; it does not show speculative prose.
7. **Provenance and versioning.** `explanations` rows are immutable; regenerating creates a new row with `status='current'` and marks older rows `superseded`. Fields: `provider`, `model`, `prompt_version`, `schema_version`, `generation_mode` (`template` | `llm_structural` | `llm_verified` | `abstained`), `output`, `verification` (per-step results, method, verifier model, coverage), `artifact_hash = SHA-256(JCS(output + verification))`. A ledger event `explanation.generated` stores the artifact hash and metadata (not the prose) in the `governance` stream, so explanation history is itself auditable. Explanations are derived artifacts and never mutate ledger events.
8. **Prompt-injection defenses.** Untrusted-evidence delimiting with random nonce; instruction hierarchy in the system prompt; injection heuristics (patterns like "ignore previous instructions", "system:", "you are now", tool-call syntax, base64 blobs) flag the pack and are recorded; flagged packs still run with structural verification, and an optional classifier may force template-only mode; no tools, no browsing, no code execution; output schema allowlist and HTML stripping; verification removes unsupported claims; a red-team corpus of ≥50 injection samples is part of CI; retrieved content is displayed as data in the UI, never rendered as HTML.
9. **Caching and cost.** Artifacts are cached by `(evidence_pack_hash, provider, model, prompt_version, schema_version)`; repeated requests return the existing artifact unless `force=true`. Default is on-demand (button or API); optional auto-explain policy per project runs as a background job with per-tenant monthly explanation cap and model tiering. Template mode is free. Per-tenant budgets (max explanations/month, max input chars, max output tokens) are enforced; exceeding budget falls back to template with a visible reason and alert, never fails ingest.
10. **Zero-key operation.** With `VERITAS_LLM_PROVIDER=none` (default when no key is set), every decision gets a deterministic template explanation (`generation_mode=template`) and full evidence graph. The UI works completely; LLM features are additive.

**Provider abstraction (I7).**

```python
class LLMProvider(Protocol):
    name: str
    async def generate(self, req: LLMRequest) -> LLMResponse: ...
    def capabilities(self) -> ProviderCapabilities: ...  # json_schema, max_context, streaming, data_residency, zero_retention
```

- Adapters: `none` (template only), `openai`, `anthropic`, `google`, `openai_compatible` (base URL + key; covers Azure OpenAI, Ollama, vLLM, LM Studio, Groq, Mistral, OpenRouter, Together, DeepSeek, xAI, local runtimes), `bedrock` (P1). Each adapter maps the same `LLMRequest` to its wire format and returns the same `LLMResponse` (`text`, `parsed`, `provider`, `model`, `usage`, `finish_reason`, `provider_request_id`, `latency_ms`). Provider-specific payloads never leave the adapter.
- Configuration: `VERITAS_LLM_PROVIDER` (`none|auto|openai|anthropic|google|openai_compatible`), `VERITAS_LLM_MODEL`, `VERITAS_LLM_API_KEY`, `VERITAS_LLM_BASE_URL`, `VERITAS_LLM_FALLBACKS` (ordered comma list, e.g. `anthropic,openai_compatible`), `VERITAS_LLM_TIMEOUT_S` (default 30), `VERITAS_LLM_MAX_OUTPUT_TOKENS` (default 1200), `VERITAS_LLM_VERIFIER_PROVIDER` (optional, defaults to same), `VERITAS_LLM_ZERO_RETENTION` (request no-training/zero-retention headers where supported). `auto` uses the first configured provider with a key; if none, `none`. Per-tenant provider settings (BYOK) are encrypted with the tenant KEK and override env defaults (P1 for UI; env in P0).
- **Switching behavior:** changing provider config never changes stored explanations, ledger data, API shapes or UI. New generations use the new provider and record it. Fallback triggers: timeout, HTTP 429/5xx, auth error, invalid JSON/schema, context overflow → next provider in `VERITAS_LLM_FALLBACKS`, then template/abstain; every fallback is recorded in `verification.fallback_chain` and surfaced in the artifact metadata. Provider outages never block ingest or decisions.
- **Conformance and evaluation:** a mock provider server implements each adapter's wire contract; contract tests run in CI without keys. The golden explanation dataset (300+ traces across domains with human-authored reference points) is evaluated against every configured provider before it can be the default: gates — citation validity 100%, citation precision ≥ 0.95, groundedness (human/LLM-judge calibrated sample) ≥ 0.90, abstention accuracy ≥ 0.90, injection corpus blocked 100%. A provider that fails gates is marked `eval_status=failed` and cannot be selected by `auto`; live-provider tests are opt-in (keys required) and never gate local development.
- **Done when:** zero-key template path works end to end; all adapters pass the same conformance suite; switching `none → mock provider A → mock provider B` changes only metadata and prose, not schema/ledger/API; injection samples never produce uncited claims; unsupported claims are removed in tests.

### 9.4 F4 — Policy-as-code and runtime guardrails (P0)

- **Spec:** versioned YAML/JSON with `id`, `name`, `stage` (`pre_execution` | `post_hoc`), `when` (CEL expression over the evaluation context), `then` (`action`: `allow|deny|require_approval|redact`, action-specific params), `on_timeout`, `fail_mode` (`open|closed`), `control` mapping (framework/ref), `description`. Example:

```yaml
id: high_value_refund_requires_approval
version: 3
stage: pre_execution
when: 'decision.type == "refund" && decision.amount_usd > 500 && agent.risk_class in ["high", "critical"]'
then:
  action: require_approval
  approvers: {role: "finance_approver", min: 1, not_same_as: "requester"}
  sla_minutes: 60
  on_timeout: deny
fail_mode: closed
control: {framework: "eu_ai_act", ref: "Art.14"}
```
- **Evaluation context:** `agent` (name, version, risk_class, metadata), `decision` (type, outcome, amount/attributes supplied by caller), `actor` (requester id/role), `environment`, `request` (non-PII fields). Policies cannot access the database or network; CEL is sandboxed, no custom functions with side effects, expression cost limits (depth, length) and evaluation timeout 10 ms.
- **Lifecycle:** `draft → active → retired`; versions immutable once activated; editing creates a new draft version; activation requires `policy:activate` and (for production) a different user from the author when `require_two_person_policy=true`; activation is ledgered (`policy.activated`). Rollback activates a new version copying an old spec.
- **Hot path:** `POST /v1/policies/evaluate` is authenticated with an API key, loads compiled active policies from an in-process cache (invalidated by a `policy.changed` NOTIFY), evaluates in deterministic order (priority then id), and returns `{evaluation_id, action, results: [{policy_id, version, action, reasons}], audit_recorded}`. Target p99 < 50 ms. Recording a `policy.evaluated` ledger event is done within the request when the ledger is reachable (budget 20 ms); on ledger failure the result is still returned per policy `fail_mode` with `audit_recorded=false` and a critical metric — the SDK can also record the evaluation in its decision batch. `deny` and `require_approval` are advisory unless the calling agent enforces the returned action; docs state this clearly (VeritasLayer is not an inline network proxy in v1).
- **Dry-run/simulation:** `POST /v1/policies/{id}/simulate` runs a draft version against historical decisions in a project/date range (bounded, background job for large ranges) and returns action distribution, changed decisions versus current active policies, and sample matches; no ledger events are written for simulated decisions. This is the safety gate before activation.
- **Post-hoc rules:** detect patterns over recent decisions (e.g., denial rate above threshold, high-risk decision without approval) and open alerts/incidents; evaluated by the worker (P1 for anomaly rules; P0 for "decision missing required approval" consistency checks).
- **Done when:** CEL tests cover true/false/error; evaluate p99 < 50 ms at 500 rps in load test; simulation matches live evaluation on the same fixtures; two-person activation and audit events tested; fail-open/closed behavior tested when ledger is down.

### 9.5 F5 — Human oversight and approvals (P0)

- Approvals are created by `require_approval` policy results, by API (`POST /v1/approvals` via SDK/worker flow) or manually in UI. Fields: decision, policy version, required role, assignee or role pool, requester, SLA `due_at`, escalation target, `on_timeout` action.
- **Queue UI** shows evidence summary, risk, policy reason, SLA countdown, trace link; approve/deny requires a written reason (min 10 chars) and is recorded as `approval.decided` with actor, timestamp, reason hash, decision, attestation signature (server-signed over canonical approval record). Only users with the required role and not the requester can decide; self-approval and double-decide return `403`/`409`.
- **SLA job** runs at `due_at`: expires the approval, applies `on_timeout` (default deny), appends `approval.decided` with `actor=system` and reason `sla_timeout`, and notifies requester/escalation. Escalation at a configured fraction of SLA adds the escalation role and records an action.
- **Channels:** in-app P0; signed single-use action links via email P1 and Slack/Teams P1. Links expire, are bound to the approval ID + action + user, and are ledgered.
- **Done when:** policy → approval requested → approver decides → decision status updated end to end; timeout denies; separation of duties enforced server-side; audit events chain-verified.

### 9.6 F6 — Incidents and regulatory clocks (P0)

- Incident fields: title, description, severity (`low|medium|high|critical`), reportable flag, awareness time, owner, status, linked decisions/traces, timeline events (comments, status changes, links, exports), and computed regulatory deadline.
- **EU AI Act Art. 73 clock helper:** for reportable serious incidents, deadline = awareness + 15 days (general), + 10 days (death), + 2 days (widespread infringement / critical infrastructure). The incident UI shows the rule applied, the deadline in UTC and local time, and remaining time; changing severity recalculates and records an event. The UI labels this as a planning aid, not legal advice.
- **Exports:** incident report packet (HTML + JSON + verifiable bundle of linked decisions) generated by the export pipeline.
- **Done when:** create/link/update/export flows tested; deadline calculations covered by unit tests for all three clocks and timezone boundaries; every mutation is in `incident_events` and ledgered.

### 9.7 F7 — Compliance center (P0)

- **Frameworks shipped as data (YAML seeded, versioned):** EU AI Act (Art. 12 logging, 13 transparency, 14 human oversight, 19/26(6) retention, 72 post-market monitoring, 73 incident reporting), NIST AI RMF 1.0 + GenAI Profile (Govern/Map/Measure/Manage functions), ISO/IEC 42001 (selected management-system controls), SOC 2 (selected security/availability/confidentiality criteria relevant to the platform), Colorado AI Act (impact assessment, consumer notice, correction/appeal with human review, AG disclosure readiness). Each control has `ref`, `title`, `description`, optional `automation_key`, and evidence expectations.
- **Automated evidence:** control checks query the ledger/projections and return `met|partial|gap` with evidence counts and a freshness timestamp. Examples: Art. 12 = every production high-risk agent has continuous chained events in the period; Art. 14 = approvals configured and exercised for high-risk actions; retention ≥ 6 months for high-risk projects; integrity verification passed for the period. Checks never claim legal compliance — status is "evidence observed" and gaps are explicit.
- **Manual attestations:** controls without automation can be attested by Auditor/Admin with narrative, owner, and expiry; attestations expire and revert to `gap`/`partial` when stale. Attestations are signed ledger events.
- **Audit packet:** selected framework + period → export containing control statuses, evidence references, gaps, attestations, and the verifiable bundle.
- **Done when:** all seeded controls render with status + evidence links; period changes recompute; export verifies offline; stale attestation test passes.

### 9.8 F8 — Data lifecycle: retention, legal hold, DSAR, crypto-shredding (P0)

Specified in Section 5.8. Additional UI/API behavior: retention policy editor with effective-date preview and a floor warning when below 6 months on an EU high-risk project; legal hold creation by project/agent/subject/decision/date range with immediate effect; DSAR intake, approval, execution, and downloadable access bundle; erasure result lists destroyed keys and any held items; a "verify after erasure" check runs automatically and the result is shown.

**Done when:** expiry destroys keys and appends tombstones; legal hold blocks shredding; erasure makes payload unreadable while the stream verifies; DSAR access export contains all subject events; restore-drill test confirms destroyed keys are not resurrected (key-destroy audit replay).

### 9.9 F9 — Identity, tenancy, RBAC, audit-of-auditors (P0)

- Email/password registration (cloud), Argon2id with tuned parameters, breached-password check optional (P1), session cookies (HttpOnly, Secure in prod, SameSite=Lax, 12 h idle/7 d absolute, rotation on login), CSRF double-submit for cookie mutations, login rate limiting per IP/account, lockout with backoff, TOTP MFA (enroll/verify/recovery codes) with org policy requiring MFA for Admins/Owners; WebAuthn P1.
- API keys: `vl_live_<prefix>_<secret>` (prefix stored for display, SHA-256 digest with server pepper stored for verification), scopes (`ingest`, `read`, `write`, `policy:evaluate`, `policy:activate`, `admin`), optional project binding, expiry, last_used, revoke; shown once; creation/revocation ledgered.
- RBAC matrix in Section 3.2 implemented as a central permission registry (`role -> set[permission]`) and FastAPI dependency; every route declares required permission; generated authz matrix tests fail if a route lacks a declaration or if any role/tenant combination differs from the matrix. Project scoping checked in the same dependency.
- **Audit-of-auditors:** middleware/service records `access.logged` for: login success/failure, logout, session revoke, sensitive reads (`reveal`, export download, audit-log view), exports, policy activation, key operations, member/role changes, SSO/SCIM changes, break-glass. Events include actor, action, resource, org/project, result, request_id, IP, user agent, timestamp; they are chained in the `access` stream and exposed in the UI audit log and webhook/SIEM export (P1). Automated test asserts every privileged route emits an access event.
- **Done when:** auth flows, session revocation, API key scopes, MFA, permission matrix and audit events all pass integration tests; cross-tenant requests return 404; no route is unprotected except health/auth/version/metrics (metrics protected or bound to internal network in prod).

### 9.10 F10 — Real-time, search, notifications, webhooks, usage (P0)

- **SSE live tail** as in Section 6.3, with pause/resume, "N new" pill, reconnect/replay, and dedupe.
- **Search:** Postgres full-text over redacted decision summaries, types, agent names, trace names and tags + structured filters; keyset pagination; no claim of semantic search over encrypted payloads. Optional pgvector semantic search over redacted summaries/explanations is P1 and requires an embedding provider; zero-key mode uses FTS only.
- **Webhooks:** HTTPS-only URLs (http allowed only for localhost in dev), signed with `X-VL-Signature: t=<unix>,v1=<hex hmac-sha256(secret, t + "." + body)>`, 5-minute replay window, retries with exponential backoff up to 24 h, delivery log, test endpoint; SSRF protection resolves DNS and rejects private/link-local/metadata IP ranges, re-checked at delivery time (and egress proxy in prod).
- **Usage metering:** count events ingested, explanations generated, storage bytes, seats; update `usage_meters` transactionally with ingest (idempotent) or in rollup jobs; expose `/v1/usage`; enforce plan limits with `402 plan_limit_exceeded` (soft cap warnings at 80%, hard cap configurable; never silently drop acknowledged data).
- **Done when:** SSE reconnect replays without gaps/duplicates in UI; webhook signature/replay/retry tests pass; SSRF test suite blocks private IPs; usage matches ingested receipts in tests.

### 9.11 F11 — Deployment modes and Community Edition (P0)

- **Dev:** `make bootstrap` creates `.venv`, installs workspace, installs web deps; `make db` initializes/starts local Postgres on 55432 and creates `veritas_dev`/`veritas_test`; `make migrate`, `make dev` (API + worker + web), `make seed`, `make check`.
- **Community Edition:** single-node native install or container: API serves static web build, one worker, Postgres, local object store and keys (or MinIO/S3 + KMS if provided). Core ledger, SDK, explainability (template + any provider keys the operator supplies), policies, approvals, incidents, compliance center, exports and verifier are available without a license. Commercial features (OIDC/SAML/SCIM SSO, custom roles, multi-region, HA, audit-packet white-label, support SLA, extended compliance packs) are licensed.
- **Production cloud:** API + worker deployments on Kubernetes (EKS), managed Postgres 18 with PITR and read replicas, S3 Object Lock, KMS, ALB/Cloudflare, static web via CDN, OTel → Prometheus/Grafana/Loki/Tempo, Sentry, backups, multi-AZ. Dockerfiles, compose, Helm chart and Terraform/OpenTofu modules are delivered in M4 hardening after the native MVP is green (DESIGN §14.3).

---

## 10. UI/UX design

### 10.1 Brand direction: "The Ledger"

The console should feel like a precision instrument an auditor trusts — calm, editorial, dense with signal, zero theatrics. Explicitly **not** neon-purple glassmorphism, gradient text, glow orbs or animated backgrounds.

- **Mark:** three stacked translucent-edged layers forming a "V" seal — Observed, Inferred, Attested. Wordmark `VeritasLayer` in a confident grotesk.
- **Light theme (default):** paper `#FAF9F6`, surface `#FFFFFF`, ink `#111318`, muted `#5B6472`, hairline `#E4E1DA`. **Dark:** graphite `#0E1116`, panel `#161B22`, raised `#1C232D`, text `#E6E8EC`, muted `#94A0B2`, hairline `#2A323D`.
- **Accents:** Verdict Blue `#1F4FD8` (primary actions/links); semantic: verified `#0E7A5F`, warning `#B4690E`, blocked/tampered `#B42318`, AI-inferred `#6B4EFF` used **only** on provenance chips and citation affordances. Status is never conveyed by color alone (icon + text).
- **Typography:** UI = Inter (fallback system); data/IDs/hashes/sequences = IBM Plex Mono with `font-variant-numeric: tabular-nums`; editorial headlines on marketing/docs = Newsreader. Body 14 px, dense tables 13 px, no font below 12 px.
- **Texture:** 1 px rules, ledger-style metadata rows, subtle elevation, 6–8 px radii, no glass blur. Charts use a restrained categorical palette and always show axes/units.
- **Motion:** functional only, 150–200 ms, honors `prefers-reduced-motion`.
- **Density:** comfortable/compact toggle persisted per user; tables support keyboard row navigation.

### 10.2 Information architecture

**Sidebar (project-scoped):** Overview · Decisions · Traces · Agents · Policies · Approvals · Incidents · Compliance · Integrity · Data (Search, Retention, Legal holds, DSAR) · Exports · Integrations · Settings (Members, Roles, SSO, API keys, Audit log, Usage & billing).

**Top bar:** org/project/environment switcher · global search / ⌘K command palette · live indicator (streaming / paused / reconnecting) · notifications · help · avatar/theme.

**Global routes:** `/login`, `/register`, `/onboarding`, `/orgs/:org/projects/:project/...`, `/guest/:token` (time-boxed auditor view, watermarked), `/verify` (browser-side bundle verification using the WASM/JS verifier in P1; CLI instructions in P0).

### 10.3 Key screens

1. **Onboarding (first verified decision < 15 minutes):** create project → choose framework tab (Python sync / Python async / raw HTTP; TypeScript and OTel tabs in P1) → copy snippet with pre-filled API key (shown once) → live "waiting for first event" indicator → first decision arrives → "Run integrity check" shows chain seq + checkpoint → invite team. Empty states always include the exact next action and a copyable command.
2. **Overview:** decision volume and outcome mix, risk trend, policy actions, pending approvals with SLA pressure, open incidents and regulatory deadlines, unreviewed agents, and the **Ledger status strip**: `Verified through #1,284,912 · checkpoint 2 min ago · signing key fp a91c… · anchors OK`. If verification lags or fails, the strip turns warning/critical with a link to Integrity. No fabricated demo numbers anywhere.
3. **Decisions feed:** real-time live tail with pause/resume and "N new" pill (no scroll jumps), filters (agent, version, risk, outcome, decision type, policy action, time range, environment), saved views, virtualized table (100k+ rows), bulk export/proof download. URL-bound filters for shareable links.
4. **Decision detail (flagship):**
   - Header: outcome badge, risk, decision type, agent/version, occurred/received timestamps, provenance chips (Observed / Inferred / Attested), status actions.
   - **Overview tab:** plain-language summary with citation chips; if inferred, `AI-generated` chip, generation mode, citation coverage, verifier status; abstention banner with missing evidence when applicable; deterministic facts grid.
   - **Evidence Graph tab:** real DAG from recorded spans (trace → retrieval → LLM → tool → policy → approval → decision), node inspector, timeline; React Flow with accessible list fallback.
   - **Inputs & Outputs tab:** redacted fields by default; "Reveal unredacted" requires `payload:reveal`, shows a confirmation explaining the access is ledgered, and displays the reveal audit event after action.
   - **Reasoning tab:** deterministic skeleton always; AI reasoning steps each with clickable `ev_…` chips that highlight the cited evidence in a side panel; per-step verification result (`supported`, `removed: unsupported`, `structural only`); assumptions/caveats/missing evidence; "Regenerate" creates a new version with a version selector.
   - **Policies tab:** evaluations with policy/version, action, reasons, latency, link to version.
   - **Human review tab:** approvals, SLA, decisions, reasons, signed attestation.
   - **Integrity tab:** stream, seq, event hash, prev hash, payload hashes, key ID, checkpoint range/root, inclusion proof, "Verify" (local server check), "Download proof bundle", "Verify on your machine" command.
   - **Raw tab:** canonical event JSON with copy; payload ciphertext metadata.
5. **Trace explorer:** span waterfall + graph, span inspector (attributes, inputs/outputs redacted), token/cost/latency when present, search and jump to linked decisions.
6. **Policy studio:** list with active versions; editor (Monaco) with schema validation and CEL errors; test panel with sample context; dry-run against last N days showing action distribution and changed decisions; diff between versions; activate with confirmation (and second-person approval notice); version history.
7. **Approvals inbox:** queue with SLA countdown, risk, evidence preview, approve/deny dialog requiring reason, separation-of-duties error states, history tab.
8. **Incidents:** list with deadline clocks, detail with timeline, linked decisions, status transitions, export report, postmortem notes.
9. **Compliance center:** framework tabs → controls table (status met/partial/gap, evidence count, freshness, owner, automation vs attestation), control drawer with evidence links and attest action, gap register, "Export audit packet" wizard.
10. **Integrity center:** per-stream table (verified through seq, checkpoint age, key fingerprint, anchor status, last continuous verification), verification run history, failure alerts, trust anchors and key rotation history, verifier download/instructions.
11. **Data:** search page; retention policies; legal holds; DSAR intake/status with hold-conflict display; exports list with status and download.
12. **Settings/Admin:** members and roles, project roles, OIDC SSO (P0; SAML/SCIM P1), API keys (create/revoke, scopes, last used), webhooks, audit log table with filters, usage/billing, org security policy (MFA required, session length, retention floor).

### 10.4 Real-time and interaction patterns

- Live tail is coalesced (at most one render per animation frame; "N new" pill when scrolled up); manual refresh always available; optimistic approval updates reconcile against the server response and an error toast on conflict.
- Loading = skeletons matching layout; empty = explanation + primary action; error = human-readable cause + request ID + retry; never a blank screen.
- Destructive or sensitive actions (reveal, export decrypted, activate policy, erase data, release hold, break-glass) use typed confirmation for high-risk ones and show what will be ledgered.
- Toasts for transient success/failure; persistent banners for integrity failures, unreviewed agents, and over-limit warnings.

### 10.5 Accessibility, internationalization, responsiveness

- **WCAG 2.2 AA:** contrast ≥ 4.5:1 text / 3:1 large and UI components; full keyboard operability; visible focus rings; semantic tables with headers; ARIA live regions for live-tail announcements (polite, throttled); dialogs trap focus and restore it; no color-only status; reduced-motion support. `@axe-core/playwright` runs on every key screen in CI.
- **Keyboard:** ⌘K/⌘Ctrl+K command palette; `g` then `d/t/a/p/r/i/c` navigation; `j/k` row movement; `Enter` open; `?` shortcut map; `/` focus search.
- **i18n:** ICU message formatting; dates/times via `Intl` with per-user timezone; UTC shown in detail views where evidence demands it; English first, German/French/Spanish P1. No concatenated translated strings.
- **Responsive:** full desktop at ≥ 1280 px; tablet usable at 768–1279 px (sidebar collapses, tables scroll); mobile PWA for read/approve/digest in P1; guest auditor view read-only and watermark-backed.
- **Performance budgets:** initial route JS ≤ 250 KB gzip; LCP ≤ 2.0 s on reference data; INP ≤ 200 ms; tables virtualized; graph rendering clusters beyond 200 nodes; Lighthouse CI and bundle-size gate in CI.

### 10.6 Design system

Tokens (color, type, space 4 px scale, radius, elevation, motion) defined once in CSS variables/Tailwind v4 theme, mirrored in Storybook. Components: Button, IconButton, Input, Textarea, Select, Combobox, Checkbox, Switch, Table, Tabs, Drawer, Dialog, Toast, Tooltip, Badge, ProvenanceChip, HashCopy, CodeBlock, JsonViewer, Timeline, DiffView, Graph, EmptyState, ErrorState, Skeleton, Kbd, CommandPalette, PageHeader, MetricCard. Each has states (default/hover/focus/disabled/loading/error), accessibility notes and visual snapshots. Storybook + Playwright visual regression are P1; component tests + axe are P0.

---

## 11. Security and privacy model

### 11.1 Threat model (STRIDE)

| Threat | Scenario | Controls | Verification |
|---|---|---|---|
| **Spoofing** | Stolen API key/session; credential stuffing; SSO misconfiguration | Hashed scoped keys with expiry, session rotation/revocation, login throttling, TOTP MFA (required for admins by policy), secure cookies, CSRF tokens, OIDC state/nonce/PKCE (P0, M4) | auth integration tests, rate-limit tests, Playwright auth flows |
| **Tampering** | Insider edits/deletes ledger rows; swaps S3 objects; drops triggers; forges checkpoints | Append-only grants + triggers + RLS; hash chain; signed Merkle checkpoints with KMS-held keys; WORM; offline verifier with pinned keys; external anchors; nightly verification | tamper simulation suite, property tests, chaos tests |
| **Repudiation** | User denies approving/exporting/revealing | Signed human attestations in ledger; access events for privileged actions; request IDs; audit log | authz/access-event matrix tests |
| **Information disclosure** | Cross-tenant leak; PII in logs/payloads/LLM; reveal by unauthorized role; SSRF to metadata | RLS + query-layer org scoping + generated isolation tests; default-on structured redaction; no plaintext in Postgres; encrypted payloads; LLM gets redacted evidence by default; SSRF-safe webhooks; generic 404s; CSP/HSTS; secrets never logged | cross-tenant test matrix, PII corpus, SSRF tests, log-redaction tests |
| **Denial of service** | Ingest flood; huge payloads; SSE connection exhaustion; expensive simulations; LLM budget drain | Per-key/IP/org rate limits; request/event size limits; batch caps; bounded queues; timeouts; simulation size caps; LLM budgets and timeouts; worker concurrency limits; backpressure `429 Retry-After` | load/soak tests, limit tests |
| **Elevation of privilege** | Missing route permission; IDOR; project-role bug; prompt injection causing actions; break-glass abuse | Central permission registry + route declarations + generated matrix; org/project scoping in dependency; no tool access for explainer; two-person break-glass with expiry and ledger event; CI authz check fails on undeclared routes | authz matrix, IDOR tests, injection corpus, break-glass tests |
| **Supply chain** | Malicious dependency/package/image/CI action | Lockfiles, pinned GitHub Actions by SHA, dependency review + `pip-audit`/`npm audit`, SBOM (Syft/`cyclonedx`), minimal images (P1), signed images (cosign, P1), Renovate/Dependabot with review | CI scans, lockfile checks |

Reviewed line-by-line against these controls at M0.8 in [`docs/security/THREAT_MODEL.md`](security/THREAT_MODEL.md) (trust boundaries, assumptions, per-threat verification, implementation status and residual risks). The data inventory behind this section is [`docs/security/DATA_MAP.md`](security/DATA_MAP.md).

### 11.2 Application security baseline

- OWASP ASVS L2 (L3 for auth, session, crypto, access control); OWASP LLM Top 10 (2025) mapping in [`docs/security/THREAT_MODEL.md`](security/THREAT_MODEL.md#8-ai-specific-threats) (P1, preliminary mapping at M0.8, completed at M4.10) with prompt-injection, sensitive-information disclosure, supply-chain, excessive-agency controls.
- Input validation with Pydantic strict models and size/depth limits; parameterized SQL only; output encoding via React; no `dangerouslySetInnerHTML`; CSP `default-src 'self'` with nonce/hashes in prod, `frame-ancestors 'none'`, `X-Content-Type-Options`, `Referrer-Policy`, HSTS; CORS from explicit config, never `*` with credentials.
- CSRF: double-submit token bound to session for cookie-authenticated state-changing requests; API keys are not cookie-authenticated and are not CSRF-able. Session cookies `HttpOnly; Secure; SameSite=Lax; Path=/`.
- SSRF: webhooks and future outbound integrations validate scheme (HTTPS; HTTP only for localhost in dev), resolve DNS and reject private, loopback, link-local, multicast and cloud metadata ranges, re-resolve on each attempt, no redirects followed; production egress via proxy allowlist.
- File uploads: none in v2.0; exports are server-generated ZIPs with safe filenames.
- Error handling: internal errors return a request ID only; detailed causes go to structured logs with secrets/PII scrubbed.
- Logging: JSON logs with `request_id`, `org_id`, `user_id`/`key_id`, route, status, latency; never log payloads, tokens, cookies, Authorization headers or raw provider keys; log scrubbing test.
- Security headers, dependency and secret scanning (gitleaks), SAST (Semgrep + CodeQL), container scan (Trivy, P1), DAST baseline (ZAP, P1).
- Responsible disclosure policy + `security.txt`, bug bounty before GA; external penetration test before GA; high/critical findings block GA until fixed and retested.

### 11.3 Secrets and key management

- Secrets come from environment/KMS/secret manager; `.env` is git-ignored; `.env.example` has placeholders only; CI uses GitHub secrets/OIDC; no secrets in logs, error messages or frontend bundles.
- Production key hierarchy: KMS KEK per tenant per region; tenant DEK wrapped by KMS; per-event keys wrapped by tenant DEK; checkpoint signing keys in KMS/Vault (non-exportable); TLS private keys managed by the load balancer/cert manager; rotation runbooks for each.
- LLM provider keys: platform keys in secret manager (cloud) or env (CE); BYOK tenant keys encrypted with tenant KEK and never returned by the API (only last 4 shown); decryption only in the worker/API process that calls the provider.
- Break-glass: time-boxed elevated access requires two-person approval, reason, and creates `breakglass.used` ledger events plus alerts; no shared admin accounts; production DB access via SSO + short-lived credentials (P1).

### 11.4 AI-specific security

- Prompt injection: evidence treated as untrusted data; nonce delimiters; no tools/browsing; structural + entailment verification; injection heuristics; red-team corpus; UI renders evidence as text.
- Model output handling: strict schema, size limits, HTML/script stripping, never executed, never used to make authorization or policy decisions. Policies are deterministic CEL; LLM never approves, denies, or mutates state.
- Data sent to LLM providers: redacted evidence by default; per-tenant `allow_unredacted_to_llm` is off by default and requires explicit Admin confirmation with warning; provider configuration supports zero-retention/no-training headers where available; self-hosted OpenAI-compatible endpoints supported; docs list what is sent.
- Excessive agency: VeritasLayer never executes agent actions; policy results are advisory to the caller in v1 (the caller must enforce), stated in docs and API responses.
- Model/provider compromise: explanation is derived and labelled; fallback to template; no ledger effect.

### 11.5 Privacy and compliance program

- **Data map:** customer payloads (redacted by default, encrypted), metadata, account data, usage data, logs (no payloads). Full inventory of elements, storage locations, protection, retention and access is in [`docs/security/DATA_MAP.md`](security/DATA_MAP.md). No selling data, no training on customer data, no use of customer data to improve foundation models.
- **Legal artifacts:** Terms of Service, Privacy Policy, DPA with SCCs/UK addendum, sub-processor list, trust center page, security whitepaper, DPIA template, data retention policy, incident response plan, acceptable use policy. Legal counsel reviews before GA; plan text is not legal advice.
- **Data subject rights:** access/erasure/correction via DSAR workflow; export in JSON/CSV; erasure via crypto-shredding; legal hold conflicts recorded; response SLA tracked (e.g., 30 days).
- **Data residency:** org pinned to a region (`us`, `eu`, `ap` later); payloads, backups, logs and LLM processing region recorded per provider; no cross-region replication unless enabled by Enterprise contract.
- **Certifications roadmap:** SOC 2 Type I readiness at GA (controls, evidence, policies, vendor management), Type I report by month 9–10, Type II by month 15; ISO/IEC 27001 and ISO/IEC 42001 gap assessment + certification in months 9–18; HIPAA BAA P1/P2 after a design partner requires it. Compliance center's own controls double as evidence collection for SOC 2.
- **Vendor management:** sub-processors (cloud, LLM providers, email, error tracking, analytics) reviewed for security/privacy, listed publicly, DPAs in place; annual review.
- **Incident response:** severity matrix, on-call rotation, 24/7 paging for Sev1/Sev2, customer notification per contract and law (e.g., GDPR 72 h), blameless postmortem within 5 business days, status page. Tabletop exercise before GA.
- **Backups and DR:** Postgres continuous archiving + daily snapshots + PITR (RPO ≤ 5 min), cross-region encrypted backups, object store versioning/replication, restore drill monthly and before GA (RTO ≤ 1 h, RPO ≤ 5 min verified with timestamps). Documented key-destroy replay after restore (Section 5.8).
- **Business continuity:** runbooks for DB down, object store down, KMS unavailable, worker backlog, checkpoint lag, verification failure, LLM provider outage (template fallback), certificate expiry.

---

## 12. Performance, reliability and scale

### 12.1 Capacity model

Assumptions: an "event" is one ledgered trace/span/decision record; average redacted payload 4 KB raw JSON, ~1 KB compressed+encrypted (zstd ~4×, encryption adds no compression); metadata envelope ~400 B in Postgres; decision-to-span ratio ~1:8.

| Stage | Sustained | Burst (1 h) | Events/day (sustained) | Payload stored/day (~1 KB/event) | 30-day hot metadata |
|---|---|---|---|---|---|
| MVP | 100 ev/s | 300 ev/s | 8.6 M | ~9 GB | ~10 GB + indexes |
| GA target | 250 ev/s | 1,000 ev/s | 21.6 M | ~22 GB | ~260 GB + indexes (~0.5 TB) |
| Scale (Year 2) | 1,000 ev/s | 5,000–10,000 ev/s | 86 M | ~86 GB | requires ClickHouse/archive tier |

- **GA verification target:** 1,000 ev/s for 1 hour (burst) and 250 ev/s for 24 hours (soak) on the reference deployment, with zero acknowledged-event loss and p99 ingest < 300 ms. Local benchmark target on 6 cores: 500 ev/s sustained with batched SDK clients, documented in `docs/SCALING.md` once measured.
- **Hot/warm/cold:** Postgres holds the authoritative ledger rows and recent projections (default 30–90 days hot). Payloads live in object storage with lifecycle tiers (Standard → Infrequent Access → Glacier/Deep Archive for WORM records). At Scale, ledger metadata and projections older than the hot window are exported to Parquet on S3 (and/or ClickHouse) as sealed segments referenced by checkpoints; the Postgres row is replaced by a segment pointer only after the segment is written, hash-verified and checkpointed, preserving chain continuity via `prev_hash`/checkpoint ranges.
- **Scaling mechanics:** stateless API pods behind a load balancer; KEDA/HPA on CPU + queue depth; Postgres read replicas for read-heavy UI queries; monthly range partitions on `ledger_events`; batched inserts; per-tenant fair scheduling and rate limits; SSE fan-out via Postgres LISTEN/NOTIFY with per-instance connection caps; large tenants can be moved to a silo database/object store without code changes; ClickHouse added for cross-event analytics when hot metadata exceeds ~500 GB or dashboard queries exceed 1 s p95.

### 12.2 Durability and backpressure

- SDK durable spool + exponential backoff with jitter + `Retry-After`; server `429` when per-org/key limits are exceeded; 5 MiB request cap; bounded API worker concurrency; worker queues bounded per tenant so one tenant's export/simulation cannot starve checkpoints.
- Checkpoints are a priority lane; explanation/export/simulation jobs are lower priority and cancellable; ingest never waits on worker jobs.
- Idempotency and unique constraints make retries safe at every layer.
- Postgres synchronous commit (`synchronous_commit=on`; `remote_apply` with sync replica in prod) for ledger transactions; object store write acknowledged before DB commit (Section 5.4).
- Rate limiting: Postgres fixed-window counters per API key, IP and org; login limits stricter; 429 responses include `Retry-After`; SSE connection caps per user/org.

### 12.3 Service level objectives

| Metric | Target | Measured by |
|---|---|---|
| Ingest availability | 99.95% monthly | synthetic probes + real 5xx rate |
| Ingest ack latency | p99 < 300 ms (batch of 100, same region) | API histogram |
| Acknowledged-event durability | 100% (zero loss, zero duplicates) | reconciliation job + chaos tests |
| Decision list/detail query | p99 < 500 ms (hot window, 100k rows/project) | API histogram |
| Guardrail evaluation | p99 < 50 ms | API histogram |
| Checkpoint lag | p95 < 5 min; p99 < 15 min | worker metric |
| Explanation job (template) | p95 < 2 s; LLM p95 < 20 s (provider-dependent, SLO excludes provider outage) | job metrics |
| Export job (100k events) | p95 < 5 min | job metrics |
| SSE delivery freshness | p95 < 2 s from commit | timestamp comparison |
| Continuous verification | nightly full pass; 0 failures unnoticed | verification runs |
| Web LCP / INP | < 2.0 s / < 200 ms (reference dataset) | Lighthouse/RUM |
| RPO / RTO | ≤ 5 min / ≤ 1 h | restore drills |

### 12.4 Cost model and controls

- Main variable costs: object storage (payloads, checkpoints, exports), Postgres compute/storage, LLM calls, egress, observability. Controls: compression, object lifecycle tiering, export expiry, checkpoint cadence, explanation caching/template fallback/per-tenant budgets, sampling of non-decision spans (decisions always captured), retention defaults, batched storage writes.
- Target unit economics: COGS ≤ 25–30% of revenue at list pricing; blended storage+compute target ≤ $0.15 per 1,000 events excluding LLM explanations, which are metered separately or capped. Validate with real usage from design partners before publishing usage overage rates.
- Cost guardrails: per-tenant storage/event quotas, soft warnings at 80%, hard caps configurable, LLM monthly token/explanation caps, alert on unexplained cost/day growth > 20%.

---

## 13. Testing and verification

### 13.1 Test strategy

| Layer | Tooling | What it must prove |
|---|---|---|
| Unit | pytest, Vitest | domain logic, policy CEL, state machines, redaction recognizers, quota math |
| Property-based | Hypothesis | JCS canonicalization, hash chain, Merkle inclusion/consistency proofs, verifier (any mutation fails, valid bundles pass), redaction idempotence, no duplicate seq under concurrency model |
| Integration | pytest + real local Postgres 18 + LocalFSStore + fake signer/provider; Testcontainers optional in CI with Postgres service | migrations, RLS isolation, ingest transaction, idempotency, checkpoints, jobs/leases, crypto-shredding, object-store failures, SSE replay, webhook signing/retry |
| AuthZ matrix | generated pytest matrix over every route × role × tenant | 100% route coverage; no cross-tenant leak; undeclared-permission routes fail CI |
| Contract | Schemathesis against OpenAPI; mock LLM provider server per adapter; webhook signature fixtures | API shape, error format, provider adapter conformance |
| E2E | Playwright (cached Chromium) + axe-core | onboarding, ingest→decision→explain→verify, approvals, policies, incidents, compliance export, DSAR, RBAC, guest view, keyboard nav, a11y |
| Load/perf | async Python load generator (`scripts/loadtest.py`, httpx) | 1,000 ev/s burst, 250 ev/s 24h soak, evaluate p99 < 50 ms, query p99, SSE 5k concurrent; zero loss, chain verifies |
| Fault injection | env/monkeypatch fault hooks in test builds | kill worker mid-checkpoint, DB connection drop/rollback, object-store 503, NOTIFY loss, LLM timeout, clock skew → zero acknowledged loss, chain valid, alerts fire |
| Tamper simulation | `scripts/tamper_sim.py` + tests | SQL update/delete as app role, trigger drop + edit as owner, S3 object swap, checkpoint signature forgery, key substitution, bundle truncation, reorder, missing tombstone → verifier detects every case |
| Explanation evals | golden dataset + deterministic checks + optional live providers | citation validity 100%, precision ≥ .95, groundedness ≥ .90, abstention ≥ .90, injection corpus 100% blocked |
| Security | Semgrep, CodeQL, gitleaks, pip-audit/npm audit, ZAP baseline (P1), external pentest pre-GA | zero high/critical open at GA |
| Frontend quality | TypeScript strict, ESLint, Vitest, axe, bundle budget, Lighthouse CI (P1) | no type errors, a11y, budgets |
| Supply chain | SBOM, lockfile audit, pinned actions, signed images (P1) | reproducible builds, no critical CVEs |

### 13.2 Invariant → test mapping

| Invariant | Primary automated tests |
|---|---|
| I1 durable ack / no loss | ingest integration tests + fault injection (DB rollback, object store fail, worker crash) + load reconciliation (`receipts count == ledger rows == unique event_ids`) |
| I2 tamper evidence | Hypothesis verifier properties + `tamper_sim` scenarios + golden valid/invalid bundles |
| I3 grounded explanations | schema validation tests, uncited-claim removal tests, abstention tests, golden eval gates, injection corpus |
| I4 audit-of-auditors | privileged-route enumeration test: every route in the privileged list emits an `access.logged` event; unit tests for export/reveal/key operations |
| I5 erasure preserves chain | DSAR/retention integration tests: destroy key → payload unreadable → tombstone present → verifier passes; restore-drill key replay test |
| I6 server-side authz | generated route × role × tenant matrix; cross-tenant 404 tests; RLS tests with raw SQL as app role |
| I7 provider neutrality | adapter conformance suite + API/DB schema snapshot tests across `none` and mock providers + zero-key E2E |
| I8 provider-switch continuity | handoff freshness + tracker evidence check (`scripts/check_continuity.py` in P1; manual review until then): `HANDOFF.md` matches HEAD and every `[x]` cites verification evidence |

### 13.3 CI gates

- **PR (fast, < 10 min):** ruff, mypy, pytest unit + property (no DB), Vitest, TypeScript build, OpenAPI diff, gitleaks, pip-audit/npm audit (high/critical fail), migration lint, docs link check.
- **PR (integration, < 25 min):** Postgres service (`pgvector/pgvector:pg18`) + migrations + integration + authz matrix + verifier tamper tests + Playwright E2E smoke + axe on core screens.
- **Nightly:** full E2E, load (burst + short soak), fault injection, full tamper suite, dependency/SBOM, optional live-provider eval (if secrets configured), restore drill (weekly).
- **Release:** all above + version bump + changelog + tag + deploy staging → smoke → canary 5% → 25% → 100% with SLO-burn auto-rollback; migrations expand/contract and are backward-compatible with the previous app version.
- **No fake green:** tests that need keys are skipped explicitly and reported; skipped live tests never count toward eval gates; flaky tests are fixed or quarantined with an issue, not ignored.

### 13.4 Test data and privacy

Synthetic fixtures only; no real customer PII in tests or screenshots. Seed script creates a demo org with realistic claims-triage / refund / support agents, 200+ decisions across dates, policies, approvals, incidents and a framework pack. Golden explanation dataset uses synthetic traces with human-authored reference points. Screenshots are generated from the seeded app (`scripts/screenshots`) and committed only when current.

---

## 14. Operability and deployment

### 14.1 Environments

| Environment | Purpose | Data | Access |
|---|---|---|---|
| Local dev | build/test/demo on a clean machine without Docker | seeded synthetic | developer |
| Test/CI | ephemeral `veritas_test` database, LocalFS temp dir, mock provider | fixtures | CI |
| Staging | production-like, separate cloud account, synthetic + design-partner test data | synthetic | team + design partners |
| Production | multi-tenant SaaS, region-pinned | customer | least privilege, break-glass |

### 14.2 Local developer workflow (P0)

`make bootstrap` → `.venv` + workspace install + npm install. `make db` → initialize `.pgdata` (if absent) and start Postgres on `127.0.0.1:55432` (role = OS user, trust local), create `veritas_dev` and `veritas_test`. `make migrate`, `make dev` (API :8000, worker, web :5173), `make seed`, `make check` (lint + types + unit + property + integration + build), `make e2e`, `make bench`, `make load`, `make smoke`, `make reset`. Every target works with no Docker and no API keys.

### 14.3 Production deployment (delivered in M4 hardening; designed now)

- **Containers/Helm/Terraform:** API and worker images (non-root, read-only root FS, pinned digests, health probes), Helm chart with values for DB URL, object store, KMS, provider config, HPA/KEDA, PodDisruptionBudget, NetworkPolicy; Terraform/OpenTofu modules for VPC, RDS Postgres 18, S3 Object Lock bucket, KMS keys, secrets, EKS, ALB, CloudFront, CloudWatch/Grafana stack. Community Edition compose file (api, worker, web, postgres, optional MinIO) for container users; native install remains the zero-Docker path.
- **Cloud topology (GA):** single region active (US or EU per org) across 3 AZs; API/worker pods; RDS Multi-AZ + read replica; S3 with Object Lock + versioning + lifecycle; KMS; Cloudflare/WAF; static web via CDN; secrets in AWS Secrets Manager; OIDC for CI deploy. Multi-region active/active is post-GA (P2), with org-level region pinning first.
- **Release:** trunk-based, short-lived branches; conventional commits; semver tags `v2.0.0`; API version `/v1` frozen at GA; database expand/contract migrations; verifier spec versioned independently (`bundle_version`, `spec_version`). Canary + automatic rollback on SLO burn. Changelog generated from commits.
- **Backups/DR:** automated RDS snapshots + WAL archiving PITR (35 days), cross-region encrypted copies, S3 versioning + cross-region replication for ledger buckets, quarterly restore drill (monthly in staging), documented RTO/RPO, runbooks for restore, region failover and key recovery.
- **Runbooks (P1 files):** DB down, DB failover, object store outage, KMS unavailable, checkpoint lag, verification failure, worker backlog, webhook backlog, LLM provider outage, certificate expiry, suspicious access, key rotation, data erasure incident, restore drill.

### 14.4 Observability and operations

- **Metrics (Prometheus):** request rate/latency/errors by route; ingest events/s, batch size, ack latency, idempotent replays, 429s; ledger chain head lag, checkpoint age per stream, anchor failures, verification failures; job queue depth/age/failures/dead-letter; SSE connections; LLM calls/latency/tokens/cost/fallback/abstain rates; DB pool saturation, slow queries; object store errors.
- **Logs:** structured JSON with request IDs, scrubbed of secrets/PII; shipped to Loki/CloudWatch; retention 30 days hot, 1 year archive.
- **Traces:** OpenTelemetry spans for API requests and worker jobs (internal only; not customer payloads).
- **Dashboards & alerts:** ingest SLO burn, checkpoint lag, verification failure (page immediately), worker backlog, error budget burn, LLM fallback spikes, cost anomaly. Status page (public) for cloud.
- **On-call:** rotation, severity matrix (Sev1 data-integrity/security/outage, Sev2 degraded, Sev3 minor), paging thresholds, blameless postmortems within 5 business days, action items tracked in tracker.
- **Support:** design partners get shared channel; Business/Enterprise get email + SLA; in-app help links to docs; status page.

---

## 15. Business model summary

### 15.1 Open core and licensing

- **Apache-2.0 (open):** Python SDK, TypeScript SDK (P1), OTel exporter (P1), verifier CLI + library, policy DSL spec, bundle format spec, Helm chart, Community Edition core (ledger, template/LLM explainability with user's own keys, policies, approvals, incidents, compliance center, exports).
- **Commercial (cloud + enterprise license):** multi-tenant hosted platform, SSO/SAML/SCIM, custom roles/ABAC, audit-packet white-label, extended compliance packs, multi-region, HA/SLA, BYOK/VPC/self-hosted enterprise, support, HIPAA BAA (P2), premium connectors (SIEM/Snowflake/PagerDuty/Jira, P1).

### 15.2 Pricing (initial hypothesis; validate with design partners)

| Plan | Price | Included | Primary buyer |
|---|---|---|---|
| Free | $0 | 50k events/mo, 30-day retention, 3 users, 1 project, template explanations, community support | developers / pilot |
| Team | $99/mo | 500k events/mo, 90-day retention, 10 users, OIDC SSO, approvals, 20 active policies, 200 LLM explanations/mo | startup teams |
| Business | $499/mo | 2M events/mo, 1-year retention, unlimited users, OIDC SSO at launch (SAML + SCIM in P1), compliance packs, RBAC, audit packets, signed webhooks, 99.9% SLA, 1,000 LLM explanations/mo | core ICP |
| Enterprise | from $25k/yr | custom volume, 7-year retention, self-hosted/VPC, BYOK, 99.95% SLA, dedicated support, custom frameworks, unlimited explanations option | regulated enterprises |

Overage: graduated per 1,000 events (target $0.06–$0.08/1k; benchmark: Langfuse $8/100k units). Explanations metered beyond included caps or BYO key. Annual discounts; AWS Marketplace billing (P1). Prices are hypotheses until three paid design partners validate willingness to pay.

### 15.3 Go-to-market

- **Design partners (5–10):** fintech, insurance, healthcare admin, HR-tech, AI vendors selling into EU. Free Business tier in exchange for weekly feedback, a signed case study and a conversion path to paid pilots by month 4–5. Success criteria: first verified decision < 15 min, first audit packet exported < 7 days, a real auditor/risk stakeholder in the loop.
- **Content and trust artifacts:** "EU AI Act Article 12 logging checklist", "tamper-evident audit logs for agents", open verifier and bundle spec, framework mapping templates, "keep your observability, add evidence" comparison guides vs Langfuse/LangSmith, live "try to tamper with our own audit log" demo.
- **Developer adoption:** open SDK, one-command quickstart, OTel compatibility, docs site, examples (LangGraph claims triage, CrewAI refund approval, OpenAI Agents support bot), GitHub issues/Discussions.
- **Partnerships:** compliance consultancies, law firms, MSSPs and system integrators; co-branded audit-readiness assessments.
- **Sales:** PLG self-serve → inbound enterprise; outbound to regulated AI teams; 30-day paid pilots with written success criteria; security questionnaire pack and trust center ready before first enterprise deal.
- **Launch moments:** GA launch with tamper demo and open verifier; EU AI Act Annex III deadline campaign (2 Dec 2027); SOC 2 report; webinars with AI governance counsel.

### 15.4 Metrics

- **Activation:** first verified decision < 15 min; first evidence pack exported < 7 days.
- **Growth:** events ingested, active projects, decisions explained, approvals processed, policies evaluated, weekly active auditors.
- **Revenue:** ARR, NRR ≥ 120%, gross margin ≥ 75%, CAC payback < 12 months, logo churn < 5%/yr (Business+).
- **Trust/ops:** verification pass rate (target 100%), checkpoint lag, incidents, MTTR, time to produce evidence for an audit request.

### 15.5 Team plan (first 12 months)

| Phase | Roles |
|---|---|
| Months 0–3 | 2 backend/platform, 1 frontend/design, 1 AI/ML, 1 founder/DevRel (5) |
| Months 4–6 | +1 security/compliance engineer, +1 developer advocate/support, +1 AE (8) |
| Months 7–12 | +2 backend, +1 frontend, +1 SRE, +1 compliance lead, +1 SDR (14) |
| Advisors | AI governance lawyer (EU/US), enterprise CISO, design-partner auditor |

Solo/agent-assisted execution is feasible for M0–M3 at roughly 2× the calendar time; the tracker is structured so tasks can be parallelized across providers/agents without file conflicts (one workstream per branch).

---

## 16. Risks and open decisions

### 16.1 Risk register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| LLM explanation hallucination creates liability | Medium | High | Evidence-only prompts, citations, verification, abstention, template fallback, provenance labels, eval gates, contract language that explanations are assistive and derived |
| Observability vendors add "audit" features | High | Medium | Depth moat: offline verifier trust model, WORM/KMS custody, governance workflows, open spec; interoperate via OTel instead of fighting on tracing |
| Regulatory timelines shift | Medium | Medium | Multi-framework value (SOC 2, ISO 42001, internal audit, customer trust) not tied to one deadline; re-verify legal claims with counsel before marketing |
| Storage/LLM costs erode margin | Medium | High | Tiering, compression, caching, template fallback, budgets, BYOK/self-host, metered pricing, cost alerts |
| Long enterprise sales cycles | High | Medium | PLG + design partners + 30-day pilots with clear success criteria; security pack ready early |
| Self-hosted support burden | Medium | Medium | Community Edition scoped; enterprise self-host priced with support; single Helm path; runbooks |
| Scope creep (observability/GRC/eval platform) | High | High | Explicit non-goals; P0 cut enforced by tracker; new ideas go to P1/P2 backlog |
| Key-person risk / provider switching | Medium | High | Docs + tracker + handoff + tests; no provider-specific state; regular commits pushed to remote |
| Data loss or integrity failure | Low | Critical | I1/I2 controls, chaos tests, backups/restore drills, continuous verification, incident runbooks |
| Security breach | Low | Critical | STRIDE controls, least privilege, pentest, bug bounty, encryption, audit-of-auditors, IR plan |
| Unclear licensing/marketing claims | Medium | Medium | Apache-2.0 LICENSE, legal review of claims, remove unverifiable statements, "readiness not certification" language |

### 16.2 Decisions taken by default (founder may override before the affected milestone)

| # | Decision | Default | Revisit by |
|---|---|---|---|
| D1 | License | Apache-2.0 | M0 |
| D2 | Frontend framework | React 19 + Vite 8 SPA (not Next.js) | M3 |
| D3 | Community Edition limits | no hard event/user cap; enterprise features licensed | M4 |
| D4 | Initial framework packs | EU AI Act, NIST AI RMF, ISO 42001, SOC 2 subset, Colorado AI Act | M3 |
| D5 | Primary cloud | AWS (us-east-1 / eu-central-1) with S3 Object Lock + KMS | M4 |
| D6 | LLM default | `none` (template) unless configured; BYOK for enterprise | M2 |
| D7 | Pricing numbers above | hypothesis until 3 design partners validate | M5 |
| D8 | Product name | keep VeritasLayer; rename only if trademark search requires | M5 |
| D9 | Verifier language | Python package + CLI first; WASM/JS P1 | M1 |
| D10 | SOC 2 timing | Type I readiness at GA, report by month 9–10; Type II month 15 | M4 |

---

## 17. Definition of done and glossary

### 17.1 Definition of done (every task)

A task is done only when: code is implemented to the design; tests cover the acceptance criteria and pass locally and in CI; error and edge states are handled; authorization and audit events are included where relevant; docs/OpenAPI/TRACKER/HANDOFF are updated; no secrets or PII are introduced; `make check` passes; the change is committed with a conventional message and pushed to `origin`. Checkboxes in `TRACKER.md` are ticked only with a passing verification command noted in the commit message or test name.

### 17.2 Glossary

- **Event:** one immutable ledger record (trace, span, decision, policy evaluation, access, etc.).
- **Stream:** an ordered hash chain (`agent:<name>:<env>`, `governance`, `access`, `lifecycle`).
- **Checkpoint:** signed Merkle root over a contiguous seq range with a chain to the previous checkpoint.
- **Evidence pack:** deterministic set of cited facts (`ev_…`) used for an explanation.
- **Observed / Inferred / Attested:** provenance classes for UI and explanations.
- **DEK / KEK:** data-encryption key (per tenant, wraps per-event keys) / key-encryption key (in KMS, wraps tenant DEK).
- **Crypto-shredding:** destroying a wrapped per-event key so the ciphertext is unrecoverable while hashes and chain remain.
- **Bundle:** portable directory/zip of events, checkpoints, keys, proofs and optional payloads verified offline by `veritas-verify`.
- **Template mode:** deterministic explanation with no LLM (`VERITAS_LLM_PROVIDER=none`).
- **Provider:** an LLM backend adapter (`none`, `openai`, `anthropic`, `google`, `openai_compatible`); switching providers is configuration only.

---

*End of DESIGN.md. Changes require an ADR entry and a PR that updates this document and the tracker.*






