"""Policy specification schema (v1) with path-aware validation.

A policy is a versioned YAML or JSON document::

    id: high_value_refund_requires_approval
    name: High-value refunds need approval
    version: 3
    stage: pre_execution
    when: >-
      decision.type == "refund" && decision.amount_usd > 500 &&
      agent.risk_class in ["high", "critical"]
    then:
      action: require_approval
      approvers: {role: "finance_approver", min: 1, not_same_as: "requester"}
      sla_minutes: 60
      on_timeout: deny
    fail_mode: closed
    control: {framework: "eu_ai_act", ref: "Art.14"}

Invalid documents raise :class:`PolicySpecError` with one :class:`PolicyIssue`
per problem, each carrying a dotted path such as ``then.approvers.role`` or
``when`` so the Policy Studio can point at the offending field.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .cel import CelEngine, PolicyCelError

PolicyActionName = Literal["allow", "deny", "require_approval", "redact"]
PolicyStage = Literal["pre_execution", "post_hoc"]
FailMode = Literal["open", "closed"]
TimeoutAction = Literal["deny", "allow", "escalate"]
RiskClass = Literal["minimal", "limited", "high", "unacceptable", "standard"]
RedactMode = Literal["mask", "remove"]

MAX_SPEC_BYTES = 64 * 1024
MAX_WHEN_CHARS = 2000

_ID_PATTERN = r"^[a-z][a-z0-9_]{2,63}$"
_ROLE_PATTERN = r"^[a-z][a-z0-9_]{1,63}$"
_FRAMEWORK_PATTERN = r"^[a-z][a-z0-9_]{1,63}$"
_TAG_PATTERN = r"^[a-z0-9][a-z0-9:_-]{0,63}$"
_FIELD_PATH_PATTERN = r"^[A-Za-z_][A-Za-z0-9_.\[\]-]{0,127}$"
_ACTION_TAGS = frozenset({"allow", "deny", "require_approval", "redact"})


@dataclass(frozen=True)
class PolicyIssue:
    """One validation failure, addressable by dotted path."""

    path: str
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "code": self.code, "message": self.message}


class PolicySpecError(ValueError):
    """Raised when a policy document fails schema or expression validation."""

    def __init__(self, issues: list[PolicyIssue]) -> None:
        self.issues = tuple(issues)
        summary = "; ".join(f"{issue.path or '$'}: {issue.message}" for issue in issues)
        super().__init__(f"invalid policy spec: {summary}")

    def to_errors(self) -> list[dict[str, str]]:
        return [issue.to_dict() for issue in self.issues]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApproversSpec(_Strict):
    """Who may decide an approval request created by a policy."""

    role: str = Field(min_length=2, max_length=64, pattern=_ROLE_PATTERN)
    min: int = Field(default=1, ge=1, le=10)
    not_same_as: Literal["requester"] | None = "requester"


class AllowAction(_Strict):
    action: Literal["allow"]
    reason: str | None = Field(default=None, max_length=500)


class DenyAction(_Strict):
    action: Literal["deny"]
    reason: str = Field(default="policy_denied", min_length=1, max_length=500)


class RequireApprovalAction(_Strict):
    action: Literal["require_approval"]
    approvers: ApproversSpec
    sla_minutes: int = Field(default=60, ge=1, le=43_200)
    on_timeout: TimeoutAction | None = None
    reason: str = Field(default="approval_required", min_length=1, max_length=500)


class RedactAction(_Strict):
    action: Literal["redact"]
    fields: list[str] = Field(min_length=1, max_length=50)
    mode: RedactMode = "mask"
    reason: str = Field(default="redacted_by_policy", min_length=1, max_length=500)

    @model_validator(mode="after")
    def _valid_fields(self) -> RedactAction:
        seen: set[str] = set()
        for index, field in enumerate(self.fields):
            if not re.fullmatch(_FIELD_PATH_PATTERN, field):
                raise ValueError(f"fields[{index}]: invalid field path {field!r}")
            if field in seen:
                raise ValueError(f"fields[{index}]: duplicate field path {field!r}")
            seen.add(field)
        return self


ThenAction = Annotated[
    AllowAction | DenyAction | RequireApprovalAction | RedactAction,
    Field(discriminator="action"),
]


class ControlRef(_Strict):
    """Maps a policy to a compliance framework control."""

    framework: str = Field(min_length=2, max_length=64, pattern=_FRAMEWORK_PATTERN)
    ref: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._§/()-]*$")


class PolicySpec(_Strict):
    """A complete, immutable policy version."""

    id: str = Field(pattern=_ID_PATTERN)
    name: str = Field(min_length=1, max_length=200)
    version: int = Field(default=1, ge=1, le=1_000_000)
    priority: int = Field(default=100, ge=0, le=10_000)
    stage: PolicyStage = "pre_execution"
    when: str = Field(min_length=1, max_length=MAX_WHEN_CHARS)
    then: ThenAction
    on_timeout: TimeoutAction | None = None
    fail_mode: FailMode = "closed"
    control: ControlRef | None = None
    description: str | None = Field(default=None, max_length=2000)
    tags: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("when")
    @classmethod
    def _when_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("expression must not be blank")
        return value

    @field_validator("tags")
    @classmethod
    def _valid_tags(cls, tags: list[str]) -> list[str]:
        seen: set[str] = set()
        for index, tag in enumerate(tags):
            if not re.fullmatch(_TAG_PATTERN, tag):
                raise ValueError(f"tags[{index}]: invalid tag {tag!r}")
            if tag in seen:
                raise ValueError(f"tags[{index}]: duplicate tag {tag!r}")
            seen.add(tag)
        return tags

    @model_validator(mode="after")
    def _semantics(self) -> PolicySpec:
        if self.on_timeout is not None:
            action = self.then
            if not isinstance(action, RequireApprovalAction):
                raise ValueError("on_timeout: only valid for require_approval actions")
            if action.on_timeout is not None and action.on_timeout != self.on_timeout:
                raise ValueError(
                    "on_timeout: top-level and then.on_timeout disagree; set it in one place"
                )
        return self

    @property
    def effective_on_timeout(self) -> TimeoutAction:
        """Timeout action for approval flows (defaults to deny)."""
        if isinstance(self.then, RequireApprovalAction):
            return self.then.on_timeout or self.on_timeout or "deny"
        return "deny"


def _format_loc(loc: tuple[int | str, ...]) -> str:
    path = ""
    for part in loc:
        if isinstance(part, int):
            path += f"[{part}]"
        elif path:
            path += f".{part}"
        else:
            path = str(part)
    return path


def _from_validation_error(exc: ValidationError) -> list[PolicyIssue]:
    issues: list[PolicyIssue] = []
    for error in exc.errors(include_url=False):
        loc = tuple(error.get("loc", ()))
        message = str(error.get("msg", "invalid value"))
        code = str(error.get("type", "value_error"))
        # For tagged unions Pydantic includes the branch tag in loc
        # (``then.deny.reason``); drop it so paths match the document shape.
        if len(loc) >= 2 and loc[0] == "then" and loc[1] in _ACTION_TAGS:
            loc = (loc[0], *loc[2:])
        if code == "union_tag_invalid":
            loc = (*loc[:1], "action")
        issues.append(PolicyIssue(path=_format_loc(loc), code=code, message=message))
    return issues


def validate_policy_spec(
    data: Mapping[str, Any],
    *,
    cel: CelEngine | None = None,
) -> PolicySpec:
    """Validate a raw policy mapping, including CEL compilation of ``when``."""
    if not isinstance(data, Mapping):
        raise PolicySpecError(
            [PolicyIssue(path="$", code="not_an_object", message="policy must be a mapping")]
        )
    try:
        spec = PolicySpec.model_validate(dict(data))
    except ValidationError as exc:
        raise PolicySpecError(_from_validation_error(exc)) from exc
    engine = cel or CelEngine()
    try:
        engine.compile(spec.when)
    except PolicyCelError as exc:
        raise PolicySpecError(
            [PolicyIssue(path="when", code=exc.code, message=exc.detail)]
        ) from exc
    return spec


def load_policy_yaml(text: str, *, cel: CelEngine | None = None) -> PolicySpec:
    """Parse one YAML policy document and validate it."""
    if len(text.encode("utf-8")) > MAX_SPEC_BYTES:
        raise PolicySpecError(
            [
                PolicyIssue(
                    path="$",
                    code="too_large",
                    message=f"policy document exceeds {MAX_SPEC_BYTES} bytes",
                )
            ]
        )
    try:
        documents = list(yaml.safe_load_all(text))
    except yaml.YAMLError as exc:
        raise PolicySpecError(
            [PolicyIssue(path="$", code="invalid_yaml", message=f"invalid YAML: {exc}")]
        ) from exc
    if len(documents) != 1:
        raise PolicySpecError(
            [
                PolicyIssue(
                    path="$",
                    code="document_count",
                    message=f"expected exactly one YAML document, found {len(documents)}",
                )
            ]
        )
    data = documents[0]
    if not isinstance(data, dict):
        raise PolicySpecError(
            [PolicyIssue(path="$", code="not_an_object", message="policy must be a mapping")]
        )
    return validate_policy_spec(data, cel=cel)


def load_policy_file(path: str | Path, *, cel: CelEngine | None = None) -> PolicySpec:
    """Read and validate a YAML/JSON policy file (size-capped before parsing)."""
    file_path = Path(path)
    if file_path.stat().st_size > MAX_SPEC_BYTES:
        raise PolicySpecError(
            [
                PolicyIssue(
                    path="$",
                    code="too_large",
                    message=f"policy document exceeds {MAX_SPEC_BYTES} bytes",
                )
            ]
        )
    return load_policy_yaml(file_path.read_text(encoding="utf-8"), cel=cel)
