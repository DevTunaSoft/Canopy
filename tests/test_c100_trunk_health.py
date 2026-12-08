"""Trunk health contract: a required context must be green at the merge commit.

Two contracts no existing module states, in one cheap module:

1. **The trunk's required contexts are green.**  ``foundation``,
   ``qt-evidence`` and ``fake-gio-launch-fixture`` must each have a completed
   ``success`` check run for the trunk's latest commit.  A merge that goes red
   is then visible on the next pull request instead of only after sixty-six of
   them inherited it.
2. **A required context cannot be masked.**  ``continue-on-error`` on the
   required job, or on a step inside it, reports a failing check as green, so a
   job that can be masked is not a required context.  The rule fails when a
   masked job is *counted as required*; it is not a ban on the key elsewhere.

Nothing here re-reads what the tree already pins.  The trigger sets belong to
``tests/test_ci_fault_injection_regressions.py`` and
``tests/test_c100_qt_workflow_cache.py``; the required-context roster and the
context -> workflow resolution are ``tools/qa/ci_capacity.py``'s
(``DEFAULT_CONTEXTS``, ``discover_workflows``, which fails closed when a
context is not a job of a workflow file).  This module adds the mask rule to
that roster and no YAML reader of its own: a job block is the lines under its
two-space job key, and a job id is the context name.

The live half reads the check-run mirror, which can drift from branch
protection, and skips with that reason when ``gh``, auth, the network or the
local ``origin/<branch>`` ref is unavailable.  A CI runner checks out shallowly,
so it skips there and the local pre-merge run is the gate.  Children go through
``run_bounded``: ``subprocess.run(timeout=)`` kills the direct child only.
"""
from __future__ import annotations

import json
import re
import shutil
import unittest
from pathlib import Path

from tests.test_c100_subprocess_bounds import run_bounded
from tools.qa.ci_capacity import DEFAULT_CONTEXTS, discover_workflows

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"
BRANCH = "integration/canopy-plasma6-20261127"

#: One `gh api` call and two local `git` calls, each of which answers well
#: inside this.  Past it the child is wedged, not slow.
CHILD_BOUND_SECONDS = 30

DRIFT_NOTE = ("the check-run mirror can drift from branch protection; re-read it "
              "before treating a red trunk as a merge blocker")

JOB_HEADER = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
TOP_LEVEL = re.compile(r"^[A-Za-z0-9_.-]+:")
MASK = re.compile(r"^\s+(?:-\s+)?continue-on-error:\s*(.+?)\s*$")


def job_block(text, job):
    """The lines of one job, from its key to the next sibling or top-level key.

    ``None`` when the job is absent, because a context whose job cannot be found
    cannot be shown to be unmasked; the caller reports that instead of passing.
    """
    lines = text.splitlines()
    for index, line in enumerate(lines):
        header = JOB_HEADER.match(line)
        if header is None or header.group(1) != job:
            continue
        block = []
        for following in lines[index + 1:]:
            if JOB_HEADER.match(following) or TOP_LEVEL.match(following):
                break
            block.append(following)
        return block
    return None


def masking_lines(block):
    """Lines that make a failure inside this job report as success.

    ``false`` is the only value that cannot mask.  ``true`` obviously can, and a
    ``${{ }}`` expression cannot be proven not to, so both are reported.
    """
    hits = []
    for line in block:
        match = MASK.match(line)
        if match is None:
            continue
        value = match.group(1).split("#", 1)[0].strip().strip("'\"")
        if value != "false":
            hits.append(line.strip())
    return hits


def masked_required_contexts(texts=None, workflows_dir=WORKFLOW_DIR):
    """One problem per required context whose job can report green while red."""
    texts = texts or {}
    problems = []
    providers = discover_workflows(DEFAULT_CONTEXTS, workflows_dir)
    for context, filename in sorted(providers.items()):
        text = texts.get(filename)
        if text is None:
            text = (workflows_dir / filename).read_text(encoding="utf-8")
        block = job_block(text, context)
        if block is None:
            problems.append(f"{context}: no {context} job in {filename}")
            continue
        for line in masking_lines(block):
            problems.append(
                f"{context}: {filename} masks the required job with {line!r}, so a "
                "failing required check would be reported as green")
    return problems


def _run(argv, cwd):
    """One bounded child; `run_bounded` kills its tree, `timeout=` does not."""
    result = run_bounded(argv, CHILD_BOUND_SECONDS, cwd=str(cwd), label="trunk health")
    return result.returncode, result.stdout, result.stderr


def trunk_check_runs(which=shutil.which, run=None):
    """Completed check runs for the trunk's latest commit, or a skip reason.

    ``status`` is ``ok`` or ``skip``.  A skip is not a pass: the mirror could not
    be read, so the caller must skip rather than claim the trunk green.
    """
    run = run or _run
    result = {"status": "skip", "sha": None, "checks": [], "reason": ""}
    if not which("gh"):
        result["reason"] = "gh CLI is not installed; " + DRIFT_NOTE
        return result
    code, out, err = run(["git", "rev-parse", "--verify", f"origin/{BRANCH}"], ROOT)
    if code != 0 or not out.strip():
        result["reason"] = (
            f"no local origin/{BRANCH} ref ({err.strip()[:120] or code}); a shallow "
            f"checkout needs `git fetch origin {BRANCH}`; " + DRIFT_NOTE)
        return result
    sha = result["sha"] = out.strip().splitlines()[0]
    # gh expands {owner}/{repo} from the working tree, so no remote-URL parsing.
    code, out, err = run(
        ["gh", "api", f"repos/{{owner}}/{{repo}}/commits/{sha}/check-runs?per_page=100"], ROOT)
    if code != 0:
        detail = (err.strip().splitlines() or [f"exit {code}"])[-1][:120]
        result["reason"] = f"gh api is unavailable or unauthenticated ({detail}); " + DRIFT_NOTE
        return result
    try:
        payload = json.loads(out)
    except ValueError:
        result["reason"] = "gh api returned unparseable JSON; " + DRIFT_NOTE
        return result
    result["checks"] = [
        {"name": item["name"], "status": item.get("status"),
         "conclusion": item.get("conclusion")}
        for item in payload.get("check_runs") or []
        if isinstance(item, dict) and item.get("name")]
    result["status"] = "ok"
    return result


def required_context_problems(checks):
    """Missing, or completed-but-not-successful, required contexts at the trunk.

    A run that has not reached a verdict is not red: the contract is about a
    verdict, and ``in_progress`` is not a conclusion.
    """
    by_name = {check["name"]: check for check in checks}
    problems = []
    for context in DEFAULT_CONTEXTS:
        check = by_name.get(context)
        if check is None:
            problems.append(f"{context}: no check run at the trunk's latest commit")
        elif check.get("status") == "completed" and check.get("conclusion") != "success":
            problems.append(
                f"{context}: completed {check.get('conclusion')} at the trunk — "
                "the trunk is red")
    return problems


_CACHED = None


def trunk_result():
    """One `gh` call per test process, shared by the live assertion."""
    global _CACHED
    if _CACHED is None:
        _CACHED = trunk_check_runs()
    return _CACHED


class RequiredContextRosterTests(unittest.TestCase):
    """The roster is ci_capacity's; the mask rule is what this module adds."""

    def test_required_contexts_resolve_to_one_workflow_each(self):
        providers = discover_workflows(DEFAULT_CONTEXTS, WORKFLOW_DIR)
        self.assertEqual(providers, {
            "foundation": "foundation.yml",
            "qt-evidence": "classic-qt.yml",
            "fake-gio-launch-fixture": "classic-launch-fixture.yml",
        })
        for context, filename in providers.items():
            with self.subTest(context=context):
                text = (WORKFLOW_DIR / filename).read_text(encoding="utf-8")
                self.assertIsNotNone(job_block(text, context),
                                     f"{context} is not a job of {filename}")

    def test_a_mask_on_a_required_job_fails_the_contract(self):
        """A masked job that is still counted as required must fail here."""
        text = (WORKFLOW_DIR / "foundation.yml").read_text(encoding="utf-8")
        job = job_block(text, "foundation")
        self.assertIsNotNone(job, "foundation.yml lost its job block")
        first_step = next(line for line in job if line.lstrip().startswith("- "))
        allowed = text.replace(
            "  foundation:\n", "  foundation:\n    continue-on-error: false\n", 1)
        self.assertEqual(masked_required_contexts({"foundation.yml": allowed}), [],
                         "an explicit false masks nothing")
        for scope, masked in (
                ("job", text.replace(
                    "  foundation:\n",
                    "  foundation:\n    continue-on-error: true\n", 1)),
                ("step", text.replace(
                    first_step, first_step + "\n        continue-on-error: true", 1))):
            with self.subTest(scope=scope):
                problems = masked_required_contexts({"foundation.yml": masked})
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("foundation.yml", problems[0])
                self.assertIn("continue-on-error", problems[0])
                self.assertIn("reported as green", problems[0])

    def test_the_real_required_jobs_are_unmasked(self):
        self.assertEqual(
            masked_required_contexts(), [],
            "a required job can report a failure as success; drop the mask or stop "
            "counting the job as a required context")


class TrunkCheckRunTests(unittest.TestCase):
    """A red required check at the trunk fails; an unreadable mirror skips."""

    #: A fixture commit id for the fake `gh api` payload.  It pins no file's
    #: bytes, so it is named as a commit and not as a digest the pin inventory
    #: would have to roster.
    COMMIT = "0" * 40

    def _runner(self, payload=None, gh_rc=0, git_rc=0, calls=None):
        def run(argv, cwd):
            if calls is not None:
                calls.append(argv)
            if argv[:2] == ["git", "rev-parse"]:
                if git_rc:
                    return git_rc, "", "fatal: Needed a single revision\n"
                return 0, self.COMMIT + "\n", ""
            if argv[:1] == ["gh"]:
                if gh_rc:
                    return gh_rc, "", "gh: authentication required\n"
                return 0, json.dumps(payload or {}), ""
            raise AssertionError(f"unexpected command {argv}")
        return run

    def test_a_red_required_context_is_named_with_its_conclusion(self):
        green = [{"name": name, "status": "completed", "conclusion": "success"}
                 for name in DEFAULT_CONTEXTS]
        self.assertEqual(required_context_problems(green), [])
        red = [dict(check) for check in green]
        red[0]["conclusion"] = "failure"
        problems = required_context_problems(red)
        self.assertEqual(len(problems), 1)
        self.assertIn("foundation", problems[0])
        self.assertIn("red", problems[0])
        running = [dict(check) for check in green]
        running[1] = {"name": "qt-evidence", "status": "in_progress", "conclusion": None}
        self.assertEqual(required_context_problems(running), [],
                         "a run without a verdict is not red")
        missing = required_context_problems(green[:-1])
        self.assertEqual(len(missing), 1)
        self.assertIn("no check run", missing[0])
        self.assertIn(DEFAULT_CONTEXTS[-1], missing[0])

    def test_the_mirror_is_read_once_and_parsed(self):
        payload = {"total_count": 3, "check_runs": [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name in DEFAULT_CONTEXTS]}
        calls = []
        result = trunk_check_runs(which=lambda name: "/usr/bin/gh",
                                  run=self._runner(payload=payload, calls=calls))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["sha"], self.COMMIT)
        self.assertEqual({check["name"] for check in result["checks"]},
                         set(DEFAULT_CONTEXTS))
        self.assertEqual(required_context_problems(result["checks"]), [])
        self.assertEqual(sum(1 for argv in calls if argv[:1] == ["gh"]), 1,
                         "the live half makes one `gh` call per test process")
        absent = trunk_check_runs(which=lambda name: None)
        self.assertEqual(absent["status"], "skip")
        self.assertIn("gh CLI is not installed", absent["reason"])
        self.assertIn("drift", absent["reason"])
        for label, kwargs in (("unauthenticated", {"gh_rc": 4}),
                              ("no trunk ref", {"git_rc": 128})):
            with self.subTest(mirror=label):
                skipped = trunk_check_runs(which=lambda name: "/usr/bin/gh",
                                           run=self._runner(**kwargs))
                self.assertEqual(skipped["status"], "skip")
                self.assertIn("drift", skipped["reason"])
                self.assertEqual(skipped["checks"], [])

    def test_the_trunk_required_contexts_are_green(self):
        result = trunk_result()
        if result["status"] == "skip":
            self.skipTest(result["reason"])
        problems = required_context_problems(result["checks"])
        self.assertEqual(
            problems, [],
            f"trunk {result['sha']} is not green: " + "; ".join(problems))


if __name__ == "__main__":
    unittest.main()
