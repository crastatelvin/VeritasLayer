# Incident Response Policy

| Field | Value |
|---|---|
| Status | Draft — pending management approval |
| Version | 0.1 (2026-12-29) |
| Owner | Security function (interim: founding engineering team) |
| Approved by | Pending management approval |
| Effective date | Pending approval |
| Review cadence | Annual and after every significant incident |
| Scope | Security, privacy, integrity and availability incidents affecting VeritasLayer |

## 1. Purpose

Define how VeritasLayer detects, triages, contains, eradicates, recovers from
and learns from security and availability incidents, and how it meets
notification obligations to customers, regulators and data subjects.

## 2. Definitions and severity

A security incident is any actual or suspected loss of confidentiality,
integrity or availability of systems or data, unauthorized access, ledger or
evidence integrity failure, key compromise, or policy violation with material
impact. Severity is assigned during triage and may be raised or lowered as facts
develop:

| Severity | Examples | Target first response | Escalation |
|---|---|---|---|
| SEV1 Critical | Cross-tenant data exposure, ledger forgery or chain failure across tenants, active key compromise, ransomware, prolonged full outage | Immediate; incident lead assigned | Management, security, affected customers/counsel as required |
| SEV2 High | Single-tenant data exposure, privilege escalation, authentication bypass, destructive data loss, significant partial outage | Within 1 hour | Management and security |
| SEV3 Medium | Limited unauthorized access, misconfiguration without confirmed data exposure, degraded availability | Within 1 business day | Security owner |
| SEV4 Low | Policy violation, minor misconfiguration, low-impact operational defect | Within 2 business days | Assigned owner |

## 3. Roles

- **Reporter:** any person who observes or suspects an incident reports it
  immediately to `security@veritaslayer.dev` and does not investigate or alter
  evidence independently.
- **Incident lead:** coordinates triage, actions, communications and the
  timeline; for SEV1/SEV2 assigned by management or the security owner.
- **Security owner (interim: founding engineering team):** owns technical
  investigation, containment, evidence preservation and remediation.
- **Management:** approves customer/regulatory notifications, external
  communication, emergency changes and residual risk acceptance.
- **Privacy/legal contact:** assesses data-protection and contractual
  notification duties with counsel (`privacy@veritaslayer.dev`,
  `legal@veritaslayer.dev`).

## 4. Response phases

1. **Detect and report.** Use monitoring alerts, integrity/verification
   failures (`vl_verification_failures_total`), audit logs, rate-limit activity,
   dependency and secret scans, customer reports and staff observations.
2. **Triage.** Record the reporter, time, affected systems, severity,
   suspected cause, data categories and customer impact. Open an incident
   timeline. Preserve logs and evidence before changes.
3. **Contain.** Limit spread and impact: revoke sessions/API keys, rotate
   secrets or keys, disable affected credentials, isolate hosts, stop writes or
   degrade safely. Keep the evidence trail in the ledger and access stream
   intact.
4. **Eradicate and recover.** Remove root cause, patch, restore from verified
   backups if required (replaying key-destruction audit records before serving
   traffic), validate ledger chains and verification, and confirm monitoring
   before closing containment.
5. **Notify.** Notify affected customers without undue delay after confirming
   a breach and assessing impact; coordinate any regulator notification with
   counsel. For personal-data breaches, GDPR requires controllers to notify a
   supervisory authority within 72 hours where applicable and processors to
   notify controllers without undue delay. For product-governed AI incidents,
   the incident register computes EU AI Act Art. 73 deadline clocks (15/10/2
   days depending on the event); legal applicability is determined by the
   customer and counsel, not by the software.
6. **Close.** Record final status, impact, actions, evidence references and
   follow-up tasks in the incident record or tracker.

## 5. Evidence preservation and logging

- Do not delete logs, ledger rows, object-store objects or backups that may be
  relevant. Export audit records and affected evidence under access control.
- The ledger, checkpoints and offline verifier preserve proof of recorded
  events; access and governance streams record administrative actions related
  to the incident.
- Store incident records and communications in a restricted location, not in
  the public repository. Keep regulatory and customer notification records for
  at least the period required by the [Data Protection Policy](./DATA_PROTECTION_POLICY.md).

## 6. Post-incident review

- Hold a blameless review for SEV1/SEV2 (and for other incidents when useful)
  within five business days of resolution.
- Document timeline, root cause, detection gaps, impact, what went well, and
  corrective actions with owners and due dates.
- Add or update regression tests, alerts, runbook steps, threat-model entries
  or policies as needed. Track corrective actions to completion.
- Update risk records and, where relevant, the vendor register or readiness
  checklist.

## 7. Testing and readiness

- Exercise incident procedures at least annually through a tabletop or
  simulated incident, plus restore drills under the
  [Business Continuity Policy](./BUSINESS_CONTINUITY_POLICY.md).
- Maintain an up-to-date contact/escalation list outside the public repository.
- Note current gap: no external incident-response retainer or 24/7 on-call rota
  is evidenced at drafting time; establishing the GA on-call rota is tracked
  in [`docs/TRACKER.md`](../TRACKER.md).

## 8. Policy review

Review this policy annually and after every SEV1/SEV2 incident or material
change in architecture, vendors or legal obligations.

## Approval record

| Name | Title | Decision | Signature | Date |
|---|---|---|---|---|
| | | PENDING management approval | | |
