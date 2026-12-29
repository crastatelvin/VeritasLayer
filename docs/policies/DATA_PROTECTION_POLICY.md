# Data Protection Policy

| Field | Value |
|---|---|
| Status | Draft — pending management approval |
| Version | 0.1 (2026-12-29) |
| Owner | Security/privacy function (interim: founding engineering team) |
| Approved by | Pending management approval |
| Effective date | Pending approval |
| Review cadence | Annual and after a material data-flow or retention change |
| Scope | Customer content, account data, audit data, logs, backups and derived data |

## 1. Purpose

Define how VeritasLayer classifies, protects, retains, discloses and erases
data, and how it supports customer obligations under privacy law. This policy is
an operating document; the customer-facing
[Privacy Policy](../legal/PRIVACY_POLICY.md),
[DPA](../legal/DPA.md) and [Terms](../legal/TERMS_OF_SERVICE.md) are separate
drafts pending counsel review.

## 2. Roles and scope

- For customer-submitted content, VeritasLayer is generally a **processor**;
  the customer is the controller and determines purposes and lawful basis.
- For account, billing, support, website and workforce data, VeritasLayer acts
  as a **controller**.
- The data inventory, flows, storage map and subprocessors are maintained in
  the [data map](../security/DATA_MAP.md) and
  [vendor register](../compliance/VENDOR_REGISTER.md).
- Each organization is pinned to a region (`orgs.region`, currently `us` or
  `eu`) for data residency planning; cloud deployment and transfer mechanisms
  require counsel-approved DPA/SCC terms before GA.

## 3. Data classification and handling

| Class | Examples | Handling requirements |
|---|---|---|
| Public | Published documentation, open-source code, trust center | No special handling; accurate and approved for release |
| Internal | Source code before release, design docs, internal metrics | Restricted repository access; no secrets in code |
| Confidential | Customer content (traces, decisions, payloads), account data, audit/access data, exports, support data | Need-to-know access, tenant isolation, encryption at rest and in transit, redacted projections, no transmission to unapproved vendors |
| Restricted | Passwords, MFA secrets, API keys, session tokens, SSO client secrets, encryption keys, production credentials | Secret manager or encrypted storage only, never logged or committed, least privilege, rotation and audited access |

- No real customer data or PII is used in tests, fixtures, seed data, examples
  or documentation. Local seed data is synthetic.
- The console sends no analytics or telemetry. Optional OTel/Sentry integrations
  are off by default and must be reviewed as vendors before enabling.

## 4. Confidentiality and encryption controls

- **In transit:** TLS terminated at the reverse proxy/ingress; HSTS, secure
  cookies and explicit CORS allowed origins in production.
- **At rest:** Customer payloads use AES-256-GCM with per-event data keys; the
  event key is wrapped by a tenant DEK, and the tenant DEK is wrapped by a
  tenant KEK held in KMS/Vault. Production local keys require explicit opt-in
  and are a known weaker custody option.
- **Database:** forced row-level security and a runtime role without
  `BYPASSRLS`; migrations and grants are managed separately.
- **Redaction:** structured default-on redaction before encryption; projections,
  search, audit output and live streams carry redacted text only. Revealing
  payloads requires `payload:reveal` authority and is logged.
- **Secrets:** session secret, API-key pepper, database credentials, provider
  keys and signing keys are supplied from environment/secret manager and never
  committed. CI runs gitleaks over full history.
- **Backups and object storage:** backups are encrypted, access restricted and
  restored only through the documented procedure; production object storage
  uses versioning and Object Lock where available.

## 5. Retention and deletion

- **Customer events:** retention is resolved at ingest from project/agent/
  data-class policy; plan defaults are Free 30 days, Business 365 days and
  Enterprise per contract, with a 180-day floor for high-risk EU AI Act
  configurations where enabled.
- **Legal holds:** active holds override expiry and erasure. The hold check
  runs in the same transaction as key destruction and a concurrent hold wins.
- **Expiry and erasure:** the retention job or approved DSAR destroys the
  wrapped per-event key (crypto-shredding), appends a tombstone event so stream
  chains remain verifiable, and removes ciphertext under object-store lifecycle
  rules. Event hashes and tombstones may remain as evidence.
- **Account and audit data:** account data is retained for the life of the
  account plus a documented wind-down period; ledger/audit and governance
  records follow contractual and statutory retention. Operational log, metric
  and backup retention windows are targeted at 30 days, 30 days and 35 days
  respectively pending management/counsel approval; proposed privacy-policy
  values for audit (12 months) and usage (24 months) also remain to be
  finalized. These open values are tracked in the readiness checklist.
- **Backups:** expired or erased keys remain destroyed after a restore because
  the restore procedure replays the append-only key-destruction audit before
  serving traffic.

## 6. Data-subject requests (DSARs)

- The in-product DSAR workflow records `received → verifying → approved →
  executing → completed/partially_completed` (or `rejected`), with a target
  response within 30 days and two-person approval where four-eyes is enabled.
- Access requests locate events by HMAC subject reference and produce an
  encrypted/downloadable access bundle; erasure destroys matching event keys
  and records `data.erased` tombstones with legal basis and approvers.
- Requests that cannot be completed because of legal holds are reported as
  `partially_completed` with held items listed.
- Customer data-subject requests are handled by the customer through the
  product or by VeritasLayer support under the DPA; VeritasLayer's own
  data-subject requests go to `privacy@veritaslayer.dev`.

## 7. Vendors, transfers and disclosure

- Vendors that process confidential data require security/privacy review, a
  DPA and, where applicable, transfer safeguards before production use.
- VeritasLayer does not sell customer data, use it to train foundation models,
  or share it with advertisers. LLM explanation providers are optional and
  disabled by default; when enabled, redacted evidence packs are sent and the
  provider is recorded on the explanation artifact.
- Disclosures to authorities occur only when legally required, with counsel
  review and, where lawful, notice to the customer.

## 8. Privacy by design and DPIAs

- New features, vendors, data categories or processing changes require a
  privacy and security review before release; high-risk processing requires a
  DPIA using the [DPIA template](../legal/DPIA_TEMPLATE.md).
- Product controls supporting DPIAs include minimization/redaction, retention
  limits, legal holds, DSAR tooling, audit logging, human oversight and
  configurable LLM use.

## 9. Breach and policy review

- Suspected breaches follow the [Incident Response Policy](./INCIDENT_RESPONSE_POLICY.md).
- Review this policy annually and after material changes to data flows,
  retention, vendors or law. Exceptions require management approval and a
  documented compensating control.

## Approval record

| Name | Title | Decision | Signature | Date |
|---|---|---|---|---|
| | | PENDING management approval | | |
