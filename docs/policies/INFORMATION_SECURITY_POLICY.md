# Information Security Policy

| Field | Value |
|---|---|
| Status | Draft — pending management approval |
| Version | 0.1 (2026-12-29) |
| Owner | Security function (interim: founding engineering team) |
| Approved by | Pending management approval |
| Effective date | Pending approval |
| Review cadence | Annual and after material change or incident |
| Scope | VeritasLayer workforce, contractors, systems, data and subprocessors |

## 1. Purpose

Define how VeritasLayer protects the confidentiality, integrity and availability
of its service, customer data and supporting systems, and establishes the
governance needed for a SOC 2 Type I readiness review. The policy supports the
security, availability and confidentiality commitments described in the
[Security Whitepaper](../SECURITY_WHITEPAPER.md) and
[Trust Center](../TRUST_CENTER.md).

## 2. Principles

1. **Evidence over assertion.** Security claims must be backed by code, tests,
   ledger records, reports or executed drills, and limits must be stated
   explicitly.
2. **Least privilege and separation of duties.** Access is scoped to a role and
   project; human-only actions are never available to API keys; policy
   activation requires a second person.
3. **Secure by default.** Production rejects weak configuration (missing
   secrets, wildcard CORS, insecure cookies, unauthenticated metrics, local
   keys without explicit opt-in). The zero-key, local-development path requires
   no external services.
4. **Tenant isolation.** Forced row-level security, runtime role separation and
   an application permission registry prevent cross-tenant access.
5. **Traceability.** Privileged actions are written to tamper-evident ledger
   streams and remain available through the audit log.

## 3. Governance and responsibilities

| Role | Responsibility |
|---|---|
| Management | Approves policies, accepts residual risk, resources security work, reviews readiness evidence |
| Security function (interim: founding engineers) | Maintains this policy set, threat model, vendor reviews, access reviews and incident readiness |
| Engineering | Implements and tests controls, remediates findings, follows change management |
| All workforce and contractors | Follow acceptable use, protect credentials, report incidents and complete assigned training |
| Customers | Determine lawful basis and configure retention, policies and controls for their own use of the product |

No dedicated security team exists at drafting time; the interim assignment and
any compensating review are recorded in the
[SOC 2 readiness checklist](../compliance/SOC2_READINESS_CHECKLIST.md).

## 4. Risk management

1. Maintain the [threat model](../security/THREAT_MODEL.md) and
   [data map](../security/DATA_MAP.md); review them at least annually and after
   a material architecture or data-flow change.
2. Perform an annual risk assessment covering assets, threats, likelihood,
   impact, existing controls and treatment (mitigate, transfer, avoid, accept).
3. Track treatment actions with an owner and due date in the readiness
   checklist or tracker. Residual risk acceptance is management-signed.
4. Security findings from scans, tests, incidents and the external penetration
   test are triaged by severity; high and critical findings block GA until fixed
   and retested (see [pentest findings tracker](../compliance/PENTEST_FINDINGS.md)).

## 5. Asset and data management

- Maintain an inventory of systems, data categories and vendors in the
  [data map](../security/DATA_MAP.md) and
  [vendor register](../compliance/VENDOR_REGISTER.md).
- Classify and handle data under the
  [Data Protection Policy](./DATA_PROTECTION_POLICY.md). Customer payloads are
  encrypted at rest with per-event keys; projections hold redacted text only.
- No real customer data or secrets in source control, tests, fixtures, examples
  or seed data. Local demo data is synthetic.
- Access to production credentials and secrets is restricted, stored outside
  the repository in a secret manager, and rotated on exposure or role change.

## 6. Control domains

| Domain | Requirement | Policy |
|---|---|---|
| Access control | Unique identities, MFA for privileged roles where configured, least privilege, quarterly access review | [Access Control](./ACCESS_CONTROL_POLICY.md) |
| Change management | Reviewed, tested, CI-gated changes; forward-only migrations; rollback plan | [Change Management](./CHANGE_MANAGEMENT_POLICY.md) |
| Incident response | Detect, triage, contain, notify, recover and review incidents | [Incident Response](./INCIDENT_RESPONSE_POLICY.md) |
| Data protection | Classify, minimize, encrypt, retain, hold, erase and respond to data-subject requests | [Data Protection](./DATA_PROTECTION_POLICY.md) |
| Vendor management | Risk-tier and review third parties before use and annually | [Vendor Management](./VENDOR_MANAGEMENT_POLICY.md) |
| Availability | Back up, drill restoration, monitor and meet availability targets | [Business Continuity](./BUSINESS_CONTINUITY_POLICY.md) |
| Acceptable use and monitoring | Authorized use, credential hygiene, workforce monitoring notice | [Acceptable Use and Monitoring](./ACCEPTABLE_USE_POLICY.md) |

## 7. Awareness and training

- Workforce and contractors complete security and privacy awareness training
  on joining and at least annually.
- Engineers receive secure-coding, secrets-handling and incident-reporting
  guidance and must follow the repository rules in
  [`AGENTS.md`](../../AGENTS.md) and [`docs/CONVENTIONS.md`](../CONVENTIONS.md).
- Training completion records are retained by management. At drafting time a
  formal training programme is not yet evidenced; this is a readiness gap.

## 8. Monitoring, testing and assurance

- CI runs lint, strict typing, tests with coverage, OpenAPI snapshot checks,
  web build/tests, secret scanning, dependency audits and docs link checks.
- Automated security baselines (`scripts/security_scan.py`), SBOM generation
  (`scripts/sbom.py`), restore drills (`scripts/restore_drill.py`) and access
  reviews (`scripts/access_review.py`) provide repeatable evidence.
- Independent testing is required at least annually and before major launches.
  An external penetration test has **not** been booked or completed; booking is
  tracked in [`docs/TRACKER.md`](../TRACKER.md) and
  [pentest scope](../security/PENTEST_SCOPE.md).
- The compliance center records control evidence and signed human attestations;
  it reports observed evidence, never a legal compliance determination.

## 9. Exceptions, violations and review

- Exceptions require a written request, risk assessment, compensating controls
  where applicable, management approval and an expiry date.
- Policy violations are handled through the incident process; suspected
  security incidents are reported immediately to `security@veritaslayer.dev`.
- This policy is reviewed annually and after material change or incident.
  Changes require management approval and a new version record.

## Approval record

| Name | Title | Decision | Signature | Date |
|---|---|---|---|---|
| | | PENDING management approval | | |
