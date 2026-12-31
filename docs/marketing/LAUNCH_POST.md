# Launch post drafts

**Draft — publish only after the final release and M5.9 gates.** Do not post the
GA version while the external pentest, production/SLO and customer gates remain
open. The release-candidate version can be used for technical previews if the
wording is changed to "preview" and no GA claims are made.

## 1. Hacker News / technical blog post

### Title options

- Show HN: VeritasLayer – tamper-evident evidence layer for AI decisions
- We built an open-source audit ledger for AI decisions (offline verifier included)
- If your AI decision log can be edited, it is not evidence

### Body

We are releasing VeritasLayer v2 as an open-source, self-hostable evidence layer
for AI decisions.

Most LLM/agent observability tools are built for debugging: traces, prompts,
tokens, evals and dashboards. Those are useful, but operational logs are not the
same as verifiable evidence. After an incident, customer dispute or audit, teams
need to show that the decision record, policy version, approval and exported
bundle have not been silently altered.

VeritasLayer records decisions, traces, policy evaluations, approvals, incidents
and compliance evidence in hash-chained streams with signed Merkle checkpoints.
Payloads are encrypted, projections are redacted, and exports can be verified
offline with `veritas-verify` — no need to trust the running server.

The default explanation path is deterministic and needs no LLM API key. Optional
LLM adapters are disabled by default and send redacted evidence unless an
administrator explicitly allows more.

What you can try locally in a few minutes:

```bash
git clone https://github.com/crastatelvin/VeritasLayer.git
cd VeritasLayer
make bootstrap
make db && make migrate && make db-roles && make seed
make dev
make demo-tamper
```

`make demo-tamper` builds a signed synthetic bundle, verifies it, edits one event
and shows the verifier reject the tampered record.

The project includes:

- Hash-chained ledger, Merkle proofs, signed checkpoints and offline verifier
- Python and TypeScript SDKs plus OTLP/HTTP ingest
- CEL policies, simulation and two-person activation
- Approvals, incident timelines and compliance reports/attestations
- Retention, legal holds, DSAR and crypto-shredding
- RBAC, MFA/SSO, forced RLS, audit logging and rate limiting
- Docker Compose, Helm and Terraform skeleton
- SOC 2 readiness documentation, threat model, data map and security whitepaper

We are being explicit about what is not done: the hosted service is not launched,
an external penetration test has not been completed, SOC 2/ISO certification is
not claimed, and the v2.0.0 GA tag waits for production deployment, SLO history
and operational readiness. The repository tracks all of this in
`docs/TRACKER.md` and `docs/HANDOFF.md`.

We would value feedback on the evidence format, verifier, policy/approval
workflows and the self-host experience. The code is Apache-2.0.

Links:

- Repository: https://github.com/crastatelvin/VeritasLayer
- Quickstart: [README](../../README.md#quickstart)
- Screenshots: [docs/screenshots](../screenshots/README.md)
- Tamper demo: `make demo-tamper`
- Architecture/security: [Security whitepaper](../SECURITY_WHITEPAPER.md)

## 2. LinkedIn / enterprise summary

We built VeritasLayer to help AI teams turn decision logs into evidence.

AI governance does not stop at model evaluation. Regulated and audit-sensitive
teams also need to answer:

- Was this decision record changed after the fact?
- Which policy version and approver were involved?
- Can an auditor verify the export without database access?
- Are retention, legal hold and erasure controls documented and testable?

VeritasLayer is an open-source evidence layer for AI decisions. It combines a
hash-chained ledger, signed checkpoints, offline verification, policy-as-code,
approvals, incident records, compliance evidence, retention/DSAR workflows and
tenant isolation.

It is designed to complement observability and evaluation platforms rather than
replace them. Use your existing tools for debugging and model quality; use
VeritasLayer for tamper-evident audit and governance records.

The Community Edition is self-hostable and works locally without Docker, brokers
or LLM API keys. We are not claiming SOC 2 certification or a completed external
pentest; those gates and the current readiness evidence are published in the
repository.

Technical overview: [Security whitepaper](../SECURITY_WHITEPAPER.md)
Product screenshots: [Screenshot gallery](../screenshots/README.md)
Readiness pack: [SOC 2 readiness](../compliance/README.md)

## 3. Short post / thread

1/ We open-sourced VeritasLayer: a tamper-evident evidence layer for AI decisions.

2/ Observability logs help debug the model. Evidence must answer whether the
record, policy, approval and export can be trusted after the fact.

3/ VeritasLayer hash-chains events, signs Merkle checkpoints and lets anyone
verify an export offline with `veritas-verify`.

4/ It also includes CEL policies, approvals, incidents, compliance reports,
retention/DSAR, RBAC/MFA/SSO and forced RLS.

5/ The default demo needs no LLM key. Run `make demo-tamper` to edit a synthetic
audit record and watch the verifier catch it.

6/ We are explicit about open gates: no hosted GA, no SOC 2 report, no completed
external pentest yet. The tracker and readiness docs show the real state.

7/ Repo: https://github.com/crastatelvin/VeritasLayer
Screenshots: [gallery](../screenshots/README.md)

## 4. Launch-day checklist

- [ ] Final `v2.0.0` tag and GitHub release published by M5.9
- [ ] Changelog finalized from `[Unreleased]`
- [ ] Screenshots regenerated from the release commit
- [ ] All docs links and CI green on the tagged commit
- [ ] External pentest high/critical findings closed and retested
- [ ] Legal/counsel review complete for public claims
- [ ] Status page points to a real hosted environment, or remains self-host-only
- [ ] Demo command tested from a clean clone
- [ ] No customer names, logos, metrics or testimonials without written approval