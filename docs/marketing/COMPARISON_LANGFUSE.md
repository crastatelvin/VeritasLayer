# VeritasLayer vs Langfuse

**Draft comparison for M5.8. Verify current product names, features, pricing and
licensing against Langfuse's live documentation before publication.** This is an
architecture and use-case comparison, not a benchmark.

## Short version

[Langfuse](https://langfuse.com/) is an open-source LLM engineering platform for
tracing, prompt management, evaluation, datasets and observability. VeritasLayer
is a **verifiable evidence and governance layer** for AI decisions: hash-chained
records, signed checkpoints, offline bundle verification, policy/approval/incident
workflows and compliance evidence.

They can be used together. Langfuse helps teams understand and improve model
behavior; VeritasLayer helps them prove that the decision record, governance
actions and evidence bundle have not been silently altered.

## Comparison

| Need | VeritasLayer | Langfuse (category view) |
|---|---|---|
| Primary job | Tamper-evident decision/evidence ledger and governance | LLM observability, tracing, evals and prompt workflows |
| Immutable evidence | Hash-chained events, signed Merkle checkpoints, append-only DB triggers | Observability event store; retention/export features should be checked in current docs |
| Offline verification | `veritas-verify` checks chains, Merkle proofs, signatures, payload hashes and bundles | Not the core workflow; verification generally occurs through the platform/API |
| Audit packets | Exportable evidence/audit bundles with manifest hashes and offline verifier | Exports and data APIs available; audit-packet format should be verified |
| Policy governance | CEL policies, immutable versions, simulation, two-person activation | Not a policy-as-code/approval ledger by default |
| Approvals and incidents | Built-in approval workflow, incident timeline and regulatory clocks | Not the primary focus; integrations may connect to external systems |
| Compliance center | Framework packs, automated evidence checks, signed attestations and report hashes | Compliance/security features may be available depending on edition; verify current scope |
| Retention/DSAR/crypto-shredding | Retention policies, legal holds, DSAR workflow, per-event encryption and key destruction | Data retention and privacy controls should be compared by edition/self-host configuration |
| LLM-specific tracing | OTLP/HTTP ingest, traces/spans and optional explanations | Strong LLM tracing, prompt management, datasets and evaluation workflows |
| Model evaluation | Explanation citation/abstention and eval harness for evidence quality | Broad evaluation, scoring, datasets and prompt iteration features |
| Deployment | Self-hosted CE with Compose/Helm/Terraform skeleton; hosted not launched | Self-host and cloud options; licensing/edition terms should be checked |
| Best fit | Regulated or audit-sensitive AI decisions where evidence integrity matters | LLM application development, debugging, quality and prompt iteration |

## When VeritasLayer is the better fit

Choose VeritasLayer when the central question is not only "what did the model
do?" but "can an internal auditor, regulator, customer or court verify that this
record is complete and unchanged?"

Typical examples:

- Claims, refunds, underwriting or healthcare-adjacent decisions with approval
  and evidence requirements.
- AI systems subject to audit, incident reporting, retention or DSAR workflows.
- Teams that need to export a self-contained evidence bundle and verify it
  offline.
- Organizations that want policy changes, approvals and compliance attestations
  in the same ledger as decisions.

## When Langfuse is the better fit

Choose Langfuse when the immediate problem is LLM application quality:

- Debugging prompts, model calls, tokens, latency and traces.
- Running datasets, evaluations and annotation workflows.
- Managing prompts and model configuration across environments.
- Comparing model/provider performance during development.

## Using them together

A practical architecture is:

1. Keep Langfuse as the developer-facing LLM observability and evaluation system.
2. Send decision-level evidence to VeritasLayer through the SDK, HTTP API or OTLP path.
3. Reference Langfuse trace IDs in VeritasLayer decision metadata where useful.
4. Use VeritasLayer exports for audit, compliance and dispute response; use Langfuse for debugging and model improvement.

Avoid duplicating every high-volume debug span into the evidence ledger. The
ledger should contain the decision, governance events and evidence needed for
verification; high-cardinality debugging data can remain in observability systems.

## Honest limitations

VeritasLayer does not yet have Langfuse's breadth of prompt management,
evaluation datasets and LLM-specific analytics. Its hosted offering, SOC 2
report and external pentest are not complete. Conversely, VeritasLayer's
tamper-evident ledger and offline verifier are purpose-built for a problem that
general observability platforms do not usually solve as an offline proof.

## Related VeritasLayer docs

- [Landing page copy](./LANDING_PAGE.md)
- [Security whitepaper](../SECURITY_WHITEPAPER.md)
- [Threat model](../security/THREAT_MODEL.md)
- [Verifier guide](../VERIFIER.md)
- [Data map](../security/DATA_MAP.md)