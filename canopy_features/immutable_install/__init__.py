"""Caller-rooted immutable install/rollback executor (re-export only)."""

from .executor import (
    ImmutableInstallExecutor,
    ImmutableInstallError,
    InstallBundle,
    InstallResult,
    InstallSnapshot,
    REASON_CODES,
    SCHEMA,
    STATES,
    digest_install_source,
    install_key,
    main,
)

__all__ = [
    "ImmutableInstallExecutor",
    "ImmutableInstallError",
    "InstallBundle",
    "InstallResult",
    "InstallSnapshot",
    "REASON_CODES",
    "SCHEMA",
    "STATES",
    "digest_install_source",
    "install_key",
    "main",
]
