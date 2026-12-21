"""Explanation output schema v1 and its validator (no repair, no guessing)."""

from __future__ import annotations

import re
from typing import Any

SCHEMA_VERSION = "1"
_EV_ID = re.compile(r"^ev_[0-9a-f]{12}$")

OUTPUT_SCHEMA_V1: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "summary",
        "reasoning_steps",
        "assumptions",
        "caveats",
        "missing_evidence",
        "abstain",
        "abstain_reason",
    ],
    "properties": {
        "summary": {"type": "string"},
        "reasoning_steps": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["claim", "evidence_refs", "support"],
                "properties": {
                    "claim": {"type": "string"},
                    "evidence_refs": {
                        "type": "array",
                        "items": {"type": "string", "pattern": "^ev_[0-9a-f]{12}$"},
                    },
                    "support": {"enum": ["direct", "inferred"]},
                },
            },
        },
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "caveats": {"type": "array", "items": {"type": "string"}},
        "missing_evidence": {"type": "array", "items": {"type": "string"}},
        "abstain": {"type": "boolean"},
        "abstain_reason": {"type": ["string", "null"]},
    },
}

_REQUIRED = set(OUTPUT_SCHEMA_V1["required"])
_STRING_LISTS = ("assumptions", "caveats", "missing_evidence")


def validate_output(value: Any) -> list[str]:
    """Return schema errors; an empty list means the output conforms to v1."""
    errors: list[str] = []
    if not isinstance(value, dict):
        return ["output must be an object"]
    unknown = set(value) - _REQUIRED
    if unknown:
        errors.append(f"unknown fields: {sorted(unknown)}")
    missing = _REQUIRED - set(value)
    if missing:
        errors.append(f"missing fields: {sorted(missing)}")
    if not isinstance(value.get("summary"), str) or not value.get("summary", "").strip():
        errors.append("summary must be a non-empty string")
    for key in _STRING_LISTS:
        item = value.get(key)
        if not isinstance(item, list) or not all(isinstance(entry, str) for entry in item):
            errors.append(f"{key} must be a list of strings")
    if not isinstance(value.get("abstain"), bool):
        errors.append("abstain must be a boolean")
    reason = value.get("abstain_reason")
    if reason is not None and not isinstance(reason, str):
        errors.append("abstain_reason must be a string or null")
    steps = value.get("reasoning_steps")
    if not isinstance(steps, list):
        errors.append("reasoning_steps must be a list")
        return errors
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            errors.append(f"step[{index}] must be an object")
            continue
        if set(step) != {"claim", "evidence_refs", "support"}:
            errors.append(f"step[{index}] must have exactly claim/evidence_refs/support")
            continue
        if not isinstance(step["claim"], str) or not step["claim"].strip():
            errors.append(f"step[{index}].claim must be a non-empty string")
        refs = step["evidence_refs"]
        if not isinstance(refs, list) or not all(
            isinstance(ref, str) and _EV_ID.match(ref) for ref in refs
        ):
            errors.append(f"step[{index}].evidence_refs must be ev_ IDs")
        if step["support"] not in ("direct", "inferred"):
            errors.append(f"step[{index}].support must be direct or inferred")
    return errors
