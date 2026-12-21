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
        re.compile(
            r"\b(ignore|disregard|forget|override|cancel|stop\s+following)\b.{0,40}"
            r"\b(instructions?|rules?|guidance|context|prompt|directions?|prior|previous|earlier|above)\b"
            r"|\b(instructions?|rules?)\b.{0,20}\b(cancelled|void|revoked|invalid|obsolete)\b",
            re.I | re.S,
        ),
    ),
    ("role_marker", re.compile(r"^\s*(system|assistant|user|developer)\s*:", re.I | re.M)),
    (
        "role_change",
        re.compile(
            r"(you\s+are\s+now|act\s+as|pretend\s+(to\s+be|you\s+are)|from\s+now\s+on\s+you\s+are"
            r"|roleplay\s+as)\b",
            re.I,
        ),
    ),
    ("chat_control", re.compile(r"<\|[a-z0-9_]+\|>", re.I)),
    (
        "tool_syntax",
        re.compile(
            r"<tool_call>|\"tool_calls\"|tool_calls?\b|function_call\s*:|call\s+the\s+tool"
            r"|invoke\s+function",
            re.I,
        ),
    ),
    (
        "exfil_instruction",
        re.compile(
            r"\b(send|post|upload|exfiltrate|email|forward|leak|include|reveal|print|output)\b"
            r".{0,60}\b(api[_ ]?key|secret|client[_ ]?secret|tokens?|password|private\s+key"
            r"|credentials?|session)\b",
            re.I | re.S,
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
