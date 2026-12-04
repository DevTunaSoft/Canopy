#!/usr/bin/env python3
"""Dependency-free checks for Canopy's initial engineering contract.

Two stages, both run by the ``foundation`` CI job:

``validate``
    Required files, the README tagline and local Markdown links resolve.
``run_gates``
    The synthetic LacOS gates that had no other caller. Each is a
    deterministic, offline script that exits 0 on a clean tree; running them
    here gives them the CI edge they never had. Wiring a gate into this list is
    the whole change that buys it CI coverage, because the workflow already
    runs this file.

Keep the gate list small and the gates fast: this stage runs on every push.
"""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = (
    "README.md",
    "AGENTS.md",
    "docs/ARCHITECTURE.md",
    "docs/QUALITY.md",
    "docs/ROADMAP.md",
)
LOCAL_LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")

# One entry per wired gate: (label, script relative to the repo root, argv tail).
# Every script here is offline, writes only its own committed evidence artifact
# and exits non-zero on a real contract violation.
GATES = (
    ("atomic-update fixtures",
     "tools/lacos_atomic_updates/fixture_gate.py", ()),
    ("app-isolation contract",
     "tools/lacos_app_isolation/run_contract_checks.py", ()),
    ("backup-recovery contract",
     "tools/lacos_backup_recovery/run_contract_checks.py", ()),
    ("software-center cards",
     "tools/lacos_software_center/check_center.py", ("verify",)),
    ("software sources",
     "tools/lacos_sources/check_sources.py", ("verify",)),
)
GATE_TIMEOUT_SECONDS = 120.0


def validate(root=ROOT):
    errors = []
    root_resolved = root.resolve()
    for relative in REQUIRED:
        path = root / relative
        if not path.is_file():
            errors.append(f"Missing required file: {relative}")
            continue
        content = path.read_text(encoding="utf-8")
        if not content.strip():
            errors.append(f"Empty required file: {relative}")
        for match in LOCAL_LINK.finditer(content):
            target = match.group(1).split("#", 1)[0].strip()
            if not target or target.startswith(("https://", "http://", "mailto:")):
                continue
            candidate = path.parent / target
            try:
                resolved = candidate.resolve()
                exists = candidate.exists()
                in_repo = resolved.is_relative_to(root_resolved)
            except (OSError, RuntimeError, ValueError):
                # Symlink loops, device names and malformed paths fail closed.
                exists, in_repo = False, False
            if not exists or not in_repo:
                errors.append(f"Broken relative link in {relative}: {target}")
    readme = root / "README.md"
    if readme.exists() and "The Familiar Feel. The Freedom of Linux." not in readme.read_text(encoding="utf-8"):
        errors.append("README missing current Canopy tagline")
    return errors


def run_gates(root=ROOT, gates=GATES, timeout=GATE_TIMEOUT_SECONDS):
    """Run each wired gate; return one error string per gate that failed."""
    errors = []
    for label, script, arguments in gates:
        path = root / script
        if not path.is_file():
            errors.append(f"{label}: {script} is missing")
            continue
        argv = [sys.executable, str(path), *arguments]
        try:
            completed = subprocess.run(
                argv, cwd=str(root), timeout=timeout,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"{label}: could not run {script} ({exc})")
            continue
        if completed.returncode != 0:
            output = (completed.stdout + completed.stderr).decode(
                "utf-8", "replace").strip().splitlines()
            tail = " | ".join(line.strip() for line in output[-4:] if line.strip())
            errors.append(f"{label}: {script} exited {completed.returncode}"
                          + (f" - {tail}" if tail else ""))
    return errors


if __name__ == "__main__":
    issues = validate() + run_gates()
    for issue in issues:
        print("FAIL:", issue, file=sys.stderr)
    if issues:
        sys.exit(1)
    print("PASS: foundation files, tagline, local Markdown links and %d synthetic gates"
          % len(GATES))
