# Vendor Management Policy

| Field | Value |
|---|---|
| Status | Draft — pending management approval |
| Version | 0.1 (2026-12-29) |
| Owner | Security function (interim: founding engineering team) |
| Approved by | Pending management approval |
| Effective date | Pending approval |
| Review cadence | Annual per vendor and before onboarding a new vendor |
| Scope | Subprocessors, cloud providers, LLM and email providers, observability, billing and development services |

## 1. Purpose

Ensure third parties that access, process, store or support VeritasLayer data
are assessed before use, bound by appropriate contractual and security terms,
recorded in a central register and reviewed periodically.

## 2. Scope and register

The [vendor register](../compliance/VENDOR_REGISTER.md) lists services that are
in use for development, optional runtime integrations (disabled by default) and
planned hosted-service providers. Bundled open-source libraries are tracked
through lockfiles and SBOMs rather than as subprocessors. Community Edition
runs in the customer's own infrastructure and does not require a hosted
VeritasLayer vendor.

## 3. Risk tiering and due diligence

| Tier | Definition | Due diligence before use | Review cadence |
|---|---|---|---|
| 1 — Critical | Processes customer content, holds production keys/credentials, or can affect availability of the hosted service | Full security questionnaire, data-processing terms/DPA, transfer assessment, incident-notification terms, access and encryption review, continuity evidence, management approval | Annual and on material change |
| 2 — Important | Processes account, support, billing or metadata; or optional integration that can receive customer-derived data when enabled | Security/privacy review, contractual terms, data-minimization and retention confirmation, management approval | Annual or at renewal |
| 3 — Low | Development-only tooling with no customer data (e.g. package registries) | License/terms check, supply-chain controls (lockfiles, audits, SBOM) | On adoption or change |

Due diligence considers, as applicable: security programme and certifications
(or stated absence of them), encryption, access controls, vulnerability and
penetration-test evidence, incident notification, subprocessor list, data
residency and transfer mechanism, retention/deletion, breach history,
business-continuity posture, insurance and termination/export support.

## 4. Contracting requirements

- Tier 1 and Tier 2 vendors require written terms covering confidentiality,
  security, privacy/DPA, subprocessors, breach notification, return/deletion of
  data and audit or assurance cooperation. International transfers require a
  counsel-approved mechanism (for example SCCs and UK addendum).
- No production customer data is sent to a vendor whose terms or review are
  not approved. Optional features stay disabled until the review is recorded.
- Subprocessors are published in the [Trust Center](../TRUST_CENTER.md) before
  hosted-service GA. Customers are notified of changes where required by the
  DPA.

## 5. Ongoing monitoring and re-review

- Track vendor status, owner, review date, next review date, contract/DPA
  reference and data categories in the vendor register.
- Monitor security advisories, breach notices, major service changes and
  subprocessor changes; reassess promptly when risk changes.
- Re-review Tier 1 and Tier 2 vendors annually or at contract renewal; re-review
  Tier 3 on adoption or when the dependency's role changes.
- Offboarding requires revoking credentials, confirming data return/deletion
  where applicable, updating the register and recording the end date.

## 6. Exceptions and approval

Any exception to onboarding requirements must be documented with a risk
assessment, compensating controls, an expiry date and management approval. At
drafting time, external vendor due diligence and DPAs for hosted-service
providers are **not yet complete** and are tracked in the
[SOC 2 readiness checklist](../compliance/SOC2_READINESS_CHECKLIST.md).

## 7. Roles and review

- The security owner maintains the register and coordinates reviews.
- Engineering owners confirm technical data flows and data-minimization
  settings.
- Management approves Tier 1/Tier 2 vendors and any exceptions.
- Review this policy annually and after a material vendor or privacy incident.

## Approval record

| Name | Title | Decision | Signature | Date |
|---|---|---|---|---|
| | | PENDING management approval | | |
