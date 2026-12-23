# Privacy Policy

> **DRAFT - not legal advice.** Placeholder text for product/engineering review.
> Counsel must review and complete every `[bracketed]` item before any use.

**Last updated:** draft, 2026-12-23

## 1. Who we are

**[Company Legal Name]**, [address], is the controller for account and website
data, and a processor for Customer Content processed on behalf of customers.

## 2. Data we process

| Category | Examples | Purpose | Retention |
|---|---|---|---|
| Account data | name, email, org name, hashed password, MFA secret (encrypted) | authentication, support | life of account + [30] days |
| Customer Content | traces, spans, decisions, redacted summaries, encrypted payloads | providing the Service | customer retention policy (default 30-365 days), legal holds |
| Subject references | HMAC hashes of data-subject identifiers | DSAR access/erasure | as above; erased on request |
| Audit data | actor ids, actions, resources, request ids | security and audit-of-auditors | [12] months |
| Usage data | event counts, storage bytes, seats | billing and limits | [24] months |
| Logs | request metadata, never payload plaintext or secrets | operations and security | [30] days |

We do not sell personal data. The console sends no telemetry.

## 3. How we use data

To provide and secure the Service, support you, meter usage and meet legal
obligations. [Legal bases for EEA/UK processing - counsel.]

## 4. Sharing

Subprocessors (published in the Trust Center) under DPAs; professional advisers;
authorities when legally required. No advertising or model-training use.

## 5. International transfers

[Data residency - an organization is pinned to one region. SCCs / adequacy
mechanism - counsel.]

## 6. Security

Encryption in transit and at rest, per-event keys wrapped by tenant KMS keys,
crypto-shredding for erasure, forced RLS, MFA/SSO, audit logging. Details in the
Security Whitepaper.

## 7. Your rights

Access, rectification, erasure, restriction, portability, objection and complaint
to a supervisory authority. VeritasLayer provides DSAR workflows for customer
data subjects; contact privacy@veritaslayer.dev for your own account data.

## 8. Children

The Service is not directed at children under 18.

## 9. Changes and contact

Material changes are announced. Contact: privacy@veritaslayer.dev.
