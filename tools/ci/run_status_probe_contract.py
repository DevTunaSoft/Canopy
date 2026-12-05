#!/usr/bin/env python3
"""Build the probe, then run the contract that measures it. One verdict.

This is the honest local form of what the foundation gate does: a build step
(``build_status_probe.py``) followed by the two Python modules that pin the
Rust wire format.  Running the modules alone on a host with cargo and no
binary is a failure by design -- that is the defect this change removes.

    python tools/ci/run_status_probe_contract.py
    python tools/ci/run_status_probe_contract.py --no-build   # assert only

A no-cargo host prints ``SKIPPED`` from the build step and the modules skip
with the same reason; that host cannot produce the evidence, and says so.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):  # direct execution: put the repo root on sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

MODULES = ("tests.test_c100_status_probe_contract", "tests.test_c100_volume_parity")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_status_probe_contract.py", description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="skip the build step and assert the binary is already present and current",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if not args.no_build:
        build = subprocess.run(
            [sys.executable, str(root / "tools" / "ci" / "build_status_probe.py"),
             "--root", str(root), "--timeout", str(args.timeout)],
            cwd=str(root),
            check=False,
        )
        if build.returncode != 0:
            print("FAIL: the probe could not be built, so the contract was not run")
            return build.returncode

    completed = subprocess.run(
        [sys.executable, "-m", "unittest", *MODULES, "-v"],
        cwd=str(root),
        check=False,
    )
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
