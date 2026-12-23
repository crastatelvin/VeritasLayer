# Data Processing Addendum

> **DRAFT - not legal advice.** Placeholder text for product/engineering review.
> Counsel must review and complete every `[bracketed]` item before any use.

This Data Processing Addendum ("DPA") forms part of the agreement between
**[Company Legal Name]** ("Processor") and the customer ("Controller") for the
VeritasLayer service. Capitalized terms follow Article 4 GDPR where applicable.

## 1. Roles and scope

- Controller determines purposes; Processor processes Customer Personal Data to
  provide the Service: recording AI decisions, traces, explanations, governance
  workflows, retention, DSAR handling and exports.
- Categories of data subjects: Controller's end users and employees referenced in
  submitted content. Categories of personal data: identifiers, decision
  attributes, and any personal data contained in submitted payloads (redacted by
  default before storage). Processing duration: the subscription term.

## 2. Processor obligations

1. Process only on documented instructions, including transfers under Chapter V.
2. Confidentiality: personnel bound and trained; least privilege.
3. Security measures (Annex II): encryption in transit and at rest with per-event
   keys wrapped by a tenant KMS KEK, forced row-level security, MFA/SSO, audit
   logging, rate limits, backups, vulnerability management and annual testing.
4. Subprocessors: listed at the Trust Center; prior notice of changes with the
   right to object.
5. Assistance with data-subject requests (built-in DSAR workflows), DPIAs and
   prior consultations.
6. Breach notification without undue delay after confirmation, with the details
   required by Art. 33.
7. Deletion or return at termination, subject to statutory retention.

## 3. Controller obligations

Lawful basis, accurate instructions, authority to submit the content, and not
submitting prohibited categories without the required safeguards.

## 4. Audits

Annual third-party certification or an external penetration test summary upon
request, plus written responses to security questionnaires. On-site audits
require [30] days notice, [once] per year, at Controller's cost.

## 5. Cross-border transfers

Controller data is pinned to a region; [SCC module two / UK addendum] applies
where required.

## 6. Liability and precedence

Liability follows the main agreement. This DPA prevails over conflicting terms
for personal data.

## Annexes

- Annex I: parties, processing details, transfers.
- Annex II: technical and organizational measures (Security Whitepaper).
- Annex III: subprocessor list (Trust Center).
