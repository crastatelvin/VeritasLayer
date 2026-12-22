# VeritasLayer v2 — Data Map

| Field | Value |
|---|---|
| Status | Living document — initial version for **M0.8** (2026-12-21), derived from DESIGN §4, §5, §11.5 |
| Design source | [`docs/DESIGN.md`](../DESIGN.md) — domain model (§4), ledger and crypto (§5), privacy and compliance (§11.5) |
| Companion | [`docs/security/THREAT_MODEL.md`](./THREAT_MODEL.md) — threats, controls and verification |
| Tracker | [`docs/TRACKER.md`](../TRACKER.md) — when each storage/control element is delivered |
| Next formal review | **M4.11 Documentation set** (legal artifacts for counsel review) and **M4.10 Security review**; also before GA (M5.6) |

> This map describes the **v2 design target** and the repository as it exists at M0.8. At M0 only the identity schema (`0001_identity.sql`), API skeleton, verifier core and web skeleton exist; ledger, payload, explainability and governance tables arrive in M1–M3 as listed in [`docs/TRACKER.md`](../TRACKER.md). Nothing in this document is legal advice; the DPA, privacy policy and DPIA are drafted and reviewed by counsel before GA (M4.11).

---

## 1. Purpose, scope and roles

**Purpose.** Record what personal and confidential data VeritasLayer processes, where it lives, how it is protected, who can access it, how long it is kept and how data-subject rights are fulfilled. This map feeds the privacy policy, DPA, DPIA, incident response and retention runbooks.

**Scope.** The VeritasLayer v2 platform (API, worker, Postgres, object storage, key management, offline verifier, web console, SDKs, LLM adapters, exports, webhooks, logs/metrics, CI) in both Community Edition (self-hosted) and VeritasLayer Cloud.

**Roles (design intent, to be confirmed in customer contracts)**

| Role | Party | Data |
|---|---|---|
| Controller | Customer organisation | Decision payloads, traces, evidence packs, subjects referenced in payloads, customer workspace user data, customer configuration and governance records |
| Processor | VeritasLayer (Cloud) | Processes customer data on documented instructions; no selling, no training on customer data, no use to improve foundation models |
| Controller | VeritasLayer (Cloud) | Account, billing, support and website data of its own customers (contract signatories, billing contacts) |
| Independent controller / operator | Customer (Community Edition) | Self-hosts the software; VeritasLayer does not receive tenant data in CE mode |
| Sub-processor | Cloud hosting, managed Postgres, object storage, KMS, optional LLM providers, email/billing vendors (when enabled) | Only the data needed for each function, under DPA; list published at GA |

---

## 2. Data classification

| Label | Definition | Examples |
|---|---|---|
| **Restricted** | Sensitive payload data, credentials or keys; compromise could cause serious harm or breach | Encrypted decision payloads (may contain personal data), unredacted evidence, API keys, provider keys, private signing keys, tenant DEKs, wrapped per-event keys, session tokens, MFA secrets |
| **Confidential** | Customer business data and internal metadata not intended for public disclosure | Redacted projections (decisions, traces, spans, summaries), ledger envelopes and hashes, policies, approvals, incidents, compliance evidence, audit trail, account emails |
| **Internal** | Operational data used to run and secure the service | Structured logs (no payloads), Prometheus metrics, job records, rate-limit counters, usage meters, CI artifacts |
| **Public** | Intended for public consumption | Marketing site, documentation, public trust anchors (public signing keys/fingerprints), open-source code |

---

## 3. Data subjects

| Subject | Relationship | Data held |
|---|---|---|
| Customer end-users / data subjects | People referenced inside the customer's AI decisions (e.g. claimants, customers, employees) | Whatever the customer's payload contains, normally redacted before storage (may include pseudonymous `subject_ref_hash`, decision outcome, evidence content) |
| Customer workspace users | Owners, Admins, Auditors, Approvers, Developers, Viewers, Guest Auditors | Name, work email, password hash, MFA secret (encrypted), membership/role, session metadata (IP, user agent, timestamps), actions recorded in ledger/audit trail |
| API clients / service accounts | Customer systems and agents using API keys | Key prefix, hashed key, scopes, creator, timestamps, last used, actor IDs in ledger events |
| Customer DPO / compliance staff | Requesters and approvers of DSARs, legal holds, exports, attestations | Name/email via workspace account, decisions/reasons recorded in ledger and governance records |
| External auditors / guest auditors | Recipients of export bundles or time-boxed scoped access (P1) | Export metadata, access events, watermarked views |
| VeritasLayer website/billing contacts | Customer signatories and billing contacts (Cloud) | Contact and billing data held by VeritasLayer as controller (outside the app database; vendor-managed) |
| VeritasLayer personnel | Operators with break-glass access | Identity via SSO, break-glass requests/approvals/reasons recorded in ledger |

---

## 4. Data inventory

### 4.1 Account, identity and access

| Data element | Examples | Classification | Storage | Protection | Retention | Access |
|---|---|---|---|---|---|---|
| Organisation record | `orgs(id, name, slug, region, plan, settings, created_at)` | Confidential | Postgres `orgs` | RLS enabled + forced on `app.org_id`; TLS in transit | Life of account; deleted on org deletion subject to legal obligations | Org members via scoped queries; platform ops under break-glass |
| User account | `users(id, email, name, password_hash, mfa_secret_enc, mfa_enabled, status, created_at)` | Restricted (credentials) / Confidential (profile) | Postgres `users` | Argon2id password hash; MFA secret encrypted; no plaintext passwords | Life of account; disabled users retained for audit integrity | Self via `/me`; Admins manage membership; never returned in list APIs beyond profile |
| Membership & roles | `org_memberships(org_id, user_id, role)`, `project_members(project_id, user_id, org_id, role)` | Confidential | Postgres | RLS; role check constraints; server-side permission checks | Life of membership; changes ledgered (`member.changed`) | Org members with management permission; audit via ledger |
| Projects & environments | `projects`, `environments` (names, slugs, retention_days, capture_default, settings) | Confidential | Postgres | RLS; scoped repositories | Life of project | Org/project roles |
| Sessions | `sessions(token_hash, csrf_hash, expires_at, last_used_at, ip, user_agent, revoked_at)` | Restricted | Postgres | Opaque token stored only as hash; CSRF hash; `HttpOnly; Secure; SameSite=Lax` cookie; rotation/revocation | Short-lived (idle + absolute expiry, then revoked/purged) | User's own session; security admins for revocation |
| API keys | `api_keys(key_prefix, key_hash, scopes, project_id, expires_at, last_used_at, revoked_at)` | Restricted | Postgres | Full key shown once; server-peppered hash only; prefix + last 4 for display; scopes/project binding/expiry | Until expiry/revocation; metadata kept for audit attribution | Key owner/Admins; never recoverable after creation |
| MFA secrets / recovery codes | `users.mfa_secret_enc`, recovery code hashes | Restricted | Postgres | Encrypted at rest; never returned after enrolment | Life of MFA enrolment | User only; reset by Admin with ledger event |
| Authentication/security events | Logins, failures, revocations, role changes, key creation/rotation/revocation | Confidential | Ledger `access` / `governance` streams (plus request logs) | Hash-chained, signed checkpoints; no secrets in event payloads | Per retention policy (audit minimum; see §7) | Owners/Admins/Auditors via audit log UI/API |

**Status:** `orgs`, `users`, `org_memberships`, `projects`, `environments`, `project_members`, `sessions`, `api_keys` exist in `0001_identity.sql` with RLS enabled and forced on all tenant tables (**M0**). Auth flows, MFA, SSO and session/CSRF hardening land in M1.4, M4.2 and M4.3.

### 4.2 Tenant configuration and governance records

| Data element | Examples | Classification | Storage | Protection | Retention | Access |
|---|---|---|---|---|---|---|
| Retention policies & legal holds | `retention_policies(project_id, data_class, retention_days, legal_basis)`, `legal_holds(scope jsonb, reason, created_by, released_by, released_at)` | Confidential | Postgres | RLS; hold release requires Owner/Admin and is ledgered | Life of org + audit retention | Owners/Admins manage; Auditors view |
| Policies & versions | `policies`, `policy_versions(spec jsonb, compiled_ast jsonb, status, activated_by, activated_at)` | Confidential | Postgres | RLS; activated versions immutable; two-person activation for production; ledger events | Version history retained for audit | Developers author; Admins/Owners activate; Auditors view |
| Policy evaluations | `policy_evaluations(decision_id, policy_version_id, action, result, latency_ms, ledger_event_id)` | Confidential | Postgres | RLS; results reference ledger events; deterministic CEL | Per retention policy | Roles with decision read access |
| Approvals & attestations | `approvals`, `approval_actions`, signed attestations (`attestation_event_id`) | Confidential | Postgres + ledger | RLS; separation of duties; signed attestations in ledger; reasons captured | Per retention policy; ledger retention for attestations | Approvers, Admins, Auditors; ledgered decisions |
| Incidents | `incidents(title, description, severity, reportable, awareness_at, deadline_at, status, owner_id)`, `incident_events`, `incident_links` | Confidential | Postgres + ledger | RLS; state transitions ledgered; deadlines computed per EU AI Act Art. 73 | Per retention policy; regulatory minimums apply | Incident managers, Owners/Admins, Auditors view |
| Compliance center | `frameworks`, `controls`, `control_evidence(status, evidence jsonb, attestation jsonb, period_start/end, owner_id, expires_at)` | Confidential | Postgres | RLS; evidence derived from ledger/control checks; attestations signed and expiring | Evidence retained for audit periods | Owners/Admins manage; Auditors attest |
| Exports & audit packets | `evidence_exports(kind, params jsonb, status, object_ref, manifest_hash, requested_by)` | Confidential | Postgres + object store `orgs/<org_id>/exports/<export_id>/bundle.zip` | RLS; write-once object; manifest hash; download ledgered; expires by lifecycle policy | Until expiry + audit metadata per retention | Roles with export permission; download ledgered |
| Webhooks | `webhooks(url, secret_enc, events, enabled)`, `webhook_deliveries(status, attempts, last_error, next_attempt_at, delivered_at)` | Confidential / Restricted (secret) | Postgres | RLS; secret encrypted with tenant KEK; signed deliveries; SSRF-safe URL validation; delivery payload references ledger events | Life of webhook; delivery logs short-lived | Admins manage; delivery workers only |
| Data subjects & DSARs | `data_subjects(subject_ref_hash, display_ref_enc)`, `dsar_requests(kind, status, requested_by, approved_by, legal_basis, result, timestamps)` | Confidential / Restricted | Postgres + ledger tombstones | RLS; subject referenced by hash; display ref encrypted; erasure requires approval and hold check; tombstones ledgered | DSAR records retained to demonstrate compliance (per policy) | DPO/Owners/Admins; Auditors view |
| Usage & limits | `usage_meters(period_start, metric, quantity)`, `rate_limits(key, window_start, count)` | Internal / Confidential | Postgres | RLS for meters; rate-limit keys are hashed/opaque | Meters per billing period; rate-limit windows purged | Billing/owners; ops |

**Status:** all Planned (M3.1–M3.12); policy/approval/incident/compliance/DSAR schemas are part of M3.

### 4.3 Ledger and evidentiary data

| Data element | Examples | Classification | Storage | Protection | Retention | Access |
|---|---|---|---|---|---|---|
| Canonical event envelopes | `ledger_events`: event/org/project/environment/stream/seq/type/timestamps/trace/span/actor/agent/decision metadata, `payload_meta` (content type, encoding, encryption, key_id, hashes, byte counts, redaction version), `prev_hash`, `event_hash`, `envelope jsonb` | Confidential (metadata) | Postgres `ledger_events` (append-only, partition-ready) | RLS; no UPDATE/DELETE grants for runtime role; raising triggers; hashes over RFC 8785 JCS; no payload plaintext | Retained as long as the ledger/retention policy requires; events are not deleted — payload keys are destroyed and tombstones appended | Roles with decision read; raw envelope via API/UI; every export ledgered |
| Idempotency receipts | `ledger_idempotency(idempotency_key, request_hash, response jsonb)` | Confidential | Postgres | RLS; request hash binds key to body; returns original receipts | Operational window (per retention; at least idempotency replay window) | Ingest service only |
| Checkpoints | `ledger_checkpoints(stream_id, from_seq, to_seq, event_count, merkle_root, head_event_hash, prev_checkpoint_hash, checkpoint_hash, signing_key_id, algorithm, signature, created_at)` | Confidential (public-verifiable with keys) | Postgres + object store `orgs/<org_id>/checkpoints/<stream_hash>/<to_seq>.json` | Append-only; write-once object; signed with Ed25519/ECDSA P-256; chained by `prev_checkpoint_hash` | Permanent (evidence) | Read via integrity API; export bundles |
| Trust anchors / public keys | `signing_keys(algorithm, public_key, fingerprint, status, created_at, retired_at)` | Public (public key + fingerprint) / Confidential (org mapping) | Postgres + `keys.json` in bundles | Public keys only; private keys in KMS/Vault or local `0600` file; fingerprint pinned out of band | Old public keys retained for verification of historical checkpoints | Integrity UI, onboarding kit, bundles |
| External anchors | `ledger_anchors(checkpoint_hash, kind ('rfc3161'\|'rekor'), payload jsonb)` | Confidential (receipt) | Postgres + object store `orgs/<org_id>/anchors/<checkpoint_hash>.json` | Append-only; write-once; verified offline against pinned TSA cert / Rekor key | Permanent | Verifier with `--require-anchors`; Integrity UI |
| Access / audit trail | `access.logged`, key lifecycle, member changes, reveals, exports, break-glass in `access` / `lifecycle` / `governance` streams | Confidential | Ledger streams (canonical envelopes; small inline payloads only, no secrets) | Hash-chained, signed checkpoints, RLS; append-only | Per retention policy / audit minimum | Owners/Admins/Auditors; audit-of-auditors UI |

**Status:** verifier core for hashes, Merkle proofs, checkpoint signatures and bundle manifest verification exists (**M0.7**). Schema, ingest, checkpoints, query API and CLI are Planned (M1.1–M1.11).

### 4.4 Customer payloads, projections and evidence packs

| Data element | Examples | Classification | Storage | Protection | Retention | Access |
|---|---|---|---|---|---|---|
| Raw event payload | Decision inputs/outputs, prompts, retrieved context, tool calls, model metadata, evidence content submitted by SDK/OTLP | Restricted | Object store `orgs/<org_id>/payloads/<event_id>.json.zst.enc` (ciphertext only); no plaintext in Postgres | SDK + server redaction before hashing; JCS canonicalised; zstd compressed; AES-256-GCM with random 96-bit nonce and AAD `event_id \|\| org_id \|\| stream_id \|\| seq`; per-event key wrapped by tenant DEK; tenant DEK wrapped by KMS KEK; write-once + hash verification; WORM in production | Retention policy per project/agent/data class (defaults Free 30 days, Business 365 days, Enterprise custom; EU AI Act high-risk floor 6 months when framework pack enabled); crypto-shredding at expiry/erasure | Reveal requires `payload:reveal` (Owner/Admin/assigned Approver); every reveal ledgered; decrypted in memory only, never persisted plaintext |
| Per-event key | `encryption_keys(kind='event', wrapped_key, kek_id, status, destroyed_at, destroy_reason)` | Restricted | Postgres `encryption_keys` | Wrapped with tenant DEK (AES-256 Key Wrap); destroying overwrites `wrapped_key` with `NULL`; only the shredder may mutate | Same lifecycle as payload; destroyed on retention expiry or approved erasure | Crypto module/worker only; never returned by API |
| Tenant DEK | `encryption_keys(kind='tenant', wrapped_key, kek_id, status)` | Restricted | Postgres | Wrapped by KMS KEK; yearly rotation; old versions retained to unwrap old event keys (or rewrapped in background) | Life of org; rotation history per policy | KMS + crypto module only |
| Redacted projections | `agents`, `traces`, `spans`, `decisions` (summary, outcome, risk, status, `subject_ref_hash`, attributes), `decision_evidence` (index, labels, content hashes, refs) | Confidential | Postgres projection tables | RLS; rebuildable from ledger; redacted text only; no payload plaintext; search indexes (`tsvector`) over redacted fields only | Rebuildable; follow ledger/retention policy; projections updated/removed with erasure tombstone handling | Roles with decision/trace read; `subject_ref_hash` is a keyed/pseudonymous reference |
| Evidence packs | Stable `ev_…` IDs, cited excerpts, pack hash | Confidential | Built on demand/for explanation from redacted projections + payloads; stored with explanation metadata | Redacted by default; stable IDs; pack hash recorded; no plaintext leakage to logs | Versioned with explanation artifact; per retention | Same as explanation access |
| Embeddings (P1) | Vector representations of redacted content | Confidential | Postgres `embeddings` (pgvector) | RLS; derived and rebuildable; org-scoped search only | Rebuildable; per retention | Roles with decision/search access |

**Status:** Planned (M1.1–M1.6, M1.8, M2.1, M3.8). Redaction engine v2 lands in M1.5; crypto module in M1.2; object store in M1.3.

### 4.5 Derived explainability artifacts

| Data element | Examples | Classification | Storage | Protection | Retention | Access |
|---|---|---|---|---|---|---|
| Explanation record | `explanations(decision_id, evidence_pack_hash, provider, model, prompt_version, schema_version, generation_mode, output jsonb, verification jsonb, artifact_hash, status, created_by, created_at)` | Confidential | Postgres `explanations` | RLS; derived and versioned (superseded, never authoritative); strict output schema; citations; `generation_mode` in `template \| llm_structural \| llm_verified \| abstained`; no provider-specific fields outside adapter metadata; `explanation.generated` ledger event records artifact hash | Version history per retention; supersede chain preserved | Roles with decision read; UI shows provenance chip and AI-generated label |
| Provider configuration / BYOK keys | Provider name, model, endpoint, budget settings; encrypted API key (last 4 shown only) | Restricted (key) / Confidential (config) | Postgres (encrypted key), env/secret manager for platform keys | Tenant BYOK key encrypted with tenant KEK; never returned by API; platform keys in secret manager; decryption only in calling process | Life of configuration; rotated/revoked by Admin | Admins configure; keys never readable via API |
| LLM usage/cost metadata | Tokens, normalized usage, cost estimate, latency, fallback reason | Internal / Confidential | Postgres usage meters, explanation metadata, logs (no prompt/payload) | RLS for tenant records; no prompt text in logs | Billing period + short-lived operational logs | Tenant usage UI; billing |

**Status:** Planned (M2.1–M2.4, M3.12).

### 4.6 Keys, secrets and configuration

| Data element | Location | Classification | Protection | Notes |
|---|---|---|---|---|
| Master key (local/CE) | `.data/keys/master.key` (git-ignored) | Restricted | `0600`, generated on first boot, never committed; production refuses local provider unless `VERITAS_ALLOW_LOCAL_KEYS=true` | Used to wrap tenant DEKs in local/CE mode |
| Tenant DEK / per-event keys | Postgres `encryption_keys` (wrapped only) | Restricted | Wrapped by KMS KEK / tenant DEK; destroyed on shredding | Never stored unwrapped |
| Checkpoint signing private key | KMS/Vault (prod) or `.data/keys` (local/CE) | Restricted | Non-exportable in KMS; `0600` local file; public key + fingerprint published | Signing key rotation with overlap; old public keys kept |
| Session secret / API-key pepper | Environment (`VERITAS_SESSION_SECRET`, `VERITAS_API_KEY_PEPPER`) | Restricted | Required ≥32 chars and non-placeholder in production; never logged; `.env` ignored | Production settings validation refuses weak/empty values (**M0**) |
| LLM provider keys | Secret manager/env (platform) or Postgres encrypted with tenant KEK (BYOK) | Restricted | Last 4 only returned; never logged; never placed in prompts | Decrypted only in the process calling the provider |
| Webhook secrets | Postgres `webhooks.secret_enc` | Restricted | Encrypted with tenant KEK | Used for HMAC signing |
| Passwords / MFA secrets | Postgres `users` | Restricted | Argon2id hash; MFA secret encrypted | Never returned |
| API keys / session tokens | Postgres hashes only | Restricted | Server-peppered hash / token hash; plaintext shown once or held in `HttpOnly` cookie | Prefix + last 4 displayed |
| Environment configuration | `.env` (git-ignored), `.env.example` (placeholders only), deployment secrets | Internal / Restricted | Not committed; gitleaks full-history scan; production validation | CI uses GitHub secrets/OIDC, no long-lived cloud keys |

### 4.7 Operational telemetry

| Data element | Examples | Classification | Storage | Protection | Retention | Access |
|---|---|---|---|---|---|---|
| Structured application logs | `request_id`, timestamp, level, route, status, latency, `org_id`, `user_id`/`key_id`, error code/class | Internal (may include identifiers) | stdout / log platform (M4.7) | JSON formatter + scrubber; never logs payloads, prompts, tokens, cookies, Authorization headers or provider keys | Operational retention configurable (finalize in M4.7 runbooks; short-lived by default) | Platform operators; tenant-visible request IDs only |
| Metrics | Prometheus counters/histograms (requests, latency, checkpoint lag, queue depth, verification failures, LLM fallback spikes) | Internal | Prometheus registry / scrape (`/metrics` protected in prod, M4.7) | No payloads, no high-cardinality PII labels; access-protected in production | Prometheus retention (ops policy) | Platform operators |
| Jobs | `jobs(kind, payload jsonb, status, attempts, last_error, timestamps)` | Internal / Confidential | Postgres `jobs` | RLS where tenant-scoped; payloads reference IDs/parameters, not plaintext payloads; bounded retries/dead-letter | Until done + retention window | Workers; ops |
| SSE / NOTIFY | `<project_id>:<global_seq>` notifications, event IDs | Internal | Postgres NOTIFY (transient) / client memory | No payload content in notification; clients fetch scoped rows with auth | Transient | Authenticated org members |
| Usage meters | `usage_meters(org_id, period_start, metric, quantity)` | Confidential | Postgres | RLS; aggregated counts only | Billing period | Owners/Admins; billing |
| CI artifacts | Test results, coverage, build output | Internal | CI platform | Synthetic data only; no secrets (gitleaks); minimal token permissions | CI retention policy | Maintainers |

### 4.8 Browser and device storage

| Storage | Content | Classification | Notes |
|---|---|---|---|
| `vl_session` cookie (planned M1.4) | Opaque session token | Restricted | `HttpOnly; Secure; SameSite=Lax; Path=/`; not readable by JavaScript; CSRF token delivered separately and sent via `X-VL-CSRF` header |
| `localStorage` (`vl-theme`) | Theme preference (`light`/`dark`) | Public / preference | Only browser storage used by the M0.5 skeleton; no tokens, no tenant data |
| In-memory React Query cache | API responses for the active session | Confidential | Cleared on reload/logout; not persisted to disk by the app |
| URLs / history | Route paths, filters (future URL state) | Confidential | No tokens or secrets in URLs; filters contain IDs only |

### 4.9 Backups, exports, anchors and test data

| Data element | Location | Classification | Protection | Retention / notes |
|---|---|---|---|---|
| Database backups | Managed Postgres snapshots + continuous archiving/PITR (prod); local cluster `.pgdata` (dev) | Restricted / Confidential | Encrypted at rest; cross-region encrypted backups; RPO ≤ 5 min, RTO ≤ 1 h target; restore drill monthly | Bounded backup retention; **restore procedure must replay key-destruction audit records before serving traffic** so destroyed keys do not reappear (§7) |
| Object-store backups/replication | S3 versioning + replication (prod) | Restricted | Object Lock Compliance + versioning; encrypted | Lifecycle per retention; crypto-shredding makes ciphertext unreadable immediately even before WORM expiry |
| Export bundles / audit packets | Object store `orgs/<org_id>/exports/<export_id>/bundle.zip`; downloaded by customer | Confidential / Restricted (if plaintext payloads included and marked decrypted) | Content-addressed by manifest hash; write-once; expires by lifecycle policy; download ledgered; verifier checks payload hashes | Customer-controlled after download; expiry removes object, metadata kept for audit |
| External anchor receipts | `ledger_anchors`, `anchors/<checkpoint_hash>.json` | Confidential | Contains checkpoint hash + TSA/Rekor receipt; no payload data | Permanent evidence |
| Seed & test data | Local dev/test databases, golden eval dataset, fixtures | Internal (synthetic) | Synthetic fixtures only; no real customer PII in tests, screenshots, seeds or golden dataset; CI uses ephemeral Postgres service | Seed script creates demo org/agents/decisions (M2.9); screenshots generated from seeded app (M5.8) |
| Local dev state | `.pgdata/`, `.data/`, `.veritas/`, `.env` | Restricted (local) | Git-ignored; loopback-only Postgres with trust auth; never committed | Developer machine only |

---

## 5. Data flows

### 5.1 Capture and ingest

```
Customer agent + SDK
  │  local redaction (structured JSON, sensitive keys, value recognizers)
  │  HTTPS + API key (Bearer, scoped)
  ▼
vl-api /v1/ingest
  │  authenticate key · scopes · rate limit · body/size limits
  │  Pydantic strict validation
  │  server-side redaction (defence in depth) → redacted payload + plaintext_hash
  │  ensure tenant DEK · generate per-event key · JCS → zstd → AES-256-GCM (AAD)
  │  ciphertext_hash
  ├──▶ Object store: orgs/<org_id>/payloads/<event_id>.json.zst.enc (write-once, verify hash)
  │
  └──▶ ONE Postgres transaction:
         encryption_keys (wrapped event key)
         pg_advisory_xact_lock(stream) → read head → seq/prev_hash/event_hash
         ledger_events + projections (traces/spans/decisions/evidence)
         ledger_idempotency receipt
         enqueue follow-up jobs
       COMMIT → 201 receipts {event_id, stream_id, seq, event_hash, occurred_at}
       after commit: NOTIFY vl_events (wake SSE; loss harmless)
```

- Acknowledgement is returned only after ciphertext exists in object storage and the chained event is committed (I1). Failure before commit returns `503` with nothing acknowledged; client retries with the same idempotency key.
- Clock skew affects `occurred_at` (client-supplied) but never `seq` or hash order; `received_at` is server time and the UI labels both.
- Streams: `agent:<name>:<environment>`, `governance`, `access`, `lifecycle`.

### 5.2 Console read path

- Browser calls `/v1/*` with the `HttpOnly` session cookie (or API key for programmatic access); cookie mutations require CSRF token + same-origin `Origin`.
- Every query is scoped by `org_id` and RLS; foreign-tenant IDs return generic 404.
- Privileged reads (reveal unredacted payload, export download, audit log access) append `access.logged` events.
- The SPA stores only the theme preference in `localStorage`; API data stays in memory.

### 5.3 Explainability path

```
decision + trace + spans + policies + evidence
  → evidence pack (redacted by default, stable ev_… IDs, pack hash)
  → generation_mode:
       template (deterministic skeleton, zero keys)
       LLM provider adapter (optional; evidence as untrusted nonce-delimited data, no tools)
  → strict JSON schema + citation resolution
  → structural verification (+ optional entailment)
  → remove unsupported/uncited claims or abstain
  → store derived, versioned explanation + verification + artifact hash
  → append explanation.generated ledger event
```

- What is sent to an LLM provider: the redacted evidence pack, decision metadata needed for the explanation, prompt/schema version and nonce delimiters. Provider-specific fields never enter the canonical schema, API contract or UI (I7).
- Unredacted evidence is sent only if the tenant explicitly enables `allow_unredacted_to_llm` (off by default, requires Admin confirmation with warning). Provider zero-retention/no-training headers are used where supported; self-hosted OpenAI-compatible endpoints are supported; provider and region are recorded.
- Model output is never executed, never authorizes anything and never mutates state; policies are deterministic CEL.

### 5.4 Checkpoints, anchors and exports

- **Checkpoints:** durable worker every 60 s or 1,000 events per stream builds the RFC 6962/9162 Merkle tree over `event_hash` leaves, computes `checkpoint_hash = SHA-256("vl:checkpoint:v1\n" || JCS(...))`, signs with the checkpoint signing key (Ed25519 default / ECDSA P-256 KMS), appends to `ledger_checkpoints` and writes the JSON to object storage (write-once). Idempotent per `to_seq`.
- **Anchors (optional):** anchor worker submits checkpoint hashes (no payload data) to an RFC 3161 TSA and/or Sigstore Rekor; receipts stored in `ledger_anchors` and object storage. Failure never blocks ingest; it raises an integrity alert.
- **Exports:** export job builds full or proof bundles (manifest with file SHA-256, events, checkpoints, keys, proofs, optional anchors/payloads, README) into write-once object storage, marks ready only on success, records manifest hash, appends `export.completed`, and ledgers downloads.
- **Webhooks (planned):** signed deliveries reference ledger events, validated with `safe_http` (SSRF-safe), retried with backoff, logged in `webhook_deliveries`.

### 5.5 Retention, legal hold, DSAR and crypto-shredding

```
retention expiry job (hourly) or approved DSAR erasure
  → check active legal holds inside the same transaction (SELECT … FOR SHARE)
      hold present → skip and record as held (DSAR partially_completed)
  → destroy wrapped event key(s): wrapped_key = NULL, status='destroyed', destroyed_at/reason
  → append retention.expired or data.erased tombstone event per affected stream
      (payload lists affected seq/event_id/key_id; tombstone not encrypted with destroyed keys)
  → append immutable key-audit record
  → update object-store lifecycle (S3) to delete ciphertext after WORM retention
  → original ledger events and hashes remain; chain stays valid; verifier reports expected erasures
```

- DSAR access: DPO records subject by hashed reference (`subject_ref_hash`), locates matching events, decrypts payloads with `payload:reveal` permission (ledgered), builds export bundle, records completion.
- DSAR erasure: two-person approval (where four-eyes is enabled) → hold check at execution time → key destruction → tombstones → status `completed` or `partially_completed` with held items listed.
- **Backup caveat:** WORM prevents deleting ciphertext before retention; crypto-shredding makes it unreadable immediately. A restored database backup could contain a destroyed wrapped key; mitigation is bounded backup retention plus an append-only key-audit record that restore procedures must replay before serving traffic. This residual risk is documented in the DPA/security docs, not hidden.

---

## 6. Storage map

### 6.1 PostgreSQL 18

| Table group | Tables | Classification | Tenant isolation | Retention / mutability |
|---|---|---|---|---|
| Identity (M0) | `orgs`, `users`, `org_memberships`, `projects`, `environments`, `project_members`, `sessions`, `api_keys` | Confidential / Restricted | RLS enabled + forced on all tenant tables (`app.org_id`); `users` global | Mutable account data; sessions/keys expire/revoke; auth events ledgered |
| Ledger (M1) | `ledger_events`, `ledger_idempotency`, `ledger_checkpoints`, `ledger_anchors`, `signing_keys` | Confidential | RLS; runtime role has INSERT/SELECT only on ledger tables; raising triggers block UPDATE/DELETE | Append-only; permanent evidence (payload keys destroyed, tombstones appended) |
| Keys (M1) | `encryption_keys` | Restricted | RLS | Only shredder mutates (destroy); tenant DEK rotation |
| Projections (M1) | `agents`, `traces`, `spans`, `decisions`, `decision_evidence` | Confidential | RLS | Rebuildable from ledger; redacted content only; follow retention/erasure |
| Derived explainability (M2) | `explanations`, `embeddings` (P1) | Confidential | RLS | Versioned/superseded; rebuildable embeddings |
| Governance (M3) | `policies`, `policy_versions`, `policy_evaluations`, `policy_simulations`, `approvals`, `approval_actions`, `incidents`, `incident_events`, `incident_links`, `frameworks`, `controls`, `control_evidence`, `evidence_exports`, `retention_policies`, `legal_holds`, `data_subjects`, `dsar_requests`, `webhooks`, `webhook_deliveries` | Confidential / Restricted | RLS | Per retention policy; immutable activated policy versions; ledgered transitions |
| Jobs & metering (M1/M3) | `jobs`, `usage_meters`, `rate_limits`, `schema_migrations` | Internal / Confidential | RLS where tenant-scoped | Operational retention; rate-limit windows purged |
| Search (M3) | FTS (`tsvector`) over redacted `decisions.summary` / `traces.name`; pgvector embeddings (P1) | Confidential | RLS | Derived, rebuildable; redacted content only |

**Rules:** no payload plaintext in Postgres; every tenant table has `org_id`, RLS enabled + forced, and `USING` + `WITH CHECK` policies; runtime role is non-superuser without `BYPASSRLS`; migrations run under a separate owner role.

### 6.2 Object storage

| Path | Content | Classification | Protection | Lifecycle |
|---|---|---|---|---|
| `orgs/<org_id>/payloads/<event_id>.json.zst.enc` | Encrypted canonical payload ciphertext | Restricted | AES-256-GCM with per-event key; write-once (`If-None-Match: *` / `O_CREAT\|O_EXCL`); S3 Object Lock Compliance + versioning in prod | WORM until retention; lifecycle deletion after retention; crypto-shred makes unreadable immediately |
| `orgs/<org_id>/checkpoints/<stream_hash>/<to_seq>.json` | Signed checkpoint JSON | Confidential | Write-once; signature verified by verifier | Permanent evidence |
| `orgs/<org_id>/exports/<export_id>/bundle.zip` | Export/audit bundle | Confidential / Restricted | Write-once; manifest hash; expiry by lifecycle policy; download ledgered | Expires; metadata retained |
| `orgs/<org_id>/anchors/<checkpoint_hash>.json` | RFC 3161 / Rekor anchor receipt | Confidential | Write-once | Permanent evidence |
| Local dev `.data/objects` | Same layout under LocalFSStore | Restricted (local) | Write-once, `0444`, fsync; git-ignored | Developer machine |

### 6.3 Logs, metrics and browser

- Logs: structured JSON with request IDs and actor identifiers; no payloads, prompts, tokens, cookies, Authorization headers or provider keys. Operational retention configured in M4.7 runbooks.
- Metrics: Prometheus counters/histograms without payloads or PII labels; `/metrics` protected in production (M4.7).
- Browser: `vl-theme` preference only in `localStorage`; session in `HttpOnly` cookie; no tenant data persisted client-side.

---

## 7. Encryption, hashing and key hierarchy

```
KMS master key (per tenant, per region; external custody in prod)
  └── tenant DEK (32 bytes; wrapped by KMS; rotated yearly)
        └── per-event key (32 bytes random; wrapped with tenant DEK via AES-256 Key Wrap)
              └── payload ciphertext (AES-256-GCM, AAD = event_id || org_id || stream_id || seq)
```

| Data | Protection |
|---|---|
| Payloads in transit | TLS 1.3 at edge in production (local dev: loopback HTTP only) |
| Payloads at rest | AES-256-GCM with per-event key, random 96-bit nonce (never reused), AAD bound to event identity; plaintext never in Postgres or logs |
| Tenant DEK | Wrapped by KMS KEK; yearly rotation; old versions kept for unwrapping/rewrap job |
| Per-event keys | Wrapped by tenant DEK; destroyed (`wrapped_key = NULL`, `status='destroyed'`) for retention/erasure |
| Checkpoint signatures | Ed25519 (default) or ECDSA P-256 (KMS-backed prod option) over `checkpoint_hash`; private key non-exportable in KMS, `0600` local file in dev/CE |
| Public keys / trust anchors | Fingerprint `sha256(pubkey_bytes)`; pinned out of band; old keys retained for verification |
| Ledger integrity | `event_hash = SHA-256("vl:event:v1\n" \|\| prev_hash_bytes \|\| JCS(event_without_event_hash))`; Merkle leaf `SHA-256(0x00 \|\| event_hash)`, node `SHA-256(0x01 \|\| left \|\| right)`; `checkpoint_hash = SHA-256("vl:checkpoint:v1\n" \|\| JCS(checkpoint_without_signature))` |
| Passwords | Argon2id |
| API keys | Server-peppered hash + prefix/last 4; full key shown once |
| Sessions | Opaque token stored hashed; CSRF token hash; `HttpOnly; Secure; SameSite=Lax` cookie |
| MFA secrets, provider keys, webhook secrets, display refs | Encrypted at rest (MFA/webhook/provider keys with tenant KEK; display refs encrypted) |
| Backups | Encrypted at rest; cross-region encrypted copies (prod) |
| Local key files | `.data/keys` `0600`; never committed; production refuses local provider unless explicitly opted in |

**Limit of encryption:** encryption at rest protects against database, backup and object-store compromise and enables crypto-shredding. It does not protect against an attacker holding both the database and the live KMS/tenant DEK; key custody is therefore separated from DBA access (see THREAT_MODEL §2, §11).

---

## 8. Access control and least privilege

- **Roles:** org-scoped roles (Owner, Admin, Auditor, Approver, Developer, Viewer, Guest Auditor) plus optional project grants; effective permission = org role ∪ project role; Owner unique per org and cannot be removed while last Owner.
- **Server-side enforcement:** central permission registry; every route declares a permission; UI only hides what the API already denies; generated route × role × tenant matrix covers 100% of routes; foreign-tenant IDs return generic 404.
- **Tenant isolation:** RLS enabled + forced with `app.org_id` set per transaction, plus repository-level org scoping as defence in depth; runtime role non-superuser without `BYPASSRLS`.
- **Sensitive actions:** unredacted payload reveal requires `payload:reveal` (Owner/Admin/assigned Approver for their decisions) and is ledgered; exports, key lifecycle, membership changes, policy activation and break-glass are ledgered; separation of duties prevents self-approval and single-person production policy activation.
- **Break-glass:** time-boxed, two-person approval, reason required, `breakglass.used` ledger event + alert; no shared admin accounts; production DB via SSO + short-lived credentials (P1).
- **Audit-of-auditors:** every privileged read/action appends to the `access`/`governance` streams; Owners/Admins/Auditors can view the audit log; the access stream itself verifies offline.
- **Least privilege in CI/ops:** workflow `permissions: contents: read`; actions pinned by commit SHA; no secrets in repo; production settings validation refuses debug, weak secrets, insecure cookies, `*` CORS and local keys without opt-in.

**Status:** identity role constraints and RLS on identity tables exist (**M0**); auth flows, full permission registry, matrix tests, MFA, SSO and audit-of-auditors are Planned (M1.4, M1.12, M4.1–M4.3).

---

## 9. Retention, legal hold, erasure and data-subject rights

### 9.1 Retention

- **Resolution:** retention policy resolved per event at write time from project/agent/data-class policy (most specific wins) and stored as `retention_until` in the projection (not in the canonical envelope; retention is operational, not evidence).
- **Defaults (design):** Free 30 days, Business 365 days, Enterprise custom; EU AI Act high-risk minimum 6 months enforced as a floor when the framework pack is enabled.
- **Expiry job:** hourly; for events past `retention_until` with no active legal hold, destroy the per-event key, append a `retention.expired` tombstone per stream listing affected `(seq, event_id, key_id)`, and update object-store lifecycle to delete ciphertext after WORM retention. Ledger events and hashes remain.
- **Other categories:** account data lives for the life of the account; audit/governance records follow contractual/regulatory retention; logs and rate-limit windows are short-lived operational data; backups follow bounded retention with restore-drill replay of key destruction.
- **Open parameters (to finalize before GA):** exact log/metric retention periods (M4.7), backup retention window (M4.9), per-plan retention table in customer-facing documentation (M4.11).

### 9.2 Legal hold

- Legal hold matches by project, agent, subject hash, decision or date range.
- The shredder checks holds inside the same transaction as key destruction; a hold added concurrently wins (`SELECT … FOR SHARE`). Held items block expiry/erasure and are reported in DSAR results as `partially_completed` with held items listed.
- Release requires Owner/Admin and is ledgered; S3 Object Lock legal hold is applied to matching objects in production.

### 9.3 DSAR access and erasure

| Request | Flow | SLA / statuses |
|---|---|---|
| Access | DPO records subject by hashed reference → system locates events with `subject_ref_hash` → decrypt with `payload:reveal` permission (ledgered) → build export bundle → record completion | Target response within 30 days (tracked in DSAR record); `received → verifying → approved → executing → completed` |
| Erasure | Two-person approval (when four-eyes enabled) → legal-hold check at execution time → destroy matching event keys → append `data.erased` tombstone per affected stream (lists subject ref hash, affected event IDs/key IDs, legal basis, approver IDs, timestamp) → status `completed` or `partially_completed` | Target within 30 days; tombstones keep chain valid and are reported as expected erasures by the verifier |
| Correction | Handled through customer workflows and new ledger events/attestations; ledger history is not rewritten | Per contract/DPO process |

**Status:** Planned (M3.8 Data lifecycle; verifier tombstone handling M1.9).

### 9.4 Backups and disaster recovery

- Postgres continuous archiving + daily snapshots + PITR (RPO ≤ 5 min), cross-region encrypted backups, object store versioning/replication; restore drill monthly and before GA (RTO ≤ 1 h, RPO ≤ 5 min verified with timestamps).
- After a restore, the restore procedure must replay the append-only key-destruction audit records before serving traffic so destroyed wrapped keys cannot be resurrected from the backup snapshot.

---

## 10. Sub-processors, LLM providers and international transfers

### 10.1 LLM providers (optional; zero-key mode is default)

| Question | Design position |
|---|---|
| Is customer data sent to an LLM provider? | Only when a tenant or platform configures a provider; default is `none` (deterministic template explainer, no external calls) |
| What is sent? | The redacted evidence pack, decision metadata needed for the explanation, prompt/schema version and nonce delimiters; no tools, no browsing, no API/tenant keys |
| Is unredacted data ever sent? | Only if the tenant explicitly sets `allow_unredacted_to_llm` (off by default; requires Admin confirmation with warning) |
| Provider data-use terms | Use providers' zero-retention/no-training headers where available; no training on customer data; self-hosted OpenAI-compatible endpoints supported for tenants that require it |
| Where is processing recorded? | Explanation artifact records actual provider, model, prompt/schema version, `generation_mode`; provider region is recorded for residency |
| Provider neutrality | Provider-specific code lives only in adapters; switching providers changes config/metadata only (I7) |

### 10.2 Sub-processors and vendors

- **Cloud (planned):** cloud hosting, managed Postgres 18, S3-compatible object storage with Object Lock, KMS/Vault, transactional email (M5.3), error tracking/observability (optional, M4.7), billing (Stripe, M5.2). Each reviewed for security/privacy, under DPA, listed publicly before GA (M4.11/M5.6).
- **No analytics/telemetry in the console:** the M0.5 console footer states "no telemetry"; no third-party scripts or trackers are included in the app.
- **No selling or model training:** VeritasLayer does not sell customer data or use it to train or improve foundation models.
- **Vendor review cadence:** annual review; sub-processor list updated before onboarding a new vendor; customers notified per DPA where required.

### 10.3 Data residency and international transfers

- Each org is pinned to a region (`us`, `eu`; `ap` later) stored on `orgs.region`; payloads, backups and logs stay in that region; LLM processing region is recorded per provider.
- No cross-region replication unless enabled by Enterprise contract.
- International transfers rely on the DPA with SCCs and UK addendum (legal drafts for counsel review in M4.11) and a documented transfer impact assessment.

---

## 11. Test, seed and development data

- **Synthetic only:** fixtures, seed script (`make seed`, M2.9), golden explanation dataset (300+ synthetic traces) and the injection corpus (50+ synthetic cases) contain no real customer PII.
- **No real PII in tests, screenshots or docs:** no screenshots are committed yet; current ones will be generated from the seeded app at M5.8. Legacy v1 screenshots were removed with the v1 code in M0.9.
- **CI databases:** ephemeral `pgvector/pgvector:pg18` service with synthetic fixtures only.
- **Local dev:** `.pgdata/`, `.data/`, `.veritas/`, `.env` are git-ignored; local Postgres uses loopback trust auth; local keys are `0600` files generated on first boot; production refuses local keys unless explicitly opted in.
- **Secret hygiene:** `.env.example` contains placeholders only; gitleaks scans full history in CI; the only allowlisted match is the documentation `Idempotency-Key` example in `docs/DESIGN.md` (not a credential).

---

## 12. Subject rights, contacts and open items

- **Data-subject requests** are handled through the in-product DSAR workflow (§9.3) or by the customer's DPO contacting VeritasLayer support under the DPA; response SLA target 30 days, tracked in the DSAR record.
- **Security and privacy contacts:** responsible disclosure policy and `security.txt` are published in M4.10; privacy policy, DPA, sub-processor list and trust center drafts in M4.11. Until then this repository is the working source of truth and no public contact is claimed.
- **Open items before GA:**

| Item | Owner / milestone |
|---|---|
| Confirm retention defaults and floors against current EU AI Act guidance and customer contracts | M3.7–M3.8, counsel review M4.11 |
| Finalize log/metric/backup retention windows and document in runbooks | M4.7, M4.9 |
| Complete DPA/SCCs, privacy policy, DPIA template, sub-processor list, trust center | M4.11, M5.6 |
| Confirm per-provider region and zero-retention/no-training availability; document what is sent to each provider | M2.2–M2.3, M4.11 |
| Publish `security.txt` and responsible disclosure policy; bug bounty brief; external pentest | M4.10, M5.6 |
| Complete OWASP LLM Top 10 detailed mapping (P1) | M4.10 |
| Add current screenshots generated from the seeded app | M5.8 |

---

## 13. Review record and maintenance

- **M0.8 review (2026-12-21):** initial data map derived from DESIGN §4, §5 and §11.5; inventory covers identity, configuration/governance, ledger, payloads/projections/evidence, explainability, keys/secrets, telemetry, browser storage, backups/exports and synthetic test data; every element mapped to storage, protection, retention and access; gaps in the design recorded as open items above (log/metric/backup retention windows, legal artifacts and counsel review, provider region details). Linked from DESIGN §11.5 and from [`docs/security/THREAT_MODEL.md`](./THREAT_MODEL.md).
- **Triggers for an out-of-cycle update:** new data category, storage system, sub-processor, LLM provider, region, retention rule or export format; schema migration that adds personal or confidential data; change to encryption/key hierarchy; new compliance framework; security or privacy incident.
- **Scheduled reviews:** M3.8 data lifecycle, M4.10 security review, M4.11 documentation set, M5.6 launch gate; at least annually after GA.
