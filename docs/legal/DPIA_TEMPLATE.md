# Data Protection Impact Assessment (DPIA) template

> **DRAFT TEMPLATE — not legal advice, not a completed DPIA.** Based on the
> structure of GDPR Article 35 and common supervisory-authority guidance.
> Counsel, the controller's DPO/privacy lead and security must adapt this
> template to the specific processing activity, confirm whether a DPIA is
> required and complete every `[bracketed]` item. Do not treat this file as
> evidence that a DPIA has been performed.

**Template version:** 0.1 (2026-12-29)
**Applies to:** a new or changed processing activity (for example onboarding a
new vendor/LLM provider, a new dataset in the ledger, a new region, an
export/report format, or a customer deployment that processes high-risk AI
decisions). VeritasLayer may act as processor for Customer Content and
controller for its own account/website/workforce data; confirm the role for
the activity before starting.

## 0. How to use this template

1. **Screen first.** Use Section 1 to decide whether a DPIA is required or
   whether a documented screening decision is enough.
2. **Describe the processing** in Section 2 with concrete data categories,
   flows, systems, vendors, retention and transfers. Link to the
   [data map](../security/DATA_MAP.md) rather than duplicating the entire
   inventory; record any differences.
3. **Assess necessity and proportionality** in Section 3. Consult the DPO,
   security, engineering and any customer/controller stakeholders.
4. **Analyse risks** in Section 4 using the risk register, then map controls
   and residual risk in Section 5. Where residual risk remains high, consult
   the supervisory authority as required and record the decision in Section 6.
5. **Sign, version and review.** Record owners, dates and review triggers.
   Keep the completed DPIA with the compliance/legal records for the required
   retention period. A DPIA is a living document; update it when the activity,
   vendors, data or risks change.

## 1. Screening and scope

| Question | Answer / notes |
|---|---|
| Processing activity / feature / project name | |
| Business owner and technical owner | |
| Date of assessment | |
| Version and status (draft / approved / superseded) | |
| Controller / processor role and entity | |
| Which customers/tenants are affected? | |
| Is the processing likely to result in a high risk to the rights and freedoms of natural persons? | Yes / No / TBD — rationale below |
| Does it involve systematic and extensive evaluation of personal aspects based on automated processing (including profiling) or automated decision-making? | |
| Does it involve large-scale processing of special-category data or data relating to criminal convictions/offences? | |
| Does it involve systematic monitoring of publicly accessible areas or of individuals at scale? | |
| Does it use innovative technology, biometrics, AI/LLMs or new data matching/combining? | |
| Does it process data of vulnerable persons (children, employees, patients, etc.)? | |
| Does it transfer data outside the EEA/UK or rely on a new subprocessor? | |
| Does it prevent data subjects from exercising a right or use data in a way they do not expect? | |
| **Screening conclusion** (DPIAs may be required by controller list, Art. 35(3), or cumulative risk): | DPIA required / not required (reason) / refer to controller/counsel |
| Who must be consulted? (DPO, legal, security, customer, works council) | |

**Note for VeritasLayer product teams:** a customer using the platform for
high-risk AI systems may need its own DPIA or fundamental-rights impact
assessment. Provide accurate product documentation (data map, security
whitepaper, control narratives, retention/DSAR capabilities) and flag gaps
rather than asserting that the customer's DPIA is satisfied.

## 2. Description of the processing

### 2.1 Purpose and legal basis

| Item | Details |
|---|---|
| Specific purpose(s) of processing | |
| Lawful basis (controller) / documented instructions (processor) | |
| Legitimate-interest assessment if relied on (LIA summary/reference) | |
| Contract/consent/safeguard references | |
| What happens if the processing is not performed? | |

### 2.2 Data subjects, data and volume

| Data subject group | Categories of personal data | Sensitive/special category? | Estimated volume / frequency | Source of data | Mandatory or optional? |
|---|---|---|---|---|---|
| | | | | | |

### 2.3 Data flow, systems and recipients

List each system, storage location, vendor/subprocessor, region and whether
data is encrypted/redacted. Attach a flow diagram if helpful.

| Step/system | Data categories | Storage/region | Recipient/subprocessor | Encryption/redaction | Retention |
|---|---|---|---|---|---|
| | | | | | |

Check specifically for VeritasLayer features and vendors:

- [ ] Ledger/projection payloads: raw payloads encrypted per event; redacted
      projections/search/live frames — verify which fields are stored where.
- [ ] Subject references: HMAC hashes only; check re-identification risk.
- [ ] Explanations: template or external LLM provider; if external, confirm
      redacted evidence pack, no tools, no-training/zero-retention terms,
      provider region and `allow_unredacted_to_llm` remains off.
- [ ] Exports/audit packets/DSAR bundles containing personal data.
- [ ] SSO/identity provider, transactional email provider, monitoring/Sentry,
      billing (if enabled).
- [ ] Backups and disaster-recovery copies (including retention and restore
      replay of key destruction).
- [ ] Cross-border transfers and region pinning (`orgs.region`).

### 2.4 Retention and deletion

| Data category | Retention rule / default | Legal hold or statutory obligation | Deletion mechanism and evidence |
|---|---|---|---|
| | | | |

Confirm how retention works in the product (plan/project/agent rules, 180-day
high-risk floor where enabled), that legal holds win over expiry, and that
erasure uses crypto-shredding with tombstones and restore replay. Record any
unresolved retention windows (logs, metrics, backups, audit) as open items.

## 3. Necessity and proportionality

| Test | Assessment | Evidence / outcome |
|---|---|---|
| Is the processing necessary for the stated purpose? Could a less intrusive alternative achieve it? | | |
| Data minimisation: are only necessary fields collected? Can fields be redacted, hashed or not collected? | | |
| Accuracy: how are errors/corrections handled? Does the ledger preserve historical attestations appropriately? | | |
| Storage limitation: is retention justified and enforced? | | |
| Transparency: are notices/privacy policy/DPA updated and understandable? | | |
| Rights: how are access, rectification, erasure, restriction, portability and objection supported (including DSAR workflow)? | | |
| Fairness and human oversight: for AI decisions, is there human review, explanation and an appeal/challenge route? | | |
| Security: are controls appropriate to the risk (encryption, RLS, RBAC, logging, vendor review)? | | |
| Accountability: are records, DPIAs, legitimate-interest assessments and processor contracts in place? | | |

## 4. Risks to the rights and freedoms of data subjects

Identify risks to individuals (not just to the company), considering
likelihood and severity. Use the product threat model and data map as inputs.

| Risk ID | Risk description (cause → event → impact on individuals) | Affected groups | Likelihood (L/M/H) | Severity (L/M/H) | Overall risk | Existing controls / evidence | Residual risk | Further measures / owner / due date |
|---|---|---|---|---|---|---|---|---|
| R-01 | Unauthorized access to customer payloads or cross-tenant exposure | | | | | | | |
| R-02 | Unlawful or excessive retention of personal data | | | | | | | |
| R-03 | Erasure ineffective because data persists in backups, logs or objects | | | | | | | |
| R-04 | Re-identification from subject hashes, metadata or correlation | | | | | | | |
| R-05 | Inaccurate or biased AI decisions without meaningful explanation/human oversight | | | | | | | |
| R-06 | Personal data sent to an LLM or other vendor without adequate safeguards/transfer mechanism | | | | | | | |
| R-07 | Data-subject rights cannot be fulfilled within required timelines | | | | | | | |
| R-08 | Excessive or insecure access by workforce/operators or API keys | | | | | | | |
| R-09 | Data loss or corruption affects availability/integrity of evidence | | | | | | | |
| R-10 | Function creep: data reused for a new purpose (analytics, model training, marketing) | | | | | | | |
| R-11 | Vulnerable persons / children's data or special-category data processed without safeguards | | | | | | | |
| R-12 | Other activity-specific risk | | | | | | | |

**Risk rating guidance (adapt with counsel):**

- **Low:** unlikely or minor impact; routine controls; accept/monitor.
- **Medium:** possible significant impact or likely minor impact; targeted
  measures and review required.
- **High:** likely significant/severe impact or uncertainty requiring
  consultation with the DPO/counsel; may require prior consultation with the
  supervisory authority if residual risk remains high.

## 5. Measures, safeguards and residual risk

| Risk ID | Measure / control (technical, organisational, contractual) | Product/policy reference | Owner | Due date | Evidence of implementation | Residual risk after measures |
|---|---|---|---|---|---|---|
| | | | | | | |

Useful references when assessing product controls (verify current status, do
not rely on drafts as approved):

- [Data map](../security/DATA_MAP.md), [threat model](../security/THREAT_MODEL.md)
- [Security whitepaper](../SECURITY_WHITEPAPER.md),
  [Trust Center](../TRUST_CENTER.md), [control narratives](../compliance/CONTROL_NARRATIVES.md)
- [Data Protection Policy](../policies/DATA_PROTECTION_POLICY.md),
  [Vendor register](../compliance/VENDOR_REGISTER.md),
  [DPA draft](./DPA.md), [Privacy Policy draft](./PRIVACY_POLICY.md)
- [Evidence collection SOP](../compliance/EVIDENCE_COLLECTION.md) for control
  reports/attestations and access reviews

## 6. Consultation, decision and sign-off

### 6.1 Consultation record

| Consultee | Role | Date | Feedback / conditions | Addressed? |
|---|---|---|---|---|
| DPO / privacy lead (if applicable) | | | | |
| Security owner | | | | |
| Legal counsel | | | | |
| Engineering/product owner | | | | |
| Customer/controller or other stakeholder (if relevant) | | | | |

### 6.2 Decision

- [ ] Processing may proceed with the measures in Section 5.
- [ ] Processing may proceed subject to conditions (list):
- [ ] Processing must not proceed until further measures are implemented.
- [ ] Prior consultation with the supervisory authority is required / has been
      initiated (record authority, date and outcome).
- [ ] Referred to the controller/customer (VeritasLayer acting as processor).

**Residual risk summary and rationale:**

### 6.3 Sign-off

| Role | Name | Decision | Signature | Date |
|---|---|---|---|---|
| Business/product owner | | | | |
| DPO / privacy lead (if applicable) | | | | |
| Security owner | | | | |
| Management / controller representative | | | | |

## 7. Review and maintenance

| Field | Value |
|---|---|
| Review date / frequency | |
| Trigger events for out-of-cycle review (new vendor, new dataset, region change, incident, legal change, model/provider change) | |
| Related records (LIAs, DPAs, SCCs, risk assessments, incidents, tickets) | |
| Storage location of this completed DPIA | |

## Appendix A — Quick screening checklist

Tick any that apply; multiple ticks usually indicate a DPIA is required or
needs formal justification:

- [ ] Systematic and extensive automated evaluation/profiling with significant
      effects, or automated decision-making.
- [ ] Large-scale special-category or criminal-offence data.
- [ ] Systematic monitoring of public areas or individuals at scale.
- [ ] Innovative technology, AI/LLM processing of personal data, biometrics or
      data matching that may affect individuals significantly.
- [ ] Vulnerable data subjects (children, employees in unequal power balance,
      patients, asylum seekers, etc.).
- [ ] Data transferred outside the EEA/UK or to a new subprocessor without an
      assessed transfer mechanism.
- [ ] Processing that may prevent data subjects from exercising a right or
      accessing a service.
- [ ] Processing using data in unexpected ways or combining datasets beyond
      the original expectation.

If any box is ticked, complete the full template, consult the DPO/counsel and
record the decision. If none apply, record a brief screening rationale and
retain it; a DPIA may still be required by law, contract or a supervisory
authority list.
