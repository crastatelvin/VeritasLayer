# Acceptable Use and Monitoring Policy

| Field | Value |
|---|---|
| Status | Draft — pending management approval |
| Version | 0.1 (2026-12-29) |
| Owner | Security function (interim: founding engineering team) |
| Approved by | Pending management approval |
| Effective date | Pending approval |
| Review cadence | Annual and after a material change in monitoring |
| Scope | Employees, contractors, vendors and any person accessing VeritasLayer systems or data |

## 1. Purpose

Set expectations for authorized, secure and ethical use of VeritasLayer
systems and make clear what activity is logged and monitored. This supports the
security culture, confidentiality and monitoring controls expected in a SOC 2
readiness programme.

## 2. Authorized use

- Access VeritasLayer systems and data only for assigned job duties or
  authorized customer support, using only the permissions granted.
- Do not attempt to access another tenant's data, bypass authentication or
  authorization, or test production security controls without written
  authorization from management and a defined scope (for example an approved
  penetration test under [`PENTEST_SCOPE.md`](../security/PENTEST_SCOPE.md)).
- Do not use VeritasLayer systems to store or process illegal content, malware,
  or data the organization is not authorized to handle.
- Development, testing and demos use synthetic data only; real customer data
  must never be copied into repositories, tests, screenshots, chat or
  personal devices.

## 3. Credentials and devices

- Use unique credentials and MFA where available; never share passwords,
  session tokens, API keys or MFA codes.
- Store secrets only in an approved secret manager or environment; never commit
  them to Git, paste them into tickets or send them through unencrypted email.
- Use organization-managed, patched devices with screen lock and disk
  encryption. Do not install unapproved remote-access tools on production
  systems.
- Report lost devices, suspected credential exposure or suspicious
  authentication promptly to `security@veritaslayer.dev`.

## 4. Data handling and external services

- Follow the [Data Protection Policy](./DATA_PROTECTION_POLICY.md) for
  classification, handling, retention and external sharing.
- Do not send customer content or internal confidential material to personal AI
  tools, external LLM providers, paste services or personal cloud accounts.
  Use only approved providers under the
  [Vendor Management Policy](./VENDOR_MANAGEMENT_POLICY.md). VeritasLayer's
  default explainer uses no external LLM; optional providers require approval
  and transmit redacted evidence only.
- Do not enable third-party analytics, telemetry or tracking in the product or
  console without privacy/security review.

## 5. Monitoring and audit

- VeritasLayer logs authentication, session, MFA, API-key, membership, export,
  reveal, policy, compliance and data-subject actions in tamper-evident audit
  streams. Application and security logs capture request metadata and errors
  but exclude secrets and payload plaintext by design.
- Logs and ledger evidence may be reviewed to protect the service, investigate
  incidents, satisfy legal/contractual obligations and produce audit evidence.
  This monitoring is performed under least privilege and access to audit data is
  itself logged.
- The product console sends no telemetry to third parties. Hosted-service
  operators are informed of operational monitoring in the
  [Privacy Policy](../legal/PRIVACY_POLICY.md) (draft pending counsel).
- Workforce members should have no expectation of privacy when using
  organizational systems, consistent with applicable law and works-council or
  contractual requirements.
- Retaliation against anyone reporting a security concern in good faith is
  prohibited.

## 6. Prohibited conduct

Examples of prohibited conduct include unauthorized access or scanning,
credential sharing, disabling security controls, storing secrets or customer
data in unapproved locations, using production data for testing, opening
malicious attachments or links, and altering or deleting audit/ledger records
outside approved procedures.

## 7. Reporting and consequences

- Report suspected incidents, phishing, lost credentials or policy violations
  immediately to `security@veritaslayer.dev` (or management for personnel
  matters). Do not attempt to conceal or investigate on your own.
- Violations may result in removal of access, disciplinary action and, where
  appropriate, legal referral. Good-faith reporting of mistakes is encouraged
  and will not be punished as a policy violation.
- Exceptions require written management approval and a documented compensating
  control.

## 8. Review

Review this policy annually and after material changes to systems, vendors or
monitoring practices.

## Approval record

| Name | Title | Decision | Signature | Date |
|---|---|---|---|---|
| | | PENDING management approval | | |
