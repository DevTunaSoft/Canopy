#!/usr/bin/env python3
"""Canopy's foundation gate: repository shape **and** the suite CI runs.

``python tools/check_foundation.py`` is the single command the ``foundation``
job runs, and it prints ``PASS`` only when every step of that job passed:

1. shape: the required documents exist, are non-empty, every local Markdown
   link resolves inside the repository, and the README keeps the tagline;
2. FOSS evidence: ``tools/check_foss_evidence.py`` verifies LICENSE,
   LICENSE.GPL-3.0, NOTICE and SBOM.json;
3. FOSS evidence tests: ``test_foss_evidence.py``;
4. protected asset pins: ``tools/protected_asset_guard.py verify`` and
   ``selftest``;
5. fault-injection regressions: ``test_ci_fault_injection_regressions.py``;
6. the full ``python -m unittest discover -s tests -v`` suite, from the
   repository root, with no extra skip filters.

A step that needs a build or a binary stays a named skip with its reason; a
suite that runs zero tests or skips every test is not a pass.

``--shape-only`` runs step 1 and prints ``SHAPE PASS (suite not run)``. That
verdict is deliberately different from ``PASS`` and must never be reported as
green CI.

Exit status: 0 only for a full ``PASS`` (or ``SHAPE PASS`` under
``--shape-only``); 1 for any shape error, failed step, or empty suite.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = (
    "README.md",
    "AGENTS.md",
    "docs/ARCHITECTURE.md",
    "docs/QUALITY.md",
    "docs/ROADMAP.md",
)
TAGLINE = "The Familiar Feel. The Freedom of Linux."
LOCAL_LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")

SHAPE_PASS_ONLY = "SHAPE PASS (suite not run)"
SHAPE_FAIL_ONLY = "SHAPE FAIL (suite not run)"
SUITE_DIR = "tests"
SUITE_PATTERN = "test*.py"


def validate(root=ROOT):
    """Shape checks: required files, non-empty, local links, tagline."""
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
    if readme.exists() and TAGLINE not in readme.read_text(encoding="utf-8"):
        errors.append("README missing current Canopy tagline")
    return errors


# --------------------------------------------------------------------------
# Steps: the foundation job, in order.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """One command of the foundation job."""

    name: str
    argv: tuple[str, ...]
    kind: str = "cli"  # "cli" or "unittest"


@dataclass
class StepResult:
    step: Step
    returncode: int
    output: str
    seconds: float
    log_path: Path | None = None


def foundation_steps(root: Path, python: str | None = None) -> tuple[Step, ...]:
    """The foundation job after the shape step, in the order the workflow runs them."""
    py = python or sys.executable
    tools = root / "tools"
    return (
        Step("foss-evidence", (py, str(tools / "check_foss_evidence.py"), "--root", ".")),
        Step(
            "foss-evidence-tests",
            (py, "-m", "unittest", "discover", "-s", SUITE_DIR, "-p", "test_foss_evidence.py", "-v"),
            "unittest",
        ),
        Step("asset-pins", (py, str(tools / "protected_asset_guard.py"), "verify", "--root", ".")),
        Step("asset-pin-selftest", (py, str(tools / "protected_asset_guard.py"), "selftest")),
        Step(
            "fault-injection",
            (
                py,
                "-m",
                "unittest",
                "discover",
                "-s",
                SUITE_DIR,
                "-p",
                "test_ci_fault_injection_regressions.py",
                "-v",
            ),
            "unittest",
        ),
        Step(
            "suite",
            (py, "-m", "unittest", "discover", "-s", SUITE_DIR, "-p", SUITE_PATTERN, "-v"),
            "unittest",
        ),
    )


def run_step(step: Step, cwd: Path, log_dir: Path | None = None, echo=None) -> StepResult:
    """Run one step with ``cwd`` set, capturing its output; never raises on failure."""
    started = time.monotonic()
    log_path = None
    if log_dir is not None:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", step.name)
        log_path = Path(log_dir) / f"{safe}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
    chunks: list[str] = []
    handle = log_path.open("w", encoding="utf-8", newline="\n") if log_path else None
    try:
        proc = subprocess.Popen(
            list(step.argv),
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            chunks.append(line)
            if handle is not None:
                handle.write(line)
            if echo is not None:
                echo(line.rstrip("\n"))
        returncode = proc.wait()
    except OSError as exc:  # missing interpreter or tool file
        chunks.append(f"{exc}\n")
        if handle is not None:
            handle.write(f"{exc}\n")
        returncode = 127
    finally:
        if handle is not None:
            handle.close()
    return StepResult(step, returncode, "".join(chunks), time.monotonic() - started, log_path)


# --------------------------------------------------------------------------
# Reading unittest's output
# --------------------------------------------------------------------------

RAN_RE = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
OK_RE = re.compile(r"^OK(?: \(skipped=(\d+)\))?\s*$", re.MULTILINE)
FAILED_RE = re.compile(r"^FAILED \(([^)]*)\)\s*$", re.MULTILINE)
SEPARATOR_RE = re.compile(r"^=+\s*$")
SKIP_RE = re.compile(
    r"^(?P<name>\S.*?) \((?P<dotted>[^()]+)\)(?: \[[^\]]*\])? \.\.\. skipped\s*(?P<reason>.*)$",
    re.MULTILINE,
)


@dataclass
class SuiteReport:
    ran: int | None = None
    skipped: int = 0
    ok: bool = False
    failures: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    skips: list[tuple[str, str]] = field(default_factory=list)
    blocks: list[str] = field(default_factory=list)
    summary: str = ""

    @property
    def failing(self) -> list[str]:
        """Every failing test, failures first, without duplicates."""
        result = list(self.failures)
        result.extend(name for name in self.errors if name not in result)
        return result


def _failure_blocks(output: str) -> list[tuple[str, str, str]]:
    """Return ``(kind, dotted_name, block_text)`` for each FAIL/ERROR traceback."""
    lines = output.splitlines()
    blocks: list[tuple[str, str, str]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        is_header = index + 1 < len(lines) and lines[index + 1].startswith(("FAIL: ", "ERROR: "))
        if SEPARATOR_RE.match(line) and is_header:
            header = lines[index + 1]
            kind = "FAIL" if header.startswith("FAIL: ") else "ERROR"
            body = [header]
            cursor = index + 2
            while cursor < len(lines):
                current = lines[cursor]
                if (
                    SEPARATOR_RE.match(current)
                    or current.startswith("Ran ")
                    or FAILED_RE.match(current)
                ):
                    break
                body.append(current)
                cursor += 1
            dotted = header
            if "(" in header and header.rstrip().endswith(")"):
                dotted = header[header.index("(") + 1 : header.rindex(")")].strip()
            blocks.append((kind, dotted, "\n".join(body).rstrip()))
            index = cursor
            continue
        index += 1
    return blocks


def parse_suite(output: str) -> SuiteReport:
    """Read unittest's summary: ran count, named skips, failing tests, verdict."""
    report = SuiteReport()
    ran_matches = RAN_RE.findall(output)
    if ran_matches:
        report.ran = int(ran_matches[-1])
    report.skips = [
        (match.group("dotted").strip(), match.group("reason").strip().strip("'"))
        for match in SKIP_RE.finditer(output)
    ]
    for kind, dotted, block in _failure_blocks(output):
        (report.failures if kind == "FAIL" else report.errors).append(dotted)
        report.blocks.append(block)
    failed_match = FAILED_RE.search(output)
    if failed_match:
        report.summary = failed_match.group(0).strip()
        skipped_match = re.search(r"skipped=(\d+)", failed_match.group(1))
        report.skipped = int(skipped_match.group(1)) if skipped_match else len(report.skips)
        report.ok = False
        return report
    ok_match = OK_RE.search(output)
    if not ok_match:
        report.summary = "no unittest summary line (discovery or import error)"
        report.ok = False
        return report
    report.summary = ok_match.group(0).strip()
    report.skipped = int(ok_match.group(1)) if ok_match.group(1) else len(report.skips)
    if report.ran is None:
        report.summary = "no 'Ran N tests' line (discovery or import error)"
        report.ok = False
    elif report.ran == 0:
        report.summary = "Ran 0 tests: an empty run is not a pass"
        report.ok = False
    elif report.skipped and report.skipped >= report.ran:
        report.summary = (
            f"Ran {report.ran} tests, skipped {report.skipped}: "
            "a suite that skips every test is not a pass"
        )
        report.ok = False
    else:
        report.ok = True
    return report


# --------------------------------------------------------------------------
# The gate
# --------------------------------------------------------------------------


def _describe(report: SuiteReport) -> str:
    parts = [report.summary or "no summary"]
    if report.skips:
        parts.append(f"{len(report.skips)} named skip(s)")
    return " — ".join(parts)


def run_gate(
    root=ROOT,
    *,
    shape_only: bool = False,
    steps: tuple[Step, ...] | None = None,
    runner=run_step,
    log_dir: Path | None = None,
    echo=None,
    out=None,
) -> int:
    """Run the foundation gate and return the process exit code."""
    stream = out if out is not None else sys.stdout

    def say(message: str = "") -> None:
        print(message, file=stream, flush=True)

    say(f"foundation: shape checks and the foundation job steps under {root}")
    shape_errors = validate(root)
    for issue in shape_errors:
        say(f"FAIL: {issue}")
    if shape_errors:
        if shape_only:
            say(SHAPE_FAIL_ONLY)
        else:
            say("FAIL: shape checks failed, so the suite was not run")
            say("FAIL: foundation gate is RED")
        return 1
    say("STEP shape: ok")
    if shape_only:
        say(SHAPE_PASS_ONLY)
        return 0

    if steps is None:
        steps = foundation_steps(root)
    if log_dir is None:
        log_dir = Path(tempfile.mkdtemp(prefix="canopy-foundation-"))

    failed: list[StepResult] = []
    named_skips: list[tuple[str, str]] = []
    suite_ran: int | None = None
    for step in steps:
        result = runner(step, cwd=root, log_dir=log_dir, echo=echo)
        if step.kind == "unittest":
            report = parse_suite(result.output)
            if step.name == "suite" and report.ran is not None:
                suite_ran = report.ran
            named_skips.extend(report.skips)
            healthy = result.returncode == 0 and report.ok
            verdict = "ok" if healthy else "FAILED"
            say(f"STEP {step.name}: {verdict} ({result.seconds:.1f}s) — {_describe(report)}")
        else:
            healthy = result.returncode == 0
            verdict = "ok" if healthy else "FAILED"
            say(f"STEP {step.name}: {verdict} ({result.seconds:.1f}s) — exit {result.returncode}")
        if not healthy:
            failed.append(result)

    for dotted, reason in named_skips:
        say(f"SKIP: {dotted} — {reason or 'no reason recorded'}")

    if failed:
        say("")
        for result in failed:
            if result.step.kind == "unittest":
                report = parse_suite(result.output)
                for dotted in report.failing:
                    say(f"FAIL: {result.step.name}: {dotted}")
                for block in report.blocks:
                    say(block)
                if not report.blocks:
                    say("\n".join(result.output.splitlines()[-25:]))
            else:
                say(f"FAIL: {result.step.name} exited {result.returncode}")
                say("\n".join(result.output.splitlines()[-40:]))
            if result.log_path is not None:
                say(f"log: {result.log_path}")
        say("")
        say(
            f"FAIL: foundation gate is RED ({len(failed)} of {len(steps)} step(s) failed); "
            "do not report this as a passing check"
        )
        return 1

    if suite_ran is None:
        say("FAIL: the suite step reported no test count, so nothing was verified")
        say("FAIL: foundation gate is RED")
        return 1

    say(
        "PASS: foundation files, tagline, local Markdown links, CI evidence steps "
        f"and the full unittest suite ({suite_ran} tests run)"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_foundation.py",
        description="Shape checks plus the same steps the foundation CI job runs.",
    )
    parser.add_argument(
        "--shape-only",
        action="store_true",
        help=f"shape checks only; prints '{SHAPE_PASS_ONLY}' and never a PASS",
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root to verify")
    parser.add_argument("--verbose", action="store_true", help="echo each step's output as it runs")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    echo = None
    if args.verbose:

        def echo(line: str) -> None:
            print(line, flush=True)

    return run_gate(root, shape_only=args.shape_only, echo=echo)


if __name__ == "__main__":
    sys.exit(main())
