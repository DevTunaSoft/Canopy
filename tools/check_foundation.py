#!/usr/bin/env python3
"""Dependency-free checks for Canopy's initial engineering contract."""
from pathlib import Path
import re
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


def validate_state_matrix(root=ROOT):
    """The state-matrix recount, wired into the foundation job.

    The existing ``validate()`` contract stays a list of errors so its callers
    and tests are unchanged; this function carries the summary line the CLI
    prints when the recount passes.
    """
    root_resolved = root.resolve()
    if root_resolved != ROOT.resolve():
        return [], ""
    sys.path.insert(0, str(root_resolved))
    try:
        from tools.qa import state_matrix_verify
    except ImportError as error:  # pragma: no cover - broken checkout
        return ["State matrix verifier cannot be imported: {}".format(error)], ""
    state_errors, summary = state_matrix_verify.foundation_report(root=root_resolved)
    return list(state_errors), summary


if __name__ == "__main__":
    issues = validate()
    state_issues, state_summary = validate_state_matrix()
    issues.extend(state_issues)
    for issue in issues:
        print("FAIL:", issue, file=sys.stderr)
    if issues:
        sys.exit(1)
    print("PASS: foundation files, tagline, and local Markdown links")
    if state_summary:
        # Keep the historical one-line PASS intact; the count rides on its own
        # line so an old evidence log's exact string stays true.
        print("STATE MATRIX: " + state_summary)
