# VeritasLayer vs LangSmith

**Draft comparison for M5.8. Verify current product names, features, pricing and
terms against LangSmith's live documentation before publication.** This is an
architecture and use-case comparison, not a benchmark.

## Short version

[LangSmith](https://www.langchain.com/langsmith) is a platform for building,
testing, evaluating and monitoring LLM applications, with strong tracing,
datasets, evaluations and prompt/agent development workflows. VeritasLayer is a
**verifiable evidence and governance ledger** for AI decisions: immutable
records, signed checkpoints, offline verification, policy/approval/incident
workflows and compliance evidence.

LangSmith helps teams build and improve agents; VeritasLayer helps them preserve
and verify the decision and governance record.

## Comparison

| Need | VeritasLayer | LangSmith (category view) |
|---|---|---|
| Primary job | Evidence integrity, audit and governance | LLM/agent development, evaluation and observability |
| Tamper-evident ledger | Hash chains, Merkle checkpoints, signed checkpoints, append-only triggers | Not positioned as an offline tamper-evident audit bundle; verify current data/export capabilities |
| Offline proof | `veritas-verify` independently verifies exported bundles | Typically depends on LangSmith cloud/API workflows |
| Governance | CEL policies, two-person activation, approvals, incidents, compliance center | Evaluation/monitoring and collaboration features; policy/approval ledger is not its core category |
| Compliance evidence | Framework controls, automated checks, signed attestations, report hashes | Security/compliance documentation and enterprise features should be checked for the current edition |
| Data lifecycle | Retention, legal holds, DSAR, crypto-shredding and restore replay | Data retention/export/deletion terms depend on deployment and plan; verify current terms |
| Agent/LLM debugging | Traces/spans and OTLP ingest, but not the primary developer workflow | Strong trace tree, prompt/run inspection, datasets, evaluators and feedback workflows |
| Evaluation | Evidence citation/abstention checks and deterministic eval harness | Broad evaluation, dataset and experiment tooling |
| Deployment | Self-hosted Community Edition; hosted not launched | SaaS and self-host/enterprise options may exist; verify current deployment options |
| Lock-in | Open verifier and bundle spec; exportable evidence | SDK/platform workflow; evaluate export and portability for your requirements |
| Best fit | Audit-sensitive decisions and governance records | Agent/LLM development, testing, monitoring and iteration |

## When VeritasLayer is the better fit

Choose VeritasLayer when you need:

- A record that an external party can verify without access to the running
  database or vendor console.
- Hash-chained decision events and signed checkpoints with tamper detection.
- Policy versions, approvals, incidents, compliance attestations and DSAR
  actions linked to the same evidence stream.
- Self-hosted evidence storage with explicit encryption, retention and
  crypto-shredding controls.
- An open verifier and bundle format rather than a proprietary audit view.

## When LangSmith is the better fit

Choose LangSmith when the immediate goal is to improve an LLM application:

- Debugging agent runs, tool calls, prompts and token usage.
- Building datasets and running repeatable evaluations/experiments.
- Collecting feedback and monitoring production quality.
- Iterating on prompts and agent behavior with a development team.

## Using them together

They are complementary:

1. Use LangSmith for agent development, trace debugging, evaluations and prompt iteration.
2. Send finalized business decisions and governance events to VeritasLayer.
3. Include the LangSmith run/trace URL or ID as a reference in VeritasLayer metadata when appropriate.
4. Use VeritasLayer for audit packets, compliance reports, incident timelines and offline verification.

Do not copy every debug event into the evidence ledger. Preserve the business
decision, evidence references, policy/approval state and required audit events;
keep high-volume debugging data in the observability/evaluation system.

## Honest limitations

VeritasLayer does not match LangSmith's depth in prompt engineering, agent
evaluation datasets, experiments and LLM-specific debugging. VeritasLayer's
hosted service, SOC 2 report and external pentest are not complete. Its advantage
is the evidence and governance layer, not superior model evaluation.

## Related VeritasLayer docs

- [Landing page copy](./LANDING_PAGE.md)
- [Verifier guide](../VERIFIER.md)
- [Compliance center](../compliance/README.md)
- [Incident response policy](../policies/INCIDENT_RESPONSE_POLICY.md)
- [Data map](../security/DATA_MAP.md)