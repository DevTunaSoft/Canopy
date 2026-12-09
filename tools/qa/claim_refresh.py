#!/usr/bin/env python3
"""Rewrite a pull request's tested-commit claim to its current head.

The lander brings a pull request up to date by merging the trunk into its
branch.  That merge is a new head, so a body that recorded ``Head: <sha>`` --
or ``Commit tested: <sha>``, or any other form ``pr_claim_check`` reads -- is
now claiming a commit that is no longer the head.  The claim gate refuses to
run any step on it::

    FAIL: pr-claim-check: claims=1 contradicted=1;
      claim 1 COMMIT_SHA claimed='1435582f…' observed='4b69bdd7…'

The claim was true when the author wrote it and the lander made it false.  This
tool repairs exactly that bookkeeping failure, and nothing else:

  * it rewrites **only** the tested-commit value, at the span the checker
    reports for it, so no other number in the body can be touched;
  * it rewrites only when the claimed commit is the head or an ancestor of it
    -- the shape a lander merge leaves.  A claim that names a commit the head
    does not descend from is a real contradiction about a different line of
    history, so the tool refuses and says which commits disagree;
  * it refuses when a body carries two different candidate commits, because
    picking one would hide the contradiction the gate exists to report;
  * after the rewrite it re-reads the body from GitHub and fires the real gate
    (``tools/check_foundation.py``'s ``check_pr_claims``), so the verdict is
    the production line, not this tool's opinion.

The checker's semantics are untouched: a claim still has to equal the head.
This tool moves the claim to the head only when the move is honest.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.qa import pr_claim_check as pcc  # noqa: E402

SCHEMA = 1
DEFAULT_REPO = "DevTunaSoft/Canopy"
DEFAULT_TIMEOUT = 60.0

# Outcomes.  ``REWRITE`` and ``UNCHANGED`` are the only ones that let the
# lander carry on; the rest name a reason a human has to read.
REWRITE = "REWRITE"
UNCHANGED = "UNCHANGED"
NO_MARKER = "NO_MARKER"
AMBIGUOUS = "AMBIGUOUS"
UNREACHABLE = "UNREACHABLE"
HEAD_MOVED = "HEAD_MOVED"
REWRITE_FAILED = "REWRITE_FAILED"

PROCEED = (REWRITE, UNCHANGED, NO_MARKER)
REFUSED = (AMBIGUOUS, UNREACHABLE, HEAD_MOVED, REWRITE_FAILED)

SHA40 = re.compile(r"[0-9a-f]{40}\Z")
SHA_PREFIX = re.compile(r"[0-9a-f]{7,40}\Z")
MAX_LISTED = 3


class RefreshError(ValueError):
    """A body, head or client payload the tool refuses to interpret."""


@dataclass(frozen=True)
class Plan:
    """What to do with a body, with no I/O performed."""

    kind: str
    reason: str
    head: str
    body: str
    claimed: str | None = None
    cue: str | None = None
    markers: tuple = field(default_factory=tuple)

    @property
    def rewritten(self) -> bool:
        return self.kind == REWRITE

    def as_dict(self) -> dict:
        return {
            "schema": SCHEMA,
            "kind": self.kind,
            "reason": self.reason,
            "head": self.head,
            "claimed": self.claimed,
            "cue": self.cue,
            "markers": [dict(marker) for marker in self.markers],
            "rewritten": self.rewritten,
        }


def _one_line(value, limit=300):
    return " ".join(str(value).split())[:limit]


def _valid_sha(value, label):
    if not isinstance(value, str):
        raise RefreshError("%s must be text" % label)
    sha = value.strip().lower()
    if not SHA40.fullmatch(sha):
        raise RefreshError("%s must be a full 40-character commit SHA" % label)
    return sha


def plan(body, head_sha, reachable, own_number=0):
    """Decide what the body's tested-commit claim needs, without writing.

    *reachable(claimed, head)* answers "is *claimed* the head or an ancestor
    of it" and is supplied by the caller -- local git in a lander worktree,
    the compare API over ``gh`` -- so this decision stays pure and testable.

    A body with no recognised cue is ``NO_MARKER``, not an error: the claim
    gate does not gate such a body either (``NO_CLAIMS`` is a SKIP), so there
    is nothing to refresh and nothing to refuse.
    """
    if not isinstance(body, str):
        raise RefreshError("body must be text")
    head = _valid_sha(head_sha, "head")
    markers = pcc.tested_commit_markers(body, own_number)
    if not markers:
        return Plan(NO_MARKER,
                    "the body carries no tested-commit marker "
                    "(Commit tested:, Tested commit, Head:, Commit:)", head,
                    body)
    values = sorted({marker["sha"] for marker in markers})
    if len(values) > 1:
        # Two candidates is the one case where a rewrite is a lie: whatever
        # this tool picked, the other value would vanish from the body.
        listed = ", ".join(value[:12] for value in values[:MAX_LISTED])
        return Plan(
            AMBIGUOUS,
            "the body names %d different tested commits (%s); refusing to "
            "rewrite because picking one would hide the contradiction"
            % (len(values), listed),
            head, body, markers=tuple(markers))
    claimed = values[0]
    cue = next(m["cue"] for m in markers if m["sha"] == claimed)
    if claimed == head:
        return Plan(UNCHANGED, "the claim already names the head", head,
                    body, claimed, cue, tuple(markers))
    if not SHA_PREFIX.fullmatch(claimed):
        raise RefreshError("the claimed commit is not a SHA prefix")
    try:
        found = reachable(claimed, head)
    except Exception as exc:  # the client's failure is not a verdict
        raise RefreshError("reachability of the claimed commit could not be "
                           "established: %s" % exc.__class__.__name__) from exc
    if not found:
        return Plan(
            UNREACHABLE,
            "the body claims commit %s; the head %s is not that commit and "
            "does not descend from it, so the claim is contradicted rather "
            "than stale" % (claimed, head),
            head, body, claimed, cue, tuple(markers))
    pieces, last = [], 0
    for marker in markers:
        # Every marker with the single claimed value moves: a body that says
        # the same thing twice must not keep a stale copy behind.
        if marker["sha"] != claimed:
            continue
        pieces.append(body[last:marker["start"]])
        pieces.append(head)
        last = marker["end"]
    pieces.append(body[last:])
    return Plan(REWRITE,
                "%s %s -> %s (the claimed commit is an ancestor of the head)"
                % (cue or "tested commit", claimed, head),
                head, "".join(pieces), claimed, cue, tuple(markers))


def _verify_rewrite(before, after, expected):
    """True when only the tested-commit values changed and all name *expected*."""
    head = expected.lower()
    markers = pcc.tested_commit_markers(after, 0)
    if not markers or any(marker["sha"] != head for marker in markers):
        return False
    # Re-derive the pre-rewrite text by putting each value back in place; if
    # anything else moved, the two bodies differ.
    pieces, last = [], 0
    for marker in markers:
        pieces.append(after[last:marker["start"]])
        pieces.append("\0")
        last = marker["end"]
    pieces.append(after[last:])
    shape = "".join(pieces)
    original = pcc.tested_commit_markers(before, 0)
    old_pieces, last = [], 0
    for marker in original:
        old_pieces.append(before[last:marker["start"]])
        old_pieces.append("\0")
        last = marker["end"]
    old_pieces.append(before[last:])
    expected_shape = "".join(old_pieces)
    return shape == expected_shape


class GhClient:
    """The three requests this tool makes, through the authenticated ``gh``."""

    def __init__(self, repo=DEFAULT_REPO, *, gh="gh", timeout=DEFAULT_TIMEOUT):
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,100}",
                            repo or ""):
            raise RefreshError("repository must be owner/name")
        self.repo = repo
        self.gh = gh
        self.timeout = timeout
        self.calls = []

    def _run(self, argv):
        try:
            completed = subprocess.run(argv, capture_output=True, text=True,
                                       timeout=self.timeout, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RefreshError("gh call failed: %s"
                               % exc.__class__.__name__) from exc
        self.calls.append(tuple(argv[:4]))
        if completed.returncode != 0:
            raise RefreshError("gh returned %d: %s"
                               % (completed.returncode,
                                  _one_line(completed.stderr or "", 120)))
        return completed.stdout

    def pull(self, number):
        raw = self._run([self.gh, "api", "repos/%s/pulls/%d"
                         % (self.repo, number)])
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise RefreshError("gh returned unparseable pull request JSON") from exc
        if not isinstance(data, dict):
            raise RefreshError("gh pull request payload is invalid")
        head = data.get("head") or {}
        return {
            "number": data.get("number", number),
            "body": data.get("body") or "",
            "head": head.get("sha"),
            "state": "MERGED" if data.get("merged_at") else
                     ("OPEN" if data.get("state") == "open" else "CLOSED"),
            "url": data.get("html_url"),
        }

    def reachable(self, claimed, head):
        """True when *claimed* is *head* or an ancestor of it.

        ``compare/{base}...{head}`` reports ``ahead`` when the head merely
        extends the claimed commit, ``identical`` when they are the same
        commit, and ``diverged``/``behind`` otherwise.  A commit GitHub cannot
        resolve at all is not reachable either.
        """
        if claimed == head:
            return True
        name = claimed
        if len(name) < 40:
            # The compare endpoint wants full SHAs; resolve the prefix once.
            raw = self._run([self.gh, "api",
                             "repos/%s/commits/%s" % (self.repo, name)])
            try:
                name = json.loads(raw).get("sha") or ""
            except (ValueError, AttributeError) as exc:
                raise RefreshError("a short claim could not be resolved") from exc
            if not SHA40.fullmatch(name.lower()):
                raise RefreshError("a short claim did not resolve to a commit")
        raw = self._run([self.gh, "api", "repos/%s/compare/%s...%s"
                         % (self.repo, name, head)])
        try:
            status = json.loads(raw).get("status")
        except (ValueError, AttributeError) as exc:
            raise RefreshError("the compare payload is invalid") from exc
        return status in ("ahead", "identical")

    def edit_body(self, number, body):
        """Replace the body.  Only the body: no title, state, label or merge."""
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".md", delete=False)
        try:
            with handle:
                handle.write(body)
            self._run([self.gh, "pr", "edit", str(number), "--repo",
                       self.repo, "--body-file", handle.name])
        finally:
            try:
                os.unlink(handle.name)
            except OSError:
                pass


def gate_body(body, number, head, state, repo):
    """Fire the production claim gate on *body* at *head*.

    Public because the lander and the tests both need the verdict for a body
    that is not (yet) the live one, and a second copy of the environment
    plumbing would be a second place to get the gate's inputs wrong.
    """
    import tools.check_foundation as cf
    env = {
        cf.CLAIM_BODY_ENV: body,
        cf.CLAIM_PR_ENV: str(number),
        cf.CLAIM_REPO_ENV: repo,
        cf.CLAIM_HEAD_ENV: head,
        cf.CLAIM_STATE_ENV: state if state in ("OPEN", "CLOSED", "MERGED")
        else "OPEN",
    }
    claim = cf.check_pr_claims(env)
    return {"outcome": claim.get("outcome"), "line": claim.get("line")}


def refresh(client, number, *, head_sha=None, previous_head=None,
            dry_run=False, gate=None, repo=None):
    """Plan, publish and gate one pull request's tested-commit claim."""
    if type(number) is not int or not 1 <= number <= 10_000_000:
        raise RefreshError("pull request number is invalid")
    pull = client.pull(number)
    observed = _valid_sha(pull.get("head"), "the pull request head")
    head = _valid_sha(head_sha, "head") if head_sha else observed
    if head != observed:
        return {
            "schema": SCHEMA, "pull_request": number, "kind": HEAD_MOVED,
            "reason": "the head moved: the caller expected %s, GitHub reports "
                      "%s; nothing was rewritten" % (head, observed),
            "head": observed, "claimed": None, "rewritten": False,
            "markers": [], "gate": None, "read_only": True,
        }
    original = pull.get("body") or ""
    try:
        decision = plan(original, head, client.reachable, number)
        body, rewritten = original, False
        if decision.rewritten and not dry_run:
            client.edit_body(number, decision.body)
            # A successful call is not a successful edit: read it back.
            confirmed = client.pull(number)
            if confirmed.get("head") != head:
                raise RefreshError("the head moved during the rewrite")
            body = confirmed.get("body") or ""
            if not _verify_rewrite(original, body, head):
                return {
                    "schema": SCHEMA, "pull_request": number,
                    "kind": REWRITE_FAILED,
                    "reason": "the body read back after the edit does not "
                              "carry the rewritten claim at the head; the "
                              "rewrite was not confirmed",
                    "head": head, "claimed": decision.claimed,
                    "rewritten": False, "markers": [],
                    "gate": None, "read_only": False,
                }
            rewritten = True
    except (RefreshError, pcc.ClaimCheckError) as exc:
        return {
            "schema": SCHEMA, "pull_request": number, "kind": REWRITE_FAILED,
            "reason": "the tested-commit claim could not be refreshed: %s"
                      % _one_line(exc), "head": head, "claimed": None,
            "rewritten": False, "markers": [], "gate": None,
            "read_only": True,
        }
    # The gate reads the body that is actually on the pull request: in a dry
    # run that is the current body, so the line states the live verdict and
    # the plan states what a real run would change.
    gate = (gate or gate_body)(body, number, head,
                               pull.get("state") or "OPEN",
                               repo or getattr(client, "repo", DEFAULT_REPO))
    report = decision.as_dict()
    report.update({
        "pull_request": number,
        "rewritten": rewritten,
        "dry_run": bool(dry_run),
        "gate": gate,
        "read_only": not rewritten,
        "previous_head": previous_head,
    })
    report["reason"] = _one_line(decision.reason)
    return report


def refresh_pull_request(repo, number, *, head_sha=None, previous_head=None,
                         gh="gh", timeout=DEFAULT_TIMEOUT, dry_run=False):
    """Convenience entry point: build the gh client and refresh one pull."""
    client = GhClient(repo, gh=gh, timeout=timeout)
    return refresh(client, number, head_sha=head_sha,
                   previous_head=previous_head, dry_run=dry_run, repo=repo)


def render_text(report):
    lines = [
        "CLAIM-REFRESH pr=%d kind=%s head=%s claimed=%s cue=%s"
        % (report["pull_request"], report["kind"],
           (report.get("head") or "")[:12],
           (report.get("claimed") or "-")[:12],
           report.get("cue") or "-"),
        "reason: %s" % report.get("reason", ""),
    ]
    gate = report.get("gate") or {}
    if gate.get("line"):
        lines.append(gate["line"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Rewrite a pull request's tested-commit claim to its head.")
    parser.add_argument("number", type=int, help="pull request number")
    parser.add_argument("--repo", default=os.environ.get(
        "PR_CLAIM_CHECK_REPO", DEFAULT_REPO))
    parser.add_argument("--head", default=None,
                        help="the head the caller expects (default: GitHub's)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--dry-run", action="store_true",
                        help="plan and gate, write nothing")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    client = GhClient(args.repo, timeout=args.timeout)
    try:
        report = refresh(client, args.number, head_sha=args.head,
                         dry_run=args.dry_run)
    except (RefreshError, pcc.ClaimCheckError) as exc:
        print("CLAIM_REFRESH_ERROR:", _one_line(str(exc), 200),
              file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(render_text(report))
    if report["kind"] in REFUSED:
        return 1
    gate = report.get("gate") or {}
    return 1 if gate.get("outcome") == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
