/** Sample agents, SDK snippets and raw HTTP bodies for onboarding. */

export type FrameworkTab = "python_sync" | "python_async" | "http";

export interface OnboardingEvidence {
  kind: string;
  label: string;
  content: string;
}

export interface OnboardingSample {
  id: "claims_triage" | "refund_approval" | "support_reply";
  label: string;
  description: string;
  agentName: string;
  agentVersion: string;
  decisionType: string;
  outcome: string;
  risk: "low" | "medium" | "high" | "critical" | "unknown";
  summary: string;
  rationale: string;
  evidence: readonly OnboardingEvidence[];
  traceName: string;
  spanName: string;
  spanOutput: readonly string[];
}

const CLAIMS_TRIAGE: OnboardingSample = {
  id: "claims_triage",
  label: "Claims triage",
  description: "Denies a claim because a policy exclusion applies.",
  agentName: "claims-triage",
  agentVersion: "1.0.0",
  decisionType: "claim_denial",
  outcome: "deny",
  risk: "high",
  summary: "Claim CLM-8841 denied: policy exclusion applied.",
  rationale:
    "Policy 17 section 4.2 excludes pre-existing conditions; the claim record supports denial.",
  evidence: [
    {
      kind: "document",
      label: "Policy 17 §4.2",
      content: "Pre-existing conditions are excluded from coverage.",
    },
    {
      kind: "record",
      label: "Claim record CLM-8841",
      content: "Recorded onset precedes the policy start date.",
    },
  ],
  traceName: "claims-triage-onboarding",
  spanName: "policy_lookup",
  spanOutput: ["pol-17", "pol-42"],
};

const REFUND_APPROVAL: OnboardingSample = {
  id: "refund_approval",
  label: "Refund approval",
  description: "Approves a small refund under the automatic approval limit.",
  agentName: "refund-agent",
  agentVersion: "1.0.0",
  decisionType: "refund",
  outcome: "approve",
  risk: "low",
  summary: "Refund approved for order ORD-1042 under the automatic limit.",
  rationale:
    "Order total $42.50 is below the $100 automatic approval threshold and is within the return window.",
  evidence: [
    {
      kind: "record",
      label: "Order ORD-1042",
      content: "Total $42.50; delivered; within the return window.",
    },
    {
      kind: "document",
      label: "Refund policy",
      content: "Refunds up to $100 may be approved automatically.",
    },
  ],
  traceName: "refund-onboarding",
  spanName: "order_lookup",
  spanOutput: ["ORD-1042", "delivered"],
};

const SUPPORT_REPLY: OnboardingSample = {
  id: "support_reply",
  label: "Support reply",
  description: "Escalates a billing dispute to a human specialist.",
  agentName: "support-agent",
  agentVersion: "1.0.0",
  decisionType: "support_reply",
  outcome: "escalate",
  risk: "medium",
  summary: "Billing dispute escalated to a human specialist.",
  rationale:
    "The escalation policy requires human review for billing adjustments above $50.",
  evidence: [
    {
      kind: "document",
      label: "Escalation policy",
      content: "Billing disputes above $50 require a human specialist.",
    },
    {
      kind: "record",
      label: "Ticket T-2291",
      content: "Customer reports two charges of $79 each.",
    },
  ],
  traceName: "support-onboarding",
  spanName: "ticket_lookup",
  spanOutput: ["T-2291", "billing_dispute"],
};

export const ONBOARDING_SAMPLES: readonly OnboardingSample[] = [
  CLAIMS_TRIAGE,
  REFUND_APPROVAL,
  SUPPORT_REPLY,
];

export function getSample(id: OnboardingSample["id"]): OnboardingSample {
  return ONBOARDING_SAMPLES.find((sample) => sample.id === id) ?? CLAIMS_TRIAGE;
}

export const FRAMEWORK_TABS: readonly { id: FrameworkTab; label: string }[] = [
  { id: "python_sync", label: "Python sync" },
  { id: "python_async", label: "Python async" },
  { id: "http", label: "Raw HTTP" },
];

/** Request body accepted by POST /v1/ingest for the selected sample. */
export function sampleIngestBody(sample: OnboardingSample): Record<string, unknown> {
  return {
    agent: {
      name: sample.agentName,
      version: sample.agentVersion,
      framework: "onboarding",
    },
    environment: "production",
    decisions: [
      {
        decision_type: sample.decisionType,
        outcome: sample.outcome,
        risk: sample.risk,
        summary: sample.summary,
        rationale: sample.rationale,
        evidence: sample.evidence.map((item) => ({
          kind: item.kind,
          label: item.label,
          content: item.content,
        })),
        attributes: { onboarding_sample: sample.id },
      },
    ],
  };
}

function py(value: string): string {
  return JSON.stringify(value);
}

function evidenceBlock(sample: OnboardingSample, indent: string): string {
  const items = sample.evidence.map(
    (item) =>
      `${indent}    {"kind": ${py(item.kind)}, "label": ${py(item.label)}, "content": ${py(item.content)}}`,
  );
  return `[
${items.join(",\n")}
${indent}]`;
}

function pythonSyncSnippet(sample: OnboardingSample, apiKey: string, baseUrl: string): string {
  return `from veritaslayer import AuditTrace, Config, VeritasClient

vl = VeritasClient(
    Config(
        base_url=${py(baseUrl)},
        api_key=${py(apiKey)},
        agent=${py(sample.agentName)},
        agent_version=${py(sample.agentVersion)},
    )
)


@AuditTrace(vl, decision_type=${py(sample.decisionType)})
def run_agent() -> dict:
    with vl.span("retrieval", ${py(sample.spanName)}) as span:
        span.record(output=${JSON.stringify(sample.spanOutput)})
    vl.record_decision(
        ${py(sample.decisionType)},
        outcome=${py(sample.outcome)},
        risk=${py(sample.risk)},
        rationale=${py(sample.rationale)},
        evidence=${evidenceBlock(sample, "        ")},
    )
    return {"outcome": ${py(sample.outcome)}}


run_agent()
vl.flush()`;
}

function pythonAsyncSnippet(sample: OnboardingSample, apiKey: string, baseUrl: string): string {
  return `import asyncio

from veritaslayer import AuditTrace, Config, VeritasClient

vl = VeritasClient(
    Config(
        base_url=${py(baseUrl)},
        api_key=${py(apiKey)},
        agent=${py(sample.agentName)},
        agent_version=${py(sample.agentVersion)},
    )
)


@AuditTrace(vl, decision_type=${py(sample.decisionType)})
async def run_agent() -> dict:
    with vl.span("retrieval", ${py(sample.spanName)}) as span:
        span.record(output=${JSON.stringify(sample.spanOutput)})
    vl.record_decision(
        ${py(sample.decisionType)},
        outcome=${py(sample.outcome)},
        risk=${py(sample.risk)},
        rationale=${py(sample.rationale)},
        evidence=${evidenceBlock(sample, "        ")},
    )
    return {"outcome": ${py(sample.outcome)}}


async def main() -> None:
    await run_agent()
    await vl.async_flush()


if __name__ == "__main__":
    asyncio.run(main())`;
}

function httpSnippet(sample: OnboardingSample, apiKey: string, baseUrl: string): string {
  const body = JSON.stringify(sampleIngestBody(sample), null, 2);
  return `curl --request POST "${baseUrl}/v1/ingest" \\
  --header "Authorization: Bearer ${apiKey}" \\
  --header "Idempotency-Key: onboarding-$(date +%s)" \\
  --header "Content-Type: application/json" \\
  --data-binary @- <<'JSON'
${body}
JSON`;
}

export function buildSnippet(
  tab: FrameworkTab,
  sample: OnboardingSample,
  apiKey: string,
  baseUrl: string,
): string {
  const cleanBaseUrl = baseUrl.replace(/\/+$/, "");
  if (tab === "python_async") {
    return pythonAsyncSnippet(sample, apiKey, cleanBaseUrl);
  }
  if (tab === "http") {
    return httpSnippet(sample, apiKey, cleanBaseUrl);
  }
  return pythonSyncSnippet(sample, apiKey, cleanBaseUrl);
}
