#!/usr/bin/env python3
"""Build the ``canopy-status`` probe the Python wire contract measures.

The foundation job (``tools/check_foundation.py``) runs this before the suite,
so the contract in ``tests/test_c100_status_probe_contract.py`` and
``tests/test_c100_volume_parity.py`` executes against a binary this tree
produced instead of reporting ``OK (skipped=20)``.

Verdicts, in the words of ``tools/ci/status_probe.py``:

* binary or override already usable, crate absent, or this host has no cargo
  and is not a gate host -- exit 0, and the reason is printed;
* cargo resolves and the build fails, the binary is still absent/stale after
  the build, or a gate host has no toolchain -- exit 1 naming the fix.

A no-cargo developer host is allowed to skip; the Actions job is not, because
``status_probe.contract_problems()`` treats ``GITHUB_ACTIONS=true`` as "this
machine's green verdict is the one the contract exists to earn".
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

if __package__ in (None, ""):  # direct execution: put the repo root on sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.ci import status_probe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="build_status_probe.py", description=__doc__)
    parser.add_argument("--root", type=Path, default=status_probe.DEFAULT_ROOT)
    parser.add_argument("--profile", choices=("debug", "release"), default="debug")
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args(argv)
    root = args.root.resolve()

    probe = status_probe.resolve(root)
    if probe.kind == "override":
        print(f"status-probe-build: provided {probe.path} ({status_probe.ENV_OVERRIDE})")
        return 0
    if probe.kind in ("crate-absent", "override-missing"):
        for problem in status_probe.contract_problems(probe):
            print(f"FAIL: status-probe-build: {problem}")
        return 1

    cargo = probe.cargo
    if cargo is None:
        problems = status_probe.contract_problems(probe)
        for problem in problems:
            print(f"FAIL: status-probe-build: {problem}")
        if problems:
            return 1
        print(f"status-probe-build: SKIPPED — {probe.reason}")
        return 0

    started = time.monotonic()
    completed = status_probe.build(root, profile=args.profile, timeout=args.timeout)
    elapsed = time.monotonic() - started
    if completed.returncode != 0:
        print(f"FAIL: status-probe-build: cargo exited {completed.returncode} "
              f"after {elapsed:.1f}s")
        tail = (completed.stderr or completed.stdout or "").strip().splitlines()[-25:]
        for line in tail:
            print(f"    {line}")
        return 1

    after = status_probe.resolve(root)
    problems = status_probe.contract_problems(after)
    if problems:
        for problem in problems:
            print(f"FAIL: status-probe-build: {problem}")
        return 1
    if not after.ok:  # pragma: no cover - contract_problems already refused these
        print(f"FAIL: status-probe-build: {after.reason}")
        return 1
    print(f"status-probe-build: built {after.path} ({after.kind}) in {elapsed:.1f}s "
          f"with {cargo}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
