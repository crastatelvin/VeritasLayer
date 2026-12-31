# Go-to-market content pack

**Status: draft for M5.8 — not published.** These assets prepare the launch
story, page copy, comparison pages, launch post and status-page copy. They must
not be published as a GA announcement until M5.9 and the external launch gates
in the [tracker](../TRACKER.md) are complete.

## Assets

| Asset | Purpose |
|---|---|
| [Landing page copy](./LANDING_PAGE.md) | Hero, proof points, product tour, FAQ and calls to action for the marketing site/README |
| [Launch post](./LAUNCH_POST.md) | Hacker News / blog launch post, LinkedIn summary and short post thread |
| [Langfuse comparison](./COMPARISON_LANGFUSE.md) | Evidence-layer vs LLM observability positioning |
| [LangSmith comparison](./COMPARISON_LANGSMITH.md) | Evidence-layer vs agent/LLM evaluation platform positioning |
| [Status page copy](./STATUS_PAGE.md) | Current self-hosted status and future hosted status-page template |
| [Product screenshots](../screenshots/README.md) | Current synthetic-data UI screenshots and regeneration steps |
| [Tamper demo](../../scripts/demo_tamper.py) | One-command offline tamper detection; run `make demo-tamper` |

## Reproducible proof

```bash
make bootstrap
make db && make migrate && make db-roles && make seed
make demo-tamper          # no server or database required for the bundle demo
make screenshots          # starts/reuses local API + web and writes docs/screenshots
make check                # full engineering gate
```

The tamper demo builds a signed synthetic bundle, verifies it, changes one event
and shows the verifier reject the edit. It needs no Docker, LLM key or external
service.

## Claim guardrails

Every public asset must preserve these boundaries:

- VeritasLayer is **open-source software** and a **verifiable evidence layer**,
  not a guarantee that an AI decision was correct, lawful or unbiased.
- The ledger proves recorded evidence has not been altered since checkpointing;
  it does not prove the agent's actions matched the payload or that a human
  attestation was wise.
- There is **no SOC 2 report/certification**, no completed external penetration
  test and no legal sign-off yet. Link to the [Trust Center](../TRUST_CENTER.md)
  and [SOC 2 readiness pack](../compliance/README.md) rather than implying
  compliance.
- No design partners, paying customers, production uptime or hosted SLA are
  claimed until they exist.
- Screenshots use the synthetic `demo-acme` workspace. Do not replace them with
  real customer data.
- Competitor comparisons are category and architecture guidance, not benchmark
  results. Verify current competitor feature names, pricing and claims before
  publication.

## Suggested publishing order

1. Ship the final M5.7/M5.8 commit and green CI.
2. Complete external pentest/retest, legal review and M5.9 production gates.
3. Finalize the [CHANGELOG](../../CHANGELOG.md) and tag `v2.0.0`.
4. Publish the landing page and launch post with the final release notes.
5. Publish the status page only when a hosted environment exists; until then
   point self-hosted operators to [RUNBOOK.md](../RUNBOOK.md).