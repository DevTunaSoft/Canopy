"""Contract tests for wiring the PR claim checker into check_foundation.

Run: python -m unittest tests.test_c100_pr_claim_gate_wired -v
"""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import tools.check_foundation as cf

HEAD = "a" * 40
OTHER = "b" * 40
PR_NUMBER = 1060
ROOT = Path(__file__).resolve().parents[1]
SKIP_PREFIX = "SKIP: pr-claim-check: reason="
PASS_PREFIX = "PASS: pr-claim-check: "
FAIL_PREFIX = "FAIL: pr-claim-check: "
INPUT_FAIL = "FAIL: pr-claim-check: the checker did not run: "
GATE_HOST = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request"}


def pull_event(body, number=PR_NUMBER, state="open", merged_at=None,
               head=HEAD, repo="DevTunaSoft/Canopy"):
    return {
        "repository": {"full_name": repo},
        "pull_request": {
            "number": number,
            "body": body,
            "state": state,
            "merged_at": merged_at,
            "draft": False,
            "html_url": "https://example.invalid/pull/%d" % number,
            "head": {"sha": head},
        },
    }


def _write_shape_files(root):
    for relative in cf.REQUIRED:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Example\n", encoding="utf-8")
    (root / "README.md").write_text(
        "# Canopy\n" + cf.TAGLINE + "\n", encoding="utf-8")


def suite_step():
    return cf.Step(cf.SUITE_STEP, (sys.executable, "-c", "pass"), "sharded")


class FakeShardedRunner:
    """Writes a canned sharded report where ``run_step`` would; records calls."""

    def __init__(self, report, code=0):
        self.report = report
        self.code = code
        self.calls = []

    def __call__(self, step, cwd=None, log_dir=None, echo=None):
        self.calls.append(step.name)
        if step.kind == "sharded" and self.report is not None:
            target = cf.shard_report_path(log_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(self.report), encoding="utf-8")
        return cf.StepResult(step, self.code, "canned output\n", 1.0, None)


class ClaimGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def event_env(self, body, **kwargs):
        path = self.root / "event.json"
        path.write_text(json.dumps(pull_event(body, **kwargs)),
                        encoding="utf-8")
        return {"GITHUB_EVENT_PATH": str(path)}

    def check(self, environ):
        return cf.check_pr_claims(environ=environ)

    # ---- PASS ---------------------------------------------------------

    def test_pass_when_the_claimed_commit_is_the_head(self):
        result = self.check(self.event_env("Commit tested: `%s`" % HEAD))
        self.assertEqual(result["outcome"], "PASS")
        self.assertEqual(result["line"],
                         "PASS: pr-claim-check: claims=1 contradicted=0 "
                         "unverifiable=0")

    def test_pass_accepts_a_short_head_prefix(self):
        result = self.check(self.event_env("Run at commit `%s`" % HEAD[:8]))
        self.assertEqual(result["outcome"], "PASS")
        self.assertTrue(result["line"].startswith(PASS_PREFIX))

    def test_pass_line_format_is_fixed(self):
        self.assertEqual(
            cf.CLAIM_PASS_FORMAT % (2, 1),
            "PASS: pr-claim-check: claims=2 contradicted=0 unverifiable=1")

    # ---- SKIP (developer host) ----------------------------------------

    def test_skip_without_a_pr_body(self):
        result = self.check({})
        self.assertEqual(result["outcome"], "SKIP")
        self.assertTrue(result["line"].startswith(SKIP_PREFIX))
        self.assertIn("no PR body", result["line"])
        self.assertFalse(result["line"].startswith(PASS_PREFIX))

    def test_skip_line_format_is_fixed(self):
        result = self.check({})
        self.assertEqual(
            result["line"],
            "SKIP: pr-claim-check: reason=no PR body: GITHUB_EVENT_PATH is "
            "unset and no PR_CLAIM_CHECK_BODY[_FILE] was supplied")

    def test_skip_for_a_push_event_without_a_pull_request(self):
        path = self.root / "push.json"
        path.write_text(json.dumps({"ref": "refs/heads/main"}),
                        encoding="utf-8")
        result = self.check({"GITHUB_EVENT_PATH": str(path)})
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("not a pull_request event", result["line"])

    def test_skip_for_unreadable_event_json(self):
        path = self.root / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        result = self.check({"GITHUB_EVENT_PATH": str(path)})
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("unreadable or not JSON", result["line"])

    def test_skip_for_an_empty_pr_body(self):
        result = self.check(self.event_env(""))
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("empty body", result["line"])

    def test_skip_for_a_malformed_head_sha(self):
        result = self.check(self.event_env("Commit tested: `%s`" % HEAD,
                                           head="not-a-sha"))
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("head SHA", result["line"])

    def test_body_with_no_claims_is_a_skip_not_a_pass(self):
        result = self.check(self.event_env(
            "Renames a constant. No behaviour change."))
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("NO_CLAIMS", result["line"])
        self.assertNotIn("PASS", result["line"])

    def test_a_word_without_a_claim_is_not_a_failure(self):
        result = self.check(self.event_env(
            "The word green appears here, but no run is described."))
        self.assertEqual(result["outcome"], "SKIP")
        self.assertNotEqual(result["outcome"], "FAIL")

    def test_only_unverifiable_claims_is_a_skip_not_a_pass(self):
        result = self.check(self.event_env("All checks pass."))
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("none could be checked", result["line"])
        self.assertIn("unverifiable", result["line"])
        self.assertFalse(result["line"].startswith(PASS_PREFIX))

    def test_merge_sentence_about_another_pull_request_is_not_a_failure(self):
        result = self.check(self.event_env(
            "The train halted while PR #895 had in fact merged at "
            "21:54:33Z."))
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("NO_CLAIMS", result["line"])

    # ---- FAIL: contradicted claims ------------------------------------

    def test_fail_when_the_claimed_commit_is_not_the_head(self):
        result = self.check(self.event_env("Commit tested: `%s`" % OTHER))
        self.assertEqual(result["outcome"], "FAIL")
        self.assertEqual(
            result["line"],
            "FAIL: pr-claim-check: claims=1 contradicted=1; claim 1 "
            "COMMIT_SHA claimed='%s' observed='%s'" % (OTHER, HEAD))

    def test_fail_line_format_is_fixed(self):
        result = self.check(self.event_env("Commit tested: `%s`" % OTHER))
        self.assertTrue(result["line"].startswith(FAIL_PREFIX))
        self.assertIn("contradicted=1", result["line"])
        self.assertIn("claim 1 COMMIT_SHA", result["line"])

    def test_fail_when_a_body_claims_the_open_pr_merged(self):
        result = self.check(self.event_env("This PR is merged."))
        self.assertEqual(result["outcome"], "FAIL")
        self.assertIn("MERGE", result["line"])
        self.assertIn("state=OPEN", result["line"])

    def test_a_merged_pr_with_a_timestamp_passes_a_merge_claim(self):
        result = self.check(self.event_env(
            "This PR is merged.", state="closed",
            merged_at="2026-12-04T10:00:00Z"))
        self.assertEqual(result["outcome"], "PASS")

    # ---- invocation paths ---------------------------------------------

    def test_body_file_and_metadata_are_accepted(self):
        body = self.root / "body.md"
        body.write_text("Commit tested: `%s`" % HEAD, encoding="utf-8")
        result = self.check({
            "PR_CLAIM_CHECK_BODY_FILE": str(body),
            "PR_CLAIM_CHECK_PR": str(PR_NUMBER),
            "PR_CLAIM_CHECK_HEAD_SHA": HEAD,
            "PR_CLAIM_CHECK_STATE": "OPEN",
        })
        self.assertEqual(result["outcome"], "PASS")

    def test_direct_body_environment_variable_is_accepted(self):
        result = self.check({
            "PR_CLAIM_CHECK_BODY": "Commit tested: `%s`" % OTHER,
            "PR_CLAIM_CHECK_PR": str(PR_NUMBER),
            "PR_CLAIM_CHECK_HEAD_SHA": HEAD,
        })
        self.assertEqual(result["outcome"], "FAIL")
        self.assertIn("COMMIT_SHA", result["line"])

    def test_body_file_without_a_pr_number_is_a_skip(self):
        body = self.root / "body.md"
        body.write_text("Renames a constant.", encoding="utf-8")
        result = self.check({"PR_CLAIM_CHECK_BODY_FILE": str(body)})
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("PR_CLAIM_CHECK_PR", result["line"])

    def test_body_file_without_a_head_sha_is_a_skip(self):
        body = self.root / "body.md"
        body.write_text("Commit tested: `%s`" % HEAD, encoding="utf-8")
        result = self.check({
            "PR_CLAIM_CHECK_BODY_FILE": str(body),
            "PR_CLAIM_CHECK_PR": str(PR_NUMBER),
        })
        self.assertEqual(result["outcome"], "SKIP")
        self.assertIn("PR_CLAIM_CHECK_HEAD_SHA", result["line"])
        self.assertNotIn("FAIL", result["line"])


class GateHostTests(unittest.TestCase):
    """On a gate host missing input is a defect; a developer host may skip."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def event_env(self, body, **kwargs):
        path = self.root / "event.json"
        path.write_text(json.dumps(pull_event(body, **kwargs)),
                        encoding="utf-8")
        return {"GITHUB_EVENT_PATH": str(path)}

    def test_missing_body_fails_on_github_actions(self):
        result = cf.check_pr_claims(environ=dict(GATE_HOST))
        self.assertEqual(result["outcome"], "FAIL")
        self.assertTrue(result["line"].startswith(INPUT_FAIL))
        self.assertIn("GITHUB_EVENT_PATH", result["line"])

    def test_missing_body_file_fails_on_github_actions(self):
        result = cf.check_pr_claims(environ={
            "GITHUB_ACTIONS": "1",
            "GITHUB_EVENT_NAME": "pull_request",
            "PR_CLAIM_CHECK_BODY_FILE": str(self.root / "absent.md"),
            "PR_CLAIM_CHECK_PR": str(PR_NUMBER),
            "PR_CLAIM_CHECK_HEAD_SHA": HEAD,
        })
        self.assertEqual(result["outcome"], "FAIL")
        self.assertIn("absent.md", result["line"])
        self.assertIn("unreadable", result["line"])

    def test_a_push_build_skips_instead_of_failing(self):
        # A push build has no pull request; failing there would red every push
        # to an integration branch for a check with nothing to check.
        result = cf.check_pr_claims(environ={
            "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"})
        self.assertEqual(result["outcome"], "SKIP")
        self.assertFalse(cf.claim_required(
            {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"}))

    def test_require_environment_variable_fails_closed_without_actions(self):
        result = cf.check_pr_claims(environ={"CANOPY_REQUIRE_PR_CLAIM": "1"})
        self.assertEqual(result["outcome"], "FAIL")
        self.assertTrue(result["line"].startswith(INPUT_FAIL))

    def test_empty_body_fails_on_github_actions(self):
        environ = dict(GATE_HOST)
        environ.update(self.event_env(""))
        result = cf.check_pr_claims(environ=environ)
        self.assertEqual(result["outcome"], "FAIL")
        self.assertIn("empty body", result["line"])

    def test_malformed_event_fails_on_github_actions(self):
        path = self.root / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        result = cf.check_pr_claims(environ={
            "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_EVENT_PATH": str(path)})
        self.assertEqual(result["outcome"], "FAIL")
        self.assertIn("unreadable or not JSON", result["line"])

    def test_a_truthful_claim_still_passes_on_a_gate_host(self):
        environ = dict(GATE_HOST)
        environ.update(self.event_env("Commit tested: `%s`" % HEAD))
        result = cf.check_pr_claims(environ=environ)
        self.assertEqual(result["outcome"], "PASS")

    def test_a_developer_host_still_skips(self):
        self.assertEqual(cf.check_pr_claims(environ={})["outcome"], "SKIP")
        self.assertFalse(cf.claim_required({}))
        self.assertTrue(cf.claim_required(dict(GATE_HOST)))
        self.assertTrue(cf.claim_required({"CANOPY_REQUIRE_PR_CLAIM": "1"}))
        self.assertFalse(cf.claim_required({"GITHUB_ACTIONS": "true"}))


class GateWiringTests(unittest.TestCase):
    """``run_gate`` prints the claim line and stops before any step on FAIL."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_shape_files(self.root)

    def _report(self):
        return {"tests": [{"id": "test_demo.Demo.test_a", "outcome": "success",
                           "seconds": 0.01, "message": ""}],
                "problems": [], "jobs": 1, "elapsed": 1.0, "serial": []}

    def _run(self, environ, runner=None, check_claims=True):
        buffer = io.StringIO()
        runner = runner or FakeShardedRunner(self._report())
        code = cf.run_gate(
            self.root,
            steps=(suite_step(),),
            runner=runner,
            log_dir=self.root,
            out=buffer,
            lock_path=self.root / "gate.lock",
            check_claims=check_claims,
            environ=environ,
            discover=lambda _root: (["test_demo.Demo.test_a"], "", 0.1),
        )
        return code, buffer.getvalue(), runner

    def test_local_run_prints_skip_and_still_passes(self):
        code, text, runner = self._run({})
        self.assertEqual(code, 0, text)
        self.assertIn(SKIP_PREFIX, text)
        self.assertNotIn(PASS_PREFIX, text)
        self.assertIn("PASS: foundation files", text)
        self.assertEqual(runner.calls, [cf.SUITE_STEP])

    def test_a_truthful_claim_prints_pass_and_runs_the_suite(self):
        path = self.root / "event.json"
        path.write_text(json.dumps(pull_event("Commit tested: `%s`" % HEAD)),
                        encoding="utf-8")
        code, text, runner = self._run({"GITHUB_EVENT_PATH": str(path)})
        self.assertEqual(code, 0, text)
        self.assertIn(PASS_PREFIX + "claims=1", text)
        self.assertEqual(runner.calls, [cf.SUITE_STEP])

    def test_a_contradicted_claim_fails_before_any_step(self):
        path = self.root / "event.json"
        path.write_text(json.dumps(pull_event("Commit tested: `%s`" % OTHER)),
                        encoding="utf-8")
        runner = FakeShardedRunner(self._report())
        code, text, _ = self._run({"GITHUB_EVENT_PATH": str(path)}, runner)
        self.assertEqual(code, 1)
        self.assertIn(FAIL_PREFIX + "claims=1 contradicted=1", text)
        self.assertIn("FAIL: foundation gate is RED", text)
        self.assertEqual(runner.calls, [], "no step may run when the claim fails")

    def test_a_gate_host_without_a_body_fails_before_any_step(self):
        runner = FakeShardedRunner(self._report())
        code, text, _ = self._run(dict(GATE_HOST), runner)
        self.assertEqual(code, 1)
        self.assertIn(INPUT_FAIL, text)
        self.assertEqual(runner.calls, [])

    def test_a_push_build_without_a_body_still_runs_the_suite(self):
        runner = FakeShardedRunner(self._report())
        code, text, _ = self._run(
            {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"}, runner)
        self.assertEqual(code, 0, text)
        self.assertIn(SKIP_PREFIX, text)
        self.assertEqual(runner.calls, [cf.SUITE_STEP])

    def test_the_check_is_off_for_a_throwaway_root_by_default(self):
        # A ``--root`` that is not this checkout has no pull request, so the
        # check must not consult the environment's GITHUB_EVENT_PATH.
        code, text, _ = self._run({"GITHUB_ACTIONS": "true"}, check_claims=None)
        self.assertEqual(code, 0, text)
        self.assertNotIn("pr-claim-check", text)


if __name__ == "__main__":
    unittest.main()
