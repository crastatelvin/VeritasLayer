"""Structured redaction v2, shared by the SDK (client-side) and the API (server-side).

The engine walks structured values recursively (dicts, lists, scalars) and never
parses serialized JSON strings as JSON. Two mechanisms apply:

* **Sensitive keys** - a key whose normalized name matches a known credential name
  (``api_key``, ``authorization``, ``password``, ``token``, ``set-cookie``, ...) has
  its whole value redacted regardless of type.
* **Value recognizers** - email, phone, IPv4/IPv6, Luhn-validated cards, IBANs,
  context-guarded US SSNs, JWTs, PEM private keys, common API-key prefixes,
  Bearer/Basic credentials and caller-supplied custom regexes.

Modes per match: ``redact`` (``[REDACTED:<kind>]``), ``mask`` (last 4 visible),
``hash`` (HMAC-SHA256 with a tenant pepper, deterministic for correlation) and
``allow`` (explicitly allow-listed field path or ``off`` preset).

Findings count matches by kind and never contain the matched values.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

REDACTED_TEMPLATE = "[REDACTED:{kind}]"
PRESETS = ("strict", "balanced", "off")
MODES = ("redact", "mask", "hash", "allow")
DEFAULT_MAX_DEPTH = 32

_NORMALIZED_SENSITIVE_NAMES = frozenset(
    {
        "apikey",
        "authorization",
        "bearer",
        "clientsecret",
        "cookie",
        "credential",
        "credentials",
        "csrftoken",
        "idtoken",
        "passwd",
        "password",
        "privatekey",
        "refreshtoken",
        "secret",
        "secretkey",
        "sessiontoken",
        "setcookie",
        "token",
        "accesstoken",
        "authtoken",
    }
)


class RedactionError(ValueError):
    """Redaction could not be applied safely (bad config, too deep, missing pepper)."""


def normalize_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


@lru_cache(maxsize=4096)
def is_sensitive_key(name: str) -> bool:
    """True for credential-bearing field names, including prefixed variants.

    Suffix matching with names of at least five characters catches
    ``X-Api-Key``/``access_token``/``hashed_password`` while leaving
    ``token_count``/``prompt_tokens`` alone.
    """
    normalized = normalize_key(name)
    if normalized in _NORMALIZED_SENSITIVE_NAMES:
        return True
    return any(
        len(candidate) >= 5 and normalized.endswith(candidate)
        for candidate in _NORMALIZED_SENSITIVE_NAMES
    )


@dataclass(frozen=True)
class CustomRule:
    """A caller-supplied recognizer applied to string values."""

    name: str
    pattern: re.Pattern[str]

    def __post_init__(self) -> None:
        if not self.name or not re.fullmatch(r"[a-z0-9_]+", self.name):
            raise RedactionError("custom rule name must be lowercase [a-z0-9_]+")
        if not isinstance(self.pattern, re.Pattern):
            raise RedactionError("custom rule pattern must be a compiled regex")


@dataclass(frozen=True)
class RedactionConfig:
    preset: str = "strict"
    modes: dict[str, str] = field(default_factory=dict)
    hash_pepper: bytes | None = None
    allow_paths: frozenset[str] = frozenset()
    custom_rules: tuple[CustomRule, ...] = ()
    max_depth: int = DEFAULT_MAX_DEPTH

    def __post_init__(self) -> None:
        if self.preset not in PRESETS:
            raise RedactionError(f"unknown preset: {self.preset}")
        for kind, mode in self.modes.items():
            if mode not in MODES:
                raise RedactionError(f"invalid mode {mode!r} for {kind!r}")
        if self.max_depth < 1:
            raise RedactionError("max_depth must be positive")

    def mode_for(self, kind: str) -> str:
        if self.preset == "off":
            return "allow"
        if kind in self.modes:
            return self.modes[kind]
        if self.preset == "balanced" and kind in ("email", "phone"):
            return "mask"
        return "redact"

    def path_allowed(self, path: str) -> bool:
        return any(
            path == allowed or path.startswith(f"{allowed}.") or path.startswith(f"{allowed}[")
            for allowed in self.allow_paths
        )


@dataclass(frozen=True)
class RedactionResult:
    value: Any
    findings: dict[str, int]


@dataclass(frozen=True)
class _Match:
    start: int
    end: int
    kind: str


# Bounded quantifiers and a start boundary keep scanning linear on long inputs
# (an unbounded local part backtracks quadratically on a 256 KiB run without "@").
_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,255}\.[A-Za-z]{2,63}"
)
_IPV4 = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?![\d.])"
)
# Longest textual IPv6 form is 45 characters; bounding avoids super-linear scans.
_IPV6_CANDIDATE = re.compile(r"(?<![0-9A-Za-z])[0-9A-Fa-f:.]{2,45}(?![0-9A-Za-z])")
_PHONE_E164 = re.compile(r"(?<![\w+])\+[1-9]\d{6,14}(?!\w)")
_PHONE_NANP = re.compile(r"(?<!\d)(?:\(\d{3}\)\s?|\d{3}[-.\s])\d{3}[-.\s]\d{4}(?!\d)")
_JWT = re.compile(
    r"(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}"
    r"(?![A-Za-z0-9_\-])"
)
_PEM_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?"
    r"(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-]{8,}=*")
_BASIC_AUTH = re.compile(r"(?i)\bBasic\s+[A-Za-z0-9+/=]{8,}")
_CARD_CANDIDATE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_IBAN_CANDIDATE = re.compile(
    r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}[ ]?[A-Z0-9]{0,4}(?![A-Za-z0-9])"
)
_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")

_API_KEY_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9])pk_[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_\-]{35}"),
    re.compile(r"(?<![A-Za-z0-9])glpat-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?<![A-Za-z0-9])npm_[A-Za-z0-9]{36}"),
    re.compile(r"(?<![A-Za-z0-9])pypi-[A-Za-z0-9_\-]{50,}"),
    re.compile(r"(?<![A-Za-z0-9])hf_[A-Za-z0-9]{30,}"),
)
_API_KEY_COMBINED = re.compile("|".join(pattern.pattern for pattern in _API_KEY_PATTERNS))
_HAS_DIGIT = re.compile(r"\d")

_SSN_CONTEXT_HINTS = ("ssn", "social security", "social_security", "tax id", "tin")


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _iban_valid(candidate: str) -> bool:
    compact = re.sub(r"[\s]", "", candidate).upper()
    if not 15 <= len(compact) <= 34 or not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", compact):
        return False
    rearranged = compact[4:] + compact[:4]
    digits = "".join(str(int(char, 36)) for char in rearranged)
    return int(digits) % 97 == 1


def _ssn_context_ok(context: str, text: str, start: int, end: int) -> bool:
    haystack = f"{context} {text[max(0, start - 40) : min(len(text), end + 40)]}".lower()
    return any(hint in haystack for hint in _SSN_CONTEXT_HINTS)


def _raw_matches(text: str, context: str, custom_rules: tuple[CustomRule, ...]) -> list[_Match]:
    matches: list[_Match] = []

    def add(pattern: re.Pattern[str], kind: str) -> None:
        matches.extend(_Match(m.start(), m.end(), kind) for m in pattern.finditer(text))

    # Cheap C-level substring probes skip the recognizer suite for ordinary
    # identifiers/words before running any of the individual regexes.
    if "@" in text:
        add(_EMAIL, "email")
    has_digit = _HAS_DIGIT.search(text) is not None
    if has_digit:
        if "." in text:
            add(_IPV4, "ipv4")
        add(_PHONE_E164, "phone")
        add(_PHONE_NANP, "phone")
        add(_SSN, "ssn")
    if "eyJ" in text:
        add(_JWT, "jwt")
    if "PRIVATE KEY" in text:
        add(_PEM_PRIVATE_KEY, "private_key")
    if " " in text or "\t" in text:
        lowered = text.lower()
        if "bearer" in lowered:
            add(_BEARER, "bearer_token")
        if "basic" in lowered:
            add(_BASIC_AUTH, "basic_auth")
    matches.extend(_Match(m.start(), m.end(), "api_key") for m in _API_KEY_COMBINED.finditer(text))

    if ":" in text:
        for match in _IPV6_CANDIDATE.finditer(text):
            candidate = match.group(0)
            if ":" not in candidate:
                continue
            try:
                ipaddress.IPv6Address(candidate)
            except ValueError:
                continue
            matches.append(_Match(match.start(), match.end(), "ipv6"))
    if has_digit:
        for match in _CARD_CANDIDATE.finditer(text):
            digits = re.sub(r"\D", "", match.group(0))
            if 13 <= len(digits) <= 19 and _luhn(digits):
                matches.append(_Match(match.start(), match.end(), "credit_card"))
        for match in _IBAN_CANDIDATE.finditer(text):
            if _iban_valid(match.group(0)):
                matches.append(_Match(match.start(), match.end(), "iban"))
        for match in _SSN.finditer(text):
            if _ssn_context_ok(context, text, match.start(), match.end()):
                matches.append(_Match(match.start(), match.end(), "ssn"))
    for rule in custom_rules:
        for match in rule.pattern.finditer(text):
            if match.end() > match.start():
                matches.append(_Match(match.start(), match.end(), rule.name))
    return matches


def _resolve_overlaps(matches: list[_Match]) -> list[_Match]:
    """Greedy longest-match-first resolution so ``::ffff:10.0.0.1`` is one IPv6 match."""
    ordered = sorted(matches, key=lambda m: (m.start, -(m.end - m.start)))
    resolved: list[_Match] = []
    for match in ordered:
        if resolved and match.start < resolved[-1].end:
            continue
        resolved.append(match)
    return resolved


def _apply_mode(value: str, kind: str, mode: str, config: RedactionConfig) -> str:
    if mode == "redact":
        return REDACTED_TEMPLATE.format(kind=kind)
    if mode == "mask":
        if len(value) <= 4:
            return REDACTED_TEMPLATE.format(kind=kind)
        return "*" * (len(value) - 4) + value[-4:]
    if mode == "hash":
        if config.hash_pepper is None:
            raise RedactionError("hash mode requires hash_pepper")
        digest = hmac.new(config.hash_pepper, value.encode(), hashlib.sha256).hexdigest()
        return f"h_{digest[:16]}"
    if mode == "allow":
        return value
    raise RedactionError(f"unknown mode: {mode}")


def _redact_string(text: str, path: str, config: RedactionConfig, findings: dict[str, int]) -> str:
    matches = _resolve_overlaps(_raw_matches(text, path, config.custom_rules))
    if not matches:
        return text
    parts: list[str] = []
    last = 0
    for match in matches:
        mode = "allow" if config.path_allowed(path) else config.mode_for(match.kind)
        if mode == "allow":
            continue
        parts.append(text[last : match.start])
        parts.append(_apply_mode(text[match.start : match.end], match.kind, mode, config))
        last = match.end
        findings[match.kind] = findings.get(match.kind, 0) + 1
    parts.append(text[last:])
    return "".join(parts)


def _sensitive_replacement(
    value: Any, path: str, config: RedactionConfig, findings: dict[str, int]
) -> Any:
    if config.path_allowed(path):
        return _walk(value, path, 1, config, findings)
    mode = config.mode_for("sensitive")
    if mode == "allow":
        return _walk(value, path, 1, config, findings)
    findings["sensitive"] = findings.get("sensitive", 0) + 1
    if mode == "hash" and isinstance(value, str):
        return _apply_mode(value, "sensitive", mode, config)
    return REDACTED_TEMPLATE.format(kind="sensitive")


def _walk(
    value: Any, path: str, depth: int, config: RedactionConfig, findings: dict[str, int]
) -> Any:
    if depth > config.max_depth:
        raise RedactionError(f"maximum redaction depth ({config.max_depth}) exceeded at {path}")
    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            child_path = f"{path}.{key_text}" if path else key_text
            if is_sensitive_key(key_text):
                result[key] = _sensitive_replacement(item, child_path, config, findings)
            else:
                result[key] = _walk(item, child_path, depth + 1, config, findings)
        return result
    if isinstance(value, (list, tuple)):
        return [
            _walk(item, f"{path}[{index}]", depth + 1, config, findings)
            for index, item in enumerate(value)
        ]
    if isinstance(value, str):
        return _redact_string(value, path, config, findings)
    return value


def redact_json(value: Any, config: RedactionConfig | None = None) -> RedactionResult:
    """Recursively redact a structured value; returns the redacted value and findings."""
    resolved = config or RedactionConfig()
    findings: dict[str, int] = {}
    redacted = _walk(value, "", 0, resolved, findings)
    return RedactionResult(value=redacted, findings=findings)
