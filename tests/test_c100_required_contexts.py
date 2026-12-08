# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 Canopy contributors
"""Contract: a required context must report on every pull request.

Three rules, and no fourth:

1. **The required contexts are the ones the workflows declare.**  The roster is
   ``tools.qa.ci_capacity.DEFAULT_CONTEXTS`` and the context -> workflow
   resolution is ``discover_workflows``, which fails closed when a context is
   not a job of a workflow file.  That fail-closed resolution is the drift
   detector: a renamed job stops resolving instead of quietly disappearing.
   ``tests/test_ci_fault_injection_regressions`` pins the literal job keys in
   the files they name, and this module pins the mapping between roster and
   files, so neither half can move alone.
2. **A required context reports on every pull request.**  A required job that
   runs only on ``push`` -- or whose ``pull_request`` trigger is filtered by
   ``paths``, ``paths-ignore``, ``branches`` or ``branches-ignore`` -- is a
   required check that is silently absent on most pull requests.  GitHub then
   holds a merge on a check that will never arrive.  The rule is proved to fire
   by injecting the filter into the real workflow text, so an empty result on
   the real tree cannot be confused with a detector that stopped detecting.
3. **The committed mirror matches live branch protection.**  The roster is a
   committed copy of ``required_status_checks.contexts`` and can drift from the
   live rule in either direction: a context added to protection makes every
   merge wait on something the tree does not know about, and one dropped leaves
   a required check that nothing enforces.  The live half skips, with the
   reason, when ``gh``, its auth or the network is unavailable, and the skip
   text says the mirror can drift, so a skip can never read as a green rule.

Nothing here re-reads what the tree already pins, and nothing here parses YAML
as a document.  A trigger region is the lines under its two-space event key,
the same line-based reading ``discover_workflows`` uses for job keys; the
trigger sets themselves stay with ``test_ci_fault_injection_regressions`` and
``test_c100_qt_workflow_cache``.

The live half reads branch protection, not the check-run mirror, and takes no
token: it uses an already-authenticated ``gh`` and never prompts.  The child
goes through ``run_bounded`` because ``subprocess.run(timeout=)`` kills the
direct child only, and ``gh`` execs helpers of its own.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import unittest
from pathlib import Path

from tests.test_c100_subprocess_bounds import run_bounded
from tools.qa.ci_capacity import DEFAULT_CONTEXTS, discover_workflows

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"

INTEGRATION_BRANCH = "integration/canopy-plasma6-20261127"
REPO_SLUG = "DevTunaSoft/Canopy"

#: One `gh api` call on the branch-protection endpoint, measured at 15 s and 29 s
#: on this host.  A bound under that turns a *working* read into a permanent
#: skip, which is the one failure this module cannot afford; past 90 s the child
#: is wedged, not slow.
CHILD_BOUND_SECONDS = 90

DRIFT_NOTE = ("the committed roster can drift from branch protection in either "
              "direction; re-read it before treating a red merge as a code defect")

#: A top-level key starts in column one; an event key is two-space indented.
TOP_LEVEL = re.compile(r"^[A-Za-z0-9_.-]+:")
EVENT = re.compile(r"^  ([a-z_]+):\s*(.*)$")

#: A pull_request filter that makes the required check absent on most PRs.
FILTER = re.compile(r"^\s+(paths|paths-ignore|branches|branches-ignore):")

#: A bare job id.  Branch protection stores the bare job name, not the
#: "<workflow name> / <job name>" display form, so the roster must be bare:
#: a context carrying the display prefix could never resolve to a job.
BARE_JOB_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def trigger_regions(text):
    """Map each event of the workflow's ``on:`` block to its own lines."""
    regions, event, in_on = {}, None, False
    for line in text.splitlines():
        if TOP_LEVEL.match(line):
            in_on, event = line.startswith("on:"), None
            continue
        if not in_on:
            continue
        header = EVENT.match(line)
        if header:
            event = header.group(1)
            regions[event] = [header.group(2)]
        elif event and line.strip():
            regions[event].append(line)
    return regions


def trigger_problems(context, filename, text):
    """Why this required context would not report on a PR; empty when it does."""
    regions = trigger_regions(text)
    lines = regions.get("pull_request")
    if lines is None:
        return [f"{context}: {filename} has no pull_request trigger, so the "
                "required check never reports on a pull request"]
    return [
        f"{context}: {filename} filters pull_request by {match.group(1)}, so "
        "the required check is absent on most pull requests"
        for match in (FILTER.match(line) for line in lines) if match
    ]


def required_context_problems(texts=None, workflows_dir=WORKFLOW_DIR):
    """One problem per required context that would not report on a PR."""
    texts = texts or {}
    problems = []
    for context, filename in sorted(
            discover_workflows(DEFAULT_CONTEXTS, workflows_dir).items()):
        text = texts.get(filename)
        if text is None:
            text = (workflows_dir / filename).read_text(encoding="utf-8")
        problems.extend(trigger_problems(context, filename, text))
    return problems


def _run(argv, cwd):
    """One bounded child; `run_bounded` kills its tree, `timeout=` does not."""
    result = run_bounded(argv, CHILD_BOUND_SECONDS, cwd=str(cwd), label="branch protection")
    return result.returncode, result.stdout, result.stderr


def live_required_contexts(which=shutil.which, run=None):
    """The live ``required_status_checks.contexts``, or why it could not be read.

    ``status`` is ``ok`` or ``skip``.  A skip is not a pass: the rule could not
    be read, so the caller must skip rather than claim the mirror is current.
    """
    run = run or _run
    result = {"status": "skip", "contexts": (), "reason": ""}
    if os.environ.get("CANOPY_LIVE_PROTECTION_OFF") == "1":
        result["reason"] = "CANOPY_LIVE_PROTECTION_OFF=1; " + DRIFT_NOTE
        return result
    if not which("gh"):
        result["reason"] = "gh CLI is not installed; " + DRIFT_NOTE
        return result
    code, out, err = run(
        ["gh", "api", f"repos/{REPO_SLUG}/branches/{INTEGRATION_BRANCH}/protection",
         "--jq", ".required_status_checks.contexts"], ROOT)
    if code != 0:
        detail = (err.strip().splitlines() or [f"exit {code}"])[-1][:120]
        result["reason"] = f"gh api is unavailable or unauthenticated ({detail}); " + DRIFT_NOTE
        return result
    try:
        contexts = json.loads(out)
    except ValueError:
        result["reason"] = "gh api returned unparseable JSON; " + DRIFT_NOTE
        return result
    if not isinstance(contexts, list):
        result["reason"] = ("gh api returned no required_status_checks.contexts, so "
                            "protection may be off; " + DRIFT_NOTE)
        return result
    result["contexts"] = tuple(str(item) for item in contexts)
    result["status"] = "ok"
    return result


def mirror_problems(live):
    """Contexts required on one side and not the other, in either direction."""
    problems = []
    for context in DEFAULT_CONTEXTS:
        if context not in live:
            problems.append(f"{context}: a committed required context that branch "
                            "protection does not require")
    for context in live:
        if context not in DEFAULT_CONTEXTS:
            problems.append(f"{context}: required by branch protection but absent "
                            "from this module's roster")
    return problems


class RequiredTriggerTests(unittest.TestCase):
    """The roster is ci_capacity's; the pull_request rule is what this adds."""

    def test_required_contexts_resolve_to_one_workflow_each(self):
        self.assertEqual(discover_workflows(DEFAULT_CONTEXTS, WORKFLOW_DIR), {
            "foundation": "foundation.yml",
            "qt-evidence": "classic-qt.yml",
            "fake-gio-launch-fixture": "classic-launch-fixture.yml",
        }, "a required context is no longer a job of the workflow this pins")
        for context in DEFAULT_CONTEXTS:
            with self.subTest(context=context):
                self.assertRegex(
                    context, BARE_JOB_ID,
                    "a roster entry carrying the '<workflow name> / <job name>' "
                    "display form cannot resolve to a job, and protection does not "
                    "store it that way")

    def test_a_pull_request_filter_fails_the_contract(self):
        """A filtered required job is absent on most PRs, so it is not required."""
        text = (WORKFLOW_DIR / "foundation.yml").read_text(encoding="utf-8")
        self.assertIn("  pull_request:\n", text, "foundation.yml lost its trigger")
        for key, filter_line in (
                ("paths", "    paths:\n      - 'tools/**'\n"),
                ("branches", "    branches: [main]\n")):
            with self.subTest(filter=key):
                filtered = text.replace("  pull_request:\n",
                                        "  pull_request:\n" + filter_line, 1)
                self.assertNotEqual(filtered, text, "the filter mutation did not apply")
                problems = required_context_problems({"foundation.yml": filtered})
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("foundation.yml", problems[0])
                self.assertIn(key, problems[0])
                self.assertIn("absent on most pull requests", problems[0])

    def test_a_push_only_required_workflow_fails_the_contract(self):
        text = (WORKFLOW_DIR / "classic-launch-fixture.yml").read_text(encoding="utf-8")
        dropped = text.replace("  pull_request:\n", "", 1)
        self.assertNotEqual(dropped, text, "the trigger mutation did not apply")
        problems = required_context_problems({"classic-launch-fixture.yml": dropped})
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("fake-gio-launch-fixture", problems[0])
        self.assertIn("no pull_request trigger", problems[0])

    def test_the_real_required_workflows_trigger_on_every_pull_request(self):
        self.assertEqual(
            required_context_problems(), [],
            "a required check is filtered or push-only; it will not report on a PR, "
            "so the merge waits on a check that never arrives")


class BranchProtectionMirrorTests(unittest.TestCase):
    """The roster is a committed copy; a stale copy is reported, not assumed."""

    def _runner(self, payload=None, gh_rc=0, calls=None):
        def run(argv, cwd):
            if calls is not None:
                calls.append(argv)
            if gh_rc:
                return gh_rc, "", "gh: authentication required\n"
            return 0, json.dumps(payload if payload is not None else {}), ""
        return run

    def test_the_mirror_is_read_and_a_skip_says_it_can_drift(self):
        calls = []
        result = live_required_contexts(
            which=lambda name: "/usr/bin/gh",
            run=self._runner(list(DEFAULT_CONTEXTS), calls=calls))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["contexts"], DEFAULT_CONTEXTS)
        self.assertEqual(mirror_problems(result["contexts"]), [])
        self.assertEqual(len(calls), 1, "the live half makes one `gh` call")
        self.assertEqual(
            calls[0][:3],
            ["gh", "api", f"repos/{REPO_SLUG}/branches/{INTEGRATION_BRANCH}/protection"])
        absent = live_required_contexts(which=lambda name: None)
        self.assertEqual(absent["status"], "skip")
        self.assertIn("gh CLI is not installed", absent["reason"])
        self.assertIn("drift", absent["reason"])
        for label, kwargs in (("unauthenticated", {"gh_rc": 4}),
                              ("no contexts", {"payload": {"required_status_checks": None}})):
            with self.subTest(mirror=label):
                skipped = live_required_contexts(which=lambda name: "/usr/bin/gh",
                                                 run=self._runner(**kwargs))
                self.assertEqual(skipped["status"], "skip")
                self.assertIn("drift", skipped["reason"])
                self.assertEqual(skipped["contexts"], ())

    def test_a_roster_that_disagrees_either_way_is_named(self):
        dropped = list(DEFAULT_CONTEXTS[1:])
        added = list(DEFAULT_CONTEXTS) + ["ci-regressions"]
        self.assertEqual(len(mirror_problems(dropped)), 1)
        self.assertIn(DEFAULT_CONTEXTS[0], mirror_problems(dropped)[0])
        self.assertEqual(len(mirror_problems(added)), 1)
        self.assertIn("ci-regressions", mirror_problems(added)[0])

    def test_the_committed_roster_matches_live_branch_protection(self):
        result = live_required_contexts()
        if result["status"] == "skip":
            if os.environ.get("CANOPY_REQUIRE_LIVE_PROTECTION") == "1":
                self.fail("live branch protection could not be read; the required "
                          f"contexts {DEFAULT_CONTEXTS!r} are an unverified mirror: "
                          + result["reason"])
            self.skipTest(result["reason"])
        problems = mirror_problems(result["contexts"])
        self.assertEqual(
            problems, [],
            "the committed roster and live branch protection disagree: "
            + "; ".join(problems))


if __name__ == "__main__":
    unittest.main()
