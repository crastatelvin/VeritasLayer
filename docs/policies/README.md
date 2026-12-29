# Security, privacy and operational policies (draft set)

> **Status: Draft — pending management approval.** These documents describe the
> control environment VeritasLayer is preparing for its SOC 2 Type I readiness
> review. They are not effective until management completes the approval record
> at the end of each policy. They are not legal advice; counsel review is
> pending. See the [SOC 2 readiness checklist](../compliance/SOC2_READINESS_CHECKLIST.md)
> for open items.

## Policy set

| Policy | Purpose | Key SOC 2 areas | Status |
|---|---|---|---|
| [Information Security Policy](./INFORMATION_SECURITY_POLICY.md) | Governance, risk management, asset protection, control ownership and review | CC1, CC2, CC3, CC4, CC5, CC9 | Draft — pending management approval |
| [Access Control Policy](./ACCESS_CONTROL_POLICY.md) | Identity lifecycle, least privilege, MFA/SSO, sessions, API keys and access reviews | CC6.1, CC6.2, CC6.3 | Draft — pending management approval |
| [Change Management Policy](./CHANGE_MANAGEMENT_POLICY.md) | Secure development, review, CI gates, migrations, policy activation and release rollback | CC8.1 | Draft — pending management approval |
| [Incident Response Policy](./INCIDENT_RESPONSE_POLICY.md) | Detection, triage, containment, notification, evidence preservation and post-incident review | CC7.3, CC7.4, CC7.5 | Draft — pending management approval |
| [Data Protection Policy](./DATA_PROTECTION_POLICY.md) | Classification, confidentiality, encryption, retention, legal hold, DSAR and crypto-shredding | C1.1, C1.2, P4, P5, P6 | Draft — pending management approval |
| [Vendor Management Policy](./VENDOR_MANAGEMENT_POLICY.md) | Third-party risk tiering, due diligence, contracts, subprocessor register and review | CC9.2 | Draft — pending management approval |
| [Business Continuity Policy](./BUSINESS_CONTINUITY_POLICY.md) | Backup, restore drills, availability targets, key custody and disaster recovery | A1.1, A1.2, A1.3 | Draft — pending management approval |
| [Acceptable Use and Monitoring Policy](./ACCEPTABLE_USE_POLICY.md) | Workforce system use, credential handling, monitoring transparency and incident reporting | CC1.1, CC1.4, CC2.2, CC7.2 | Draft — pending management approval |

## Document control

- **Version:** 0.1 (drafted 2026-12-29).
- **Owner:** Security function; interim owner is the founding engineering team
  until a named security lead is appointed.
- **Approval:** each policy ends with an approval record. Every record is
  currently blank and marked pending management approval; no policy has been
  signed or made effective.
- **Review cadence:** at least annually and after a material architecture,
  vendor, legal or security change, or after a significant incident.
- **Exceptions:** requested in writing, risk-assessed, time-bound and approved
  by management. Exceptions are recorded with the readiness evidence and in the
  [SOC 2 readiness checklist](../compliance/SOC2_READINESS_CHECKLIST.md).
- **Supporting evidence:** the in-product compliance center is described in
  [Control narratives](../compliance/CONTROL_NARRATIVES.md); evidence handling is
  in [Evidence collection](../compliance/EVIDENCE_COLLECTION.md).
- **Legal artefacts:** [Privacy Policy](../legal/PRIVACY_POLICY.md),
  [Terms of Service](../legal/TERMS_OF_SERVICE.md),
  [DPA](../legal/DPA.md) and [DPIA template](../legal/DPIA_TEMPLATE.md) are
  separate drafts pending counsel review.

## Implementation status

These policies describe the required operating model. Where the current
implementation is narrower than a policy requirement, the gap is tracked in
the [SOC 2 readiness checklist](../compliance/SOC2_READINESS_CHECKLIST.md) and
not hidden in policy language. Known examples at drafting time:

- No external penetration test has been booked or completed and no SOC 2 audit
  has been performed.
- There is no in-product member role-change or member-removal endpoint yet;
  offboarding is an operator-assisted, reviewed change and a tracked gap.
- Production monitoring history, alert routing and an on-call rota are GA
  prerequisites (M5.9) and are not yet evidenced.
- The policy set, vendor due diligence and legal documents are unapproved
  drafts pending management and counsel review.
