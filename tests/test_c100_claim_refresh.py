"""Tests for the tested-commit claim refresh. No network, no real git.

A lander merge moves the head and the body still names the old one. Three
outcomes matter, and each is asserted through the production gate
(``tools/check_foundation.py``'s ``check_pr_claims``), not a stub:

  * stale after a lander merge -> rewritten to the head, gate runs and passes;
  * a commit the head does not descend from -> refused (UNREACHABLE), no edit,
    gate still FAILS;
  * two candidate commits -> refused (AMBIGUOUS) by name, no edit, both claims
    still reported, so the contradiction stays visible.

Run: python -m unittest tests.test_c100_claim_refresh -v
"""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.qa import claim_refresh as cr  # noqa: E402
from tools.qa import pr_claim_check as pcc  # noqa: E402

HEAD, OLD, WRONG, DECOY, N, PASS_1, FAIL_1, FAIL_2 = (
    "4b69bdd767434752ef1ac28c559a657601afb9ec",
    "1435582f" + "0" * 32,
    "9f2c" + "a" * 36,
    "d7bbace90c3f7ff3e94b2832dad9364d4eb575e8",
    1221,
    "PASS: pr-claim-check: claims=1 contradicted=0",
    "FAIL: pr-claim-check: claims=1 contradicted=1",
    "FAIL: pr-claim-check: claims=2 contradicted=2",
)


class Pull:
    """A pull request whose body, head and ancestry this test controls."""

    repo = "DevTunaSoft/Canopy"

    def __init__(self, body, head=HEAD, ancestors=(), accept=True):
        self.body, self.head, self.ancestors = body, head, set(ancestors)
        self.accept, self.edits = accept, []

    def pull(self, number):
        return {"number": number, "body": self.body, "head": self.head,
                "state": "OPEN", "url": "https://example.invalid/p/%d" % number}

    def reachable(self, claimed, head):
        return claimed == head or claimed in self.ancestors

    def edit_body(self, number, body):
        self.edits.append(body)
        if self.accept:
            self.body = body


def decided(body, reachable):
    return cr.plan(body, HEAD, reachable, N)


def verdict(body, head=HEAD):
    return cr.gate_body(body, N, head, "OPEN", Pull.repo)["line"]


def refreshed(body, head=HEAD, ancestors=(), **kwargs):
    return cr.refresh(Pull(body, head=head, ancestors=ancestors, **kwargs), N,
                      head_sha=head)


class TheClaimStaysAClaim(unittest.TestCase):
    def test_every_recognised_label_names_the_head(self):
        for cue in ("Head", "Commit", "Commit SHA used for tests"):
            line = verdict("%s: `%s`\n" % (cue, HEAD))
            self.assertTrue(line.startswith(PASS_1), line)

    def test_a_label_naming_another_commit_is_contradicted(self):
        self.assertTrue(verdict("Head: `%s`\n" % OLD).startswith(FAIL_1))

    def test_a_bare_commit_number_is_not_a_claim(self):
        self.assertEqual(pcc.tested_commit_markers("Commit: 12 of 14\n", N), [])
        self.assertEqual(decided("58 tests pass.\n", lambda c, h: True).kind,
                         cr.NO_MARKER)


class Decisions(unittest.TestCase):
    def test_the_stale_value_moves_and_nothing_else_does(self):
        body = "Head: `%s`\n\nBase: `%s`\n58 tests ran.\n" % (OLD, DECOY)
        decision = decided(body, lambda claimed, head: claimed in {OLD, head})
        self.assertEqual(decision.kind, cr.REWRITE)
        self.assertEqual(decision.body,
                         "Head: `%s`\n\nBase: `%s`\n58 tests ran.\n"
                         % (HEAD, DECOY))

    def test_two_candidates_are_refused_by_name(self):
        body = "Head: `%s`\nCommit tested: `%s`\n" % (DECOY, WRONG)
        decision = decided(body, lambda c, h: True)
        self.assertEqual(decision.kind, cr.AMBIGUOUS)
        self.assertIn("2 different tested commits", decision.reason)
        self.assertIn(DECOY[:12], decision.reason)
        self.assertIn(WRONG[:12], decision.reason)
        self.assertEqual(decision.body, body)

    def test_a_commit_the_head_does_not_descend_from_is_refused(self):
        decision = decided("Head: `%s`\n" % WRONG, lambda c, h: False)
        self.assertEqual(decision.kind, cr.UNREACHABLE)
        self.assertIn("does not descend", decision.reason)


class Proofs(unittest.TestCase):
    """The three outcomes the tool exists for."""

    def test_proof_1_a_stale_head_claim_is_refreshed_and_the_gate_passes(self):
        pull = Pull("Head: `%s`\n" % OLD, ancestors={OLD})
        report = cr.refresh(pull, N, head_sha=HEAD)
        self.assertEqual(report["kind"], cr.REWRITE)
        self.assertTrue(report["rewritten"])
        self.assertEqual(pull.body, "Head: `%s`\n" % HEAD)
        self.assertTrue(report["gate"]["line"].startswith(PASS_1),
                        report["gate"]["line"])

    def test_proof_2_a_wrong_claim_still_fails_and_is_not_rewritten(self):
        body = "Commit tested: `%s`\n" % WRONG
        pull = Pull(body, ancestors={OLD})
        report = cr.refresh(pull, N, head_sha=HEAD)
        self.assertEqual(report["kind"], cr.UNREACHABLE)
        self.assertEqual(pull.edits, [])
        self.assertEqual(pull.body, body)
        self.assertTrue(report["gate"]["line"].startswith(FAIL_1),
                        report["gate"]["line"])

    def test_proof_3_two_candidates_refuse_and_both_claims_stay_visible(self):
        body = "Head: `%s`\nCommit tested: `%s`\n" % (DECOY, WRONG)
        pull = Pull(body, ancestors={DECOY, WRONG})
        report = cr.refresh(pull, N, head_sha=HEAD)
        self.assertEqual(report["kind"], cr.AMBIGUOUS)
        self.assertEqual(pull.edits, [])
        self.assertIn("2 different tested commits", report["reason"])
        self.assertTrue(report["gate"]["line"].startswith(FAIL_2),
                        report["gate"]["line"])

    def test_an_edit_that_does_not_land_is_refused(self):
        report = refreshed("Head: `%s`\n" % OLD, ancestors={OLD}, accept=False)
        self.assertEqual(report["kind"], cr.REWRITE_FAILED)
        self.assertIn("not confirmed", report["reason"])


def _train_fixtures():
    """The existing fake GitHub, so the train's loop is not re-derived here."""
    path = Path(__file__).with_name("test_c100_merge_train.py")
    spec = importlib.util.spec_from_file_location("_train_fixtures", path)
    if spec is None or spec.loader is None:  # pragma: no cover
        raise unittest.SkipTest("train fixtures unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TRAIN = _train_fixtures()


class ClaimingGitHub(TRAIN.FakeGitHub):
    """The train's fake client plus a lander's claim refresh, in memory."""

    def __init__(self, body, ancestors=(), scripted=None):
        super().__init__()
        self.pull_body = Pull(body, ancestors=ancestors)
        self.scripted, self.refresh_calls = scripted, []

    def refresh_claim(self, number, *, previous_head, expected_head):
        self.refresh_calls.append((number, previous_head, expected_head))
        if self.scripted is not None:
            return self.scripted
        self.pull_body.head = expected_head
        return cr.refresh(self.pull_body, number, head_sha=expected_head,
                          previous_head=previous_head)


class TheLanderRefreshesBeforeItMerges(unittest.TestCase):
    def test_a_lander_sync_rewrites_the_claim_and_the_pull_merges(self):
        stale = TRAIN.sha("head", 301, 0)
        fake = ClaimingGitHub("Head: `%s`\n" % stale, ancestors={stale})
        fake.add(301, synced_trunk=TRAIN.sha("old", 301))
        harness = TRAIN.Harness(fake)
        result, events = harness.run(301)
        self.assertEqual(
            [e["kind"] for e in harness.named(events, "claim_refresh")],
            [cr.REWRITE])
        self.assertEqual(fake.pull_body.body,
                         "Head: `%s`\n" % fake.pulls[301].head)
        self.assertEqual([row["pr"] for row in result.merged], [301])

    def test_an_ambiguous_body_is_refused_and_never_merged(self):
        fake = ClaimingGitHub("Head: `%s`\nCommit tested: `%s`\n"
                              % (TRAIN.sha("head", 302, 0), WRONG),
                              scripted={"kind": cr.AMBIGUOUS, "reason": "two",
                                        "gate": None})
        fake.add(302, synced_trunk=TRAIN.sha("old", 302))
        harness = TRAIN.Harness(fake)
        result, events = harness.run(302)
        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"],
                         "CLAIM_AMBIGUOUS")
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(result.merged, [])


if __name__ == "__main__":
    unittest.main()
