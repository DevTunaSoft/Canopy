"""Caller-rooted software-source health executor (re-export only)."""
from .executor import (
    HealthEvidence,
    HealthResult,
    HealthSnapshot,
    REASON_CODES,
    SCHEMA,
    STATES,
    SourceHealthError,
    SourceHealthExecutor,
    digest_catalog,
    main,
    source_key,
)

__all__ = (
    "HealthEvidence",
    "HealthResult",
    "HealthSnapshot",
    "REASON_CODES",
    "SCHEMA",
    "STATES",
    "SourceHealthError",
    "SourceHealthExecutor",
    "digest_catalog",
    "main",
    "source_key",
)
