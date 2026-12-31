# VeritasLayer landing page copy

**Draft — M5.8. Do not publish as GA until M5.9/external gates are complete.**
This is page copy for the marketing site or README-style landing page. Relative
links work from `docs/marketing/` in the repository.

## Page metadata

- **Title:** VeritasLayer — Tamper-evident evidence for AI decisions
- **Description:** Record AI decisions, traces, policies, approvals and incidents in a hash-chained, signed ledger. Verify evidence offline. Self-hosted, open source and zero-key for local demo.
- **Primary CTA:** [Get started in the README](../../README.md#quickstart)
- **Secondary CTA:** [Run the tamper demo](../../scripts/demo_tamper.py) · [View screenshots](../screenshots/README.md)

## Hero

### Eyebrow

Open-source AI evidence infrastructure

### Headline

If your AI decision log can be edited, it is not evidence.

### Subhead

VeritasLayer records agent decisions, traces, policy evaluations, approvals and
incidents in a hash-chained ledger with signed checkpoints. Anyone can verify an
export offline — without trusting the VeritasLayer server.

### CTAs

- **Start locally** — `make bootstrap && make db && make migrate && make dev`
- **Watch it detect tampering** — `make demo-tamper`
- **Explore the console** — [screenshots](../screenshots/README.md)

### Trust strip

Apache-2.0 · Self-hosted Community Edition · No LLM API key required ·
PostgreSQL 18 · Offline verifier · Forced row-level security

## Proof bar

| Claim | What it means |
|---|---|
| Tamper-evident by construction | Events are hash-chained; Merkle checkpoints are signed; exports verify offline. |
| Evidence, not vibes | Explanations cite evidence IDs and abstain when evidence is insufficient. |
| Governance workflows included | CEL policies, two-person approvals, incidents, compliance controls, retention and DSAR. |
| Built for self-hosting | Docker Compose, Helm, Terraform skeleton, backup/restore scripts and a zero-Docker dev path. |

## The problem

AI teams are asked to produce records after an incident, audit or customer
dispute. Most observability logs are mutable operational data: useful for
debugging, but weak as evidence. They do not answer:

- Was this decision record changed after the fact?
- Which policy version and approver applied?
- Can an external auditor verify the export without database access?
- Were retention, legal hold and erasure handled consistently?

VeritasLayer separates **operational observability** from **verifiable
evidence**. Keep your existing traces and metrics; add an evidence layer that
can be checked independently.

## How it works

1. **Capture.** Python and TypeScript SDKs, the HTTP API or OTLP/HTTP ingest send decisions, traces and spans. Redaction runs in the SDK and again on the server.
2. **Seal.** The API stores encrypted payloads, appends canonical events to hash-chained streams and the worker creates signed Merkle checkpoints.
3. **Govern.** Policies evaluate in a sandboxed CEL engine; approvals, incidents, compliance attestations, retention and DSAR workflows write ledger records.
4. **Export and verify.** Export an evidence bundle and verify it with `veritas-verify`, including event chains, Merkle proofs, checkpoint signatures and payload hashes.

## Interactive proof: tamper demo

The fastest way to understand the product is to attack a record:

```bash
make demo-tamper
```

The demo creates a signed synthetic bundle, verifies it, changes one event from
`decision.recorded` to `decision.tampered`, and verifies the copy again. The
verifier reports the first broken event hash. No database, server, Docker or LLM
key is required.

For the full eight-scenario suite, run:

```bash
uv run python scripts/tamper_sim.py
```

## Product tour

| Area | Screenshot |
|---|---|
| Overview and ledger health | [Overview](../screenshots/01-overview.png) |
| Decision ledger | [Decisions](../screenshots/02-decisions.png) |
| Decision evidence and verification | [Decision detail](../screenshots/03-decision-detail.png) |
| Policy governance | [Policies](../screenshots/04-policies.png) |
| Human approvals | [Approvals](../screenshots/05-approvals.png) |
| Incident deadlines | [Incidents](../screenshots/06-incidents.png) |
| Compliance center | [Compliance](../screenshots/07-compliance.png) |
| Retention and DSAR | [Data lifecycle](../screenshots/08-data-lifecycle.png) |
| Audit log | [Audit log](../screenshots/10-audit-log.png) |
| Search | [Search](../screenshots/11-search.png) |
| Live ledger tail | [Live tail](../screenshots/12-live-tail.png) |
| Integrity view | [Integrity](../screenshots/14-integrity.png) |

## Feature grid

### Verifiable ledger

- Canonical RFC 8785 JSON hashing and `vl:event:v1` event chains
- RFC 6962/9162 Merkle inclusion and consistency proofs
- Ed25519/ECDSA P-256 checkpoint signatures with pinned trust anchors
- Append-only database triggers and tamper/fault test suites
- Offline CLI and Python verifier library

### AI evidence and explanation

- Evidence packs with citations and schema validation
- Deterministic template explainer by default — no external LLM required
- Optional OpenAI, Anthropic, Google and OpenAI-compatible adapters
- Redacted evidence packs sent to LLMs; unredacted sending is opt-in
- Python and TypeScript SDKs with batching, retries, idempotency and redaction

### Governance

- CEL policy-as-code with simulation and immutable versions
- Two-person policy activation and approval workflows
- Incident timeline with EU AI Act deadline clocks
- Compliance center with EU AI Act, NIST AI RMF, ISO/IEC 42001, SOC 2 subset and Colorado AI Act packs
- Signed human attestations and hash-committed compliance reports
- Retention, legal holds, DSAR access/erasure and crypto-shredding

### Security and operations

- Forced row-level security and least-privilege database roles
- Argon2id, MFA/TOTP, OIDC SSO, scoped API keys and session controls
- Structured secret-scrubbed logs, rate limits, CSP and security headers
- Prometheus metrics, Grafana dashboard and alert rules
- Backup/restore scripts with key-destruction replay and restore drill
- Docker Compose, Helm chart and Terraform skeleton

## Deployment options

- **Community Edition:** run on your own infrastructure with Docker Compose, Helm or the zero-Docker local source path.
- **Bare metal / VM:** PostgreSQL 18, the API, worker and static web build; see the [self-host guide](../SELF_HOST.md).
- **Hosted VeritasLayer:** planned, not launched. The [vendor register](../compliance/VENDOR_REGISTER.md) and [status page copy](./STATUS_PAGE.md) describe the future hosted model honestly.

## Security and compliance, without the theatre

VeritasLayer provides strong technical controls and preparation material, but it
does **not** currently hold SOC 2, ISO 27001 or another certification, and an
external penetration test has not been completed. The [Trust Center](../TRUST_CENTER.md),
[Security Whitepaper](../SECURITY_WHITEPAPER.md) and [SOC 2 readiness pack](../compliance/README.md)
publish both the controls and the open gaps.

## Compare

- [VeritasLayer vs Langfuse](./COMPARISON_LANGFUSE.md)
- [VeritasLayer vs LangSmith](./COMPARISON_LANGSMITH.md)

## FAQ

### Is this an observability tool?

It includes operational metrics, logs, traces and a live tail, but its core job
is verifiable evidence and governance. It can sit beside an existing
observability platform rather than replacing it.

### Does the ledger prove the AI decision was correct?

No. It proves the recorded evidence has not been silently altered and that
checkpoint signatures verify. Decision quality, legal compliance and human
judgment remain organizational responsibilities.

### Does it require an LLM API key?

No. The default explanation path is deterministic and works offline. External
LLM providers are optional and disabled by default.

### Can I use it in production today?

Community Edition is self-hostable and has deployment/backup documentation, but
the v2.0.0 GA tag and hosted launch remain gated by production deployment, SLO
history, external security review and operational readiness. Check the
[tracker](../TRACKER.md) before treating a release candidate as GA.

## Final CTA

[Clone the repository](../../README.md#quickstart) · [Read the docs](../../README.md#documentation) ·
[Run the tamper demo](../../scripts/demo_tamper.py) · [View the changelog](../../CHANGELOG.md)