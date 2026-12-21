"""SDK error types.

Fail modes (DESIGN §9.1): ``spool`` blocks up to a timeout then raises
``VeritasSpoolFull``; ``open`` drops with a warning; ``closed`` raises
``VeritasUnavailable`` immediately. SDK errors never mask application errors.
"""

from __future__ import annotations


class VeritasError(Exception):
    """Base class for SDK errors."""


class VeritasNotConfigured(VeritasError):
    """The client is missing required configuration (API key, base URL)."""


class VeritasUnavailable(VeritasError):
    """The API is unreachable and the fail mode is ``closed``."""


class VeritasSpoolFull(VeritasError):
    """The durable spool is full and the fail mode is ``spool`` (after blocking)."""
