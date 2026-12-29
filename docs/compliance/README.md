# Compliance readiness pack

**Status: internal readiness material — not a certification, audit report or
legal opinion.** VeritasLayer does not hold SOC 2 or any other certification,
has not completed an external penetration test and has not engaged a SOC 2
auditor. This pack prepares the evidence and operating documents needed for a
future SOC 2 Type I readiness review and launch gate.

## What is in this pack

| Document | Purpose | Status (2026-12-29) |
|---|---|---|
| [SOC 2 readiness checklist](./SOC2_READINESS_CHECKLIST.md) | Scope, control-by-control readiness status, gaps and sign-off block | Prepared internally; management sign-off and auditor engagement pending |
| [Control narratives](./CONTROL_NARRATIVES.md) | Design and operating narratives for the five shipped SOC 2 subset controls, mapped to code, tests and evidence | Draft prepared; management/auditor review pending |
| [Evidence collection SOP](./EVIDENCE_COLLECTION.md) | How to generate, verify, store and review compliance evidence, access reviews and attestations | Ready for use; first full-period evidence collection after approval |
| [Vendor register](./VENDOR_REGISTER.md) | Vendor/subprocessor inventory, data exposure and review methodology | Draft; due diligence and contracts for hosted-service vendors pending |
| [Pentest findings tracker](./PENTEST_FINDINGS.md) | Internal baseline results, external engagement status, severity/retest policy and tracker template | External test not booked; no external findings |
| [Policy set](../policies/README.md) | Information security, access, change, incident, data protection, vendor, continuity and acceptable-use policies | Drafts — pending management approval |
| [DPIA template](../legal/DPIA_TEMPLATE.md) | GDPR Art. 35 data protection impact assessment template | Draft template — pending counsel review |
| [Trust Center](../TRUST_CENTER.md) | Published artefacts and explicit non-claims | Updated to link this pack |

## Scope boundary

The in-product compliance center ships a `soc2_subset` framework with five
controls covering logical access and audit logging (`CC6.1`), monitoring
(`CC7.2`), change management for governance policies (`CC8.1`), availability
and checkpoint coverage (`A1.2`) and confidentiality/data handling (`C1.2`).
A full SOC 2 Type I report normally also covers governance, risk assessment,
human resources, vendor management, communication and other common criteria.
Those organisational controls are supported by the
[policy set](../policies/README.md), this readiness pack and future auditor
scoping; they are not claimed as certified or fully evidenced by the product
alone.

The compliance center reports **observed evidence** (`met`, `partial`, `gap`)
and signed manual attestations. It deliberately avoids representing that a
customer or VeritasLayer is legally compliant.

## Scripts

| Script | Purpose | Tests |
|---|---|---|
| [`scripts/collect_compliance_evidence.py`](../../scripts/collect_compliance_evidence.py) | Calls `POST /v1/compliance/reports` with a read-scoped API key, verifies the report's canonical `report_hash` locally and writes a JSON evidence packet | `apps/api/tests/test_compliance_evidence.py` |
| [`scripts/access_review.py`](../../scripts/access_review.py) | Read-only operator access review across members, MFA, API keys, sessions, SSO providers and pending invitations; JSON/Markdown output with exceptions | `apps/api/tests/test_access_review.py` |

Both scripts are development/operations tools and exclude secrets from their
outputs. The evidence SOP explains how to run them without placing keys or
customer data in the repository.

## Quick reference

```bash
# 1. Collect a verified compliance report packet (read-scoped key in env)
uv run python scripts/collect_compliance_evidence.py \
  --base-url http://127.0.0.1:8000 \
  --framework soc2_subset --days 30 \
  --output /tmp/opencode/soc2-evidence.json

# 2. Generate an access review packet with an operator read-only DB connection
uv run python scripts/access_review.py --org demo-acme --format md \
  --output /tmp/opencode/access-review.md

# 3. Existing supporting evidence commands
uv run python scripts/sbom.py --output /tmp/opencode/sbom.cdx.json
uv run python scripts/restore_drill.py
uv run python scripts/security_scan.py --base-url http://127.0.0.1:8000 --json
python3 scripts/check_docs_links.py
```

## External items still open

These are not fabricated in this repository and remain open in
[`docs/TRACKER.md`](../TRACKER.md):

- External penetration test booking, execution, fixes and retest (M4.10/M5.6).
- SOC 2 Type I auditor engagement and management sign-off (M5.6).
- Legal counsel review of privacy policy, terms, DPA, DPIA template and policy
  set (M5.6 and M4.11 follow-up).
- Vendor due diligence/DPAs for hosted-service providers, if a hosted offering
  is launched (M5.2/M5.6).
- Product follow-up for in-product member removal/role change and production
  monitoring/on-call (GA readiness).

## Contacts

Security: `security@veritaslayer.dev` · Privacy: `privacy@veritaslayer.dev` ·
Legal: `legal@veritaslayer.dev`.
