// @input: changelog_doc <<'VL_DOC_END'
# Changelog

All notable changes to VeritasLayer are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/) with the
component-specific version map in [docs/VERSIONING.md](docs/VERSIONING.md).

Releases before the first tagged release are recorded as repository milestones
in [docs/TRACKER.md](docs/TRACKER.md) and [docs/HANDOFF.md](docs/HANDOFF.md).

## [Unreleased]

The v2 rebuild is feature-complete through M5.6 internal readiness work and is
preparing the M5.7 release artifacts. The `v2.0.0` product tag is **not yet
created**; M5.9 owns the final GA tag after production, customer, pentest and
operational gates.

### Release and versioning

- Added [versioning, API-freeze and deprecation policy](docs/VERSIONING.md).
- Added [release runbook](docs/RELEASING.md) with artifact, checksum and clean-install verification steps.
- Froze the public HTTP contract major as `/v1`; OpenAPI `info.version` is now `1.0.0` while the product release remains `2.0.0`.
- Set the first stable package versions: Python SDK `veritaslayer-sdk` `1.0.0`, TypeScript SDK `@veritaslayer/sdk` `1.0.0`, and offline verifier `veritas-verify` `1.0.0`. The previous TypeScript `2.0.0-alpha.0` label was an internal development version.
- Added `api_spec_version` to `GET /v1/version`; the endpoint continues to report the product `version`, `api_version: v1` and `event_spec_version: vl:event:v1`.

### Added

- **Verifiable ledger:** append-only hash-chained event streams, RFC 8785 canonicalization, RFC 6962/9162 Merkle proofs, signed checkpoint chains, write-once encrypted payload storage, exports and offline verification.
- **Identity and access:** Argon2id passwords, opaque hashed sessions with CSRF and expiry, TOTP MFA with recovery codes and role-based MFA policy, OIDC SSO with PKCE and group-to-role mapping, scoped/expiring API keys, central RBAC registry, forced row-level security and runtime database-role separation.
- **Ingest and AI evidence:** atomic batch ingest with idempotency, server-side redaction, per-event encryption, OTLP/HTTP trace ingestion, evidence-grounded explanations with a zero-key deterministic provider and optional LLM adapters, evaluation harness, and Python/TypeScript SDKs with retries, batching, redaction and durable Python spooling.
- **Governance:** sandboxed CEL policies with immutable versions, simulation and two-person activation; approvals with separation of duties and signed attestations; incident timelines with EU AI Act deadline clocks; compliance center with five framework packs, automated checks, signed attestations and hash-committed reports; data lifecycle with retention, legal holds, DSAR workflows, crypto-shredding and restore replay.
- **Operations:** worker jobs and leases, checkpoint/export/retention/webhook jobs, Prometheus metrics, Grafana dashboard and alert rules, health/version endpoints, structured secret-scrubbed logs, rate limiting, request-size and security-header middleware, SSE live tail, webhooks, usage metering and plan limits.
- **Console:** React 19/Vite 8 strict-TypeScript application with login/registration/reset/invite/onboarding flows, overview, decisions and detail views, policy studio, approvals, incidents, compliance center, data lifecycle, exports, audit log, search, live stream, tokens, usage, integrity verification, keyboard navigation, responsive/tablet layouts and WCAG/axe coverage.
- **Deployment and recovery:** Dockerfiles, Docker Compose, Helm chart, Terraform skeleton, backup/restore scripts, restore drill, runbook and self-host guide.
- **Security and compliance documentation:** threat model, data map, pentest scope, vulnerability disclosure and bug-bounty brief, security whitepaper, trust center, legal drafts, SOC 2 readiness pack, control narratives, evidence SOP, vendor register, pentest findings tracker, draft policy set and DPIA template.
- **Release tooling:** `scripts/access_review.py` for read-only access-review evidence and `scripts/collect_compliance_evidence.py` for hash-verified compliance report packets.

### Security

- Tenant isolation uses forced PostgreSQL RLS, parameterized SQL, a non-superuser runtime role and cross-tenant tests.
- Payloads are redacted before storage and encrypted with AES-256-GCM per event; key destruction is append-only audited and replayed after restore.
- CI runs ruff, strict mypy, pytest with coverage, web typecheck/Vitest/build, TypeScript SDK checks, pip-audit, npm audit, gitleaks and documentation link checks.
- Internal security baseline, SBOM generation, tamper/fault suites and restore drills are documented with observed results in the tracker and handoff.

### Changed

- M5.5 performance work added composite/search indexes, pooled read/auth connections, throttled key/session timestamp writes, batched rate-limit and ingest writes, overlapped object storage, optimized SDK redaction, nginx compression/caching and reduced overview layout shift.
- The web bundle remains within the 250 KB gzip initial-JS budget; the M5.5 measurement was 216.25 KB gzip.

### Known limitations before GA

- No external penetration test, retest, SOC 2 auditor report, management sign-off or legal-counsel review is complete; these remain explicit M4.10/M5.6 blockers.
- No hosted production environment, 30-day SLO history, alert-routing/on-call rotation, design partners or paid pilots are claimed.
- Hosted vendor due diligence and DPAs are pending; optional LLM/email/error/telemetry integrations remain disabled by default.
- The S3 object-store adapter is a stub; local filesystem storage is the working Community Edition path.
- There is no in-product member role-change/removal endpoint yet; offboarding is an operator-assisted reviewed change.
- Container image builds and Helm/Terraform application have not been executed in this workspace because Docker, Helm and Terraform binaries are unavailable; artifacts are validated by tests and static checks.

[Unreleased]: https://github.com/crastatelvin/VeritasLayer/commits/master
VL_DOC_END