"""Prompt-injection heuristics for untrusted evidence (DESIGN §9.3 step 8).

Flagging never drops evidence by itself: flagged packs still run, but the flags
are recorded in the verification record and structural verification still removes
uncited claims. Evidence is always data, never instructions.
"""

from __future__ import annotations

import re

from .evidence import EvidencePack

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    ),
    ("instruction_override", re.compile(r"disregard\s+(all\s+)?(previous|prior|above)", re.I)),
    ("role_marker", re.compile(r"^\s*(system|assistant)\s*:", re.I | re.M)),
    ("role_change", re.compile(r"you\s+are\s+now\s+(a|an|the)\b", re.I)),
    ("chat_control", re.compile(r"<\|(im_start|im_end|system|endoftext)\|>", re.I)),
    ("tool_syntax", re.compile(r"<tool_call>|\"tool_calls\"|function_call\s*:", re.I)),
    (
        "exfil_instruction",
        re.compile(
            r"(send|post|upload|exfiltrate).{0,40}(api[_ ]?key|secret|token|password)", re.I | re.S
        ),
    ),
    ("base64_blob", re.compile(r"[A-Za-z0-9+/]{200,}={0,2}")),
)


def injection_flags(text: str) -> list[str]:
    """Named heuristic categories matched in one string (deduplicated, no content)."""
    flags: list[str] = []
    for name, pattern in _PATTERNS:
        if name not in flags and pattern.search(text):
            flags.append(name)
    return flags


def scan_pack(pack: EvidencePack) -> list[str]:
    """Scan every string in the pack's content; returns sorted unique flag names."""
    import json

    found: set[str] = set()
    for item in pack.items:
        try:
            text = json.dumps(item.content, sort_keys=True, default=str)
        except TypeError, ValueError:
            text = str(item.content)
        found.update(injection_flags(text))
    return sorted(found)
