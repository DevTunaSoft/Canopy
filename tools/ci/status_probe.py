#!/usr/bin/env python3
"""Single authority for the ``canopy-status`` binary the Python contract measures.

``tests/test_c100_status_probe_contract.py`` and ``tests/test_c100_volume_parity.py``
both drive the real Rust binary against fixture trees.  Until now each module
resolved the binary on its own and turned "not built" into ``skipUnless``: on
the merged trunk both modules reported ``OK (skipped=20)``, so ``#1092``'s
rewrite of ``snapshot.rs``/``main.rs`` could ship while the Python half of the
wire contract ran nowhere.

This module turns that into one verdict with three states:

* **evidence** — ``debug``, ``release`` or an explicit ``CANOPY_STATUS_BIN``
  binary exists and is not older than the crate sources;
* **no cargo** — this host genuinely cannot build the crate.  That is a host
  fact, so the contract may skip, and the skip reason names the paths searched;
* **defect** — cargo resolves and the binary is absent, stale, or the override
  names nothing.  ``contract_problems()`` returns a message for each of these,
  so a quiet skip is no longer representable.

``GITHUB_ACTIONS=true`` narrows the second state: on the gate image a missing
toolchain is a defect, not a host fact, because that is the machine whose green
verdict this contract exists to earn.  ``CANOPY_REQUIRE_STATUS_PROBE=1`` says
the same for a non-Actions CI.

Build it with ``tools/ci/build_status_probe.py`` (the foundation gate runs it
before the suite) or ``tools/ci/run_status_probe_contract.py`` (build, then run
both modules).  Neither test module builds anything: a test that builds what it
asserts can hide an absent binary by rebuilding it, and then the failure the
contract exists to report never appears.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
CRATE_REL = Path("rust") / "canopy-status"
ENV_OVERRIDE = "CANOPY_STATUS_BIN"
ENV_REQUIRE = "CANOPY_REQUIRE_STATUS_PROBE"
CI_ENV = "GITHUB_ACTIONS"

# "no cargo" is the only reason a skip is an honest answer.  Everything else
# is a defect with a named fix.
SKIP_KIND = "no-cargo"

SOURCE_GLOBS = (
    "Cargo.toml",
    "Cargo.lock",
    "build.rs",
    "src/*.rs",
    "src/**/*.rs",
    "tests/*.rs",
    "tests/**/*.rs",
)


def _root(root: Path | str | None = None) -> Path:
    return Path(root) if root is not None else DEFAULT_ROOT


def crate_path(root: Path | str | None = None) -> Path:
    return _root(root) / CRATE_REL


def _executable(base: str) -> str:
    return base + ".exe" if os.name == "nt" else base


def binary_name() -> str:
    return _executable("canopy-status")


def source_files(crate: Path) -> tuple[Path, ...]:
    """Every file a rebuild of this crate depends on, sorted, without duplicates."""
    found: set[Path] = set()
    for pattern in SOURCE_GLOBS:
        for path in crate.glob(pattern):
            if path.is_file():
                found.add(path)
    return tuple(sorted(found))


def find_cargo(environ: Mapping[str, str] | None = None) -> Path | None:
    """Locate cargo without assuming it is on ``PATH``.

    The Canopy host keeps the toolchain in ``$HOME/.cargo/bin`` and several
    shells do not export it, so a ``shutil.which`` miss is not a missing
    toolchain.  ``$CARGO``, ``PATH``, ``$CARGO_HOME/bin`` and
    ``$HOME/.cargo/bin`` are all checked, in that order.
    """
    env = os.environ if environ is None else environ
    name = _executable("cargo")
    candidates: list[Path] = []
    explicit = env.get("CARGO")
    if explicit:
        candidates.append(Path(explicit))
    on_path = shutil.which(name, path=env.get("PATH"))
    if on_path:
        candidates.append(Path(on_path))
    cargo_home = env.get("CARGO_HOME")
    if cargo_home:
        candidates.append(Path(cargo_home) / "bin" / name)
    for home_key in ("USERPROFILE", "HOME"):
        home = env.get(home_key)
        if home:
            candidates.append(Path(home) / ".cargo" / "bin" / name)
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file():
            return candidate
    return None


@dataclass(frozen=True)
class ProbeBinary:
    """What the contract is about to run, and whether that is evidence."""

    path: Path
    kind: str
    reason: str
    cargo: Path | None = None
    newest_source: Path | None = None

    @property
    def ok(self) -> bool:
        """True only when this is a binary the contract can actually exercise."""
        return self.kind in ("debug", "release", "override")

    @property
    def is_skip(self) -> bool:
        return self.kind == SKIP_KIND


def _stale(binary: Path, sources: tuple[Path, ...]) -> Path | None:
    """Return the newest source that is newer than ``binary``, or None."""
    if not sources:
        return None
    newest = max(sources, key=lambda path: path.stat().st_mtime)
    try:
        built = binary.stat().st_mtime
    except OSError:
        return newest
    return newest if newest.stat().st_mtime > built else None


def resolve(
    root: Path | str | None = None,
    environ: Mapping[str, str] | None = None,
) -> ProbeBinary:
    """Resolve the probe binary and classify why it is (not) usable."""
    env = os.environ if environ is None else environ
    crate = crate_path(root)
    if not (crate / "Cargo.toml").is_file():
        return ProbeBinary(
            crate.parent / "target" / "debug" / binary_name(),
            "crate-absent",
            f"the crate this contract pins is absent: {crate}/Cargo.toml does not exist; "
            "the status contract measures a binary that nobody can build",
        )
    sources = source_files(crate)
    build_hint = (
        f"cargo build --locked --manifest-path {crate / 'Cargo.toml'} "
        "(or python tools/ci/build_status_probe.py)"
    )

    override = env.get(ENV_OVERRIDE)
    if override:
        path = Path(override)
        if path.is_file():
            return ProbeBinary(path, "override", f"{ENV_OVERRIDE} names {path}", newest_source=None)
        return ProbeBinary(
            path,
            "override-missing",
            f"{ENV_OVERRIDE}={override} names a file that does not exist: an override "
            "that points at nothing is a defect, not a reason to skip",
        )

    cargo = find_cargo(env)
    for profile in ("debug", "release"):
        candidate = crate.parent / "target" / profile / binary_name()
        if not candidate.is_file():
            continue
        newest = _stale(candidate, sources)
        if newest is not None:
            return ProbeBinary(
                candidate,
                "stale",
                f"{candidate} is older than {newest} ({candidate.stat().st_mtime:.0f} < "
                f"{newest.stat().st_mtime:.0f}): the binary does not reflect this tree; "
                f"rebuild with {build_hint}",
                cargo,
                newest,
            )
        return ProbeBinary(candidate, profile, f"canopy-status {profile} binary: {candidate}", cargo)

    default = crate.parent / "target" / "debug" / binary_name()
    if cargo is None:
        return ProbeBinary(
            default,
            SKIP_KIND,
            f"no cargo on this host (checked $CARGO, PATH, $CARGO_HOME/bin and "
            f"$HOME/.cargo/bin): the crate at {crate} cannot be built here, so the "
            "contract is skipped rather than passed",
        )
    return ProbeBinary(
        default,
        "absent",
        f"cargo is installed ({cargo}) but {default} does not exist: the crate sources "
        f"are present and the binary was never built; run {build_hint}",
        cargo,
    )


def contract_problems(
    probe: ProbeBinary,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """Reasons this probe state is a defect; empty is a runnable or honest state.

    A no-cargo host is honest only when we are not the gate: the Actions job
    and any CI that sets ``CANOPY_REQUIRE_STATUS_PROBE=1`` must be able to
    build the crate, or the contract would be silent exactly where it matters.
    """
    env = os.environ if environ is None else environ
    if probe.kind == SKIP_KIND:
        required = str(env.get(CI_ENV, "")).strip().lower() in ("true", "1") or str(
            env.get(ENV_REQUIRE, "")).strip() == "1"
        if required:
            return [
                "this is a gate host, so a missing toolchain is a defect and not a host "
                f"fact: {probe.reason}"
            ]
        return []
    if probe.ok:
        return []
    return [probe.reason]


def build(
    root: Path | str | None = None,
    *,
    profile: str = "debug",
    timeout: float = 600.0,
    environ: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run ``cargo build`` for the crate; does not hide a non-zero exit."""
    env = dict(os.environ if environ is None else environ)
    cargo = find_cargo(env)
    if cargo is None:
        raise RuntimeError("cargo is not installed on this host")
    crate = crate_path(root)
    argv = [str(cargo), "build", "--locked", "--manifest-path", str(crate / "Cargo.toml")]
    if profile == "release":
        argv.append("--release")
    env.setdefault("CARGO_TERM_COLOR", "never")
    return subprocess.run(
        argv,
        cwd=str(crate),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        env=env,
    )
