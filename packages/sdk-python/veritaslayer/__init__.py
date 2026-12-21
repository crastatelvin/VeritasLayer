"""VeritasLayer Python SDK.

Captures traces, spans and decisions, redacts them locally, and delivers them to
the VeritasLayer API through a durable spool.
"""

from .client import SpanHandle, VeritasClient
from .config import Config, ConfigError
from .decorators import AuditTrace
from .errors import (
    VeritasError,
    VeritasNotConfigured,
    VeritasSpoolFull,
    VeritasUnavailable,
)
from .redaction import (
    CustomRule,
    RedactionConfig,
    RedactionError,
    RedactionResult,
    redact_json,
)

__version__ = "2.0.0"

__all__ = [
    "AuditTrace",
    "Config",
    "ConfigError",
    "CustomRule",
    "RedactionConfig",
    "RedactionError",
    "RedactionResult",
    "SpanHandle",
    "VeritasClient",
    "VeritasError",
    "VeritasNotConfigured",
    "VeritasSpoolFull",
    "VeritasUnavailable",
    "__version__",
    "redact_json",
]
