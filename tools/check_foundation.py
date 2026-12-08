#!/usr/bin/env python3
"""Canopy's foundation gate: repository shape **and** the suite CI runs.

``python tools/check_foundation.py`` is the single command the ``foundation``
job runs, and it prints ``PASS`` only when every step of that job passed:

1. shape: the required documents exist, are non-empty, every local Markdown
   link resolves inside the repository, and the README keeps the tagline;
2. FOSS evidence: ``tools/check_foss_evidence.py`` verifies LICENSE,
   LICENSE.GPL-3.0, NOTICE and SBOM.json, and compares the SBOM's
   ``generated_for.base_commit`` with this tree's ``git rev-parse HEAD`` (or
   with a dated, recorded accepted base in ``SBOM.accepted-bases.json``);
3. FOSS evidence tests: ``test_foss_evidence.py``;
4. protected asset pins: ``tools/protected_asset_guard.py verify`` and
   ``selftest``;
5. fault-injection regressions: ``test_ci_fault_injection_regressions.py``;
6. status probe: ``tools/ci/build_status_probe.py`` builds ``rust/canopy-status``
   so the Python wire contract (``test_c100_status_probe_contract``,
   ``test_c100_volume_parity``) exercises a real binary.  Without this step
   those twenty tests reported ``OK (skipped=20)`` on a runner that can build
   the crate: the build has to happen where the contract is checked;
7. the full suite, run through ``tools/run_tests.py``'s shards: the same
   discovery, the same modules and the same test ids as
   ``python -m unittest discover -s tests -v``, in parallel, in a fifth of the
   wall clock.

A 61-minute gate is a gate people skip; an 11-minute gate is one they run.
The suite step is sharded so the gate is affordable, not so it is weaker: the
step prints its wall time and the shard count it used, and nothing below is
relaxed.

Before any step runs, the gate checks the pull request body itself with
``tools/qa/pr_claim_check.py``: a body that claims a commit other than the
head, or a merge that has not happened, fails the gate.  The check reads the
body from the ``pull_request`` event and, in CI, reads the head's check runs
with the same read-only ``gh api`` calls the CLI makes; on a developer host it
makes no network call at all.  It prints one
of four lines: ``PASS: pr-claim-check``, ``UNVERIFIABLE: pr-claim-check``,
``SKIP: pr-claim-check`` or ``FAIL: pr-claim-check``.
On a gate host (``GITHUB_ACTIONS`` on a ``pull_request`` event, or
``CANOPY_REQUIRE_PR_CLAIM=1``) a body it cannot read is a FAIL, not a SKIP: a
checker that never saw its input has not checked anything.  A body that names
no claim at all is the same case: ``NO_CLAIMS`` fails on a gate host, because
deleting every claim must not be cheaper than writing a false one.  A push
build has no pull request, so there the SKIP is the honest answer.

``UNVERIFIABLE`` is the fourth case, and it used to be a SKIP: the body made
claims, this job observes no check runs, ``checked=0``, and the required check
went green behind a line that read like "nothing to see".  A gate whose success
is indistinguishable from not running is the defect, so the line now names every
claim that went unverified, the job summary carries the same table, an Actions
warning annotation repeats it on the run page, and the report is written to a
machine-readable record (``PR_CLAIM_CHECK_RECORD``, else
``$RUNNER_TEMP/pr-claim-report.json``) for a later audit to read.  It is still
not a failure: ``GUEST_RUN`` is unverifiable by construction and a narrower
local run is legitimate, so failing would make deleting a truthful claim the
only way to get green.  A job that *can* observe check runs may demand it with
``CANOPY_PR_CLAIM_REQUIRE_OBSERVABLE=1``, which turns this outcome into a FAIL.

The job also *looks*, when it is allowed to.  On ``GITHUB_ACTIONS`` the gate
reads the head's check runs through the same ``gh api`` path the CLI uses --
provided a token is in the step's environment (``GH_TOKEN`` or
``GITHUB_TOKEN``; Actions does not export one to a step by default) and the
workflow's ``permissions:`` block grants ``checks: read`` and ``actions:
read``.  What that buys is bounded by construction, and the gate says which:

* a **named** check's verdict is observable once that check has finished;
* the sharded suite count (``N tests run``) is observable only from the log of
  a job that has already finished, so a job that runs *after* the suite sees
  it and the job that produces it never does;
* the **aggregate** ``all checks pass`` is never observable from inside the run
  that produces the checks: this gate's own check run is still in flight and
  checks from other workflows have not started.  It is reported UNVERIFIABLE,
  naming how many checks were unsettled, never contradicted.

An observation taken that way is *provisional*: an unfinished check is not a
failed check.  The CLI keeps the opposite reading -- at review time a pending
check is a claim the body cannot support yet -- so the two paths share one
observation builder and differ only in the reading of ``not finished yet``,
which is the difference between reading a finished head and reading your own.

What keeps the verdict honest (the property #1106 exists for):

* ``PASS`` is printed only after the suite step produced a report *and* that
  report accounts for every discovered test id.
* A shard with no verdict, a shard that timed out, a runner exit that names no
  problem, and a run with fewer executed ids than discovery holds are each a
  failure, and each is named.
* A run that executes zero tests, or skips every test, is not a pass.
* ``--shape-only`` runs step 1 and prints ``SHAPE PASS (suite not run)``. That
  verdict is deliberately different from ``PASS`` and must never be reported as
  green CI.

Two consequences of sharding are handled here, because both would otherwise let
the gate lie:

* **Concurrency.**  Nine modules stay out of the parallel shards because they
  use a machine-wide resource (a fixed temp path, a bound port, the git state).
  A second gate, or a build, running at the same time collides with them. The
  gate holds the repository's existing process lock
  (``tools/qa/integrator_lock.py``, the primitive the merge train uses) and
  refuses to start while another gate holds it, naming the holder. It does not
  invent a second locking scheme.
* **Load sensitivity.**  A unit whose verdict depends on host load is not a
  product verdict, so the gate can name such units and, when they are the only
  thing failing, report ``LOAD_SENSITIVE`` instead of a product failure. The
  table that drives that is empty: the three units it used to carry bounded an
  internal child by a fixed timeout and now wait for that child's exit or
  output with a stated deadline (``tests/test_c100_load_sensitivity.py`` holds
  the property), so a slow host no longer flips their verdict. Listing them
  anyway would excuse a genuine failure as the machine's load, which is the
  false negative this gate exists to avoid.

Exit status: 0 only for a full ``PASS`` (or ``SHAPE PASS`` under
``--shape-only``); 1 for any shape error, a contradicted pull request claim, a
failed step, an uncovered test id, or a refused gate lock.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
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

# One entry per wired gate: (label, script relative to the repo root, argv tail).
# Every script here is offline, writes only its own committed evidence artifact
# and exits non-zero on a real contract violation. #1077 found these five with
# no caller of any kind; wiring one into this tuple is the whole change that
# buys it the foundation job's edge, because the workflow already runs this
# file. Keep the list small and the gates fast: this stage runs on every push.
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
GATE_TIMEOUT_SECONDS = 180.0
GATES_STEP = "synthetic-gates"
GATES_ONLY_FLAG = "--gates-only"

SHAPE_PASS_ONLY = "SHAPE PASS (suite not run)"
SHAPE_FAIL_ONLY = "SHAPE FAIL (suite not run)"
SUITE_DIR = "tests"
SUITE_PATTERN = "test*.py"
SUITE_STEP = "suite"
TIMINGS_FILE = Path("tools") / "ci" / "module_timings.json"
SUITE_REPORT_NAME = "suite-report.json"
DISCOVERY_TIMEOUT = 900.0

# The units measured to change outcome between an idle and a busy host. Empty
# on purpose, and only measurement may refill it: the three entries this table
# carried (the launcher catalogue compile, the acceptance_run.sh replay and
# StubCaptureTests) bounded a real child by a fixed internal timeout, so a
# saturated host made them fail. Each of those children now waits for its exit
# or its output under a stated deadline (``tests/load_safety.py``, proven in
# ``tests/test_c100_load_sensitivity.py``), which a slow-but-working host
# reaches and a wedged child does not. Keeping the entries would report a
# genuine failure in those units as "neither a pass nor a product failure" -- a
# false negative. A gate that hides load would report a machine's state as a
# property of the product; a gate that calls a real failure load would hide a
# defect. Extend this table only with a fresh failure and the measurement that
# still shows the unit flipping under load.
LOAD_SENSITIVE_MODULES: dict[str, str] = {}
LOAD_SENSITIVE_CLASSES: dict[str, str] = {}

GATE_LOCK_ENV = "CANOPY_FOUNDATION_LOCK"
GATE_LOCK_NAME = "canopy-foundation-gate.lock"
LOCK_POLL_SECONDS = 5.0
HEARTBEAT_SECONDS = 60.0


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


def run_gates(root=ROOT, gates=GATES, timeout=GATE_TIMEOUT_SECONDS):
    """Run each wired gate; return one error string per gate that failed.

    A gate that is missing is an error, not a skip: the workflow runs this
    file, so a gate named here but absent from the tree would otherwise pass
    by having nothing to run.
    """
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


# --------------------------------------------------------------------------
# The PR claim check: one check, on the body of the pull request being gated.
# --------------------------------------------------------------------------
#
# ``tools/qa/pr_claim_check.py`` was on the trunk with no caller: a body could
# claim a commit, a merge or a test count and no gate objected.  This runs it
# against the pull request body GitHub Actions puts in ``GITHUB_EVENT_PATH``
# (or ``PR_CLAIM_CHECK_BODY`` / ``PR_CLAIM_CHECK_BODY_FILE`` when a job supplies
# the body directly).  The checker's semantics are untouched: only a claim the
# observed head contradicts makes this fail.
#
# The three lines are fixed and distinguishable:
#
#   ``PASS: pr-claim-check: claims=<N> contradicted=0 unverifiable=<U>``
#   ``SKIP: pr-claim-check: reason=<reason>``
#   ``FAIL: pr-claim-check: claims=<N> contradicted=<C>; claim <id> ...``
#
# A missing claim input is a SKIP on a developer host and a FAIL on a
# pull-request gate run (``GITHUB_ACTIONS`` with a ``pull_request`` event, or
# ``CANOPY_REQUIRE_PR_CLAIM=1``), the same shape ``tools/ci/status_probe.py``
# uses for a missing toolchain: a checker that cannot read its input has not
# checked anything, and on the machine whose verdict the PR earns, that is a
# defect, not a host fact.  A push build has no pull request to check, so it
# keeps the SKIP.

CLAIM_BODY_ENV = "PR_CLAIM_CHECK_BODY"
CLAIM_BODY_FILE_ENV = "PR_CLAIM_CHECK_BODY_FILE"
CLAIM_PR_ENV = "PR_CLAIM_CHECK_PR"
CLAIM_REPO_ENV = "PR_CLAIM_CHECK_REPO"
CLAIM_HEAD_ENV = "PR_CLAIM_CHECK_HEAD_SHA"
CLAIM_STATE_ENV = "PR_CLAIM_CHECK_STATE"
CLAIM_MERGED_AT_ENV = "PR_CLAIM_CHECK_MERGED_AT"
CLAIM_URL_ENV = "PR_CLAIM_CHECK_URL"
CLAIM_REQUIRE_ENV = "CANOPY_REQUIRE_PR_CLAIM"
CLAIM_CI_ENV = "GITHUB_ACTIONS"
CLAIM_EVENT_ENV = "GITHUB_EVENT_NAME"
CLAIM_DEFAULT_REPO = "DevTunaSoft/Canopy"
CLAIM_MAX_REASON = 300
CLAIM_FIX = ("set GITHUB_EVENT_PATH (the pull_request event) or pass "
             "PR_CLAIM_CHECK_BODY / PR_CLAIM_CHECK_BODY_FILE with "
             "PR_CLAIM_CHECK_PR and PR_CLAIM_CHECK_HEAD_SHA")

CLAIM_PASS_FORMAT = (
    "PASS: pr-claim-check: claims=%d contradicted=0 unverifiable=%d")
CLAIM_SKIP_FORMAT = "SKIP: pr-claim-check: reason=%s"
CLAIM_FAIL_FORMAT = (
    "FAIL: pr-claim-check: claims=%d contradicted=%d; %s")
CLAIM_INPUT_FAIL_FORMAT = "FAIL: pr-claim-check: the checker did not run: %s"
CLAIM_NO_CLAIMS_FIX = (
    "a gate run must name something it can check, so write the head commit "
    "(\"Commit tested: <40-hex>\") or a check/test count in the body")

# A claim this job cannot observe gets its own line and its own outcome.  It is
# deliberately neither the PASS line (which implies something was checked) nor
# the SKIP line (which implies there was nothing to check): ``checked=0`` is
# printed, the claims are named, and the hint names the two ways to make the
# claim observable.  The strict form is for a job that supplies observations and
# therefore has no excuse for checking none of them.
CLAIM_UNVERIFIABLE_FORMAT = (
    "UNVERIFIABLE: pr-claim-check: claims=%d checked=0 unverifiable=%d; %s")
CLAIM_UNVERIFIABLE_STRICT_FORMAT = (
    "FAIL: pr-claim-check: claims=%d checked=0 unverifiable=%d; no claim was "
    "observable in this job and CANOPY_PR_CLAIM_REQUIRE_OBSERVABLE=1; %s")
CLAIM_UNVERIFIABLE_HINT = (
    "UNVERIFIABLE: pr-claim-check: no claim was verified by this job; %s. "
    "fix=claim the head commit (Commit tested: <40-hex>), which this job can "
    "see, or run tools/qa/pr_claim_check.py %d where `gh` reads the head "
    "check runs")
# The default reason: no attempt was made to read the head, so the hint must
# not imply the head had no checks.  When the gate does attempt the read (CI),
# the reason is the observation or the refusal, never this sentence.
CLAIM_HINT_NO_OBSERVATIONS = (
    "it observes no check runs, so a check-green or test-count claim cannot "
    "be confirmed or refuted here")
CLAIM_OBSERVE_ENV = "CANOPY_PR_CLAIM_OBSERVE"
CLAIM_TOKEN_ENVS = ("GH_TOKEN", "GITHUB_TOKEN")
CLAIM_TIMEOUT_ENV = "PR_CLAIM_CHECK_TIMEOUT"
CLAIM_TIMEOUT_DEFAULT = 20.0
CLAIM_TIMEOUT_MAX = 60.0
CLAIM_UNVERIFIABLE_MAX_LISTED = 3
CLAIM_EVIDENCE_CHARS = 120
CLAIM_RECORD_ENV = "PR_CLAIM_CHECK_RECORD"
CLAIM_RECORD_NAME = "pr-claim-report.json"
CLAIM_RECORD_SCHEMA = 1
CLAIM_RECORD_TEMP_ENV = "RUNNER_TEMP"
CLAIM_SUMMARY_ENV = "GITHUB_STEP_SUMMARY"
CLAIM_REQUIRE_OBSERVABLE_ENV = "CANOPY_PR_CLAIM_REQUIRE_OBSERVABLE"

SHA40 = re.compile(r"[0-9a-f]{40}\Z")
UINT = re.compile(r"[0-9]{1,7}\Z")


class _ClaimInputError(ValueError):
    """The PR body is absent or the supplied metadata cannot be trusted."""


def claim_required(environ=None) -> bool:
    """True when a missing claim input must fail instead of skip.

    That is a pull-request gate run: ``GITHUB_ACTIONS`` is set *and* the event
    is a pull request (``GITHUB_EVENT_NAME``), or a job says so explicitly
    with ``CANOPY_REQUIRE_PR_CLAIM=1``.  A push or dispatch build has no pull
    request to check, so "no body" there is a host fact and stays a SKIP; if
    that were a failure, every push to an integration branch would be red for
    a check that has nothing to check.
    """
    env = os.environ if environ is None else environ
    if str(env.get(CLAIM_REQUIRE_ENV, "")).strip() == "1":
        return True
    on_actions = str(env.get(CLAIM_CI_ENV, "")).strip().lower() in ("true", "1")
    event = str(env.get(CLAIM_EVENT_ENV, "")).strip().lower()
    return on_actions and event in ("pull_request", "pull_request_target")


def _one_line(value):
    return " ".join(str(value).split())[:CLAIM_MAX_REASON]


def _skip(reason):
    return {"outcome": "SKIP",
            "line": CLAIM_SKIP_FORMAT % _one_line(reason),
            "report": None}


def _pass(report, note=None):
    counts = report["counts"]
    result = {
        "outcome": "PASS",
        "line": CLAIM_PASS_FORMAT % (counts["total"], counts["unverifiable"]),
        "report": report,
    }
    if note:
        # A PASS can still leave claims open (a narrower count, a guest run).
        # When the job *tried* to observe and could not, the reason is printed
        # beside the verdict: the count says five were unverified, and this says
        # why, instead of leaving a reader to guess whether it was permitted.
        result["note"] = _one_line(note)
    return result


def _fail(report):
    parts = []
    for claim in report["claims"]:
        if claim["verdict"] != "CONTRADICTED":
            continue
        parts.append("claim %d %s claimed=%r observed=%r"
                     % (claim["id"], claim["kind"], claim["claimed"],
                        claim["observed"]))
    line = CLAIM_FAIL_FORMAT % (report["counts"]["total"],
                                len(report["contradicted_ids"]),
                                "; ".join(parts))
    return {"outcome": "FAIL", "line": line, "report": report}


def _input_fail(reason, fix=CLAIM_FIX):
    return {"outcome": "FAIL",
            "line": CLAIM_INPUT_FAIL_FORMAT
            % (_one_line(reason) + "; " + fix),
            "report": None}


def claim_observable_required(environ=None) -> bool:
    """True when a job that sees no observation must fail instead of report.

    Off by default: the foundation job cannot read check runs, so demanding an
    observable claim there would fail every body that mentions ``all checks
    pass``.  A job that does supply observations -- or an owner who decides this
    check should stop being satisfiable by an unverifiable body -- sets it.
    """
    env = os.environ if environ is None else environ
    return str(env.get(CLAIM_REQUIRE_OBSERVABLE_ENV, "")).strip() == "1"


def _unverified_parts(report):
    """One bounded phrase per unverified claim: what it said and why it is open."""
    parts = []
    claims = [c for c in report["claims"] if c["verdict"] == "UNVERIFIABLE"]
    for claim in claims[:CLAIM_UNVERIFIABLE_MAX_LISTED]:
        evidence = _one_line(claim.get("evidence") or "no observation available")
        parts.append("claim %d %s claimed=%r unobserved: %s"
                     % (claim["id"], claim["kind"], claim["claimed"],
                        evidence[:CLAIM_EVIDENCE_CHARS]))
    if len(claims) > CLAIM_UNVERIFIABLE_MAX_LISTED:
        parts.append("+%d more unverifiable claim(s)"
                     % (len(claims) - CLAIM_UNVERIFIABLE_MAX_LISTED))
    return parts


def _unverifiable(report, strict=False, why=None):
    """The body makes real claims and this job could check none of them.

    This is the case the gate used to print as a SKIP: ``checked=0`` looked the
    same as "no claim was examined", and a required check that verifies nothing
    must not be mistaken for one that verified the body.  The line names the
    claims and the reason they are open; the hint names what would close them.

    ``why`` is the observation the job actually took -- a refusal (no token,
    no ``gh``, HTTP 403 on the check-runs request) or the provisional read --
    so the hint never claims "it observes no check runs" when the truth is
    "it was not allowed to look".
    """
    counts = report["counts"]
    template = (CLAIM_UNVERIFIABLE_STRICT_FORMAT if strict
                else CLAIM_UNVERIFIABLE_FORMAT)
    line = template % (counts["total"], counts["unverifiable"],
                       "; ".join(_unverified_parts(report))
                       or "no claim detail available")
    reason = _one_line(why or CLAIM_HINT_NO_OBSERVATIONS).rstrip(".")
    return {
        "outcome": "FAIL" if strict else "UNVERIFIABLE",
        "line": line,
        "hint": CLAIM_UNVERIFIABLE_HINT % (reason, report["pull_request"]),
        "hint_reason": reason,
        "report": report,
    }


def _escaped_for_actions(value):
    """Escape a workflow-command message body (``%``, CR and LF)."""
    return (str(value).replace("%", "%25").replace("\r", "%0D")
            .replace("\n", "%0A"))


def _annotation(claim):
    """The same fact as a warning annotation, which GitHub shows off the log."""
    counts = claim["report"]["counts"]
    detail = ("claims=%d checked=0 unverifiable=%d; %s"
              % (counts["total"], counts["unverifiable"],
                 "; ".join(_unverified_parts(claim["report"]))))
    return ("::warning title=pr-claim-check: no claim was checked::%s"
            % _escaped_for_actions(detail))


def _summary_section(claim):
    """A job-summary section: what went unchecked and the two ways to fix it."""
    report = claim["report"]
    counts = report["counts"]
    rows = ["| # | kind | claimed | why it is unobservable |",
            "|---|------|---------|------------------------|"]
    for item in report["claims"][:5]:
        rows.append("| %d | %s | `%s` | %s |" % (
            item["id"], item["kind"],
            _one_line(item["claimed"]).replace("|", "\\|")[:60],
            _one_line(item.get("evidence") or "").replace("|", "\\|")[:160]))
    return (
        "\n### pr-claim-check: UNVERIFIABLE\n\n"
        "This job checked **none** of the %d claim(s) in the pull request body "
        "(%d unverifiable). Why: %s.\n\n%s\n\n"
        "**Action:** run `python tools/qa/pr_claim_check.py %d` where `gh` can "
        "read the head check runs, or have the body claim the head commit "
        "(`Commit tested: <40-hex>`), which this job can see.\n"
        % (counts["total"], counts["unverifiable"],
           claim.get("hint_reason") or CLAIM_HINT_NO_OBSERVATIONS,
           "\n".join(rows), report["pull_request"]))


def claim_record_path(environ=None):
    """Where the machine-readable record goes; ``None`` on a bare dev host.

    Never inside the tree: the caller names the path, or the runner's own temp
    directory holds it.  ``pr_claim_check.py`` stays read-only, so the record is
    an output of this gate rather than a file the checker writes.
    """
    env = os.environ if environ is None else environ
    explicit = str(env.get(CLAIM_RECORD_ENV) or "").strip()
    if explicit:
        return Path(explicit)
    runner_temp = str(env.get(CLAIM_RECORD_TEMP_ENV) or "").strip()
    if runner_temp:
        return Path(runner_temp) / CLAIM_RECORD_NAME
    return None


def write_claim_record(claim, environ=None):
    """Persist the report for a later audit; return ``(path, problem)``."""
    report = claim.get("report")
    if report is None:
        return None, ""
    path = claim_record_path(environ)
    if path is None:
        return None, ""
    counts = report["counts"]
    payload = {
        "schema": CLAIM_RECORD_SCHEMA,
        "tool": "pr-claim-check",
        "outcome": claim["outcome"],
        "line": claim["line"],
        "note": claim.get("note") or "",
        "repository": report["repository"],
        "pull_request": report["pull_request"],
        "url": report.get("url"),
        "head_sha": report["observable"]["head_sha"],
        "counts": {
            "total": counts["total"],
            "match": counts["match"],
            "contradicted": counts["contradicted"],
            "unverifiable": counts["unverifiable"],
            # The number the old SKIP left implicit: claims this run actually
            # compared against an observation.
            "checked": counts["match"] + counts["contradicted"],
        },
        "claims": [
            {"id": c["id"], "kind": c["kind"], "claimed": c["claimed"],
             "observed": c["observed"], "verdict": c["verdict"],
             "evidence": c["evidence"]}
            for c in report["claims"]
        ],
        "observable": {
            "checks_read": report["observable"]["checks_read"],
            "test_counts": report["observable"]["test_counts"],
            "test_count_note": report["observable"]["test_count_note"],
            "suite_counts": list(report["observable"].get("suite_counts")
                                 or []),
            "provisional": bool(report["observable"].get("provisional")),
            "checks_note": report["observable"].get("checks_note") or "",
        },
        "read_only": True,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8")
    except OSError as exc:
        return None, ("could not write the claim record to %s (%s)"
                      % (path, exc.__class__.__name__))
    return path, ""


def _append_step_summary(environ, text):
    """Append to the job summary when the runner supplies one; never fail on it."""
    env = os.environ if environ is None else environ
    path = str(env.get(CLAIM_SUMMARY_ENV) or "").strip()
    if not path:
        return ""
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text if text.endswith("\n") else text + "\n")
    except OSError as exc:
        return ("could not append to %s (%s)"
                % (CLAIM_SUMMARY_ENV, exc.__class__.__name__))
    return ""


def _read_text(path, label):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise _ClaimInputError("%s is unreadable (%s)"
                               % (label, exc.__class__.__name__)) from exc
    if not text.strip():
        raise _ClaimInputError("%s is empty" % label)
    return text


def _valid_head(value):
    if not isinstance(value, str) or not SHA40.fullmatch(value.lower()):
        raise _ClaimInputError("the pull request head SHA is missing or malformed")
    return value.lower()


def _from_event(env):
    path = env.get("GITHUB_EVENT_PATH")
    if not path:
        raise _ClaimInputError(
            "no PR body: GITHUB_EVENT_PATH is unset and no "
            "PR_CLAIM_CHECK_BODY[_FILE] was supplied")
    try:
        raw = Path(path).read_text(encoding="utf-8")
        event = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise _ClaimInputError("GITHUB_EVENT_PATH is unreadable or not JSON") from exc
    if not isinstance(event, dict):
        raise _ClaimInputError("GITHUB_EVENT_PATH is not a JSON object")
    pull = event.get("pull_request")
    if not isinstance(pull, dict):
        raise _ClaimInputError("GITHUB_EVENT_PATH is not a pull_request event")
    body = pull.get("body")
    if not isinstance(body, str) or not body.strip():
        raise _ClaimInputError("the pull_request payload has an empty body")
    raw_number = pull.get("number")
    if type(raw_number) is not int or not 1 <= raw_number <= 10_000_000:
        raise _ClaimInputError("the pull_request payload has no valid number")
    merged_at = pull.get("merged_at")
    raw_state = pull.get("state")
    if raw_state == "open":
        state = "OPEN"
    elif merged_at:
        state = "MERGED"
    elif raw_state == "closed":
        state = "CLOSED"
    else:
        raise _ClaimInputError(
            "the pull_request payload has an unsupported state")
    repository = event.get("repository")
    repo = None
    if isinstance(repository, dict):
        candidate = repository.get("full_name")
        if isinstance(candidate, str) and candidate:
            repo = candidate
    return {
        "body": body,
        "number": raw_number,
        "repo": repo or env.get("GITHUB_REPOSITORY") or CLAIM_DEFAULT_REPO,
        "head_sha": _valid_head((pull.get("head") or {}).get("sha")),
        "state": state,
        "merged_at": merged_at if isinstance(merged_at, str) else None,
        "draft": pull.get("draft") if isinstance(pull.get("draft"), bool) else None,
        "url": pull.get("html_url") if isinstance(pull.get("html_url"), str) else None,
        "source": "GITHUB_EVENT_PATH",
    }


def _from_environment(env):
    body = env.get(CLAIM_BODY_ENV)
    if body is not None:
        if not body.strip():
            raise _ClaimInputError("%s is empty" % CLAIM_BODY_ENV)
        source = CLAIM_BODY_ENV
    else:
        path = env.get(CLAIM_BODY_FILE_ENV)
        if not path:
            return None
        body = _read_text(path, "%s (%s)" % (CLAIM_BODY_FILE_ENV, path))
        source = CLAIM_BODY_FILE_ENV
    raw_number = env.get(CLAIM_PR_ENV)
    if raw_number is None or not UINT.fullmatch(str(raw_number)):
        raise _ClaimInputError(
            "%s is required with %s" % (CLAIM_PR_ENV, source))
    number = int(raw_number)
    if not 1 <= number <= 10_000_000:
        raise _ClaimInputError("%s is not a pull request number"
                               % CLAIM_PR_ENV)
    head = env.get(CLAIM_HEAD_ENV)
    if not head:
        raise _ClaimInputError(
            "%s is required with %s" % (CLAIM_HEAD_ENV, source))
    state = env.get(CLAIM_STATE_ENV, "OPEN")
    if state not in ("OPEN", "CLOSED", "MERGED"):
        raise _ClaimInputError("%s must be OPEN, CLOSED or MERGED"
                               % CLAIM_STATE_ENV)
    merged_at = env.get(CLAIM_MERGED_AT_ENV)
    return {
        "body": body,
        "number": number,
        "repo": env.get(CLAIM_REPO_ENV) or env.get("GITHUB_REPOSITORY")
        or CLAIM_DEFAULT_REPO,
        "head_sha": _valid_head(head),
        "state": state,
        "merged_at": merged_at if isinstance(merged_at, str) else None,
        "draft": None,
        "url": env.get(CLAIM_URL_ENV),
        "source": source,
    }


def _observations(pull, note):
    return {
        "repository": pull["repo"],
        "number": pull["number"],
        "url": pull["url"],
        "state": pull["state"],
        "merged_at": pull["merged_at"],
        "draft": pull["draft"],
        "head_sha": pull["head_sha"],
        "body": pull["body"],
        "checks": [],
        "checks_total": 0,
        "test_counts": [],
        "test_count_note": note,
        "timeout_seconds": 0.0,
        "api_calls": 0,
    }


def _claim_client(pcc, repo, timeout):
    """The read-only client the CI path uses; the one seam tests replace.

    ``tools.qa.pr_claim_check.GitHubClient`` shells out to ``gh api``, so the
    gate needs ``gh`` on PATH and a token in the environment.  Absence is
    reported, not raised past here: a job that cannot look must still say so in
    its own line rather than crash or quietly claim the head had no checks.
    """
    if shutil.which("gh") is None:
        raise pcc.ClaimCheckError("the `gh` CLI is not on PATH in this job")
    return pcc.GitHubClient(repo, timeout)


def _claims_observing(env):
    """True when this job should try to read the head itself (CI, or opted in).

    A developer host is offline by default: the claim check there reads the
    body from the event and observes nothing, exactly as before.  CI is where
    an observation exists to be taken.
    """
    on_actions = str(env.get(CLAIM_CI_ENV, "")).strip().lower() in ("true", "1")
    opted_in = str(env.get(CLAIM_OBSERVE_ENV, "")).strip() == "1"
    return on_actions or opted_in


def _claim_timeout(env):
    raw = str(env.get(CLAIM_TIMEOUT_ENV, "")).strip()
    if not raw:
        return CLAIM_TIMEOUT_DEFAULT
    try:
        value = float(raw)
    except ValueError:
        return CLAIM_TIMEOUT_DEFAULT
    return value if 0 < value <= CLAIM_TIMEOUT_MAX else CLAIM_TIMEOUT_DEFAULT


def _which_token(env):
    """Name (not value) of the token variable this job has, or ``None``."""
    for name in CLAIM_TOKEN_ENVS:
        if str(env.get(name) or "").strip():
            return name
    return None


def _ci_observations(pull, env, pcc):
    """Read the head's check runs for this pull request; say why if not.

    Returns ``(observations, why)``.  ``observations`` is ``None`` when the
    read was refused, and ``why`` is then the refusal in one bounded clause.
    When the read succeeds ``why`` describes what it saw, which is what the
    UNVERIFIABLE hint prints: "read 3 check runs, 2 had not finished" is a
    different fact from "was not allowed to look", and the gate must not print
    the second when it means the first.

    The read is provisional by construction -- it is taken from inside the run
    that produces the head's checks -- and it carries the body, head and
    metadata the event supplied, so both paths compare a body against the same
    kind of observation, built by the same function.
    """
    token_name = _which_token(env)
    if token_name is None:
        return None, ("no API token is in this job (%s are unset), so the "
                      "head's check runs cannot be read"
                      % " and ".join(CLAIM_TOKEN_ENVS))
    timeout = _claim_timeout(env)
    try:
        client = _claim_client(pcc, pull["repo"], timeout)
        observations = pcc.observations_for_pull(
            client,
            {
                "headSha": pull["head_sha"],
                "state": pull["state"],
                "mergedAt": pull["merged_at"],
                "draft": pull["draft"],
                "body": pull["body"],
                "url": pull["url"],
            },
            pull["number"], pull["repo"], timeout, provisional=True)
    except pcc.ClaimCheckError as exc:
        return None, ("the head's check runs could not be read (%s)"
                      % _one_line(str(exc))[:CLAIM_EVIDENCE_CHARS])
    except Exception as exc:  # noqa: BLE001 - a refusal must not crash the gate
        return None, ("the head's check runs could not be read (%s)"
                      % exc.__class__.__name__)
    checks = observations["checks"]
    unsettled = sum(1 for check in checks if check["status"] != "completed")
    if not checks:
        why = ("%s read the head and found no check run recorded there yet, "
               "so a check-green claim cannot be settled before the checks "
               "exist" % token_name)
    elif unsettled:
        why = ("%s read %d check run(s) at the head and %d had not finished "
               "(this run is one of them); an unfinished check is not a "
               "failed one, and a run cannot observe its own conclusion"
               % (token_name, len(checks), unsettled))
    else:
        why = ("%s read %d check run(s) at the head, all finished"
               % (token_name, len(checks)))
    return observations, why


def check_pr_claims(environ=None):
    """Run the read-only claim checker when a PR body is available.

    Returns a dict with ``outcome`` in PASS/SKIP/UNVERIFIABLE/FAIL and the
    exact ``line`` to print.  No PR body is not a pass: it is SKIP on a
    developer host and FAIL on a gate host, and the reason names what is
    missing.
    """
    env = os.environ if environ is None else environ
    required = claim_required(env)
    try:
        pull = _from_environment(env)
        if pull is None:
            pull = _from_event(env)
    except _ClaimInputError as exc:
        return _input_fail(str(exc)) if required else _skip(str(exc))

    root_text = str(ROOT)
    if root_text not in sys.path:
        sys.path.insert(0, root_text)
    try:
        from tools.qa import pr_claim_check as pcc
    except ImportError as exc:
        reason = "the claim checker is unavailable (%s)" % exc.__class__.__name__
        return _input_fail(reason) if required else _skip(reason)

    if pull["source"] == "GITHUB_EVENT_PATH":
        note = ("the pull_request event carries no check runs; check-green "
                "and test-count claims are unverifiable here")
    else:
        note = ("no check runs were supplied to the foundation check; "
                "check-green and test-count claims are unverifiable here")
    observations = None
    why = None
    attempted = _claims_observing(env)
    if attempted:
        observations, why = _ci_observations(pull, env, pcc)
    if observations is None:
        if attempted and why:
            note = why + "; check-green and test-count claims are unverifiable here"
        observations = _observations(pull, note)
        if attempted and why:
            # Only an attempted read explains an empty result: the no-attempt
            # path keeps its fixed "no checks recorded at the head commit"
            # evidence and its fixed hint, which say what they always did.
            observations["checks_note"] = why
    try:
        report = pcc.evaluate(pull["body"], observations, pull["number"])
    except pcc.ClaimCheckError as exc:
        reason = "the claim checker refused the input: %s" % exc
        return _input_fail(reason) if required else _skip(reason)

    if report["status"] == pcc.STATUS_NO_CLAIMS:
        # A body that names nothing must not be cheaper than one that names
        # something false: on a gate host "nothing to check" is not a pass.
        # The interactive CLI still reports NO_CLAIMS; only this path fails.
        reason = "NO_CLAIMS: the body makes no claim the checker recognises"
        return (_input_fail(reason, fix=CLAIM_NO_CLAIMS_FIX) if required
                else _skip(reason))
    if report["contradicted_ids"]:
        return _fail(report)
    if report["counts"]["match"] == 0:
        # Claims the body made, none of which this job could compare with an
        # observation.  Not a PASS (nothing was checked), not a SKIP (there was
        # something to check), and not a FAIL (a truthful guest run or a
        # narrower local run would be failed for being unobservable).
        return _unverifiable(report,
                             strict=claim_observable_required(env),
                             why=why)
    return _pass(report, note=why if attempted and why else None)


# --------------------------------------------------------------------------
# Steps: the foundation job, in order.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """One command of the foundation job.

    ``kind`` decides how the output is judged: ``cli`` on its exit status,
    ``unittest`` on unittest's summary, ``sharded`` on the JSON report
    ``tools/run_tests.py --json`` writes.  The production suite step is
    ``sharded``; ``unittest`` stays for the two pattern-filtered steps.
    """

    name: str
    argv: tuple[str, ...]
    kind: str = "cli"  # "cli", "unittest" or "sharded"


@dataclass
class StepResult:
    step: Step
    returncode: int
    output: str
    seconds: float
    log_path: Path | None = None


def git_head(root: Path) -> str:
    """The commit this tree is, or ``unavailable`` (the step then fails closed).

    ``tools/check_foss_evidence.py`` is dependency-free and may not shell out
    (its test forbids ``subprocess``), so the foundation step resolves HEAD
    here and hands it to the checker.  A tree without a usable history cannot
    prove what its SBOM describes, and says so instead of passing.
    """
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    text = completed.stdout.decode("ascii", "replace").strip()
    return text if completed.returncode == 0 and SHA40.match(text) else "unavailable"


def foundation_steps(root: Path, python: str | None = None, timings: Path | None = None) -> tuple[Step, ...]:
    """The foundation job after the shape step, in the order the workflow runs them."""
    py = python or sys.executable
    tools = root / "tools"
    return (
        # The five gates #1077 found with no caller, run from the same file the
        # workflow already invokes. First, because they are fast and a broken
        # synthetic gate should fail the job before the suite is spent.
        Step(
            GATES_STEP,
            (py, str(tools / "check_foundation.py"), GATES_ONLY_FLAG),
        ),
        # The SBOM must describe *this* tree, not a constant in another file:
        # the checker compares generated_for.base_commit with the commit the
        # step is running on (or with a dated, reasoned accepted base).
        Step("foss-evidence", (py, str(tools / "check_foss_evidence.py"), "--root", ".",
                                "--head-commit", git_head(root))),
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
        # Build the Rust status probe before the suite.  The Python contract
        # in tests/test_c100_status_probe_contract.py and
        # tests/test_c100_volume_parity.py measures the real binary; building
        # it here is what turns `OK (skipped=20)` into evidence.  On a host
        # with no cargo the step prints SKIPPED and the contract skips with
        # that reason; on the Actions gate a missing toolchain is a failure.
        Step(
            "status-probe-build",
            (py, str(tools / "ci" / "build_status_probe.py"), "--root", "."),
        ),
        # The suite, sharded: same discovery, same loader, same ids, one
        # verdict. ``--json`` is appended by run_step so the report lands
        # beside the step log.
        Step(
            SUITE_STEP,
            (py, str(tools / "run_tests.py"), *(("--timings", str(timings)) if timings else ())),
            "sharded",
        ),
    )


def shard_report_path(log_dir) -> Path:
    """Where the suite step's machine-readable report is written."""
    return Path(log_dir) / SUITE_REPORT_NAME


def run_step(step: Step, cwd: Path, log_dir: Path | None = None, echo=None) -> StepResult:
    """Run one step with ``cwd`` set, capturing its output; never raises on failure."""
    started = time.monotonic()
    log_path = None
    argv = list(step.argv)
    if log_dir is not None:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", step.name)
        log_path = Path(log_dir) / f"{safe}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if step.kind == "sharded":
            argv += [
                "--json",
                str(shard_report_path(log_dir)),
                "--result-dir",
                str(Path(log_dir) / f"{safe}-shards"),
            ]
    chunks: list[str] = []
    handle = log_path.open("w", encoding="utf-8", newline="\n") if log_path else None
    try:
        proc = subprocess.Popen(
            argv,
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
# Reading unittest's output (the two pattern-filtered steps)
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
# Discovery: every id the serial command would discover.
# --------------------------------------------------------------------------

# Counted in a child process with unittest's own loader and discovery rules, so
# the number the gate compares against is the number
# ``python -m unittest discover -s tests`` sees. It cannot be inferred from the
# shard report: a shard reports what it executed, and "executed" is exactly the
# thing that has to be checked.
DISCOVERY_SCRIPT = r"""
import json, sys, unittest

start, pattern, dest = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, start)
suite = unittest.TestLoader().discover(start, pattern=pattern)
ids = []
stack = [suite]
while stack:
    node = stack.pop()
    if isinstance(node, unittest.TestSuite):
        stack.extend(reversed(list(node)))
    else:
        ids.append(node.id())
with open(dest, "w", encoding="utf-8") as handle:
    json.dump(sorted(ids), handle)
print("discovered %d test id(s)" % len(ids))
"""


def discover_test_ids(root, python: str | None = None) -> tuple[list[str] | None, str, float]:
    """Return ``(ids, error, seconds)``; ``ids`` is None when discovery failed."""
    py = python or sys.executable
    started = time.monotonic()
    start_dir = str((Path(root) / SUITE_DIR).resolve())
    holder = tempfile.NamedTemporaryFile(prefix="canopy-discovery-", suffix=".json", delete=False)
    holder.close()
    dest = Path(holder.name)
    try:
        proc = subprocess.run(
            [py, "-c", DISCOVERY_SCRIPT, start_dir, SUITE_PATTERN, str(dest)],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=DISCOVERY_TIMEOUT,
        )
        seconds = time.monotonic() - started
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-8:]
            return None, f"discovery exited {proc.returncode}: " + " / ".join(tail), seconds
        payload = json.loads(dest.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            return None, "discovery wrote a non-list report", seconds
        return [str(item) for item in payload], "", seconds
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return None, f"discovery failed: {type(exc).__name__}: {exc}", time.monotonic() - started
    finally:
        dest.unlink(missing_ok=True)


# --------------------------------------------------------------------------
# The sharded suite report
# --------------------------------------------------------------------------

FAILING_OUTCOMES = ("failure", "error", "unexpectedSuccess")
SETUPCLASS_PREFIX = "setUpClass ("


@dataclass
class ShardVerdict:
    """The judged result of one sharded suite run."""

    problems: list[str] = field(default_factory=list)
    failures: list[dict] = field(default_factory=list)
    load_sensitive: list[dict] = field(default_factory=list)
    # ids that failed again when re-run without shards; None means the
    # confirmation has not run (no failures, or a verdict that never reached it).
    confirmed: set[str] | None = None
    shard_only: tuple[str, ...] = ()
    skipped: int = 0
    ran: int = 0
    shards: int | None = None
    elapsed: float | None = None
    discovered: int | None = None
    excused: int = 0
    serial: list[str] = field(default_factory=list)
    summary: str = ""

    @property
    def skipped_all(self) -> bool:
        return self.ran > 0 and self.skipped >= self.ran

    @property
    def blocking_failures(self) -> list[dict]:
        """Failures a serial rerun reproduced; shard-only ones are not ours."""
        if self.confirmed is None:
            return self.failures
        return [r for r in self.failures if str(r.get("id")) in self.confirmed]

    @property
    def ok(self) -> bool:
        return (
            not self.problems
            and not self.failures
            and not self.load_sensitive
            and self.ran > 0
            and not self.skipped_all
        )

    @property
    def load_sensitive_only(self) -> bool:
        return bool(self.load_sensitive) and not self.failures and not self.problems


def load_shard_report(path) -> tuple[dict | None, str]:
    """Read the runner's JSON report; return ``(payload, error)``."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "the sharded runner wrote no report file"
    except (OSError, ValueError) as exc:
        return None, f"the sharded report is unreadable ({type(exc).__name__}: {exc})"
    if not isinstance(payload, dict) or not isinstance(payload.get("tests"), list):
        return None, "the sharded report has no per-test records"
    return payload, ""


def _setupclass_owner(test_id: str) -> str | None:
    """The class a ``setUpClass (...)`` entry belongs to."""
    if not test_id.startswith(SETUPCLASS_PREFIX) or not test_id.rstrip().endswith(")"):
        return None
    return test_id[len(SETUPCLASS_PREFIX) : test_id.rindex(")")].strip()


def load_sensitive_unit(test_id: str) -> tuple[str, str] | None:
    """Return ``(unit, reason)`` when ``test_id`` belongs to a load-sensitive unit."""
    owner = _setupclass_owner(test_id)
    candidate = owner or test_id
    for cls, reason in LOAD_SENSITIVE_CLASSES.items():
        if candidate == cls or candidate.startswith(cls + "."):
            return cls, reason
    for module, reason in LOAD_SENSITIVE_MODULES.items():
        if candidate == module or candidate.startswith(module + "."):
            return module, reason
    return None


def evaluate_shards(payload: dict, discovered: list[str] | None, discovery_error: str = "") -> ShardVerdict:
    """Judge a sharded run: shard problems, product failures, coverage, load sensitivity."""
    verdict = ShardVerdict()
    raw_records = payload.get("tests") or []
    records = [record for record in raw_records if isinstance(record, dict)]
    verdict.ran = len(records)
    verdict.shards = payload.get("jobs") if isinstance(payload.get("jobs"), int) else None
    elapsed = payload.get("elapsed")
    verdict.elapsed = float(elapsed) if isinstance(elapsed, (int, float)) else None
    verdict.serial = [str(name) for name in (payload.get("serial") or [])]
    verdict.problems = [str(item) for item in (payload.get("problems") or [])]
    if len(records) != len(raw_records):
        verdict.problems.append("the sharded report contains a record that is not an object")

    for record in records:
        if "id" not in record:
            verdict.problems.append("the sharded report contains a record with no test id")
            continue
        outcome = record.get("outcome")
        if outcome in FAILING_OUTCOMES:
            verdict.failures.append(record)
        elif outcome in ("skip", "expectedFailure"):
            verdict.skipped += 1

    # A load-sensitive failure is moved out of "product failure" and named.
    product: list[dict] = []
    for record in verdict.failures:
        if "id" in record and load_sensitive_unit(str(record["id"])) is not None:
            verdict.load_sensitive.append(record)
        else:
            product.append(record)
    verdict.failures = product

    executed = {str(record["id"]) for record in records if "id" in record}
    excused_classes = {
        owner
        for record in records
        for owner in [_setupclass_owner(str(record.get("id", "")))]
        if owner and record.get("outcome") == "skip"
    }

    if discovered is None:
        verdict.problems.append(
            "test discovery failed, so the executed ids cannot be checked against what "
            "discovery holds: " + (discovery_error or "unknown error")
        )
    else:
        verdict.discovered = len(discovered)
        missing = [test_id for test_id in discovered if test_id not in executed]
        uncovered = [
            test_id
            for test_id in missing
            if not any(test_id.startswith(owner + ".") for owner in excused_classes)
        ]
        verdict.excused = len(missing) - len(uncovered)
        if uncovered:
            shown = ", ".join(sorted(uncovered)[:10])
            more = "" if len(uncovered) <= 10 else f" (+{len(uncovered) - 10} more)"
            verdict.problems.append(
                f"{len(uncovered)} discovered test(s) never executed and no setUpClass skip "
                f"covers them: {shown}{more}"
            )

    if verdict.ran == 0:
        verdict.problems.append("the sharded run executed 0 tests: an empty run is not a pass")
    elif verdict.skipped_all:
        verdict.problems.append(
            f"the sharded run executed {verdict.ran} test(s) and skipped all of them: "
            "a suite that skips every test is not a pass"
        )

    verdict.summary = _shard_summary(verdict)
    return verdict


def _shard_summary(verdict: ShardVerdict) -> str:
    parts = [f"{verdict.shards} shard(s)" if verdict.shards else "sharded"]
    parts.append(f"{verdict.ran} tests run")
    parts.append(f"{len(verdict.failures)} failed")
    if verdict.load_sensitive:
        parts.append(f"{len(verdict.load_sensitive)} load-sensitive")
    parts.append(f"{verdict.skipped} skipped")
    return ", ".join(parts)


def load_sensitive_lines() -> list[str]:
    """The load-sensitive units, named with the reason each one is listed."""
    units = list(LOAD_SENSITIVE_MODULES.items()) + list(LOAD_SENSITIVE_CLASSES.items())
    if not units:
        return [
            "LOAD_SENSITIVE units: none — every suite unit waits for a child "
            "signal under a stated deadline, so host load cannot flip a verdict"
        ]
    lines = [
        "LOAD_SENSITIVE units (measured to change outcome between an idle and a busy "
        "host; never a product verdict):"
    ]
    for unit, reason in units:
        lines.append(f"  {unit} — {reason}")
    return lines


# --------------------------------------------------------------------------
# The gate lock: tools/qa/integrator_lock.py, the primitive the merge train
# uses. Nine suite modules use a machine-wide resource, so two gates on one
# host can collide; one of them has to refuse.
# --------------------------------------------------------------------------


def load_lock_module():
    """Load tools/qa/integrator_lock.py by path without changing sys.path."""
    path = Path(__file__).resolve().parents[1] / "tools" / "qa" / "integrator_lock.py"
    if not path.is_file():
        return None
    name = "canopy_foundation_integrator_lock"
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves annotations through sys.modules; register first.
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        return None
    return module


def default_lock_path() -> Path:
    return Path(tempfile.gettempdir()) / GATE_LOCK_NAME


def _describe_holder(lock_module, path: Path) -> str:
    state = lock_module.lock_state(path)
    info = state.info or {}
    pid = info.get("pid")
    if pid is None:
        return f"{state.status} lock ({state.reason})"
    host = info.get("host") or "unknown host"
    owner = info.get("owner") or "unknown owner"
    since = info.get("ts") or "unknown time"
    return f"pid {pid} on {host}, owner {owner}, heartbeat {since}"


def acquire_gate_lock(lock_module, path: Path, wait_seconds: float = 0.0):
    """Take the gate lock, waiting up to ``wait_seconds``; RuntimeError names the holder."""
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        try:
            return lock_module.acquire(path, owner="foundation-gate")
        except lock_module.LockHeld:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "gate lock held by " + _describe_holder(lock_module, path)
                ) from None
            time.sleep(LOCK_POLL_SECONDS)


class _Heartbeat:
    """Keep the lock's heartbeat fresh while the suite runs for minutes."""

    def __init__(self, handle, interval: float = HEARTBEAT_SECONDS) -> None:
        self.handle = handle
        self.interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="canopy-gate-heartbeat", daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.handle.touch()
            except Exception:
                return

    def __enter__(self) -> "_Heartbeat":
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join(5)


def estimated_timings(root: Path = ROOT, out_path: Path | None = None) -> tuple[Path | None, int, float]:
    """The shipped module costs, plus an estimate for every module they omit.

    ``tools/run_tests.py`` weighs an unknown module by its source **bytes** while
    a known module weighs **seconds**, and LPT cannot compare the two units: the
    unmeasured modules take one shard each and every measured module piles onto
    the shard holding the cheapest of them. One new test module is enough -- with
    eight added to the 538-entry table, 530 of 537 modules landed on a single
    shard and the gate ran to that shard's clock.

    Filling the gap in seconds (from the median measured seconds-per-byte) keeps
    every weight comparable. Returns the written path, the number of estimates
    and the total cost the runner will balance against.
    """
    table: dict[str, float] = {}
    source = root / TIMINGS_FILE
    if source.is_file():
        try:
            table = {str(k): float(v) for k, v in json.loads(source.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError):
            table = {}
    modules = sorted((root / SUITE_DIR).glob(SUITE_PATTERN))
    if not modules:
        return None, 0, sum(table.values())
    sizes = {path.stem: max(1, path.stat().st_size) for path in modules}
    known = [(name, size) for name, size in sizes.items() if table.get(name, 0.0) > 0]
    per_byte = 0.0
    if known:
        per_byte = statistics.median(table[name] / size for name, size in known)
    estimated = 0
    for name, size in sizes.items():
        if table.get(name, 0.0) > 0:
            continue
        table[name] = max(0.05, per_byte * size) if per_byte else 0.5
        estimated += 1
    if out_path is None:
        out_path = Path(tempfile.mkdtemp(prefix="canopy-gate-timings-")) / "module_timings.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(table, indent=0, sort_keys=True), encoding="utf-8")
    return out_path, estimated, sum(table.values())


SERIAL_CONFIRM_TIMEOUT = 600.0


def confirm_serially(root: Path, ids: list[str], *, timeout: float = SERIAL_CONFIRM_TIMEOUT) -> tuple[set[str], str]:
    """Re-run failing ids in one unsharded process; return the ones that still fail.

    A shard is an optimisation, not the reference. ``docs/TEST_RUNNER.md`` calls
    ``unittest discover`` the reference implementation for a reason: modules in
    one process share ``sys.modules``, ``os.environ`` and module globals, so a
    failure that a single-process run does not reproduce is a property of the
    shard grouping, not of the product. Confirming costs seconds -- only the ids
    that already failed are re-run -- and a non-zero exit we cannot attribute to
    a named id keeps every failure, so this can only ever excuse a failure the
    reference run proves is not there.

    Two things this used to get wrong, both silent:

    * the runner reports ids as ``module.Class.test`` because discovery starts at
      ``tests/``, while ``python -m unittest <id>`` from the repo root resolves
      imports from the repo root -- so every id raised
      ``ModuleNotFoundError``, the error was attributed to the *module* id, no
      ``(id)`` matched, and the function took its "cannot attribute" branch and
      returned **every** id as confirmed.  A shard-only failure was then
      reported as a product failure, which is the same false red as a false
      green.  ``tests/`` now goes on ``PYTHONPATH`` so the ids resolve.
    * a rerun that never executed the ids looked identical to one that executed
      and failed them.  The number of tests actually run is now compared with
      the number asked for, and a shortfall confirms nothing -- the caller gets
      every id back, plus a reason it can print.
    """
    if not ids:
        return set(), ""
    command = [sys.executable, "-m", "unittest", "-v", *ids]
    # Discovery starts at tests/, so the ids are relative to that directory.
    # Putting it on the path makes the confirmation ask the same question the
    # shard asked instead of failing to import the module under a different name.
    env = dict(os.environ)
    tests_dir = root / "tests"
    extra = [str(tests_dir), str(root)]
    env["PYTHONPATH"] = os.pathsep.join(
        extra + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
    )
    try:
        done = subprocess.run(
            command, cwd=str(root), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return set(ids), f"serial rerun could not run ({exc})"
    text = (done.stdout or "") + (done.stderr or "")
    # ``unittest -v`` prints ``test_name (dotted.id) ... ok`` for every test it
    # touches, so matching ``(id)`` anywhere in the output marks a *passing*
    # test as still failing -- every id that merely executed was "confirmed".
    # Only the verdict sections carry a failure.
    verdict: list[str] = []
    for line in text.splitlines():
        if line.startswith("FAIL: ") or line.startswith("ERROR: "):
            opened = line.find("(")
            closed = line.rfind(")")
            if opened != -1 and closed > opened:
                verdict.append(line[opened + 1:closed])
    still = {i for i in ids if i in verdict}
    ran = 0
    for line in text.splitlines():
        if line.startswith("Ran ") and " test" in line:
            try:
                ran = int(line.split()[1])
            except (IndexError, ValueError):
                ran = 0
    if ran < len(ids):
        # A rerun that did not execute what it was asked to execute proves
        # nothing about those tests, so nothing is excused.
        return set(ids), (
            f"serial rerun executed {ran} of {len(ids)} requested test(s); "
            f"no failure is excused by it\n{text}"
        )
    if done.returncode and not still:
        return set(ids), text
    return still, text



# --------------------------------------------------------------------------
# The gate
# --------------------------------------------------------------------------


def _describe(report: SuiteReport) -> str:
    parts = [report.summary or "no summary"]
    if report.skips:
        parts.append(f"{len(report.skips)} named skip(s)")
    return " — ".join(parts)


def _emit_claim(claim, env, say) -> bool:
    """Print the claim verdict, its record and its annotations; True on FAIL.

    The full gate and ``--claims-only`` share this so a body is reported the
    same way in the job that runs the suite and in the job that only reads the
    body: one line, one hint, one record, one annotation.
    """
    say(claim["line"])
    if claim.get("note"):
        say(f"NOTE: pr-claim-check: {claim['note']}")
    if claim.get("hint"):
        say(claim["hint"])
    record, record_problem = write_claim_record(claim, env)
    if record is not None:
        say(f"NOTE: pr-claim-check: report recorded at {record}")
    elif record_problem:
        say(f"NOTE: pr-claim-check: {record_problem}")
    if claim["outcome"] == "UNVERIFIABLE":
        # The line above is only visible to someone who opens the log; the
        # annotation lands on the run page and the summary on the job page,
        # so "checked=0" survives the glance at a green check.
        if str(env.get(CLAIM_CI_ENV, "")).strip().lower() in ("true", "1"):
            say(_annotation(claim))
        summary_problem = _append_step_summary(env, _summary_section(claim))
        if summary_problem:
            say(f"NOTE: pr-claim-check: {summary_problem}")
    return claim["outcome"] == "FAIL"


def run_gate(
    root=ROOT,
    *,
    shape_only: bool = False,
    claims_only: bool = False,
    steps: tuple[Step, ...] | None = None,
    runner=run_step,
    log_dir: Path | None = None,
    echo=None,
    out=None,
    lock_path=None,
    lock_wait: float = 0.0,
    discover=discover_test_ids,
    check_claims: bool | None = None,
    environ=None,
) -> int:
    """Run the foundation gate and return the process exit code."""
    stream = out if out is not None else sys.stdout
    env = os.environ if environ is None else environ

    def say(message: str = "") -> None:
        print(message, file=stream, flush=True)

    say(f"foundation: shape checks and the foundation job steps under {root}")
    if claims_only:
        # A job that only reads the body: no shape run, no suite, no gate lock,
        # and no PASS line -- the suite verdict belongs to the job that runs it.
        claim = check_pr_claims(environ=env)
        if _emit_claim(claim, env, say):
            say("FAIL: foundation gate is RED (claim check only)")
            return 1
        say("CLAIMS-ONLY: no step was run; this is not the foundation verdict")
        return 0
    shape_errors = validate(root)
    state_errors, state_summary = validate_state_matrix(root)
    for issue in shape_errors + state_errors:
        say(f"FAIL: {issue}")
    if shape_errors or state_errors:
        if shape_only:
            say(SHAPE_FAIL_ONLY)
        else:
            say("FAIL: shape or state-matrix checks failed, so the suite was not run")
            say("FAIL: foundation gate is RED")
        return 1
    say("STEP shape: ok")
    if state_summary:
        say(f"STEP state-matrix: ok — {state_summary}")
    if shape_only:
        say(SHAPE_PASS_ONLY)
        return 0

    # The claim check is about the pull request being gated, so it runs only
    # for this checkout (the tree GitHub checked out): a throwaway ``--root``
    # in a test has no pull request, and pretending it had one would make the
    # verdict depend on the environment rather than the tree.  ``check_claims``
    # forces it either way for a caller that knows what it is asking.
    run_claims = (root.resolve() == ROOT.resolve()) if check_claims is None else check_claims
    claim = None
    if run_claims:
        claim = check_pr_claims(environ=env)
        if _emit_claim(claim, env, say):
            say("FAIL: the pull request claim check did not pass, so no step was run")
            say("FAIL: foundation gate is RED")
            return 1

    if log_dir is None:
        log_dir = Path(tempfile.mkdtemp(prefix="canopy-foundation-"))
    if steps is None:
        timings_path, estimated, total_cost = estimated_timings(root, log_dir / "module_timings.json")
        if timings_path is not None:
            say(
                f"suite balance: {estimated} module(s) had no entry in {TIMINGS_FILE.as_posix()}; "
                f"estimated from source size, balancing {total_cost:.0f}s of measured cost"
            )
        steps = foundation_steps(root, timings=timings_path)
    if not any(step.name == SUITE_STEP and step.kind in ("sharded", "unittest") for step in steps):
        say("FAIL: the foundation job has no suite step, so nothing would verify the tests")
        say(
            f"FAIL: foundation gate is RED (1 of {len(steps) + 1} step(s) failed); "
            "do not report this as a passing check"
        )
        return 1
    lock_module = load_lock_module()
    if lock_module is None:
        say(
            "FAIL: cannot take the gate lock: tools/qa/integrator_lock.py is missing from "
            "this checkout, and the suite must not run unlocked"
        )
        say("FAIL: foundation gate did not run (no lock available); this is not a pass")
        return 1
    target_lock = Path(lock_path) if lock_path is not None else default_lock_path()
    try:
        lock_handle = acquire_gate_lock(lock_module, target_lock, lock_wait)
    except RuntimeError as exc:
        say(f"FAIL: {exc}")
        say(
            "FAIL: foundation gate did not run (another gate holds the lock); "
            "this is not a pass"
        )
        return 1

    failed: list[StepResult] = []
    named_skips: list[tuple[str, str]] = []
    suite_ran: int | None = None
    suite_shards: int | None = None
    suite_verdict: ShardVerdict | None = None
    try:
        with _Heartbeat(lock_handle):
            for step in steps:
                result = runner(step, cwd=root, log_dir=log_dir, echo=echo)
                if step.kind == "unittest":
                    report = parse_suite(result.output)
                    if step.name == SUITE_STEP and report.ran is not None:
                        suite_ran = report.ran
                    named_skips.extend(report.skips)
                    healthy = result.returncode == 0 and report.ok
                    verdict = "ok" if healthy else "FAILED"
                    say(f"STEP {step.name}: {verdict} ({result.seconds:.1f}s) — {_describe(report)}")
                elif step.kind == "sharded":
                    payload, report_error = load_shard_report(shard_report_path(log_dir))
                    if payload is None:
                        current = ShardVerdict(
                            problems=[f"{report_error} (runner exit {result.returncode})"],
                            summary="no report file",
                        )
                    else:
                        discovered_ids, discovery_error, discovery_seconds = discover(root)
                        current = evaluate_shards(payload, discovered_ids, discovery_error)
                        say(
                            "suite coverage: "
                            f"{current.discovered if current.discovered is not None else 'unknown'} "
                            f"discovered ({discovery_seconds:.1f}s), {current.ran} executed, "
                            f"{current.excused} covered by a setUpClass skip, "
                            f"{max(0, (current.discovered or 0) - current.ran - current.excused)} "
                            "never executed"
                        )
                    if (
                        result.returncode != 0
                        and not current.problems
                        and not current.failures
                        and not current.load_sensitive
                    ):
                        current.problems.append(
                            f"the sharded runner exited {result.returncode} without naming a problem"
                        )
                    if current.failures and not current.load_sensitive_only:
                        failing_ids = [str(record.get("id")) for record in current.failures]
                        confirmed, _output = confirm_serially(root, failing_ids)
                        current.confirmed = confirmed
                        current.shard_only = tuple(i for i in failing_ids if i not in confirmed)
                        if current.shard_only:
                            say(
                                f"serial confirmation: {len(current.shard_only)} of "
                                f"{len(failing_ids)} sharded failure(s) did not reproduce without "
                                "shards, so they are not product failures"
                            )
                            for dotted in current.shard_only:
                                say(
                                    f"SHARD_ONLY: {dotted} — failed inside a shard but passed on "
                                    "a serial rerun; suite state, not a product verdict (report "
                                    "the module to tools/run_tests.py)"
                                )
                    suite_ran = current.ran
                    suite_shards = current.shards
                    suite_verdict = current
                    healthy = (
                        not current.problems
                        and not current.blocking_failures
                        and not current.load_sensitive_only
                    )
                    verdict = "ok" if healthy else "FAILED"
                    say(f"STEP {step.name}: {verdict} ({result.seconds:.1f}s) — {current.summary}")
                    for line in load_sensitive_lines():
                        say(line)
                else:
                    healthy = result.returncode == 0
                    verdict = "ok" if healthy else "FAILED"
                    say(f"STEP {step.name}: {verdict} ({result.seconds:.1f}s) — exit {result.returncode}")
                if not healthy:
                    failed.append(result)
    finally:
        lock_handle.release()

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
            elif result.step.kind == "sharded":
                _report_sharded_failure(say, result, suite_verdict)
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

    shard_text = f"{suite_shards} shard(s), " if suite_shards else ""
    shard_only = len(suite_verdict.shard_only) if suite_verdict else 0
    shard_note = (
        f"; {shard_only} test(s) failed only under sharding (SHARD_ONLY, listed above)"
        if shard_only
        else ""
    )
    # The success line is the last thing a reader (and `tail`) sees, so a green
    # run that checked none of the body's claims says so here too, not only in
    # a line 600 tests further up.
    claim_note = ""
    if claim is not None and claim["outcome"] == "UNVERIFIABLE":
        claim_note = (
            "; pr-claim-check UNVERIFIABLE: none of the %d claim(s) in the body "
            "was checked (checked=0)"
            % claim["report"]["counts"]["total"])
    say(
        "PASS: foundation files, tagline, local Markdown links, CI evidence steps "
        f"and the full unittest suite ({shard_text}{suite_ran} tests run{shard_note}{claim_note})"
    )
    return 0


def _report_sharded_failure(say, result: StepResult, verdict: ShardVerdict | None) -> None:
    """Name what failed, and never call load sensitivity a product failure."""
    if verdict is None:
        say(f"FAIL: {result.step.name}: the sharded run produced no verdict (exit {result.returncode})")
        say("\n".join(result.output.splitlines()[-25:]))
        return
    for problem in verdict.problems:
        say(f"FAIL: {result.step.name}: {problem}")
    for record in verdict.blocking_failures:
        say(f"FAIL: {result.step.name}: {record.get('id')}")
        message = str(record.get("message") or "").strip()
        for line in message.splitlines()[-12:]:
            say(f"    {line}")
    for record in verdict.load_sensitive:
        unit, _reason = load_sensitive_unit(str(record.get("id", ""))) or ("", "")
        say(
            f"LOAD_SENSITIVE: {record.get('id')} — in {unit}, whose outcome changes with "
            "host load; neither a pass nor a product failure"
        )
    if verdict.load_sensitive_only:
        say(
            "FAIL: suite: LOAD_SENSITIVE only — every failing test is in a load-sensitive unit "
            f"({len(verdict.load_sensitive)} test(s)); this is neither a pass nor a product "
            "failure. Re-run the gate on an idle host to get a product verdict."
        )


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
    parser.add_argument(
        "--claims-only",
        action="store_true",
        help="the pull request claim check only; prints 'CLAIMS-ONLY' and "
             "never a PASS (for a job that runs after the suite)",
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root to verify")
    parser.add_argument("--verbose", action="store_true", help="echo each step's output as it runs")
    parser.add_argument(
        "--lock-path",
        default=None,
        help=f"gate lock file (default ${GATE_LOCK_ENV}, else {GATE_LOCK_NAME} in the temp dir)",
    )
    parser.add_argument(
        "--lock-wait",
        type=float,
        default=0.0,
        help="seconds to wait for a held gate lock before refusing (default 0: refuse now)",
    )
    parser.add_argument(
        "--gates-only",
        action="store_true",
        help="run only the wired synthetic gates; the form the foundation step uses",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.gates_only:
        errors = run_gates(root)
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        if errors:
            return 1
        print(f"PASS: {len(GATES)} synthetic gates")
        return 0
    echo = None
    if args.verbose:

        def echo(line: str) -> None:
            print(line, flush=True)

    return run_gate(
        root,
        shape_only=args.shape_only,
        claims_only=args.claims_only,
        echo=echo,
        lock_path=_env_lock_path(args.lock_path),
        lock_wait=args.lock_wait,
    )


def _env_lock_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    configured = os.environ.get(GATE_LOCK_ENV)
    return Path(configured) if configured else default_lock_path()


if __name__ == "__main__":
    sys.exit(main())
