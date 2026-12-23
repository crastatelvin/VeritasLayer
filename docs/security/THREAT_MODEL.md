# VeritasLayer v2 — Threat Model

| Field | Value |
|---|---|
| Status | Living document — reviewed for **M4.10** on 2026-12-23 against DESIGN §11.1 and §5.10 |
| Design source | [`docs/DESIGN.md`](../DESIGN.md) — §1.3 invariants, §5.3–§5.10 ledger and crypto, §11 security and privacy |
| Companion | [`docs/security/DATA_MAP.md`](./DATA_MAP.md) — data categories, flows, storage and retention |
| Tracker | [`docs/TRACKER.md`](../TRACKER.md) — implementation status per milestone |
| Next formal review | **M5.6 launch gate** (also review on any new trust boundary, external integration or schema/crypto change) |

> This document describes the **design target** and how each threat is controlled and verified. It is not a claim that every control is perfect: implementation status is tracked honestly in the last column of each table and in [`docs/TRACKER.md`](../TRACKER.md). As of the M4.10 review, M0–M4 core functionality is implemented and verified; open items are listed in §11.

---

## 1. Scope and method

**In scope**

- The VeritasLayer v2 platform: `vl-api` (FastAPI), `vl-worker`, PostgreSQL 18, object storage (`LocalFSStore` / S3 with Object Lock), `KeyProvider`/`Signer` (local files / KMS / Vault), the offline `veritas-verify` library and CLI, the web console (`apps/web`), the Python/TypeScript capture SDKs, LLM provider adapters, exports, webhooks and the CI/CD supply chain.
- Threats to **confidentiality, integrity, availability, authenticity and accountability** of customer ledger data and of the evidence produced from it.
- Insider and tenant-isolation threats, because the ledger's core promise is tamper evidence against a compromised or dishonest operator as well as against external attackers.

**Out of scope**

- The honesty of the customer's own agent runtime: VeritasLayer cannot prove that an agent actually performed the action its SDK reports (§5.9). Controls there are provenance fields, optional runtime guardrails and signed human attestations, not ledger cryptography.
- Security of the customer's identity provider, cloud account, endpoints or CI beyond the integration boundaries described here.
- Physical security of cloud regions and managed-service internals (covered by the provider's compliance attestations and vendor review, §11.5).
- Marketing website, billing processor internals (Stripe-hosted) and email delivery internals; these are covered by vendor review and DPAs when introduced (M5.2–M5.3).

**Method**

1. Assets and trust boundaries derived from DESIGN §4–§6 and §11.
2. STRIDE analysis reviewed line-by-line against the controls in DESIGN §11.1–§11.4 and the abuse cases in §5.10.
3. Each threat mapped to an automated verification where one exists (DESIGN §13.2) and to the milestone that delivers it (TRACKER).
4. Residual risks recorded explicitly; "what the ledger does not prove" is part of the model, not a footnote.

---

## 2. What the ledger proves — and what it does not

VeritasLayer must never imply stronger guarantees than the cryptography and process provide (DESIGN §5.9). This boundary is itself a security property: overstating it is a trust and compliance risk.

| It proves | Mechanism |
|---|---|
| A recorded event existed in this exact form at or before the checkpoint time | Signed checkpoint over a Merkle root of event hashes; optional RFC 3161 / Rekor external anchor proves existence independently of VeritasLayer |
| The sequence of events in a stream has not been altered, reordered, removed or truncated since | Per-stream hash chain (`event_hash` includes `prev_hash`), contiguous `seq`, checkpoint chain (`prev_checkpoint_hash`, contiguous `from_seq`/`to_seq`) |
| The checkpoint was signed by the pinned key | Ed25519 / ECDSA P-256 signature verified against a key fingerprint pinned out of band (`veritas-verify --trust <fp>`) |
| Included payloads match their committed hashes | `plaintext_hash = SHA-256(JCS(payload))`, `ciphertext_hash = SHA-256(ciphertext)` in the signed envelope |
| Erasure happened and was authorised | `data.erased` / `retention.expired` tombstones + destroyed wrapped key recorded in the ledger and key-audit trail |
| Privileged actions were performed by an identified actor | `access.logged` / governance events with actor, request ID, timestamp; signed human attestations |

| It does **not** prove | Where that is addressed instead |
|---|---|
| That the agent actually did what the payload says | Capture SDK provenance fields, optional runtime policy enforcement, signed human attestations, audit-of-auditors; stated in product copy and docs |
| That an LLM-generated explanation is true | Evidence-grounded pipeline with citations, structural verification, optional entailment check, abstention, derived-artifact labelling (`explanation.generated` records artifact hash) |
| That a human approval or attestation was wise | Policy, separation of duties, approval reasons, audit trail; human accountability remains human |
| That data at rest is unreadable to an attacker holding **both** the database and the live KMS/tenant DEK | Encryption protects against database/backup/object-store compromise alone and enables crypto-shredding; key custody is separated (KMS, DBA has no key access) and the limit is documented in §5.3 |
| That a restored database backup cannot contain a previously destroyed wrapped key | Bounded backup retention + append-only key-audit record that restore procedures must replay before serving traffic (§5.8) |

---

## 3. Assets and security objectives

| Asset | Why it matters | Primary objective |
|---|---|---|
| Ledger events, checkpoints, anchors, Merkle proofs | The evidentiary record; silent modification destroys the product's value | Integrity, authenticity, durability, auditability |
| Canonical envelope / hash / bundle format and verifier code | Any weakening makes tampering undetectable; shared by server and offline verifier | Integrity, correctness (100% branch coverage + property tests) |
| Checkpoint signing keys and trust anchors | A substituted signing key lets an attacker re-sign rewritten history | Confidentiality (private key), authenticity (pinned fingerprints) |
| Tenant DEKs and per-event keys | Protect payload confidentiality and enable exact crypto-shredding | Confidentiality, availability of decrypt for authorised reveal |
| Customer payloads and evidence packs | May contain personal or confidential business data | Confidentiality, privacy, lawful processing, erasability |
| Decision/trace/explanation projections and derived artifacts | Drive the console, search and explainability; rebuildable but sensitive | Confidentiality, integrity, tenant isolation |
| Credentials: passwords, sessions, API keys, MFA secrets, LLM provider keys, webhook secrets | Direct path to spoofing, data access or budget abuse | Confidentiality, scoping, rotation, revocation |
| Governance records: policies, approvals, incidents, compliance evidence, DSARs, legal holds, exports | Regulatory evidence and access decisions | Integrity, non-repudiation, retention |
| Audit-of-auditors trail (`access` stream) | Proves who read/revealed/exported what | Integrity, completeness |
| Availability of ingest, query, explain and verification paths | Outages block customer AI operations and regulatory deadlines | Availability, bounded degradation, backpressure |
| CI/CD pipeline, dependencies and release artifacts | Supply-chain compromise bypasses every other control | Integrity, provenance, least privilege |

---

## 4. Actors and trust boundaries

### 4.1 Actors

| Actor | Trust level | Capabilities / notes |
|---|---|---|
| Customer agent process (SDK) | Untrusted input | Holds a scoped API key; may be compromised; submits event batches; capture honesty not guaranteed |
| Tenant users (Owner, Admin, Auditor, Approver, Developer, Viewer, Guest Auditor) | Authenticated, partially trusted | Browser sessions; role-scoped; may include a malicious insider with legitimate credentials |
| Tenant admins / DPO | Authenticated, privileged | Manage members, keys, retention, legal hold, DSAR; every privileged action is ledgered |
| External auditor / verifier | Untrusted network, offline verifier | Receives export bundles; verifies offline with pinned trust anchors; must not need to trust VeritasLayer servers |
| Platform operator / DBA / SRE | Privileged insider, trusted only for availability | Has infrastructure access; must not be able to silently rewrite history or read payload plaintext; all access is logged and governed by break-glass |
| LLM provider (optional, tenant BYOK or platform key) | Third party, untrusted for data handling | Receives redacted evidence as untrusted text; has no tools; response is validated, never executed; may be self-hosted |
| External anchor (RFC 3161 TSA, Sigstore Rekor) | Third party, optional | Provides independent existence proof; verified offline against pinned material |
| Attackers (internet, other tenant, supply chain) | Hostile | Credential stuffing, SSRF, injection, dependency compromise, resource exhaustion |
| CI/CD system and dependencies | Build-time trust boundary | Pinned actions, lockfiles, audits, secret scanning; release artifacts must be reproducible/verifiable |

### 4.2 Trust boundaries

```
                     ┌──────────────────────────────────────────────┐
  Internet / other   │  Tenant browser (React SPA)                  │
  tenants ──────────▶│  session cookie (HttpOnly/Secure/SameSite)   │
                     │  CSRF token · theme preference only in LS   │
                     └──────────────────────┬───────────────────────┘
                                            │ HTTPS (TLS 1.3 at edge in prod)
  Customer agent ──── API key (Bearer) ─────┤
  + SDK (redacts)                           ▼
                     ╔══════════════════════════════════════════════╗
                     ║ Boundary 1 — VeritasLayer application zone   ║
                     ║  vl-api: authn/authz · RBAC · rate limits    ║
                     ║  validation · server redaction · ingest      ║
                     ║  vl-worker: checkpoints · jobs · exports ·   ║
                     ║  retention/DSAR · webhooks · explainability  ║
                     ╚═══╤═══════════════╤════════════════════╤═══════╝
                         │               │                    │
         ┌───────────────▼───┐   ┌───────▼─────────┐  ┌───────▼────────────┐
         │ Postgres 18       │   │ Object store    │  │ KMS / Vault /      │
         │ RLS + app role    │   │ WORM write-once │  │ local key files    │
         │ no plaintext      │   │ ciphertext,     │  │ KEK, tenant DEK,   │
         │ payloads          │   │ checkpoints,    │  │ signing keys       │
         │                   │   │ exports         │  │ (DBA cannot read)  │
         └───────────────────┘   └─────────────────┘  └────────────────────┘
                         │
                         │ Boundary 2 — third-party services (optional)
          ┌──────────────┼───────────────────┬─────────────────────┐
          ▼              ▼                   ▼                     ▼
   LLM provider    RFC 3161 TSA /      Webhook receiver      Email / billing
   (redacted       Rekor (checkpoint   (SSRF-safe, signed,   (M5, vendor
   evidence, no    hashes only)        retried)              review + DPA)
   tools)              │
                       │
               ┌───────▼─────────────────────────────┐
               │ Boundary 3 — offline verifier        │
               │ veritas-verify --trust <fp>          │
               │ no network; pinned trust anchors     │
               └──────────────────────────────────────┘
```

**Boundary notes**

- **Browser ↔ API:** cookies are `HttpOnly; Secure; SameSite=Lax; Path=/`; cookie-authenticated mutations require a double-submit CSRF token and same-origin `Origin`; API-key calls are not cookie-authenticated and are not CSRF-able. CORS is an explicit allowlist and production refuses `*` with credentials.
- **Agent ↔ API:** the SDK redacts locally as a first line of defence; the server redacts again (defence in depth) before hashing/encrypting. Client-supplied `occurred_at` affects display only, never ordering or hashes.
- **API/worker ↔ Postgres/object store:** the runtime connects as a non-superuser role without `BYPASSRLS`; ledger tables are append-only (no UPDATE/DELETE grant, raising triggers); payload plaintext never enters Postgres; object writes are write-once and verified by hash before acknowledgement.
- **Application ↔ KMS:** private signing keys and KEKs are held by the KMS/`KeyProvider`; the DBA role does not control them. In local/CE mode keys are `0600` files under `.data/keys` (never committed) and production refuses the local provider unless `VERITAS_ALLOW_LOCAL_KEYS=true` is explicitly set.
- **Application ↔ LLM provider:** evidence is treated as untrusted data in nonce delimiters, redacted by default, sent with no tools, and its output is never executed, never authorizes anything, and is stored as a derived, labelled artifact.
- **Application ↔ webhook receiver:** outbound HTTP only through `safe_http` (HTTPS allowlist, DNS resolution rejecting private/loopback/link-local/metadata ranges, re-resolve per attempt, no redirects, timeouts), signed payloads, retries with backoff.
- **Export ↔ verifier:** the bundle is self-contained and content-hashed; the verifier trusts only pinned key fingerprints supplied out of band, never the server.

---

## 5. Assumptions

1. In production, TLS terminates at the edge with TLS 1.3 and HSTS; local development runs plain HTTP on loopback only (`127.0.0.1`).
2. The production KMS/Vault and the database are administered by separate roles/accounts; the DBA cannot export or use signing keys or tenant KEKs. In CE single-operator mode this separation is weaker by design and documented.
3. S3 Object Lock (Compliance mode) + versioning is enabled for payload, checkpoint, anchor and export buckets in production; local `LocalFSStore` provides write-once semantics only.
4. The host running an agent is trusted to run the VeritasLayer SDK honestly; VeritasLayer does not attest host integrity.
5. Administrators are not omniscient: insider controls rely on cryptographic separation (KMS keys the DBA does not hold, offline verification with pinned anchors, external anchoring), not on operators behaving well.
6. Clocks are approximately synchronised (NTP); `received_at` and checkpoint `created_at` are server time. Clock skew on `occurred_at` is a display/data-quality issue, never a hash/ordering issue.
7. Backup restore and disaster recovery follow the documented runbook, including replaying key-destruction audit records before serving traffic.
8. LLM providers are optional and untrusted for confidentiality; zero-key (`none` template explainer) mode is fully functional and required for all automated tests.

---

## 6. STRIDE analysis

The categories below are a direct review of the DESIGN §11.1 table — the six STRIDE categories plus its additional **Supply chain** row — against the detailed controls in §5, §9 and §11.2–§11.4. **Status** in these tables reflects the M0.8 baseline review: `M0` items existed then and `Planned (Mx.y)` items were tracked in [`docs/TRACKER.md`](../TRACKER.md). For the current state see §9 and §10, refreshed in the M4.10 review.

### 6.1 Spoofing

| ID | Scenario / attack vector | Controls | Verification | Status |
|---|---|---|---|---|
| S1 | Stolen or leaked API key used to ingest or read data | Keys shown once, stored only as server-peppered hash + prefix/last-4; scopes, project binding, expiry, revocation; rate limits; every use attributable via `actor.id` and `access.logged`; secrets never logged | Key scope/revocation integration tests; log-scrubbing tests; rate-limit tests | Planned (M1.4, M4.6) |
| S2 | Credential stuffing / brute force on console login | Argon2id password hashes, opaque session tokens stored hashed, session rotation and revocation, login throttling/backoff, generic error messages (no user enumeration) | Auth integration tests; throttle tests | Planned (M1.4, M4.2) |
| S3 | Session hijack / fixation / CSRF | `HttpOnly; Secure; SameSite=Lax` cookie, double-submit CSRF token bound to session, same-origin `Origin` check on cookie mutations, rotation on privilege change, idle + absolute expiry, revoke-all | CSRF tests; Playwright auth flows; cookie attribute tests | Planned (M1.4, M4.2, M4.6) |
| S4 | Admin account takeover via missing second factor | TOTP MFA with recovery codes; admin MFA required by policy; MFA secret encrypted at rest | TOTP flow tests; policy blocks un-MFA'd admins | Planned (M4.2) |
| S5 | SSO misconfiguration or forged callback | OIDC authorization code + PKCE, state/nonce validation, domain verification, JIT provisioning default lowest role, group→role mapping allowlist | Mock OIDC IdP tests incl. state/nonce failure paths | Planned (M4.3) |
| S6 | Forged checkpoint / substituted signing key | Checkpoint signature over `checkpoint_hash` with Ed25519 or ECDSA P-256; key fingerprints pinned out of band (`--trust`); key rotation ledgered; retired keys valid only in their recorded window; external anchor optional | Verifier unit + property tests; `--trust` mismatch test; tamper suite | Core verifier **M0**; key lifecycle/pinning UI Planned (M1.2, M1.8, M1.9, M1.11) |
| S7 | Forged human attestation / approval by another user | Attestations signed and bound to authenticated actor and decision; separation of duties; double-decide conflicts; ledgered | Approval e2e tests; self-approval 403; conflict 409 | Planned (M3.4) |
| S8 | Spoofed webhook deliveries | HMAC-signed webhook payloads with per-webhook secret, timestamp/replay window, delivery IDs | Webhook signature fixtures and retry tests | Planned (M3.11) |

### 6.2 Tampering

| ID | Scenario / attack vector | Controls | Verification | Status |
|---|---|---|---|---|
| T1 | App-level `UPDATE`/`DELETE` on ledger rows | No UPDATE/DELETE grants for runtime role; `BEFORE UPDATE OR DELETE` triggers raise; RLS enabled and forced; migration/owner role separate and unused at runtime | Migration tests; raw-SQL as app role fails; trigger tests | Planned (M1.1) |
| T2 | Insider with owner/DB privileges rewrites history | Per-stream hash chain + signed Merkle checkpoints with keys held outside DB; checkpoint chain prevents omission/reorder; WORM object storage; offline verification; external anchor; nightly verification | Tamper simulation (`scripts/tamper_sim.py`); Hypothesis mutation properties; verifier 100% branch coverage | Verifier core **M0**; full tamper suite Planned (M1.7–M1.11, M4.8) |
| T3 | Replace or swap a payload object in storage | `plaintext_hash` and `ciphertext_hash` committed in signed envelope; verifier checks ciphertext and optional decrypted payload; object write-once + hash read-back at ingest | Ingest hash mismatch hard-fails; tamper suite object-swap case | Planned (M1.2, M1.3, M1.6, M1.11) |
| T4 | Truncate, reorder or splice a bundle/export | Manifest lists stream ranges and per-file SHA-256; checkpoint `to_seq` and `from_seq` continuity; inclusion/consistency proofs; pinned key required | Golden valid/invalid bundles; truncation/reorder tamper cases | Bundle schema **M0**; full CLI + export Planned (M1.9, M1.10, M1.11) |
| T5 | Rewrite or forge an explanation as if it were ledger fact | Explanations are separate derived artifacts; evidence-pack hash, citations, `generation_mode`, versioning; `explanation.generated` ledger event records artifact hash; UI labels AI-generated content | Citation validity tests; schema/uncited-claim tests; eval gates | Planned (M2.1, M2.4, M2.5, M2.6) |
| T6 | Erase a payload and hide the erasure | Per-event key destruction recorded; mandatory `data.erased` / `retention.expired` tombstone; missing payload without tombstone fails verification; key destruction also in append-only key-audit trail | DSAR/retention integration tests: unreadable + tombstone + verifier passes; tamper case missing tombstone | Planned (M3.8, M1.9, M1.11) |
| T7 | Tamper with legal-hold or retention state to destroy held data | Shredder re-checks holds inside the same transaction with row locks; hold added concurrently wins; release requires Owner/Admin and is ledgered; S3 Object Lock legal hold in prod | Hold-vs-shred race tests; release authz tests | Planned (M3.8) |
| T8 | Poison the ledger via client-supplied ordering, IDs or duplicate retries | Server assigns `seq`, `prev_hash`, `event_hash`, `received_at`; strict Pydantic models reject unknown fields where required; per-stream advisory locks; unique constraints; idempotency receipts (same key + different body → 409) | Concurrency test (no gaps/dupes); replay tests; batch atomicity tests | Planned (M1.6) |
| T9 | Tamper with policy versions or self-activate a production policy | Immutable activated versions (edits create new version); two-person activation for production; ledger events; deterministic CEL evaluation with no `eval` | Policy lifecycle tests; self-activation blocked; ledger event recorded | Planned (M3.1, M3.2) |
| T10 | Supply-chain tampering (dependency, CI action, image) | Lockfiles (`uv.lock`, `package-lock.json`), GitHub Actions pinned by commit SHA, `pip-audit`/`npm audit`, gitleaks, minimal images and SBOM/signing (P1) | CI jobs (backend, web, gitleaks, docs) | Lockfiles, pinned actions, gitleaks, pip-audit, npm audit **M0**; SBOM/signing Planned (M4.9, M4.10) |
| T11 | Tamper with CI or repo history to hide a leak | Full-history gitleaks scan; protected `master` guidance; no force-push; branch checks | CI secret-scan job | **M0** (`.github/workflows/ci.yml`, `.gitleaks.toml`) |

### 6.3 Repudiation

| ID | Scenario / attack vector | Controls | Verification | Status |
|---|---|---|---|---|
| R1 | User denies approving/denying or exporting a decision | Signed human attestations stored in ledger (`approval.decided`, `attestation_event_id`); actor bound to authenticated identity; request IDs in logs | Approval e2e tests; attestation verification | Planned (M3.4, M1.12) |
| R2 | Privileged read/reveal/export/key action leaves no trace | Every privileged action appends to the `access` or `governance` stream via central hooks; audit-of-auditors UI; central permission registry | Privileged-route enumeration test: every listed route emits `access.logged`; access stream verifies | Planned (M1.12, M4.1) |
| R3 | Operator denies accessing the database or changing config | Request IDs in structured logs; break-glass requires two-person approval + reason + ledger event + alerts; production DB via SSO + short-lived credentials (P1) | Break-glass tests; log/ledger correlation | Planned (M4.2/M4.6/M4.7) |
| R4 | Dispute over which policy or key version was in force | Policy versions immutable; key rotation/destruction ledgered; checkpoint records `signing_key_id` and algorithm; events carry `spec_version` | Ledger event and version tests | Planned (M1.2, M1.7, M3.2) |
| R5 | User denies receiving/being shown a guest-auditor view | Guest Auditor views are ledgered and watermarked | Guest portal tests (P1) | Planned (M6.2) |

### 6.4 Information disclosure

| ID | Scenario / attack vector | Controls | Verification | Status |
|---|---|---|---|---|
| I1 | Cross-tenant read/write (IDOR, missing org scope, RLS bypass) | `org_id` on every tenant row; RLS enabled + forced with `USING`/`WITH CHECK`; runtime role non-superuser without `BYPASSRLS`; repository always scopes by org; generic 404 for foreign IDs; route × role × tenant matrix | RLS raw-SQL tests; cross-tenant matrix tests; 100% route permission coverage | RLS on identity tables **M0**; full matrix Planned (M1.1, M4.1) |
| I2 | PII/secrets in logs, errors, traces or metrics | JSON structured logs with `request_id`, never log payloads, tokens, cookies, Authorization headers or provider keys; scrubber; internal errors return request ID only; log-scrubbing tests | Log-scrubbing tests; gitleaks; error handler tests | Middleware/request IDs/error envelope **M0**; scrub tests Planned (M4.6) |
| I3 | Plaintext payload exposure from DB/backup/object-store compromise | Payloads canonicalised (JCS), zstd-compressed, AES-256-GCM encrypted with per-event key and AAD bound to `event_id/org_id/stream_id/seq`; only ciphertext in object store; no plaintext in Postgres; projections redacted; tenant DEK wrapped by KMS KEK | Crypto unit tests (AAD tamper, wrap/unwrap, destroy); schema checks no payload column | Planned (M1.1, M1.2, M1.6) |
| I4 | Unauthorised reveal of unredacted payloads | Reveal requires `payload:reveal` role (Owner/Admin/assigned Approver); reveal is ledgered; UI redaction labels; DSAR export gated | Authz matrix; reveal ledger test | Planned (M1.12, M3.8, M4.1) |
| I5 | PII leaks to LLM provider | Server + SDK redaction before storage and before evidence packs; evidence redacted by default; `allow_unredacted_to_llm` off by default and requires explicit Admin confirmation with warning; zero-retention/no-training headers where supported; self-hosted OpenAI-compatible endpoints supported; provider + region recorded | PII corpus zero-leak tests; evidence-pack redaction tests; provider contract tests with mock servers | Planned (M1.5, M2.1–M2.4) |
| I6 | SSRF to cloud metadata or internal services via webhooks/integrations | `safe_http` helper: HTTPS allowlist (HTTP localhost dev only), DNS resolve + reject private/loopback/link-local/multicast/metadata ranges, re-resolve each attempt, no redirects, timeouts; production egress proxy allowlist | SSRF tests incl. private-IP block and redirect refusal | Planned (M3.11, M4.6) |
| I7 | XSS / CSP / clickjacking in console | React output encoding, no `dangerouslySetInnerHTML`; CSP `default-src 'self'`, `frame-ancestors 'none'`, `X-Content-Type-Options`, `Referrer-Policy`, HSTS in prod; LLM/evidence output rendered as text | Header tests; Playwright + axe; injection corpus | Security headers **M0**; CSP/HSTS hardening + E2E Planned (M4.6, M4.12) |
| I8 | Secret leakage from repository, CI or frontend bundle | `.env` ignored, `.env.example` placeholders only; gitleaks full history; secrets from env/KMS; no secrets in frontend bundles; production settings validation refuses insecure defaults | gitleaks CI; production settings tests; `npm run build` bundle review | **M0** (gitleaks, settings validation, `.gitignore`); broader scans Planned (M4.6, M4.10) |
| I9 | API keys / provider keys recoverable from database | API keys stored as server-peppered hash + prefix/last-4; LLM provider keys encrypted with tenant KEK and never returned (last 4 only); webhook secrets encrypted; session tokens hashed | Key storage tests; API response schema tests | Planned (M1.4, M2.2, M3.11) |
| I10 | Sensitive data in error details or verbose debug responses | Production refuses `debug=true`; RFC 9457 problem+json with safe `detail`, `code`, `request_id`; internal exceptions logged, not returned | Production settings tests; error handler tests | **M0** |
| I11 | Browser storage leaks session or tenant data | Session in `HttpOnly` cookie (not readable by JS); `localStorage` holds only theme preference (`vl-theme`); no tokens in URLs | Frontend review; auth tests | Theme-only storage **M0**; session cookie Planned (M1.4) |

### 6.5 Denial of service

| ID | Scenario / attack vector | Controls | Verification | Status |
|---|---|---|---|---|
| D1 | Ingest flood / oversized payloads / huge batches | Per-key, per-IP and per-org rate limits; request/event size limits and batch caps; bounded queues; body limits before full parse; `429` with `Retry-After`; backpressure | Limit tests; load/soak harness | Planned (M1.6, M4.6, M4.8) |
| D2 | Expensive policy evaluation / regex or CEL escape | CEL cost limits + timeout, deterministic ordering, no Python `eval`; p99 < 50 ms budget; cached compiled policies | Policy truth-table + limit/escape tests; microbench | Planned (M3.1, M3.2) |
| D3 | SSE connection exhaustion / slow clients | Bounded per-user/org SSE connections, heartbeats, idle timeouts, `Last-Event-ID` replay from table | SSE reconnect tests; load harness | Planned (M3.11, M4.8) |
| D4 | LLM budget drain or provider outage | Per-tenant budgets, timeouts, bounded retries, fallback chain to `none` template explainer; provider outage never blocks ledger operations | Budget/timeout tests; provider outage tests | Planned (M2.2–M2.4) |
| D5 | Worker crash, stuck jobs, duplicate processing | Durable Postgres jobs with `FOR UPDATE SKIP LOCKED`, leases + heartbeat, exponential backoff, dead-letter state, idempotent workers (checkpoint rerun for same `to_seq` skips) | Job lease/retry tests; fault injection (worker kill) | Planned (M1.7, M1.11) |
| D6 | Database or object-store outage during ingest | Object write before DB commit; failure before commit returns `503` with nothing acknowledged; client retries with same idempotency key; orphan objects harmless and GC'd only when unreferenced | Fault injection: DB rollback, object-store 503; retry tests | Planned (M1.3, M1.6, M1.11) |
| D7 | Disk/memory exhaustion from export generation or load | Export builds in worker with size caps; bounded queues; worker concurrency limits; export artifacts expire | Export job tests; load tests | Planned (M1.10, M3.9, M4.8) |

### 6.6 Elevation of privilege

| ID | Scenario / attack vector | Controls | Verification | Status |
|---|---|---|---|---|
| E1 | Route missing a permission check | Central permission registry; every route declares its permission; server-side dependency; CI fails on undeclared route; UI only hides what API denies | Generated route × role × tenant matrix; undeclared-route CI check | Planned (M4.1) |
| E2 | Project-role or org-role bug grants excess capability | Effective permission = org role ∪ project role; role enum constraints; separation of duties (requester ≠ approver, author ≠ activator for production); last Owner cannot be removed | Authz matrix; separation-of-duties tests | Partial schema **M0** (`0001_identity.sql` role constraints); enforcement Planned (M1.4, M3.2, M3.4, M4.1) |
| E3 | IDOR via guessing IDs or omitting org/project filters | Prefixed ULIDs are identifiers, not authorisation; every query scoped by `org_id` + RLS; generic 404; tenant context set per transaction | IDOR/cross-tenant tests; RLS tests | Planned (M1.1, M4.1) |
| E4 | Prompt injection makes the explainer call tools or mutate state | Explainer has **no tools/browsing**; evidence delimited with nonces as untrusted data; strict JSON schema; structural + optional entailment verification; injection heuristics; output never executed or used for authorization/policy; policies are deterministic CEL | Injection corpus 100% blocked; eval gates; schema tests | Planned (M2.2–M2.5) |
| E5 | Break-glass abuse | Time-boxed elevated access requires two-person approval + reason; emits `breakglass.used` ledger event + alert; no shared admin accounts | Break-glass tests; alerts | Planned (M4.2, M4.6) |
| E6 | Tenant admin uses export/reveal to exfiltrate another tenant's data | RLS + org scoping; export job built from scoped query; manifest lists org; downloads ledgered; cross-tenant matrix | Cross-tenant export tests | Planned (M1.10, M4.1) |
| E7 | Malicious or compromised dependency/action gains CI secrets or release rights | Pinned actions by SHA; least-privilege `permissions: contents: read`; lockfiles; audits; no long-lived cloud keys in CI (OIDC where available); SBOM/signing (P1) | CI config review; dependency audits; actionlint | Least-privilege workflow, pinned actions, audits **M0**; SBOM/signing/SAST Planned (M4.6, M4.10) |

### 6.7 Supply chain (additional DESIGN §11.1 row)

| ID | Scenario / attack vector | Controls | Verification | Status |
|---|---|---|---|---|
| SC1 | Malicious or compromised Python/npm dependency | Lockfiles (`uv.lock`, `package-lock.json`), `pip-audit` and `npm audit` gates in CI, dependency review + Renovate/Dependabot with review, minimal dependency surface, heavy web deps deferred until used | CI backend/web audit jobs; lockfile review | Audits + lockfiles **M0**; automated update bot and SBOM (Syft/`cyclonedx`) Planned (M4.6, M4.10) |
| SC2 | Compromised GitHub Action or workflow injection | Actions pinned by full commit SHA; minimal `permissions: contents: read`; `pull_request` workflows never receive repository write tokens; gitleaks config reviewed; actionlint in local checks | CI workflow review; actionlint; pinned SHAs | **M0** (`.github/workflows/ci.yml`) |
| SC3 | Tampered build/release artifact or container image | Reproducible builds from lockfiles; non-root minimal images, SBOM, image signing with cosign (P1); release tags protected; deploy via canary with smoke checks | Release pipeline checks; image scan (Trivy, P1) | Planned (M4.9, M4.10, M5.7) |
| SC4 | Compromised LLM provider SDK or endpoint | Provider adapters isolated behind `LLMProvider`; provider calls use plain HTTP clients with schema validation; mock-server contract tests without keys; opt-in live smoke only; self-hosted OpenAI-compatible endpoints supported | Adapter contract tests; zero-key CI | Planned (M2.2–M2.3) |
| SC5 | Secret or PII leaked through repository history or CI logs | gitleaks full-history scan; `.env` ignored; `.env.example` placeholders only; production settings validation; log scrubber; no secrets in frontend bundle | gitleaks CI job; log-scrub tests; production settings tests | gitleaks + settings validation **M0**; log-scrub tests Planned (M4.6) |

---

---

## 7. Ledger-specific abuse cases

Reviewed against DESIGN §5.10. The offline verifier is the backstop for every row: if a control fails at runtime, verification must still detect the tampering.

| Attack | Runtime control | Detection by offline verifier / tests | Status |
|---|---|---|---|
| App-level SQL `UPDATE`/`DELETE` on ledger | No grants + triggers + RLS; runtime role separate from migration role | `tamper_sim` SQL as app role fails; if owner edits, chain/hash mismatch fails verification | Planned (M1.1, M1.11) |
| Insider rewrites history with owner role | Hash chain + checkpoints signed by KMS key the DBA does not control + offline verification + WORM | Recompute `event_hash`/`prev_hash`, checkpoint signature, Merkle root | Verifier core **M0**; suite Planned (M1.11) |
| Replace signing key and re-sign history | Pinned fingerprints distributed at onboarding; key rotation ledgered; external anchor (RFC 3161/Rekor) | `--trust` fingerprint mismatch fails; unpinned verification exits non-zero unless `--allow-unpinned` | Verifier trust logic **M0**; CLI/anchor Planned (M1.9, M1.10) |
| Delete a checkpoint to hide events | Checkpoint chain `prev_checkpoint_hash` + contiguous `from_seq` | Missing/broken checkpoint chain fails verification; manifest range check | Verifier chain checks **M0**; suite Planned (M1.11) |
| Swap payload object | `ciphertext_hash` / `plaintext_hash` in signed envelope; write-once store | Verifier checks ciphertext and optional plaintext hashes | Planned (M1.3, M1.9, M1.11) |
| Truncate bundle | Manifest stream ranges + checkpoint `to_seq` + chain checks | Verifier fails on range/checkpoint/file-digest mismatch | Manifest schema + digest verify **M0**; full CLI Planned (M1.9) |
| Forge an explanation as fact | Derived artifact separate from ledger; citations verified; provenance labels; `explanation.generated` records artifact hash | Citation verification; UI provenance chips; ledger event hash | Planned (M2.4, M2.6) |
| Erase and hide | Tombstone required; key destruction ledgered | Missing payload without `data.erased` / `retention.expired` tombstone fails verification; tombstone reported as expected erasure | Planned (M3.8, M1.9) |

---

## 8. AI-specific threats

DESIGN §11.4 and the OWASP LLM Top 10 (2025) mapping. The explainability subsystem is **derived** and never authoritative; the LLM never approves, denies, mutates state or touches the ledger directly. The detailed OWASP LLM Top 10 mapping is a P1 deliverable; this preliminary table records the design position and is reviewed again in M4.10.

| Threat (OWASP LLM Top 10 2025) | Applicability to VeritasLayer | Controls | Verification | Status |
|---|---|---|---|---|
| LLM01 Prompt injection | Evidence payloads, trace attributes or tool outputs contain instructions aimed at the explainer | Evidence treated as untrusted data in nonce delimiters; no tools/browsing; strict JSON schema; structural + optional entailment verification; injection heuristics; output never executed; policies are deterministic CEL; UI renders evidence as text | Injection corpus 100% blocked; schema tests; eval gates | Planned (M2.2–M2.5) |
| LLM02 Sensitive information disclosure | Provider receives PII/secrets; model repeats sensitive data in output | SDK + server redaction; evidence redacted by default; `allow_unredacted_to_llm` off by default (Admin confirmation + warning); provider zero-retention/no-training headers where available; self-hosted endpoints; output schema + size limits | PII corpus tests; evidence-pack redaction tests; provider contract tests | Planned (M1.5, M2.1–M2.4) |
| LLM03 Supply chain | Compromised SDK/provider library/model endpoint | Lockfiles, audits, pinned CI actions; provider adapters isolated behind `LLMProvider`; local/mock provider tests; opt-in live smoke only; self-hosted OpenAI-compatible endpoints supported | CI audits; adapter contract tests without keys | Adapter boundary planned (M2.2–M2.3); dependency audits **M0** |
| LLM04 Data and model poisoning | Malicious evidence/trace content biases explanations or future derived artifacts | Explanations are per-decision derived artifacts tied to a versioned evidence pack hash; no training or fine-tuning on customer data; embeddings (P1) derived and rebuildable; citation checks | Golden eval dataset; citation validity; no-training commitment | Planned (M2.1–M2.5) |
| LLM05 Improper output handling | Model output contains HTML/script, oversized or malformed JSON | Strict schema validation, size limits, HTML/script stripping, output never executed, never used for authorization/policy; UI renders text | Schema/limit tests; E2E XSS checks | Planned (M2.4, M4.12) |
| LLM06 Excessive agency | Explainer or agent integration takes actions on behalf of users | Explainer has no tools and cannot mutate state; VeritasLayer never executes agent actions; policy results are advisory to the caller in v1 and stated in docs/API responses; approvals require explicit human decisions | Tool-less adapter conformance; API contract tests | Planned (M2.2, M2.4, M3.4) |
| LLM07 System prompt leakage | Prompt reveals internal instructions or secrets | Prompt contains no secrets; system prompt versioned (`prompt_version`) and not security-critical; tenant/provider keys never placed in prompts; prompt injection cannot escalate | Prompt review; secret scan; injection corpus | Planned (M2.4) |
| LLM08 Vector and embedding weaknesses | Cross-tenant retrieval or poisoned embeddings (P1) | Embeddings derived, rebuildable and org-scoped under RLS; no cross-tenant vector search; source citations required | RLS + vector isolation tests (P1) | Planned (M6.7/P1) |
| LLM09 Misinformation | Fluent but unsupported explanation presented as fact | Citations mandatory; uncited/unsupported claims removed; entailment check where enabled; abstention state; provenance chips; no confidence score; `generation_mode` recorded; UI labels AI-generated content | Uncited-claim removal tests; abstention tests; golden eval groundedness ≥ .90 | Planned (M2.1, M2.4, M2.5, M2.6) |
| LLM10 Unbounded consumption | Budget drain, long-running prompts, retry storms | Per-tenant budgets, timeouts, bounded retries, fallback chain to `none`, worker concurrency limits, usage metering | Budget/timeout tests; usage metering tests | Planned (M2.2, M3.12) |

**Additional AI-specific controls**

- **Provider neutrality (I7):** provider-specific code lives only in adapters; switching providers changes config/metadata only; stored artifacts record actual provider/model/mode; zero-key mode is fully functional and required in tests.
- **Model output is never an authorization input:** policies are deterministic CEL; LLM output cannot approve, deny, change membership, reveal payloads or alter the ledger.
- **Tenant data is not training data:** no selling of data, no training on customer data, no use of customer data to improve foundation models (DESIGN §11.5).

---

## 9. Application security baseline

Mapped from DESIGN §11.2. Target: OWASP ASVS L2 (L3 for authentication, session, cryptography, access control).

| Area | Controls | Status (M4.10) |
|---|---|---|
| Input validation | Pydantic v2 strict models; unknown fields rejected on ingest/security-sensitive endpoints; body/event size and batch limits; depth limits; bounded OTLP decoder | **Implemented** across ingest, OTLP, lifecycle, policy and export paths |
| SQL | Parameterised queries only; no string-built SQL without a static-fragment `noqa`; raw psycopg3 with org scoping; no ORM | **Implemented**; S608 lint and forced-RLS tests |
| Output encoding | React escapes by default; no `dangerouslySetInnerHTML`; search snippets parsed into text segments; audit-packet HTML escaped | **Implemented**; axe E2E on every console screen |
| Security headers / CSP | `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`/`frame-ancestors 'none'`, CSP `default-src 'self'`, Permissions-Policy, HSTS in production | **Implemented** (M4.6) |
| CORS | Explicit allowlist from config; production refuses `*` with credentials | **Implemented** |
| CSRF | Double-submit token bound to session + same-origin `Origin` for cookie-auth mutations; API keys exempt | **Implemented**; generated test covers every mutating route (M4.6) |
| SSRF | Scheme allowlist, DNS + private/loopback/link-local/metadata rejection, re-resolve at delivery, no redirects, timeouts | **Implemented** for webhooks (creation + delivery) and OIDC issuers (M3.11, M4.3, M4.6); egress proxy is a deployment control |
| File uploads | None in v2.0; exports are server-generated ZIPs with safe filenames | **Implemented** |
| Error handling | RFC 9457 `problem+json` with safe detail, `code`, `request_id`; internal errors return request ID only; production refuses debug | **Implemented**; scan checks error hygiene |
| Logging | JSON logs with `request_id`, `org_id`, `user_id`/`key_id`, route, status, latency; never payloads/tokens/cookies/Authorization/provider keys; scrubber + tests | **Implemented**; `scrub()` redacts bearer tokens, secret assignments, `vl_live_`/`sk-` keys and JWTs (M4.6) |
| Secrets | Environment/KMS/secret manager; `.env` ignored; `.env.example` placeholders; production refuses insecure defaults and local keys without explicit opt-in | **Implemented** |
| Scanning | gitleaks (full history), pip-audit, npm audit in CI; Semgrep + CodeQL configs committed; SBOM script; HTTP baseline scan | **Implemented** where tooling exists; ZAP needs Java and is replaced by `scripts/security_scan.py`; Trivy is a deployment follow-up |
| Disclosure / pentest | `SECURITY.md`, `security.txt`, bug bounty brief, external penetration test before GA; high/critical findings block GA | **Drafted** (M4.10); pentest booking is an external action still pending |
| Frontend | TypeScript strict, token-only styles, status never colour-only, accessible components; no secrets in bundle | **Implemented**; Playwright + axe on every screen |

---

## 10. Control status at M4.10 (what exists today)

Honest inventory so this document cannot be mistaken for a description of shipped security:

- **Ledger** (`packages/verifier` + `apps/api`): RFC 8785 JCS, `vl:event:v1` hash chains, RFC 6962/9162 Merkle proofs, signed checkpoints with trust anchors, bundle manifest/digest verification, offline CLI, tombstones for erasure/retention, forced RLS plus append-only triggers, tamper/fault suites.
- **Crypto and storage**: per-event AES-256-GCM keys wrapped by a tenant DEK (KMS/local), write-once object store, crypto-shredding with an append-only destroyed-key audit, restore drill with audit replay.
- **Identity and access**: sessions with idle + absolute expiry, rotation and revoke-all, TOTP MFA with replay protection and recovery codes, per-org MFA policy, OIDC SSO with PKCE/state/nonce and JIT group mapping, API-key scopes, a central RBAC matrix covering every route, CSRF and rate limiting.
- **Governance**: policies with a CEL sandbox, approvals with two-person rules, incidents with Art. 73 clocks, compliance center with signed attestations, retention/legal hold/DSAR, search, audit log, live tail, signed webhooks, usage meters and plan limits, exports and audit packets.
- **Operations**: observability metrics/dashboard/alerts, `/metrics` protection, deployment artifacts and a runbook, load harness with documented results, SBOM script, HTTP security baseline.
- **Open items:** external penetration test and bug bounty launch (external), Trivy/container scanning (needs images), semantic SAST execution in CI, reference-deployment performance validation and a 24 h soak (§12, `docs/SCALING.md`).

---

## 11. Residual risks and open items

| Risk | Why it remains / limit | Mitigation / owner | Revisit |
|---|---|---|---|
| Database + live KMS/DEK compromise exposes payloads | Encryption at rest cannot protect against an attacker who holds both ciphertext and decryption authority | Separate KMS custody from DBA; break-glass with two-person approval and ledger events; BYOK for Enterprise; document the limit in DPA/whitepaper | M4.10, M5.6 |
| Restored backup contains a destroyed wrapped key | Backups are snapshots in time; crypto-shredding destroys the live key, not old backup copies | Bounded backup retention; append-only key-audit record replayed before serving traffic after restore; restore drills; documented in DPA/security docs | M3.8, M4.9 |
| Capture dishonesty | VeritasLayer cannot prove the agent actually performed the recorded action | SDK provenance metadata; optional runtime guardrails; signed human attestations; product copy states the limit (§5.9) | Product copy review (M2.6, M5.8) |
| LLM explanation error or injection bypass | LLMs are probabilistic; filters and entailment checks reduce but do not eliminate risk | Derived-artifact labelling, citations, abstention, fallback to deterministic template, no tools/state changes, eval gates, injection corpus | M2.5, M4.10 |
| Local/CE single-operator mode | Same host may hold DB, object store and local key files (`.data/keys`); trust separation is weaker than cloud KMS | Production refuses local keys unless explicitly opted in; docs state the CE trust model; `0600` key files; `.data/` and `.pgdata/` git-ignored | M4.9, M4.11 |
| Local dev Postgres trust auth | `127.0.0.1:55432` uses trust auth for developer convenience | Loopback only; non-superuser runtime role + grants arrive with ledger schema; never exposed beyond localhost | M1.1, M4.9 |
| Anchoring is optional | Without RFC 3161/Rekor, existence proof relies on the pinned signing key and operator honesty over time | Anchoring configurable per org; failure raises integrity alert and is visible in UI; anchor verification in CLI; Rekor P1 | M1.9, M1.10, M6.4 |
| Third-party dependencies and CI actions | Any dependency can be compromised; pinned SHAs reduce but do not remove risk | Lockfiles, audits, minimal permissions, Renovate/Dependabot with review, SBOM/signing (P1), external pentest | Continuous; M4.10 |
| SSO JIT provisioning is only as strong as the IdP | A compromised IdP account can sign in as any allowed-domain user; group mapping can grant admin | Domain allowlists, verified-email requirement, never grants Owner, existing roles preserved, every SSO login ledgered; IdP hardening is the customer's responsibility | M4.10, M5.6 |
| Webhook/OIDC outbound requests can be abused for SSRF | Operator-configured URLs are fetched by the server; DNS can change between validation and use | HTTPS-only, DNS resolution with non-global address rejection at creation and delivery, no redirects, admin-only configuration; egress proxy recommended in production | M4.10 |
| Rate limiting fails open if the counter store is unavailable | Availability was chosen over strict enforcement to avoid a self-inflicted outage | The limiter logs and serves; per-login limits remain; monitor `rate_limit_unavailable` | M4.10 |
| Legal documents are drafts until counsel review | ToS, DPA, privacy policy, DPIA, acceptable use are not legal advice | Legal counsel reviews before GA; data map feeds the DPA/privacy policy | M4.11, M5.6 |
| Guest Auditor / P1 features | Time-boxed guest access and enterprise identity extensions are post-GA | Scoped read-only grants, watermarking, every view ledgered, planned M6.1–M6.2 | M6 |
| Multi-region / residency expansion | v2.0 pins an org to one region; later multi-region adds replication paths | No cross-region replication without Enterprise contract; region recorded per org and provider | M6.3 |

---

## 12. Verification map

| Invariant | Threat rows | Primary automated verification | Milestone |
|---|---|---|---|
| **I1** durable ack / no loss | T8, D5, D6 | Ingest integration tests + fault injection (DB rollback, object-store 503, worker kill, NOTIFY loss) + load reconciliation | M1.6, M1.7, M1.11, M4.8 |
| **I2** tamper evidence | S6, T1–T4, T6, T8, T9 | Hypothesis verifier properties, `tamper_sim` scenarios, golden valid/invalid bundles, verifier 100% branch coverage | M0.7 (core), M1.9, M1.11 |
| **I3** grounded explanations | T5, I5, E4, LLM01/LLM05/LLM09 | Schema validation, uncited-claim removal, abstention tests, golden eval gates, injection corpus | M2.1, M2.4, M2.5 |
| **I4** audit-of-auditors | R2, I4 | Privileged-route enumeration test: every privileged route emits `access.logged`; access stream verifies | M1.12, M4.1 |
| **I5** erasure preserves chain | T6, T7 | DSAR/retention integration tests: destroy key → unreadable → tombstone → verifier passes; restore-drill key replay | M3.8 |
| **I6** server-side authz | I1, E1–E3, E6 | Generated route × role × tenant matrix; cross-tenant 404; RLS raw-SQL tests | M1.1, M4.1 |
| **I7** provider neutrality | LLM02, LLM03, LLM10 | Adapter conformance suite; API/DB schema snapshots across `none` + mock providers; zero-key E2E | M2.10 |
| **I8** continuity | R1–R5, T10, T11 | Handoff freshness + tracker evidence check; gitleaks; docs link check; CI required checks | **M0.6** (CI), continuous |

---

## 13. Review record and maintenance

- **M4.10 review (2026-12-23):** full update after M0–M4 delivery. Re-checked every STRIDE row and the verification map against shipped code and tests; refreshed §9 control statuses and §10 inventory; added residual risks for SSO JIT trust, webhook/OIDC SSRF and rate-limit fail-open. Published `SECURITY.md`, `security.txt`, the bug bounty brief and the pentest scope. Internal scanning: gitleaks, pip-audit and npm audit are green in CI; the local HTTP baseline (`scripts/security_scan.py`, ZAP equivalent without Java) reports no high/medium findings; an SBOM is generated by `scripts/sbom.py`. External pentest booking remains open.
- **M0.8 review (2026-12-21):** DESIGN §11.1 table (six STRIDE categories + supply chain) reviewed line-by-line against its controls; ledger abuse cases reviewed against §5.10; AI-specific risks reviewed against §11.4; every control mapped to a verification and milestone; no control gaps found in the design. Two implementation caveats recorded explicitly: (1) most application controls are still planned (see §10), and (2) the trust boundary for local/CE key custody is weaker than cloud KMS and is called out as a residual risk. Links added from DESIGN §5.9 and §11.1/§11.5 to this document and the data map.
- **Triggers for an out-of-cycle update:** new external integration or sub-processor; new authentication method; change to canonical envelope, hash formula, Merkle/checkpoint spec, bundle format or trust model (requires ADR + DESIGN + verifier tests + tracker together); new data category or retention behaviour; security incident or near miss; new deployment mode.
- **Scheduled reviews:** M4.10 security review (full update, SBOM, pentest scope); M5.6 launch gate; at least annually after GA.
