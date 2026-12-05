"""Contract tests for wiring the PR claim checker into check_foundation.

Run: python -m unittest tests.test_c100_pr_claim_gate_wired -v
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import tools.check_foundation as cf

HEAD = "a" * 40
OTHER = "b" * 40
PR_NUMBER = 1060
ROOT = Path(__file__).resolve().parents[1]
SKIP_PREFIX = "SKIP: pr-claim-check: reason="
PASS_PREFIX = "PASS: pr-claim-check: "
FAIL_PREFIX = "FAIL: pr-claim-check: "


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

    def invoke(self, environ):
        """The gate's own entry point, not `main`, which now runs the suite."""
        stdout, stderr = io.StringIO(), io.StringIO()
        code = cf.pr_claim_gate(environ, out=stdout, err=stderr)
        return code, stdout.getvalue(), stderr.getvalue()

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

    # ---- SKIP ---------------------------------------------------------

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

    # ---- FAIL ---------------------------------------------------------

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

    # ---- invocation paths --------------------------------------------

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

    # ---- process-level behaviour -------------------------------------

    def test_main_exits_zero_locally_and_prints_skip(self):
        code, out, err = self.invoke({})
        self.assertEqual(code, 0)
        self.assertIn(SKIP_PREFIX, out)
        self.assertNotIn(PASS_PREFIX, out)
        self.assertEqual(err, "")

    def test_gate_exits_one_when_a_claim_is_contradicted(self):
        code, out, err = self.invoke(self.event_env("Commit tested: `%s`" % OTHER))
        self.assertEqual(code, 1)
        self.assertIn(FAIL_PREFIX, err)
        self.assertIn(FAIL_PREFIX, out)

    def test_gate_prints_a_pass_to_stdout_only(self):
        code, out, err = self.invoke(self.event_env("Commit tested: `%s`" % HEAD))
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(PASS_PREFIX))
        self.assertEqual(err, "")

    def test_run_gate_still_fails_a_broken_foundation_tree(self):
        """The claim check is wired in without weakening the shape gate."""
        empty = self.root / "repo"
        empty.mkdir()
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cf.run_gate(empty, environ={})
        self.assertEqual(code, 1)
        self.assertIn("FAIL: Missing required file", stdout.getvalue())
        # Shape fails first: the claim check must not mask a broken tree.
        self.assertNotIn(SKIP_PREFIX, stdout.getvalue())

    def test_local_cli_shape_run_exits_zero(self):
        """The CLI still starts locally without a PR body.

        The full gate runs the sharded suite and belongs to CI, so this runs
        its cheap half: shape checks only, which must not need a PR body.
        """
        env = {key: value for key, value in os.environ.items()
               if key != "GITHUB_EVENT_PATH"
               and not key.startswith("PR_CLAIM_CHECK_")
               and key != "GITHUB_SHA"}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        completed = subprocess.run(
            [sys.executable, "tools/check_foundation.py", "--shape-only"],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
            timeout=120, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(cf.SHAPE_PASS_ONLY, completed.stdout)


if __name__ == "__main__":
    unittest.main()
