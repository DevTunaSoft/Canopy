"""Reconcile reversal of a partially installed set of owned files.

An interrupted install can leave only some of the files an installer owns on
disk. The decision surface here is pure: :func:`plan_rollback` takes frozen
:class:`FileObservation` values and returns a frozen :class:`RollbackPlan`
without touching the filesystem. Only files whose bytes still match the exact
SHA-256 recorded at install time are ever planned for removal; foreign entries
(different bytes, symlinks, directories, oversized or unreadable files) and
missing paths are never removed.

Two thin, explicitly documented I/O boundaries exist because the capability is
inherently about bytes on disk: :func:`observe_owned_file` performs one bounded
read to classify one file, and :func:`apply_rollback` unlinks exactly the paths
the plan names. Both re-check ownership immediately before acting and fail
closed.

It does not poll, run a background service, escalate privilege, open a socket,
read the environment, or keep history, and it removes no parent directory.
Callers supply the owned set; files are never discovered by walking a tree.
Ownership follows the hash-verified model already used by
``tools/register_classic_preview.py`` (``ownership.json`` plus exact-byte
check); this module does not modify that tool, any GUI asset or any package
manager state.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from typing import Sequence, Tuple

MAX_OWNED_FILES = 256
MAX_OWNED_BYTES = 8 * 1024 * 1024
_CHUNK = 64 * 1024
_HASH = re.compile(r"[0-9a-f]{64}\Z")

STATE_OURS = "ours"
STATE_FOREIGN = "foreign"
STATE_MISSING = "missing"
STATES: Tuple[str, ...] = (STATE_OURS, STATE_FOREIGN, STATE_MISSING)


class RollbackError(ValueError):
    """Invalid declaration of owned files or an invalid observation."""


@dataclass(frozen=True)
class OwnedFile:
    """One installer-owned file and the SHA-256 of the bytes it wrote."""

    path: Path
    sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.path, Path):
            raise RollbackError("owned path must be a pathlib.Path")
        if not self.path.is_absolute():
            raise RollbackError("owned path must be absolute")
        if type(self.sha256) is not str or not _HASH.fullmatch(self.sha256):
            raise RollbackError("owned sha256 must be 64 lowercase hex chars")


@dataclass(frozen=True)
class FileObservation:
    """Classification of one owned file, as seen by the caller or by us."""

    owned: OwnedFile
    state: str

    def __post_init__(self) -> None:
        if not isinstance(self.owned, OwnedFile):
            raise RollbackError("observation needs an OwnedFile")
        if self.state not in STATES:
            raise RollbackError("unknown file state %r" % (self.state,))


@dataclass(frozen=True)
class RollbackPlan:
    """What a partial reversal would remove, and everything it would leave."""

    remove: Tuple[OwnedFile, ...]
    retained: Tuple[Path, ...]
    kept_foreign: Tuple[Path, ...]
    missing: Tuple[Path, ...]
    partial: bool


@dataclass(frozen=True)
class ReconcileResult:
    """What reconciliation observed and actually acted on."""

    removed: Tuple[Path, ...]
    retained: Tuple[Path, ...]
    kept_foreign: Tuple[Path, ...]
    missing: Tuple[Path, ...]
    partial: bool


def _sha256(path: Path) -> str | None:
    """Return the digest of a bounded regular file, or None if unverifiable."""
    try:
        if path.is_symlink() or not path.exists() or not path.is_file():
            return None
        if path.stat().st_size > MAX_OWNED_BYTES:
            return None
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(_CHUNK), b""):
                total += len(chunk)
                if total > MAX_OWNED_BYTES:
                    return None
                digest.update(chunk)
        return digest.hexdigest()
    except (OSError, ValueError):
        # Cannot verify => never remove. Fail closed on unreadable entries.
        return None


def observe_owned_file(owned: OwnedFile) -> FileObservation:
    """Classify one owned file with a single bounded, read-only hash pass.

    This is an I/O boundary. A symlink, directory, oversized, missing or
    unreadable path is reported as ``foreign`` or ``missing``; it is never
    reported as ours, so it can never be removed.
    """
    if not isinstance(owned, OwnedFile):
        raise RollbackError("observe_owned_file needs an OwnedFile")
    try:
        if owned.path.is_symlink():
            return FileObservation(owned, STATE_FOREIGN)
        if not owned.path.exists():
            return FileObservation(owned, STATE_MISSING)
    except OSError:
        return FileObservation(owned, STATE_FOREIGN)
    digest = _sha256(owned.path)
    if digest is None:
        return FileObservation(owned, STATE_FOREIGN)
    return FileObservation(
        owned, STATE_OURS if digest == owned.sha256 else STATE_FOREIGN)


def plan_rollback(observations: Sequence[FileObservation]) -> RollbackPlan:
    """Decide what a partial reversal removes. Pure; no filesystem access.

    ``partial`` is true when at least one owned file still holds our exact
    bytes and at least one other owned path is missing or foreign. A complete
    install (every owned file matches) is left intact for the normal uninstall
    path, and an install with nothing of ours is a no-op.
    """
    if isinstance(observations, (str, bytes)) or not isinstance(
            observations, (tuple, list)):
        raise RollbackError("observations must be a tuple or list")
    if not observations:
        raise RollbackError("owned set must not be empty")
    if len(observations) > MAX_OWNED_FILES:
        raise RollbackError("owned set exceeds the file bound")

    seen = set()
    for observation in observations:
        if not isinstance(observation, FileObservation):
            raise RollbackError("observations must contain FileObservation")
        path = observation.owned.path
        if path in seen:
            raise RollbackError("duplicate owned path")
        seen.add(path)

    ours = sum(1 for item in observations if item.state == STATE_OURS)
    partial = 0 < ours < len(observations)

    remove, retained, foreign, missing = [], [], [], []
    for observation in observations:
        if observation.state == STATE_MISSING:
            missing.append(observation.owned.path)
        elif observation.state == STATE_FOREIGN:
            foreign.append(observation.owned.path)
        elif partial:
            remove.append(observation.owned)
        else:
            retained.append(observation.owned.path)

    return RollbackPlan(
        remove=tuple(remove),
        retained=tuple(retained),
        kept_foreign=tuple(foreign),
        missing=tuple(missing),
        partial=partial,
    )


def apply_rollback(plan: RollbackPlan) -> ReconcileResult:
    """Unlink exactly the files the plan names, re-verifying each first.

    This is an I/O boundary. A file that no longer holds our exact bytes, or
    that cannot be unlinked, is reported under ``kept_foreign`` instead of
    being forced. The re-check narrows the window in which a foreign file
    could be swapped in; a concurrent swap between check and unlink is out of
    scope for this unprivileged, single-user reconciliation.
    """
    if not isinstance(plan, RollbackPlan):
        raise RollbackError("apply_rollback needs a RollbackPlan")
    removed, foreign = [], list(plan.kept_foreign)
    for owned in plan.remove:
        if observe_owned_file(owned).state != STATE_OURS:
            foreign.append(owned.path)
            continue
        try:
            owned.path.unlink()
        except OSError:
            foreign.append(owned.path)
            continue
        removed.append(owned.path)
    return ReconcileResult(
        removed=tuple(removed),
        retained=plan.retained,
        kept_foreign=tuple(foreign),
        missing=plan.missing,
        partial=plan.partial,
    )


def reconcile_partial(owned: Sequence[OwnedFile]) -> ReconcileResult:
    """Reverse a partial install, removing only provably owned files.

    Composes observation, the pure plan and the bounded unlink pass. Callers
    that want the decision without side effects should use
    :func:`plan_rollback` directly.
    """
    if isinstance(owned, (str, bytes)) or not isinstance(owned, (tuple, list)):
        raise RollbackError("owned set must be a tuple or list")
    if not owned:
        raise RollbackError("owned set must not be empty")
    for item in owned:
        if not isinstance(item, OwnedFile):
            raise RollbackError("owned entries must be OwnedFile instances")
    observations = tuple(observe_owned_file(item) for item in owned)
    return apply_rollback(plan_rollback(observations))
