#!/usr/bin/env python3
"""Compare what a pull request body claims with what GitHub reports.

A reviewer reads a PR body and cannot tell a measured claim from a hopeful
one: this cycle three bodies said a full suite passed when only a targeted
module had run, one said every check was green while ``qt-evidence`` was
still pending, and one described a guest run the author had not performed.

This tool extracts only a closed set of claim classes from the body and
compares each class against the observable state of the pull request:

  ``TEST_COUNT``   ``N tests``, ``N test cases`` or ``cases=N`` -- compared
                   with the ``Ran N tests`` lines printed by the head check
                   runs and their job logs.  A count the head printed is
                   ``MATCH``; a count the head did not print is
                   ``UNVERIFIABLE``.  Nothing is refuted by size.  The suite
                   runs sharded through ``run_tests.py --json``, so the CI
                   output at any commit carries the fixed-module unittest
                   steps and never a full-suite total: a number above every
                   count printed is a targeted or local run this tool cannot
                   see, which is not evidence against the body.  Only these
                   shapes are claims: ``10,455 test methods`` is a measurement
                   of the tree, not a run, and a number the tool manufactured
                   would be noise in a report whose only value is that its
                   claims are real.
  ``CHECK_GREEN``  an aggregate phrase (``all checks pass``, ``CI green``,
                   ``every check passed``) or the literal name of a check
                   that exists at the head commit, mentioned next to a green
                   word.  Each becomes its own claim.
  ``COMMIT_SHA``   a commit named by an explicit cue (``Commit tested:``,
                   ``Final head:``, ``Current head:``, ``Full head:``,
                   ``Head:``, ``Commit:``, ``Commit SHA used for tests:``,
                   ``at commit``, ``verified at``) -- compared with
                   the PR's ``headRefOid``; a 7-39 character prefix is a prefix
                   match.  A body that names a commit as its head and names one
                   that is not the head is ``CONTRADICTED``: the body is stale,
                   and stale is the shape this class exists to catch.
  ``GUEST_RUN``    a statement that a guest, VM or acceptance host run
                   occurred.  GitHub cannot show this, so it is always
                   ``UNVERIFIABLE``; the tool never invents evidence for it.
  ``MERGE``        a statement that this pull request merged -- compared
                   with ``state`` and ``mergedAt``.  The pull request has to
                   be the subject of the merge: ``This PR is merged``,
                   ``has been merged``, ``merged into integration/...``.  A
                   phrase where ``merged`` modifies a following noun ("the
                   merged vocabulary", "the merged-at column") states a
                   property of the tree, not a merge of the PR, and is not
                   a claim.

Every claim is reported on its own line with the value it claimed and the
value observed, as ``MATCH``, ``CONTRADICTED`` or ``UNVERIFIABLE``.  The tool
never says a body is honest or dishonest, and a body with no extractable
claim reports ``NO_CLAIMS`` instead of passing.  A sentence that names a
different pull request (``#895``) is not read as a claim about this one.

``UNVERIFIABLE`` belongs to a real claim GitHub cannot resolve -- a guest
run, a narrower local run, a check recorded at another commit.  It is never
the verdict for a number this tool manufactured: a claim class that exists
only in the parser is an extraction defect, not a fourth verdict, so the
shapes above are exact rather than permissive.

A test count or a green phrase is read from the body's own prose only.  These
bodies paste the output of the run they describe -- indented or fenced blocks
of ``Ran N tests`` and ``name PASS`` lines -- and that output is an echo of a
command, not a claim the author made about the head.  Reading it turns a
body's own example output into a contradiction against itself, so code blocks
are blanked before those two classes are extracted.  A ``COMMIT_SHA`` cue is
not blanked: ``Commit tested:`` is how the harness records the commit a run
used, and it is meant to be read.

Read-only and bounded: one GET for the pull request metadata and one for a
single page of check runs at the head (at most ``MAX_CHECKS`` entries, no
paging); when, and only when, the body makes a test-count claim, at most
``MAX_LOGS`` job logs are read for their count lines (``Ran N tests`` from
unittest, ``N tests run`` from the sharded runner).  Every
request has a timeout, no comment, label, review, close or merge call is
made, and nothing is written to the repository.
"""
import argparse
import json
import os
import re
import subprocess
import sys

SCHEMA = 1
DEFAULT_REPO = "DevTunaSoft/Canopy"
MAX_CHECKS = 30
MAX_LOGS = 3
MAX_BODY_CHARS = 65_536
MAX_CLAIMS = 64
MAX_TEXT = 200
DEFAULT_TIMEOUT = 20.0

MATCH = "MATCH"
CONTRADICTED = "CONTRADICTED"
UNVERIFIABLE = "UNVERIFIABLE"

STATUS_REPORTED = "CLAIMS_REPORTED"
STATUS_NO_CLAIMS = "NO_CLAIMS"

KIND_TEST_COUNT = "TEST_COUNT"
KIND_CHECK_GREEN = "CHECK_GREEN"
KIND_COMMIT_SHA = "COMMIT_SHA"
KIND_GUEST_RUN = "GUEST_RUN"
KIND_MERGE = "MERGE"

KINDS = (KIND_TEST_COUNT, KIND_CHECK_GREEN, KIND_COMMIT_SHA,
         KIND_GUEST_RUN, KIND_MERGE)
VERDICTS = (MATCH, CONTRADICTED, UNVERIFIABLE)

# A test-count claim is a number that names a *run*: ``46 tests``, ``9 test
# cases`` or ``cases=46``.  The shape is required, not merely the
# neighbourhood: a number beside any plural noun (``10,455 test methods``,
# ``1,234 modules``) measures the tree, and reading it as a run count
# manufactures a claim the body never made.  A gate that reports numbers nobody
# claimed teaches reviewers to ignore it, and the contradiction it exists to
# catch walks through.
#
# The number is matched whole -- ``1,234`` or ``10,455`` -- so a thousands
# separator can never yield its last three digits as a count of ``455``.  The
# phrase must sit on one line: a number that ends a line and a noun that starts
# the next are not one phrase, and joining them is how a wrapped measurement
# becomes a claim.
_COUNT = r"(?P<n>[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,6})"

TEST_COUNT = re.compile(
    r"(?<![\w.,])" + _COUNT + r"[ \t]+(?:tests\b|test[ \t]+cases?\b)",
    re.IGNORECASE)

# ``cases=N`` is the machine-readable form of the same claim.  A flag such as
# ``--max-cases=42`` limits a parameter; it does not count a run, so the
# lookbehind refuses a hyphenated prefix.
CASES_COUNT = re.compile(
    r"(?<![-\w])cases[ \t]*=[ \t]*" + _COUNT + r"\b",
    re.IGNORECASE)

AGGREGATE_GREEN = re.compile(
    r"(?:"
    r"\ball\s+(?:the\s+)?checks?\s+(?:are\s+|were\s+|is\s+|was\s+)?"
    r"(?:green|passing|pass(?:ed)?|successful|clean)\b"
    r"|\ball\s+(?:checks?\s+)?green\b"
    r"|\bevery\s+(?:check|test|gate)\s+(?:passed|is\s+green|passes)\b"
    r"|\b(?:ci|checks?)\s+(?:is|are|was|were|all)\s+(?:green|passing|clean)\b"
    r"|\bgreen\s+(?:ci|checks?)\b"
    r"|\bci\s+(?:green|passes|passed)\b"
    r")",
    re.IGNORECASE)

GREEN_NEAR = re.compile(
    r"\b(?:pass(?:ed|es|ing)?|green|success(?:ful(?:ly)?)?|clean|ok)\b",
    re.IGNORECASE)

# The commit a body says it tested, in the conventions these bodies use.  A
# body that records its head with ``Final head:`` / ``Current head:`` /
# ``Full head:`` / ``Head:`` and then rebases leaves the line behind, and a
# stale head is exactly what a reviewer cannot see: the number in the body and
# the number on the pull request both look like commits.  An audit of thirty
# merged bodies found ten naming a head that is not the merged head, two to
# forty-three commits behind; eight of the ten use one of these five cues, and
# the tool -- which read only ``Commit tested:`` -- reported none of them.
# ``Commit tested:`` stays because the harness writes it; the head forms are
# added because authors do.
_SHA_CUE = (
    r"(?:final\s+head|current\s+head|full\s+head"
    r"|head\s+commit|commit\s+tested|tested\s+commit"
    r"|commit\s+sha\s+used\s+(?:for\s+)?tests?"
    r"|at\s+commit|verified\s+(?:at|on)\s+commit|commit\s+under\s+test"
    r"|head)")

# The separator admits markdown emphasis as well as the colon and backtick the
# body may put between the cue and the value (``**Head:** `abc1234` ``).  The
# value must contain a hex letter: eight all-digit characters after a cue are
# a date (``20261206``) or a run id, not a commit.
SHA_CLAIM = re.compile(
    r"\b" + _SHA_CUE + r"\b[^0-9A-Za-z\n]{0,12}"
    r"(?=[0-9a-f]*[a-f])(?P<sha>[0-9a-f]{7,40})\b",
    re.IGNORECASE)

# ``Commit: <sha>`` is the other label these bodies use.  A bare ``commit``
# inside a sentence is how a body names a prerequisite, a base or a follow-up
# commit ("the commit that fixed #1173"), so only a line-leading label counts
# and it must carry a hex letter: a date or a run id after the colon is not a
# commit.  No body in the last forty pull requests used this form; it is read
# because authors do write it, not because the audit found it.
SHA_LABEL_COMMIT = re.compile(
    r"^[ \t>|*_~-]{0,6}(?:\*\*)?commit(?:\*\*)?[ \t]*:[ \t]*[`'\"]?"
    r"(?=[0-9a-f]*[a-f])(?P<sha>[0-9a-f]{7,40})\b",
    re.IGNORECASE | re.MULTILINE)

GUEST_RUN = re.compile(
    r"(?:"
    r"\bguest\s+verification\b"
    r"|\b(?:real|live|actual|manual)\s+(?:read-only\s+|runtime\s+)?"
    r"(?:run|runs|execution|session|test)\b[^.\n]{0,60}"
    r"\b(?:guest|vm|virtual\s+machine|acceptance\s+host)\b"
    r"|\b(?:run|ran|executed|launched)\b[^.\n]{0,40}"
    r"\b(?:on|in|inside)\s+the\s+(?:guest|vm|virtual\s+machine)\b"
    r"|\bin\s+the\s+real\s+[^.\n]{0,30}\bguest\b"
    r"|\bvm\s+run\b"
    r")",
    re.IGNORECASE)

# A merge claim is the pull request as the *subject* of a merge: a copula or
# the merge verb attached to the PR noun phrase ("is merged", "has been
# merged", "has now been merged", "merged into").  The words merely sitting
# near each other are not a claim.  The looser shape -- ``this PR`` within
# forty characters of ``merged`` -- read #1205's real heading, "## Every
# sentence this PR introduces, re-derived against the merged vocabulary", as
# an assertion that the PR had merged, and failed foundation twice on prose
# that was accurate.  Here ``merged`` modifies the noun after it ("the merged
# vocabulary", "the merged-at column"), so there is no predicate and no
# claim.  The compound-noun forms are why the bare verb branch requires a
# merge complement: ``merged into|in|to|at|on|with`` is a verb with an
# adjunct ("merged with 3/3 checks", "merged at 21:54"), while ``merged
# vocabulary`` is an adjective.  A transitive object (``merged the two
# tables``) is the PR's content, not a merge event, so it is not read.  A
# passive with no subject ("has now been merged") is still read, because
# that is how these bodies state the fact.
MERGE_ASSERTION = re.compile(
    r"(?:"
    # The PR noun phrase, then a copula or the merge verb itself.
    r"\bthis\s+(?:pr|pull\s+request)\b[ \t*_`]{0,6}"
    r"(?:(?:is|was|got)\s+(?:now\s+|already\s+|finally\s+|fully\s+)*merged\b"
    r"|(?:has|had)\s+(?:now\s+|already\s+|finally\s+)*(?:been\s+)?"
    r"(?:now\s+|already\s+)?merged\b"
    r"|merged\b(?=\s*(?:into|in|to|at|on|with)\b))"
    r"|\bhas\s+(?:now\s+)?been\s+merged\b"
    r"|\b(?:was|is)\s+merged\s+into\s+`?integration/"
    r"|\bmerge\s+(?:is\s+)?complete(?:d)?\b"
    r"|\bmerged\s+at\s+\d{4}-[0-9]{2}-[0-9]{2}"
    r")",
    re.IGNORECASE)

MERGE_NEGATION = re.compile(
    r"\b(?:not|no|never|un|without)\s*(?:merged|merges?|merge)\b|"
    r"\bunmerged\b",
    re.IGNORECASE)

OTHER_PR = re.compile(r"#(?P<n>[0-9]{1,7})\b")
NEWLINES = (chr(13), chr(10))
CI_TEST_LINE = re.compile(r"\bRan\s+(?P<n>[0-9]{1,6})\s+tests?\b")
# ``tools/run_tests.py`` runs the suite in shards and prints one summary line
# per job -- ``4 shard(s), 10549 tests run, 1 failed, 108 skipped`` -- so the
# full-suite count in a CI log is written in this dialect, not unittest's
# ``Ran N tests``.  A reader that knows only ``Ran N tests`` finds no count at
# all in a foundation job log, which is what made a test-count claim
# unverifiable in CI even where the number is printed.
CI_SHARDED_LINE = re.compile(r"\b(?P<n>[0-9]{1,6})\s+tests?\s+run\b")
CI_COUNT_PATTERNS = (CI_TEST_LINE, CI_SHARDED_LINE)
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
SHA_PREFIX = re.compile(r"[0-9a-f]{7,40}\Z")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n{2,}|\r\n\r\n")


class ClaimCheckError(ValueError):
    """A body, client payload or argument the tool refuses to interpret."""


def _clip(value, limit=MAX_TEXT):
    text = value if isinstance(value, str) else str(value)
    return text[:limit]


def _sentences(body):
    """Split a body into bounded sentence-ish units without regex backtracking."""
    return [part for part in SENTENCE_SPLIT.split(body) if part.strip()]


def _names_other_pr(unit, own_number):
    for match in OTHER_PR.finditer(unit):
        try:
            number = int(match.group("n"))
        except ValueError:  # pragma: no cover - regex guarantees digits
            continue
        if number != own_number:
            return True
    return False


def _claim(kind, text, **values):
    record = {"kind": kind, "text": _clip(" ".join(text.split()))}
    record.update(values)
    return record


FULL_SUITE_BREADTH = re.compile(
    r"\b(?:full|entire|whole|complete)\s+(?:test\s+)?suite\b"
    r"|\ball\s+(?:the\s+)?tests\b"
    r"|\bfull\s+(?:test\s+)?run\b"
    r"|\bevery\s+test\b",
    re.IGNORECASE)


def _extract_test_counts(body):
    claims = []
    matches = []
    for pattern in (TEST_COUNT, CASES_COUNT):
        matches.extend(pattern.finditer(body))
    # The two shapes must still be reported in the order the body wrote them.
    for match in sorted(matches, key=lambda m: m.start()):
        try:
            number = int(match.group("n").replace(",", ""))
        except ValueError:  # pragma: no cover - regex guarantees digits
            continue
        if not 0 <= number <= 1_000_000:
            continue
        unit = _unit_around(body, match.start(), match.end())
        claims.append(_claim(
            KIND_TEST_COUNT, match.group(0), claimed=number,
            breadth=bool(FULL_SUITE_BREADTH.search(unit))))
    return claims


def _extract_aggregate_green(body, own_number):
    # "all checks pass" is one fact about the head, so a body that says it
    # three ways still makes one claim.
    for match in AGGREGATE_GREEN.finditer(body):
        if _in_inline_code(body, match.start(), match.end()):
            continue
        unit = _unit_around(body, match.start(), match.end())
        if _names_other_pr(unit, own_number):
            continue
        if THIRD_PARTY.search(unit):
            continue
        return [_claim(KIND_CHECK_GREEN, match.group(0),
                       name=None, aggregate=True)]
    return []


COMMAND_CONTEXT = re.compile(
    r"\bpython(?:3)?\s|\bunittest\b|\bgh\s|\.py\b|\btools/|\btests/|\bdocs/",
    re.IGNORECASE)

# A body that describes what another body or another author said is not
# making that statement about itself.
THIRD_PARTY = re.compile(
    r"\bbodies\b|\bthe author\b|\bauthors\b|"
    r"\b(?:said|stated|described|reported)\b",
    re.IGNORECASE)


def _line_block(body, start, end):
    """The line around a match plus a short tail, for command-context checks."""
    left = body.rfind("\n", 0, max(0, start - 300))
    right = body.find("\n", end)
    return body[max(0, left):right if right != -1 else min(len(body),
                                                           end + 200)]


def _extract_named_checks(body, check_names):
    """A check name counts as a claim only beside a green word in the body.

    A line that runs a command (``python tools/check_foundation.py``) or
    quotes a path is describing that command, not asserting the CI check of
    the same name, so it is skipped: the two names collide by design in this
    repository.
    """
    claims = []
    for name in check_names:
        if len(name) < 3:
            continue
        pattern = re.compile(
            r"(?<![A-Za-z0-9_/.-])" + re.escape(name) + r"(?![A-Za-z0-9_/.-])",
            re.IGNORECASE)
        for match in pattern.finditer(body):
            window = body[max(0, match.start() - 100):match.end() + 100]
            if not GREEN_NEAR.search(window):
                continue
            block = _line_block(body, match.start(), match.end())
            if COMMAND_CONTEXT.search(block) or THIRD_PARTY.search(block):
                continue
            claims.append(_claim(KIND_CHECK_GREEN, name, name=name,
                                 aggregate=False))
            break
    return claims


FENCE_LINE = re.compile(r"[ \t]*(?:```|~~~)")


def _prose(body):
    """Blank the body's pasted output blocks, preserving every offset.

    These bodies show the run they are describing: an indented or fenced block
    of ``Ran 58 tests`` and ``name PASS`` lines, pasted from a command.  That
    block is an echo of what a wrapper printed, not a claim the author made
    about the head, and reading it turns a body's own example output into a
    contradiction against itself.  Masking instead of deleting keeps match
    offsets identical, so the same code can scan prose and quote context.

    A line indented by four spaces is a code block in Markdown; a tab likewise.
    """
    out = list(body)
    in_fence = False
    pos = 0
    for line in body.splitlines(keepends=True):
        stripped = line.lstrip(" \t")
        is_fence = FENCE_LINE.match(line) is not None
        blank = False
        if in_fence:
            blank = True
            if is_fence:
                in_fence = False
        elif is_fence:
            blank = True
            in_fence = True
        elif line.startswith("    ") or line.startswith("\t"):
            blank = True
        if blank:
            for index in range(pos, pos + len(line)):
                if out[index] not in NEWLINES:
                    out[index] = " "
        pos += len(line)
    return "".join(out)


def _line_around(body, start, end):
    """The single line holding a match, for another-pull-request checks."""
    left = body.rfind("\n", 0, start) + 1
    right = body.find("\n", end)
    return body[left:right if right != -1 else len(body)]


def _line_start(body, start):
    return body.rfind("\n", 0, start) + 1


def _cue_text(body, start):
    """The label a marker sat behind (``Head``, ``Commit tested``), for reports."""
    return _clip(re.sub(r"[^A-Za-z ]+", " ", body[_line_start(body, start):start])
                 .strip(), 40)


def tested_commit_markers(body, own_number=0):
    """Every recognised tested-commit cue, with the span of its value.

    The span bounds the SHA characters only, so a caller that rewrites the
    value cannot touch any other number in the body: the claim is the hex
    string, not the line it sits on.  A cue on a line that names a different
    pull request is skipped, exactly as the claim extraction skips it, so a
    body listing its dependencies above its own head line still reports one
    marker.

    One vocabulary, two consumers: ``_extract_sha`` turns these markers into
    claims, and ``tools/qa/claim_refresh.py`` rewrites the value the marker
    points at.  A cue added here is recognised by both in the same change.
    """
    if not isinstance(body, str):
        raise ClaimCheckError("body must be text")
    markers = []
    for pattern in (SHA_CLAIM, SHA_LABEL_COMMIT):
        for match in pattern.finditer(body):
            sha = match.group("sha").lower()
            if not SHA_PREFIX.fullmatch(sha):
                continue
            start, end = match.span("sha")
            line = _line_around(body, match.start(), match.end())
            if _names_other_pr(line, own_number):
                continue
            markers.append({
                "sha": sha,
                "start": start,
                "end": end,
                "cue": _cue_text(body, match.start("sha")),
            })
    markers.sort(key=lambda marker: marker["start"])
    unique, seen = [], set()
    for marker in markers:
        key = (marker["start"], marker["end"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(marker)
        if len(unique) >= MAX_CLAIMS:
            break
    return unique


def _extract_sha(body, own_number=0):
    claims = []
    for marker in tested_commit_markers(body, own_number):
        # The value is the claim; the cue is only how the body introduced it.
        claims.append(_claim(KIND_COMMIT_SHA, marker["sha"],
                             claimed=marker["sha"]))
    return claims



def _extract_guest(body):
    # A body that says it ran on the guest three times still makes one
    # statement of that class; report it once instead of three times.
    for match in GUEST_RUN.finditer(body):
        if _in_inline_code(body, match.start(), match.end()):
            continue
        unit = _unit_around(body, match.start(), match.end())
        if THIRD_PARTY.search(unit):
            continue
        return [_claim(KIND_GUEST_RUN, match.group(0))]
    return []


def _extract_merge(body, own_number):
    claims = []
    for unit in _sentences(body):
        match = MERGE_ASSERTION.search(unit)
        if match is None:
            continue
        if MERGE_NEGATION.search(unit):
            continue
        if _names_other_pr(unit, own_number):
            continue
        if THIRD_PARTY.search(unit):
            continue
        claims.append(_claim(KIND_MERGE, match.group(0)))
    return claims


def _in_inline_code(body, start, end):
    """True when a match sits inside a single-backtick code span.

    A body that writes `` `all checks pass` `` is quoting the vocabulary, not
    asserting it; a body that writes ``All checks pass.`` is asserting it.
    """
    line_start = body.rfind("\n", 0, start) + 1
    line_end = body.find("\n", end)
    line = body[line_start:line_end if line_end != -1 else len(body)]
    offset = start - line_start
    if line.count("`") < 2:
        return False
    return line[:offset].count("`") % 2 == 1


def _unit_around(body, start, end):
    left = max(body.rfind("\n\n", 0, start), body.rfind(". ", 0, start))
    right_candidates = [body.find(mark, end) for mark in ("\n\n", ". ")]
    right = min([c for c in right_candidates if c != -1] or [len(body)])
    return body[left + 1 if left != -1 else 0:right + 1]


# ``extract_claims`` threads the pull request number through so a sentence
# naming a different pull request is never read as a claim about this one.
def extract_claims(body, own_number=0, check_names=()):
    """Extract the bounded claim set from a body.  Order is stable."""
    if not isinstance(body, str):
        raise ClaimCheckError("body must be text")
    if len(body) > MAX_BODY_CHARS:
        raise ClaimCheckError("body is oversized")
    claims = []
    prose = _prose(body)
    claims.extend(_extract_merge(body, own_number))
    claims.extend(_extract_aggregate_green(prose, own_number))
    claims.extend(_extract_named_checks(prose, tuple(check_names)))
    claims.extend(_extract_sha(body, own_number))
    claims.extend(_extract_test_counts(prose))
    claims.extend(_extract_guest(body))
    # One claim per (kind, normalised value); the body may repeat a phrase.
    unique, seen = [], set()
    for claim in claims:
        key = (claim["kind"], claim["text"].lower(),
               claim.get("name"), claim.get("claimed"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(claim)
        if len(unique) >= MAX_CLAIMS:
            break
    for index, claim in enumerate(unique, start=1):
        claim["id"] = index
    return unique


def _check_is_green(check):
    return (check["status"] == "completed"
            and check["conclusion"] == "success")


def _check_is_settled(check):
    """True when the head's verdict for this check exists.

    ``_validated_observations`` normalises every unfinished status to
    ``pending``.  An unsettled check is not a failed check: a run that reads
    the head while it is still producing checks must not call a pending entry
    red, which is why the provisional path (below) separates the two.
    """
    return check["status"] == "completed"


def _describe(check):
    return "status=%s conclusion=%s" % (check["status"],
                                        check["conclusion"] or "none")


MAX_LOG_CHARS = 2_000_000


def _collapse_latest(checks):
    """One entry per check name: the newest run of that check.

    GitHub keeps every attempt of a check on the same commit, and the CLI
    client already asks for ``filter=latest``.  A body that claims "all checks
    green" is a claim about the head, so an older cancelled or failed attempt
    must never contradict a newer success of the same check -- but a payload
    carrying both attempts (a re-run, or a second app reporting the same name)
    would otherwise be counted twice and reported as "6/9 green".

    Recency decides only when both entries carry a stamp; ``completed_at``
    beats ``started_at`` because a completed run has a verdict to report.  An
    entry with no stamp is a run that has not started, or a payload that
    carries no timestamps at all: list order is then the whole signal, and it
    is newest first, so the entry already in hand keeps its place.  Letting a
    stamp displace an un-stamped entry would read a failing or still-queued
    newest run as green from the attempt before it.  Order of first
    appearance is preserved so reports stay stable.
    """
    latest, order = {}, []
    for check in checks:
        name = check["name"]
        stamp = check.get("completed_at") or check.get("started_at")
        if name not in latest:
            latest[name] = (stamp, check)
            order.append(name)
            continue
        previous_stamp, _ = latest[name]
        if stamp and previous_stamp is not None and stamp > previous_stamp:
            latest[name] = (stamp, check)
    return [latest[name][1] for name in order]


def _log_test_counts(checks, head_sha, logs):
    """Return (sorted counts, note, sorted suite counts) for the head.

    A job log usually carries several lines -- targeted module runs early and
    the full suite last -- so the observation is the set of counts that were
    actually printed, not one chosen favourite.  A claim matches when its own
    number appears in that set; a claim whose number never appears is
    reported against the numbers that did.

    Two dialects are read: unittest's ``Ran N tests`` and the sharded runner's
    ``... N tests run``.  The foundation job prints only the second one, so a
    reader that knows only the first reports "no count" for every CI log.  The
    sharded counts are also returned apart, because they are the only ones that
    measure the whole suite: a module's ``Ran 9 tests`` from another job cannot
    refute a claim about the suite total.
    """
    counts = set()
    suite = set()
    for check in checks:
        if check.get("head_sha") not in (None, head_sha):
            continue
        blob = "\n".join(filter(None, (check.get("summary"),
                                       check.get("text"))))
        for pattern in CI_COUNT_PATTERNS:
            for match in pattern.finditer(blob[:MAX_BODY_CHARS]):
                counts.add(int(match.group("n")))
        for match in CI_SHARDED_LINE.finditer(blob[:MAX_BODY_CHARS]):
            suite.add(int(match.group("n")))
    for text in logs:
        if not isinstance(text, str):
            continue
        for pattern in CI_COUNT_PATTERNS:
            for match in pattern.finditer(text[:MAX_LOG_CHARS]):
                counts.add(int(match.group("n")))
        for match in CI_SHARDED_LINE.finditer(text[:MAX_LOG_CHARS]):
            suite.add(int(match.group("n")))
    ordered = sorted(counts)
    readable = [text for text in logs if isinstance(text, str) and text.strip()]
    if not ordered:
        if readable:
            return [], ("no test count line ('Ran N tests' or 'N tests run') "
                        "in the head job log"), []
        return [], ("no test count line in the head check output and no "
                    "job log was readable"), []
    shown = ", ".join(str(n) for n in ordered[:6])
    return ordered, ("head output printed Ran %s tests (%d job log(s) read)"
                     % (shown, len(logs))), sorted(suite)


def _evaluate_claim(claim, observations):
    checks = observations["checks"]
    head_sha = observations["head_sha"]
    kind = claim["kind"]
    result = {"id": claim["id"], "kind": kind, "text": claim["text"],
              "claimed": None, "observed": None,
              "verdict": UNVERIFIABLE, "evidence": ""}

    if kind == KIND_TEST_COUNT:
        result["claimed"] = claim["claimed"]
        observed = observations["test_counts"]
        suite = observations.get("suite_counts") or []
        provisional = bool(observations.get("provisional"))
        printed = ", ".join(str(n) for n in observed[:6]) if observed else ""
        result["observed"] = list(observed) if observed else None
        if not observed:
            result["evidence"] = observations["test_count_note"]
            result["verdict"] = UNVERIFIABLE
        elif claim["claimed"] in observed:
            result["verdict"] = MATCH
            if claim.get("breadth"):
                result["evidence"] = ("body claims the whole suite; the head "
                                      "printed %d tests" % claim["claimed"])
            else:
                result["evidence"] = ("the head printed Ran %d tests"
                                      % claim["claimed"])
        elif suite and claim.get("breadth"):
            # The sharded runner's own ``N tests run`` line is the only count
            # that measures the whole suite.  A breadth claim that disagrees
            # with it is refuted by the suite's own number, never by a module
            # count from another job.
            result["observed"] = list(suite)
            result["verdict"] = CONTRADICTED
            result["evidence"] = (
                "body claims the full suite ran %d tests; the sharded suite "
                "line printed %s"
                % (claim["claimed"], ", ".join(str(n) for n in suite)))
        elif suite and claim["claimed"] > max(suite):
            result["observed"] = list(suite)
            result["verdict"] = CONTRADICTED
            result["evidence"] = (
                "body claims %d tests; the sharded suite line printed %s"
                % (claim["claimed"], ", ".join(str(n) for n in suite)))
        elif provisional:
            # No readable suite line yet: the counts in hand are module runs
            # from the same run, which cannot settle a suite total.
            result["observed"] = list(observed)
            result["verdict"] = UNVERIFIABLE
            result["evidence"] = (
                "body claims %d tests; the largest count this run can read is "
                "%d and the sharded suite count line is not readable from "
                "inside it, so the claim cannot be settled here"
                % (claim["claimed"], max(observed)))
        else:
            # No readable suite count line and not a provisional read: there is
            # deliberately no refutation here, by size or otherwise.  The
            # counts in hand are module runs (`Ran 9 tests` from another job),
            # which cannot show that a suite total was never printed.  A count
            # above every number printed is therefore a targeted, local or
            # sharded run whose output this tool never reads -- it is not
            # evidence that the body is wrong.  The branch that read
            # ``claimed > max(observed)`` as CONTRADICTED produced twelve
            # verdicts in this repository and six of them were true claims
            # checked by a method CI does not run.  Reporting "not decidable
            # here" is the honest answer to a comparison that cannot be made.
            result["verdict"] = UNVERIFIABLE
            result["evidence"] = (
                "body claims %d tests; the head's CI output printed %s and "
                "carries no full-suite total, so a count outside that set "
                "names a run this tool cannot see"
                % (claim["claimed"], printed))

    elif kind == KIND_CHECK_GREEN:
        provisional = bool(observations.get("provisional"))
        if claim["aggregate"]:
            result["claimed"] = "all checks green"
            if not checks:
                result["evidence"] = (observations.get("checks_note")
                                      or "no checks recorded at the head commit")
                result["verdict"] = UNVERIFIABLE
                return result
            settled = [c for c in checks if _check_is_settled(c)]
            unsettled = [c for c in checks if not _check_is_settled(c)]
            if provisional:
                # Inside the run that produces these checks, an entry that has
                # not finished is not a failure; only a settled one can be.
                bad = [c for c in settled if not _check_is_green(c)]
            else:
                # The CLI reads a head it did not produce: a check still
                # pending there cannot support "all checks pass".
                bad = [c for c in checks if not _check_is_green(c)]
            if not bad and provisional and unsettled:
                # The reader is the run producing these checks: its own entry
                # is still in flight, and so may be others started from the
                # same event.  "All checks pass" is not false here and not
                # true yet, so it is neither matched nor contradicted.
                result["observed"] = "%d/%d settled green" % (
                    len(settled) - len(bad), len(checks))
                result["verdict"] = UNVERIFIABLE
                result["evidence"] = (
                    "%d of %d check(s) at the head had not finished when this "
                    "run read them (this run is one of them); a run cannot "
                    "observe the verdict of the checks it is part of"
                    % (len(unsettled), len(checks)))
                return result
            if not bad:
                result["observed"] = "%d/%d green" % (len(checks), len(checks))
                result["verdict"] = MATCH
                result["evidence"] = "every recorded check is successful"
            else:
                names = ", ".join("%s (%s)" % (c["name"], _describe(c))
                                  for c in bad[:5])
                result["observed"] = "%d/%d green" % (
                    len(checks) - len(bad), len(checks))
                result["verdict"] = CONTRADICTED
                result["evidence"] = "not green at head: " + names
            return result
        name = claim["name"]
        result["claimed"] = "%s green" % name
        match = next((c for c in checks if c["name"] == name), None)
        if match is None:
            # A note only explains an empty read; when the head's checks were
            # read and this one is not among them, the absence is the fact.
            result["evidence"] = (
                (observations.get("checks_note") if not checks else None)
                or ("no check named %r is recorded at the head commit" % name))
            return result
        if match.get("head_sha") not in (None, head_sha):
            result["evidence"] = ("the check %r was recorded at %s, not at "
                                  "the head %s" % (name, match["head_sha"],
                                                   head_sha))
            return result
        result["observed"] = _describe(match)
        if not _check_is_settled(match) and provisional:
            result["verdict"] = UNVERIFIABLE
            result["evidence"] = (
                "check %r is still %s at the head; this run is producing it, "
                "so its verdict cannot be read from inside the run"
                % (name, match.get("raw_status") or match["status"]))
        elif _check_is_green(match):
            result["verdict"] = MATCH
            result["evidence"] = "check %r is successful at the head" % name
        else:
            result["verdict"] = CONTRADICTED
            result["evidence"] = ("body claims %r green; head reports %s"
                                  % (name, _describe(match)))

    elif kind == KIND_COMMIT_SHA:
        claimed = claim["claimed"]
        result["claimed"] = claimed
        result["observed"] = head_sha
        if SHA40.fullmatch(claimed):
            if claimed == head_sha:
                result["verdict"] = MATCH
                result["evidence"] = "claimed commit is the head commit"
            else:
                result["verdict"] = CONTRADICTED
                result["evidence"] = ("body claims commit %s; head is %s"
                                      % (claimed, head_sha))
        else:
            if head_sha.startswith(claimed):
                result["verdict"] = MATCH
                result["evidence"] = ("claimed prefix %s matches head %s"
                                      % (claimed, head_sha[:len(claimed)]))
            else:
                result["verdict"] = CONTRADICTED
                result["evidence"] = ("body claims commit prefix %s; head is "
                                      "%s" % (claimed, head_sha))

    elif kind == KIND_GUEST_RUN:
        result["claimed"] = "guest or VM run performed"
        result["evidence"] = ("a guest or VM execution leaves no record in "
                              "the GitHub API; this tool cannot observe it")
        result["verdict"] = UNVERIFIABLE

    elif kind == KIND_MERGE:
        state = observations["state"]
        merged_at = observations["merged_at"]
        result["claimed"] = "merged"
        result["observed"] = ("state=%s mergedAt=%s"
                              % (state, merged_at or "none"))
        if state == "MERGED" and merged_at:
            result["verdict"] = MATCH
            result["evidence"] = "GitHub reports the pull request merged"
        elif state == "MERGED":
            result["evidence"] = ("GitHub reports MERGED without a mergedAt "
                                  "timestamp; the merge instant is unproven")
        else:
            result["verdict"] = CONTRADICTED
            result["evidence"] = ("body claims a merge; GitHub reports "
                                  "state=%s" % state)

    result["text"] = _clip(claim["text"])
    return result


def evaluate(body, observations, own_number=0):
    """Return the fixed-shape claim report for a body and observations."""
    checks = observations["checks"]
    names = [check["name"] for check in checks]
    claims = extract_claims(body, own_number, names)
    results = [_evaluate_claim(claim, observations) for claim in claims]
    counts = {verdict.lower(): 0 for verdict in VERDICTS}
    for result in results:
        counts[result["verdict"].lower()] += 1
    contradicted = [r["id"] for r in results if r["verdict"] == CONTRADICTED]
    return {
        "schema": SCHEMA,
        "repository": observations["repository"],
        "pull_request": observations["number"],
        "url": observations.get("url"),
        "status": STATUS_REPORTED if results else STATUS_NO_CLAIMS,
        "observable": {
            "head_sha": observations["head_sha"],
            "state": observations["state"],
            "merged_at": observations["merged_at"],
            "draft": observations.get("draft"),
            "checks_total": observations.get("checks_total", len(checks)),
            "checks_read": len(checks),
            "checks": [
                {"name": _clip(c["name"]), "status": c["status"],
                 "conclusion": c["conclusion"]}
                for c in checks
            ],
            "test_counts": list(observations["test_counts"]),
            "test_count_note": observations["test_count_note"],
            "suite_counts": list(observations.get("suite_counts") or []),
            "provisional": bool(observations.get("provisional")),
            "checks_note": observations.get("checks_note") or "",
        },
        "claims": results,
        "counts": {
            "total": len(results),
            "match": counts["match"],
            "contradicted": counts["contradicted"],
            "unverifiable": counts["unverifiable"],
        },
        "contradicted_ids": contradicted,
        "limits": {
            "max_checks": MAX_CHECKS,
            "max_body_chars": MAX_BODY_CHARS,
            "max_claims": MAX_CLAIMS,
            "timeout_seconds": observations.get("timeout_seconds"),
            "api_calls": observations.get("api_calls", 2),
        },
        "read_only": True,
    }


def _bounded_text(value, label, limit=4096):
    if not isinstance(value, str) or len(value) > limit:
        raise ClaimCheckError("client %s is invalid" % label)
    return value


def _validated_observations(repo, number, pull, runs, timeout, logs=(),
                            api_calls=2):
    """Fail closed on any client payload the tool would otherwise reinterpret."""
    if not isinstance(pull, dict):
        raise ClaimCheckError("client pull request payload is invalid")
    head_sha = pull.get("headSha")
    if not isinstance(head_sha, str) or not SHA40.fullmatch(head_sha.lower()):
        raise ClaimCheckError("client head SHA is malformed")
    head_sha = head_sha.lower()
    state = pull.get("state")
    if state not in ("OPEN", "CLOSED", "MERGED"):
        raise ClaimCheckError("client pull request state is unsupported")
    merged_at = pull.get("mergedAt")
    if merged_at is not None:
        merged_at = _bounded_text(merged_at, "mergedAt")
    body = pull.get("body")
    if body is None:
        body = ""
    body = _bounded_text(body, "body", MAX_BODY_CHARS)
    if not isinstance(runs, list):
        raise ClaimCheckError("client check run payload is invalid")
    checks = []
    for run in runs[:MAX_CHECKS]:
        if not isinstance(run, dict):
            raise ClaimCheckError("client check run entry is invalid")
        name = run.get("name")
        if not isinstance(name, str) or not name or len(name) > MAX_TEXT:
            raise ClaimCheckError("client check name is invalid")
        status = run.get("status")
        if status not in ("queued", "in_progress", "completed",
                          "pending", "waiting", "requested"):
            raise ClaimCheckError("client check status is unsupported")
        conclusion = run.get("conclusion")
        if conclusion is not None and conclusion not in (
                "success", "failure", "neutral", "cancelled", "skipped",
                "timed_out", "action_required", "stale"):
            raise ClaimCheckError("client check conclusion is unsupported")
        check_sha = run.get("head_sha")
        if check_sha is not None:
            if not isinstance(check_sha, str) or not SHA40.fullmatch(
                    check_sha.lower()):
                raise ClaimCheckError("client check head SHA is malformed")
            check_sha = check_sha.lower()
        summary = run.get("summary") or ""
        text = run.get("text") or ""
        if not isinstance(summary, str) or not isinstance(text, str):
            raise ClaimCheckError("client check output is invalid")
        checks.append({
            "name": name,
            "status": "completed" if status == "completed" else "pending",
            "raw_status": status,
            "conclusion": conclusion,
            "head_sha": check_sha,
            "summary": summary[:MAX_BODY_CHARS],
            "text": text[:MAX_BODY_CHARS],
        })
    checks = _collapse_latest(checks)
    count, note, suite_counts = _log_test_counts(checks, head_sha, list(logs))
    return {
        "repository": repo,
        "number": number,
        "url": pull.get("url") if isinstance(pull.get("url"), str) else None,
        "state": state,
        "merged_at": merged_at,
        "draft": (pull.get("draft")
                  if isinstance(pull.get("draft"), bool) else None),
        "head_sha": head_sha,
        "body": body,
        "checks": checks,
        "checks_total": pull.get("checksTotal", len(checks))
        if isinstance(pull.get("checksTotal"), int) else len(checks),
        "test_counts": count,
        "test_count_note": note,
        "suite_counts": suite_counts,
        "timeout_seconds": timeout,
        "api_calls": api_calls,
    }


def observations_for_pull(client, pull, number, repo=DEFAULT_REPO,
                          timeout=DEFAULT_TIMEOUT, provisional=False,
                          checks_note=""):
    """Read the head's check runs (and count lines) for a known pull request.

    Shared by the CLI path (``run``) and the foundation gate's CI path, so a
    body is compared against observations built the same way: the same
    validation, the same ``MAX_LOGS`` policy and the same count dialects.

    ``provisional`` marks a read taken while the head's checks are still being
    produced -- inside the run that produces them -- which is what decides
    whether an unfinished check is evidence of failure (it is not) or the whole
    observation is authoritative (the CLI path, where it is).  ``checks_note``
    carries why the gate could not read the check runs at all, so that an
    unreadable head is not reported as a head with no checks.
    """
    head_sha = pull.get("headSha") if isinstance(pull, dict) else None
    if not isinstance(head_sha, str):
        raise ClaimCheckError("client head SHA is malformed")
    runs = client.check_runs(head_sha)
    logs, api_calls = [], 2
    # A test count can only be compared against a count line in the job log.
    # At most ``MAX_LOGS`` completed jobs at the head are read, and only when
    # the body actually makes a count claim.
    body = pull.get("body") if isinstance(pull, dict) else ""
    if (isinstance(body, str)
            and (TEST_COUNT.search(body) or CASES_COUNT.search(body))
            and isinstance(runs, list) and hasattr(client, "job_log")):
        for entry in runs[:MAX_CHECKS]:
            if len(logs) >= MAX_LOGS:
                break
            if not isinstance(entry, dict) or entry.get("status") != "completed":
                continue
            job_id = entry.get("job_id")
            if type(job_id) is not int or job_id <= 0:
                continue
            try:
                logs.append(client.job_log(job_id))
            except ClaimCheckError:
                # An unreadable log is not a tool failure: the count claim is
                # then reported UNVERIFIABLE with that note.
                logs.append("")
            api_calls += 1
    observations = _validated_observations(repo, number, pull, runs, timeout,
                                          logs, api_calls)
    observations["provisional"] = bool(provisional)
    observations["checks_note"] = str(checks_note or "")[:MAX_BODY_CHARS]
    return observations


def run(client, number, repo=DEFAULT_REPO, timeout=DEFAULT_TIMEOUT):
    """Read one pull request read-only and report each extracted claim."""
    if type(number) is not int or not 1 <= number <= 10_000_000:
        raise ClaimCheckError("pull request number is invalid")
    if (type(timeout) not in (int, float)
            or not 0 < timeout <= 300):
        raise ClaimCheckError("timeout must be 0-300 seconds")
    if not isinstance(repo, str) or not re.fullmatch(
            r"[A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,100}", repo):
        raise ClaimCheckError("repository must be owner/name")
    pull = client.pull_request(number)
    observations = observations_for_pull(client, pull, number, repo, timeout)
    return evaluate(observations["body"], observations, number)


class GitHubClient:
    """Two read-only GET requests through the ``gh`` CLI, nothing else."""

    def __init__(self, repo=DEFAULT_REPO, timeout=DEFAULT_TIMEOUT):
        self.repo = repo
        self.timeout = timeout
        self.api_calls = 0

    def _get(self, path):
        argv = ["gh", "api", "--method", "GET", path]
        try:
            completed = subprocess.run(
                argv, capture_output=True, text=True, timeout=self.timeout,
                check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ClaimCheckError("gh api call failed: %s"
                                  % exc.__class__.__name__) from exc
        self.api_calls += 1
        if completed.returncode != 0:
            # gh prints the HTTP status and GitHub's message on stderr; that is
            # the difference between "403 Resource not accessible by
            # integration" (a permissions block) and "401" (no token at all),
            # and the gate's line has to name which one it hit.
            detail = " ".join((completed.stderr or "").split())[:160]
            raise ClaimCheckError(
                "gh api returned %d for the %s request%s"
                % (completed.returncode, path.rsplit("/", 1)[-1],
                   (" (%s)" % detail) if detail else ""))
        try:
            return json.loads(completed.stdout)
        except ValueError as exc:
            raise ClaimCheckError("gh api returned unparseable JSON") from exc

    def pull_request(self, number):
        data = self._get("repos/%s/pulls/%d" % (self.repo, number))
        if not isinstance(data, dict):
            raise ClaimCheckError("gh api pull request payload is invalid")
        head = data.get("head") or {}
        merged_at = data.get("merged_at")
        # The REST payload reports ``open``/``closed``; the merged condition
        # is a separate field, so a merged pull request is normalized to
        # MERGED exactly once here.
        raw_state = data.get("state")
        if raw_state == "open":
            state = "OPEN"
        elif merged_at:
            state = "MERGED"
        elif raw_state == "closed":
            state = "CLOSED"
        else:
            raise ClaimCheckError("gh api pull request state is unsupported")
        return {
            "number": data.get("number", number),
            "state": state,
            "mergedAt": merged_at,
            "draft": data.get("draft"),
            "headSha": head.get("sha"),
            "body": data.get("body") or "",
            "url": data.get("html_url"),
        }

    def check_runs(self, sha):
        path = ("repos/%s/commits/%s/check-runs?per_page=%d&filter=latest"
                % (self.repo, sha, MAX_CHECKS))
        data = self._get(path)
        if not isinstance(data, dict):
            raise ClaimCheckError("gh api check run payload is invalid")
        runs = []
        for entry in (data.get("check_runs") or [])[:MAX_CHECKS]:
            output = entry.get("output") or {}
            # The job id lives only in the details URL; it is the single way
            # to reach the log that carries the ``Ran N tests`` line.
            job = re.search(r"/job/([0-9]{1,12})\Z",
                            entry.get("details_url") or "")
            runs.append({
                "name": entry.get("name"),
                "status": entry.get("status"),
                "conclusion": entry.get("conclusion"),
                "head_sha": entry.get("head_sha"),
                "started_at": entry.get("started_at"),
                "completed_at": entry.get("completed_at"),
                "job_id": int(job.group(1)) if job else None,
                "summary": output.get("summary") or "",
                "text": output.get("text") or "",
            })
        return runs

    def job_log(self, job_id):
        """Read one job log (GET only), keeping its bounded tail."""
        if type(job_id) is not int or job_id <= 0:
            raise ClaimCheckError("job id is invalid")
        argv = ["gh", "api", "--method", "GET", "--allow-escape-sequences",
                "repos/%s/actions/jobs/%d/logs" % (self.repo, job_id)]
        try:
            completed = subprocess.run(
                argv, capture_output=True, text=True, timeout=self.timeout,
                check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ClaimCheckError("gh job log call failed: %s"
                                  % exc.__class__.__name__) from exc
        self.api_calls += 1
        if completed.returncode != 0:
            raise ClaimCheckError("gh job log returned %d"
                                  % completed.returncode)
        return completed.stdout[-MAX_LOG_CHARS:]


def render_text(report):
    observable = report["observable"]
    lines = [
        "PR %d head=%s state=%s merged=%s draft=%s checks=%d"
        % (report["pull_request"], observable["head_sha"][:8],
           observable["state"],
           observable["merged_at"] or "no",
           (observable["draft"] if observable["draft"] is not None
            else "unknown"),
           observable["checks_read"]),
    ]
    if report["status"] == STATUS_NO_CLAIMS:
        lines.append("NO_CLAIMS: no bounded claim of the supported classes "
                     "was found in the body")
    for claim in report["claims"]:
        lines.append(
            "CLAIM %d %s %s claimed=%r observed=%r evidence=%r"
            % (claim["id"], claim["kind"], claim["verdict"],
               claim["claimed"], claim["observed"], claim["evidence"]))
    counts = report["counts"]
    lines.append(
        "SUMMARY status=%s claims=%d match=%d contradicted=%d "
        "unverifiable=%d read_only=%s api_calls=%d"
        % (report["status"], counts["total"], counts["match"],
           counts["contradicted"], counts["unverifiable"],
           str(report["read_only"]).lower(),
           report["limits"]["api_calls"]))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare a pull request body's claims with GitHub.")
    parser.add_argument("number", type=int, help="pull request number")
    parser.add_argument("--repo", default=os.environ.get(
        "PR_CLAIM_CHECK_REPO", DEFAULT_REPO))
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--json", action="store_true",
                        help="emit the report as JSON")
    args = parser.parse_args(argv)
    try:
        client = GitHubClient(args.repo, args.timeout)
        report = run(client, args.number, args.repo, args.timeout)
    except ClaimCheckError as exc:
        print("PR_CLAIM_CHECK_ERROR:", _clip(str(exc), 150), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(render_text(report))
    # Exit 1 means "a claim is contradicted by the observed head", not a
    # judgement about the author.  UNVERIFIABLE and NO_CLAIMS never exit 1.
    return 1 if report["contradicted_ids"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
