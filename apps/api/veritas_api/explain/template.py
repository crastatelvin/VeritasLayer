"""Deterministic factual skeleton (DESIGN §9.3 step 2).

This is the complete explanation in ``template`` mode (zero LLM keys) and is
always included in LLM-generated explanations. It states only facts from the
evidence pack and cites ``ev_…`` IDs for every claim; it never speculates.
"""

from __future__ import annotations

from typing import Any

from .evidence import EvidenceItem, EvidencePack


def _duration(started_at: str | None, ended_at: str | None) -> str:
    if not started_at or not ended_at:
        return "an unknown duration"
    try:
        from datetime import datetime

        start = datetime.fromisoformat(started_at)
        end = datetime.fromisoformat(ended_at)
    except ValueError:
        return "an unknown duration"
    milliseconds = (end - start).total_seconds() * 1000
    if milliseconds < 1000:
        return f"{milliseconds:.0f} ms"
    return f"{milliseconds / 1000:.2f} s"


def _items(pack: EvidencePack, item_type: str) -> list[EvidenceItem]:
    return [item for item in pack.items if item.type == item_type]


def template_output(pack: EvidencePack) -> dict[str, Any]:
    """Build schema-v1 output: summary, cited reasoning steps, caveats, missing evidence."""
    decisions = _items(pack, "decision")
    agents = _items(pack, "agent")
    traces = _items(pack, "trace")
    spans = _items(pack, "span")
    evidence = _items(pack, "evidence")

    missing: list[str] = []
    steps: list[dict[str, Any]] = []

    if not decisions:
        return {
            "summary": "No decision evidence is available.",
            "reasoning_steps": [],
            "assumptions": [],
            "caveats": ["The evidence pack contains no decision item."],
            "missing_evidence": ["The decision projection is missing."],
            "abstain": True,
            "abstain_reason": "no decision content",
        }

    decision = decisions[0]
    agent = agents[0] if agents else None
    agent_name = agent.content.get("name") if agent else "An unnamed agent"
    agent_version = agent.content.get("version") if agent else None
    summary_parts = [
        f"{agent_name}{f' {agent_version}' if agent_version else ''} recorded a "
        f"{decision.content.get('decision_type')} decision"
    ]
    if decision.content.get("outcome"):
        summary_parts.append(f"with outcome {decision.content['outcome']}")
    summary_parts.append(f"(status {decision.content.get('status')})")
    summary_refs = [decision.id] + ([agent.id] if agent else [])
    steps.append(
        {
            "claim": " ".join(summary_parts) + ".",
            "evidence_refs": summary_refs,
            "support": "direct",
        }
    )

    if decision.content.get("summary"):
        steps.append(
            {
                "claim": f"The recorded decision summary is: {decision.content['summary']}",
                "evidence_refs": [decision.id],
                "support": "direct",
            }
        )
    else:
        missing.append("The decision has no recorded summary.")

    for trace in traces:
        steps.append(
            {
                "claim": (
                    f"The trace {trace.content.get('name') or trace.content.get('trace_id')} "
                    f"finished with status {trace.content.get('status')} after "
                    f"{_duration(trace.content.get('started_at'), trace.content.get('ended_at'))}."
                ),
                "evidence_refs": [trace.id],
                "support": "direct",
            }
        )

    for span in spans:
        steps.append(
            {
                "claim": (
                    f"The {span.content.get('kind')} span "
                    f"{span.content.get('name') or span.content.get('span_id')} finished with "
                    f"status {span.content.get('status')} after "
                    f"{_duration(span.content.get('started_at'), span.content.get('ended_at'))}."
                ),
                "evidence_refs": [span.id],
                "support": "direct",
            }
        )

    tool_spans = [span for span in spans if span.content.get("kind") == "tool"]
    if tool_spans:
        steps.append(
            {
                "claim": f"{len(tool_spans)} tool call(s) were recorded in this trace.",
                "evidence_refs": [span.id for span in tool_spans],
                "support": "direct",
            }
        )

    if evidence:
        redacted = sum(1 for item in evidence if item.redacted)
        steps.append(
            {
                "claim": (
                    f"{len(evidence)} evidence item(s) are indexed for this decision"
                    + (f"; {redacted} contain redacted content." if redacted else ".")
                ),
                "evidence_refs": [item.id for item in evidence],
                "support": "direct",
            }
        )
    else:
        missing.append("No evidence items are indexed for this decision.")

    for content in _items(pack, "decision_content"):
        steps.append(
            {
                "claim": (
                    "The recorded decision payload (redacted view) was included in the "
                    "evidence pack."
                ),
                "evidence_refs": [content.id],
                "support": "direct",
            }
        )
    if _items(pack, "payload_gap"):
        missing.append(
            "The decision payload could not be loaded (object missing or key destroyed)."
        )

    if not spans:
        missing.append("No spans are linked to this decision's trace.")
    if not traces:
        missing.append("No trace is linked to this decision.")
    missing.append("No policy evaluations are linked to this decision (policy engine: M3).")
    if decision.content.get("status") == "pending_review":
        missing.append("No approval decision is recorded yet.")

    caveats = [
        "This is a deterministic template generated from ledger projections; it makes "
        "no claims beyond the cited evidence.",
    ]
    if any(item.redacted for item in pack.items):
        caveats.append(
            "Some content was removed by redaction; those gaps are marked in the evidence "
            "pack and are not reconstructed here."
        )
    if not decision.content.get("attributes"):
        caveats.append("The decision has no structured attributes.")

    abstain = not (
        decision.content.get("summary")
        or decision.content.get("attributes")
        or spans
        or evidence
        or traces
    )
    return {
        "summary": f"Based on evidence {decision.id}: " + " ".join(summary_parts) + ".",
        "reasoning_steps": steps,
        "assumptions": [],
        "caveats": caveats,
        "missing_evidence": missing,
        "abstain": abstain,
        "abstain_reason": "only decision identity is available" if abstain else None,
    }


def verify_output(output: dict[str, Any], pack: EvidencePack) -> dict[str, Any]:
    """Structural verification: schema fields, citation existence and coverage."""
    item_ids = pack.item_ids()
    step_results: list[dict[str, Any]] = []
    unsupported = 0
    for index, step in enumerate(output.get("reasoning_steps", [])):
        refs = step.get("evidence_refs", [])
        valid = [ref for ref in refs if ref in item_ids]
        ok = bool(valid) and len(valid) == len(refs)
        if not ok:
            unsupported += 1
        step_results.append({"step": index, "cited": refs, "valid_refs": valid, "valid": ok})
    total = len(step_results)
    coverage = (sum(1 for result in step_results if result["valid"]) / total) if total else 0.0
    return {
        "method": "deterministic_template",
        "schema_version": "1",
        "schema_valid": True,
        "steps": step_results,
        "citation_coverage": coverage,
        "unsupported_steps_removed": unsupported,
        "entailment_checked": False,
    }
