# SOC 2 Type I readiness checklist

**Status: NOT SIGNED OFF — readiness preparation is in progress.** This
checklist tracks what is ready, what is partial and what remains open for a
SOC 2 Type I readiness review. It is not an audit report, certification or
legal opinion. Sign-off blocks are intentionally blank until management and
the external parties complete their review.

- Prepared internally: 2026-12-29
- Observation date: **TBD** (set when the auditor is engaged and the period is
  scoped)
- Management sign-off: **PENDING**
- Auditor engagement: **PENDING** (no auditor engaged or report obtained)
- External penetration test: **NOT BOOKED / NOT COMPLETED**

## 1. System scope and boundary (proposed)

| Component | Description | In scope |
|---|---|---|
| API (`apps/api/veritas_api`) | FastAPI service: auth/RBAC, ingest, ledger/proofs, policy evaluation, approvals, incidents, compliance center, data lifecycle, exports, search, SSE/webhooks, usage | Yes |
| Worker (`veritas_api.worker`) | Checkpoints, exports, retention/DSAR jobs, webhook delivery, simulations, notifications | Yes |
| PostgreSQL 18 | Ledger, projections, jobs, governance, compliance and tenant tables with forced RLS | Yes |
| Object storage | Encrypted payloads/exports; local filesystem in CE/development, S3-compatible with Object Lock for hosted | Yes |
| Key custody | Per-tenant KEK wrapping DEKs, checkpoint signing keys; KMS/Vault in production, local provider only for dev/CE with explicit opt-in | Yes |
| Web console (`apps/web`) | React/Vite SPA with axe/WCAG checks | Yes (supporting) |
| Offline verifier (`packages/verifier`) and SDKs | `veritas-verify` / proof bundle verification; Python and TypeScript SDKs | Supporting evidence |
| Deployment artifacts (`deploy/`) | Dockerfiles, compose, Helm chart, Terraform skeleton, nginx config | Builds and CE Compose stack exercised 2027-01-01 (images build, stack healthy, smoke passes, worker drains jobs); Helm/Terraform unapplied and no production cloud account provisioned |
| Hosted infrastructure and workforce laptops/identity provider | Not provisioned in this repository; required for hosted-service audit | **Gap — to define with auditor** |

**Scope caveat:** the in-product `soc2_subset` pack covers five controls
(`CC6.1`, `CC7.2`, `CC8.1`, `A1.2`, `C1.2`). Full SOC 2 Type I common criteria
governance/organisational controls are **not** fully evidenced by the product
and require management evidence, policies and auditor scoping. See
[control narratives](./CONTROL_NARRATIVES.md) and [open gaps](#5-open-gaps-and-external-dependencies).

## 2. Readiness checklist

Status key: **Ready** = artefact implemented and internally verified;
**Partial** = some evidence exists, more work required before sign-off;
**Open** = not started or blocked externally; **Pending approval** = draft
exists but requires management/counsel/auditor action.

### 2.1 Governance, risk and policies (common criteria)

| ID | Requirement | Evidence / artefact | Status | Owner |
|---|---|---|---|---|
| GOV-01 | Policy set covering security, access, change, incident, data protection, vendor, continuity and acceptable use | [`docs/policies/`](../policies/README.md) | **Pending approval** — drafts only, no signatures/effective dates | Management |
| GOV-02 | Roles/responsibilities, org chart and security ownership | Interim ownership stated in policies/readiness pack; no named security lead or org chart with job descriptions | **Partial** | Management |
| GOV-03 | Annual risk assessment with treatment and management acceptance | [Threat model](../security/THREAT_MODEL.md), [data map](../security/DATA_MAP.md), internal observations in [pentest tracker](./PENTEST_FINDINGS.md); no signed annual risk assessment | **Partial** | Management + security |
| GOV-04 | Code of conduct, confidentiality acknowledgements, background checks/HR controls | Not evidenced in repository | **Open** | Management |
| GOV-05 | Security/privacy awareness training and completion records | Requirements stated in policy; no training programme or completion records yet | **Open** | Management |
| GOV-06 | Management oversight, meeting cadence and review of security/compliance performance | No minutes or oversight log | **Open** | Management |
| GOV-07 | Communication of security commitments to customers | [Trust Center](../TRUST_CENTER.md), [Security Whitepaper](../SECURITY_WHITEPAPER.md), [SECURITY.md](../../SECURITY.md), `security.txt`; legal docs draft | **Partial** — legal drafts pending counsel | Management |
| GOV-08 | Vendor due diligence, contracts/DPAs and subprocessor publication | [Vendor register](./VENDOR_REGISTER.md), [Vendor Management Policy](../policies/VENDOR_MANAGEMENT_POLICY.md); hosted vendor reviews not completed | **Open** for hosted vendors; **Partial** otherwise | Management + security |
| GOV-09 | Risk/exception register with owners and due dates | This checklist + tracker + pentest observations; no formal signed risk register | **Partial** | Management |
| GOV-10 | Incident response plan, roles and exercises | [Incident Response Policy](../policies/INCIDENT_RESPONSE_POLICY.md), [RUNBOOK](../RUNBOOK.md); no tabletop/on-call rota exercised yet | **Partial** | Security |
| GOV-11 | Business continuity / DR plan and test evidence | [Business Continuity Policy](../policies/BUSINESS_CONTINUITY_POLICY.md), local restore drill results; no production-reference drill | **Partial** | Operations |

### 2.2 Logical access and audit logging (CC6.1)

| ID | Requirement | Evidence / artefact | Status | Owner |
|---|---|---|---|---|
| AC-01 | Unique identities, password hashing, session security, MFA, SSO | `identity/`, `0017_mfa_sessions.sql`, `0018_sso.sql`, tests: `test_auth_api.py`, `test_mfa_sessions.py`, `test_sso.py` | **Ready** (code/tests) | Engineering |
| AC-02 | Central RBAC, API-key scopes, fail-closed route permissions, human-only actions | `identity/permissions.py`, `identity/dependencies.py`, `test_rbac_matrix.py` | **Ready** | Engineering |
| AC-03 | Tenant isolation: forced RLS, runtime role separation, cross-tenant tests | migrations, `scripts/db_roles.sql`, `test_db_integration.py`, `test_rbac_matrix.py` | **Ready** (tested) | Engineering |
| AC-04 | Privileged-action audit logging in tamper-evident stream; audit-of-auditors | `ledger/access.py`, `/v1/audit-log`, `test_audit_log.py`, automated `access_audit` check | **Ready** | Engineering |
| AC-05 | Access-review procedure and tooling | `scripts/access_review.py`, `test_access_review.py`, [Evidence SOP](./EVIDENCE_COLLECTION.md); demo run on synthetic seed flagged 2 medium exceptions | **Ready** (tooling); no production review executed | Security |
| AC-06 | Access review executed and signed for the observation period | No production org/observation period; quarterly cadence not yet operated | **Open** | Management |
| AC-07 | MFA required for privileged roles in production organizations | Feature exists (`PUT /v1/auth/mfa-policy`); org provisioning does not set it automatically; access review flags missing policy | **Partial** | Engineering + management |
| AC-08 | Member role change/removal and user disable workflow | No in-product member lifecycle endpoint; operator-assisted change only | **Open** (I-01) | Engineering |
| AC-09 | Production operator access, secret management, least privilege evidence | Documented requirements in policy/hardening checklist; no production environment or access list to review | **Open** for hosted | Operations |

### 2.3 Monitoring and anomaly detection (CC7.2)

| ID | Requirement | Evidence / artefact | Status | Owner |
|---|---|---|---|---|
| MON-01 | Metrics wired to code paths; Prometheus rules and Grafana dashboard validated | `observability`, metrics modules, `ops/`, `test_observability.py` | **Ready** | Engineering |
| MON-02 | Health/readiness endpoints and production `/metrics` protection | `main.py`, `test_health.py`, settings tests | **Ready** | Engineering |
| MON-03 | Structured logs with secret scrubbing and request IDs | `log.py`, `test_log.py`, `test_hardening.py` | **Ready** | Engineering |
| MON-04 | Automated operational activity evidence in compliance center | `monitoring_metrics` check, `test_compliance_checks.py`, report generation | **Ready** | Engineering |
| MON-05 | Alert routing, on-call rotation and production monitoring history | Alert rules exist; no production deployment, routing or on-call rota | **Open** (GA M5.9) | Operations |
| MON-06 | Incident detection/response records and post-incident reviews | Incident policy/runbook ready; no production incident records | **Open** for audit period | Operations |

### 2.4 Change management (CC8.1)

| ID | Requirement | Evidence / artefact | Status | Owner |
|---|---|---|---|---|
| CHG-01 | Version control, branching/review workflow and traceable commits | Git history; [Change Management Policy](../policies/CHANGE_MANAGEMENT_POLICY.md) (draft); master branch protection enabled 2026-12-31 with the five CI checks required and force-push/deletion blocked | **Partial** — policy/PR-review workflow pending; solo direct-push flow retained | Engineering |
| CHG-02 | Required CI gates: lint, typecheck, tests/coverage, OpenAPI, web build/tests, dependency audit, gitleaks, docs | `.github/workflows/ci.yml`; checks run on `master`; `make check`; branch protection requires all five GitHub check runs as of 2026-12-31 | **Ready** (automated and enforced) | Engineering |
| CHG-03 | Migrations numbered, forward-only, tested from empty DB; grants separate | `db/migrations/`, `db/migrate.py`, `test_migrate.py`, `test_db_integration.py` | **Ready** | Engineering |
| CHG-04 | Governance policy versioning and two-person activation with ledger evidence | `policy/service.py`, `0008_policies.sql`, `test_policy_api.py`, automated `policy_governance` check | **Ready** | Engineering |
| CHG-05 | Rollback/restore and release procedure documented | [RUNBOOK](../RUNBOOK.md), [IMPLEMENTATION_PLAN](../IMPLEMENTATION_PLAN.md), deploy artifacts | **Ready** (docs); production deployment not executed | Engineering |
| CHG-06 | Vulnerability management: dependency scanning, SBOM, security baseline, pentest | `scripts/sbom.py`, `scripts/security_scan.py`, CI audits, `.semgrep.yml`, CodeQL config; external pentest not booked | **Partial** — external test pending | Security |
| CHG-07 | Peer review evidence for material changes and emergency-change procedure | Policy requirement; solo development flow uses local gate; PR review variability | **Partial** | Engineering |

### 2.5 Availability and checkpoint coverage (A1.2)

| ID | Requirement | Evidence / artefact | Status | Owner |
|---|---|---|---|---|
| AVL-01 | Signed Merkle checkpoints, hash chains and offline verification | `ledger/checkpoints.py`, `packages/verifier`, `test_checkpoints.py`, `test_tamper_suite.py` | **Ready** | Engineering |
| AVL-02 | Automated checkpoint coverage observation and reports | `checkpoint_coverage` check, `test_compliance_checks.py`, compliance report | **Ready** | Engineering |
| AVL-03 | Backup/restore scripts and restore drill with chain verification and key-destruction replay | `scripts/backup.sh`, `scripts/restore.sh`, `scripts/restore_drill.py`; executed local drill 2026-12-29: 20 tables parity, 2 streams/277 events verified, RTO 3.2 s, exit 0 | **Partial** — local only; production-reference drill pending | Operations |
| AVL-04 | RTO/RPO configuration, WAL/PITR, offsite encrypted backups for production | Targets in policy/data map and RUNBOOK; no production environment to verify | **Open** for hosted | Operations |
| AVL-05 | Availability monitoring, SLO tracking and on-call | Metrics/alert rules ready; no 30-day SLO history or on-call | **Open** (GA M5.9) | Operations |
| AVL-06 | Incident response and continuity exercises | Policies drafted; restore drill done; no full tabletop/BCP exercise | **Partial** | Operations |

### 2.6 Confidentiality and data handling (C1.2)

| ID | Requirement | Evidence / artefact | Status | Owner |
|---|---|---|---|---|
| CON-01 | Data inventory, flows and classification | [DATA_MAP](../security/DATA_MAP.md), [Data Protection Policy](../policies/DATA_PROTECTION_POLICY.md) (draft) | **Partial** — policy pending approval; data map needs status refresh/retention finalisation | Security |
| CON-02 | Encryption in transit/at rest, per-event keys, key custody guardrails | `crypto/`, `test_crypto.py`, settings production checks, deploy TLS docs; local CE key custody weaker than KMS | **Ready** (design/tests); production KMS deployment pending | Engineering |
| CON-03 | Redaction before storage/projections; encrypted payload reveal audited | `redaction/`, ingest/explain/search/live pipelines, tests incl. PII corpus and injection corpus | **Ready** | Engineering |
| CON-04 | Tenant isolation and least privilege | same as AC-02/AC-03; raw-SQL isolation tests | **Ready** | Engineering |
| CON-05 | Retention, legal hold, DSAR access/erasure, crypto-shredding, restore replay | `data_lifecycle/`, `0013_data_lifecycle.sql`, `test_data_lifecycle.py`, restore drill replay | **Ready** (code/tests); retention windows for logs/metrics/backups pending finalization | Engineering + management |
| CON-06 | Signed manual attestation for C1.2 and control reports | Compliance center attestation/report endpoints, `test_compliance.py`, `scripts/collect_compliance_evidence.py`, `test_compliance_evidence.py` | **Ready** (tooling); actual attestation for a real organization/period pending | Management |
| CON-07 | Vendor/subprocessor inventory, reviews and DPAs | [Vendor register](./VENDOR_REGISTER.md), policy draft; hosted reviews/DPAs pending | **Open** for hosted | Management |
| CON-08 | Privacy policy, DPA, terms and DPIA template reviewed by counsel | Drafts in `docs/legal/` incl. [DPIA_TEMPLATE.md](../legal/DPIA_TEMPLATE.md); no counsel sign-off | **Pending approval** | Counsel + management |
| CON-09 | Secure disposal/data return and backup retention | Procedures described in data policy/RUNBOOK; backup retention approval pending | **Partial** | Operations |
| CON-10 | No real data in tests/seed; no telemetry in console | `test_seed_and_smoke.py`, DATA_MAP §11, frontend no-telemetry statement, CSP | **Ready** | Engineering |

### 2.7 Evidence collection and assurance

| ID | Requirement | Evidence / artefact | Status | Owner |
|---|---|---|---|---|
| EVD-01 | Evidence SOP, integrity verification and register | [Evidence collection SOP](./EVIDENCE_COLLECTION.md), `scripts/collect_compliance_evidence.py`, tests | **Ready** | Security |
| EVD-02 | First full-period `soc2_subset` report for a real organization | No production organization yet; script/tests and a local demo run exist (see section 3) | **Open** | Management |
| EVD-03 | External penetration test and clean high/critical retest | [Pentest findings tracker](./PENTEST_FINDINGS.md); not booked/completed | **Open external** | Management |
| EVD-04 | SOC 2 Type I auditor engagement and report | Not engaged; no report | **Open external** | Management |
| EVD-05 | Management assertion / system description / control matrix approved | This pack is draft input; no signed management assertion | **Open** | Management |

## 3. Internal evidence collected (2026-12-29)

These local runs prove the tooling and procedures work; they are not an audit
or production evidence.

| Evidence | Result |
|---|---|
| `make check` | Green: 753 backend tests passed, 1 live skip, 90.38% branch coverage; lint/format and strict mypy clean; web typecheck, 17 Vitest tests and build green with initial JS 216.25 kB gzip (≤ 250 kB); OpenAPI snapshot current |
| Docs link check | `python3 scripts/check_docs_links.py` — 282 links in 43 files passed (re-run after final edits) |
| Security baseline (`scripts/security_scan.py`) | Exit 0; only informational HSTS/Secure-cookie notices on plain-HTTP localhost |
| SBOM (`scripts/sbom.py`) | CycloneDX generated, 303 components (217 npm, 86 PyPI) |
| Restore drill (`scripts/restore_drill.py`) | Exit 0: 20 tables parity, 2 streams / 277 events chain OK, RTO 3.2 s (backup 0.32 s, restore 2.76 s), key destruction replay skipped (none destroyed) |
| Access review (`scripts/access_review.py`) | Unit/integration tests pass (secret-hash exclusion, exceptions, rendering); synthetic `demo-acme` run flagged 2 medium exceptions (`mfa_policy_not_configured`, `privileged_key_without_expiry`) — expected unconfigured demo, not production evidence |
| Compliance evidence collector | Tests pass including canonical hash verification and a real API report round-trip. Local run 2026-12-29 with a temporary read-scoped key: exit 0, `report_hash_verified: true`, `report_hash` `sha256:798ae04d59f8371056f721476821080930d4db8c1c55d2ea97d2496a5f6709b9`, ledger event `evt_01MB09E5WKEFH8CW2BPX9M3NF1`, summary `met 1 / partial 1 / gap 3` for `soc2_subset` (2026-11-30 → 2026-12-30). Gaps reflect the synthetic demo lacking active policies, checkpoints and a C1.2 attestation; temporary key revoked (204). |
| Pentest | Not booked; internal baseline summary in [pentest tracker](./PENTEST_FINDINGS.md) |

## 4. Management assertion inputs still needed

Before a Type I observation, management must:

1. Agree the system boundary, observation date and selected trust services
   criteria with the auditor (not only the five in-product controls).
2. Approve the [policy set](../policies/README.md), record effective dates and
   communicate them to the workforce; complete training/confidentiality
   acknowledgements.
3. Approve the risk assessment and any residual risk acceptances; track
   remediation actions from the internal observations and external pentest.
4. Complete hosted vendor due diligence/DPAs and publish the subprocessor list
   if a hosted service is launched.
5. Operate the evidence cadence for at least the period required by the
   auditor, including access reviews and control reports/attestations for the
   production organization.
6. Have counsel review the privacy policy, terms, DPA, transfer mechanism and
   DPIA template, and complete a DPIA if any processing is high risk.
7. Book, complete and remediate the external penetration test with independent
   retest of fixed high/critical findings.

## 5. Open gaps and external dependencies

| Gap | Impact | Owner | Status / next step |
|---|---|---|---|
| G-01 External pentest not booked/executed | Acceptance criterion "pentest high/critical = 0 open" cannot be met | Management | External blocker; use [`PENTEST_SCOPE.md`](../security/PENTEST_SCOPE.md) |
| G-02 Fixes + retest after pentest | Blocked by G-01 | Engineering + vendor | Pending |
| G-03 Management sign-off of policies and this checklist | Acceptance criterion "readiness checklist signed" cannot be met | Management | Review drafts, record approvals/signatures/date |
| G-04 Auditor engagement and Type I scope | No independent assurance | Management | Engage auditor; agree criteria |
| G-05 Legal counsel review | Privacy/terms/DPA/DPIA/transfer mechanism remain drafts | Management + counsel | Schedule review |
| G-06 Hosted vendor due diligence/DPAs | Hosted service blocked; optional integrations stay disabled | Management + security | Complete register reviews |
| G-07 In-product member removal/role change | Operational offboarding relies on manual process | Engineering | Add reviewed endpoint/workflow |
| G-08 Production monitoring, alert routing, on-call, SLO history | Operational evidence missing | Operations | GA prerequisite (M5.9) |
| G-09 Production-reference restore drill/RPO measurement | Local drill does not establish production RTO/RPO | Operations | Execute on reference deployment |
| G-10 S3 object store adapter is a stub | Hosted object storage path incomplete | Engineering | Implement/verify before hosted use |
| G-11 Full SOC 2 common criteria coverage | `soc2_subset` is not a full SOC 2 report | Management + auditor | Scope with auditor; add evidence |
| G-12 Training, HR/confidentiality and code-of-conduct evidence | Common criterion gaps | Management | Implement and retain records |
| G-13 Signed annual risk assessment / oversight records | Governance evidence missing | Management | Complete and retain |
| G-14 Log/metric/backup retention finalisation | Policy/data map open items | Management + counsel | Approve retention schedule |

## 6. Sign-off block

**This checklist is NOT signed off.** Internal preparation is complete for the
documents and tooling listed above, but the acceptance criteria require
management approval, external pentest/retest and auditor readiness review.

| Role | Name | Decision | Signature | Date |
|---|---|---|---|---|
| Prepared internally (engineering) | Engineering team (interim) | Internal pack drafted; tooling and docs verified locally 2026-12-29 | — | 2026-12-29 |
| Management / security owner | | **PENDING** — review policies, risk and evidence | | |
| External auditor (if engaged) | | **PENDING** — not engaged | | |

Do not tick M5.6 in `docs/TRACKER.md` until the external pentest/retest and
readiness sign-off are completed and linked here.
