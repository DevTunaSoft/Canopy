#!/usr/bin/env python3
"""Dependency-free checks for Canopy's initial engineering contract.

Besides the required files and local Markdown links, one check wires the
read-only PR claim checker (``tools/qa/pr_claim_check.py``) to a pull request.
The body is read from ``GITHUB_EVENT_PATH`` (the file GitHub Actions writes for
every ``pull_request`` event), or from ``PR_CLAIM_CHECK_BODY`` /
``PR_CLAIM_CHECK_BODY_FILE`` when a CI job supplies it directly.  A local run
has no PR body, so that check reports SKIP instead of a silent PASS.  The
checker's own semantics are untouched: only a claim the observed head
contradicts (for example a commit SHA that is not the head, or a merge claim
on an open pull request) makes this check FAIL.  Using a word such as "green"
is never enough; the claim must be one the checker recognises and the head
must contradict it.

The three output lines are fixed:

  ``PASS: pr-claim-check: claims=<N> contradicted=0 unverifiable=<U>``
  ``SKIP: pr-claim-check: reason=<reason>``
  ``FAIL: pr-claim-check: claims=<N> contradicted=<C>; claim <id> <KIND>
  claimed=<repr> observed=<repr>[; ...]``

With no PR body present the check only reads environment variables (and
returns before importing the checker); it costs a few microseconds and no
network, process or file access beyond ``os.environ``.
"""
from pathlib import Path
import json
import os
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


CLAIM_BODY_ENV = "PR_CLAIM_CHECK_BODY"
CLAIM_BODY_FILE_ENV = "PR_CLAIM_CHECK_BODY_FILE"
CLAIM_PR_ENV = "PR_CLAIM_CHECK_PR"
CLAIM_REPO_ENV = "PR_CLAIM_CHECK_REPO"
CLAIM_HEAD_ENV = "PR_CLAIM_CHECK_HEAD_SHA"
CLAIM_STATE_ENV = "PR_CLAIM_CHECK_STATE"
CLAIM_MERGED_AT_ENV = "PR_CLAIM_CHECK_MERGED_AT"
CLAIM_URL_ENV = "PR_CLAIM_CHECK_URL"
CLAIM_DEFAULT_REPO = "DevTunaSoft/Canopy"
CLAIM_MAX_REASON = 300

CLAIM_PASS_FORMAT = (
    "PASS: pr-claim-check: claims=%d contradicted=0 unverifiable=%d")
CLAIM_SKIP_FORMAT = "SKIP: pr-claim-check: reason=%s"
CLAIM_FAIL_FORMAT = (
    "FAIL: pr-claim-check: claims=%d contradicted=%d; %s")

SHA40 = re.compile(r"[0-9a-f]{40}\Z")
UINT = re.compile(r"[0-9]{1,7}\Z")


class _ClaimInputError(ValueError):
    """The PR body is absent or the supplied metadata cannot be trusted."""


def _one_line(value):
    return " ".join(str(value).split())[:CLAIM_MAX_REASON]


def _skip(reason):
    return {"outcome": "SKIP",
            "line": CLAIM_SKIP_FORMAT % _one_line(reason),
            "report": None}


def _pass(report):
    counts = report["counts"]
    return {
        "outcome": "PASS",
        "line": CLAIM_PASS_FORMAT % (counts["total"], counts["unverifiable"]),
        "report": report,
    }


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


def _local_head(root):
    import subprocess
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(root),
            capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise _ClaimInputError("git HEAD is unavailable (%s)"
                               % exc.__class__.__name__) from exc
    if completed.returncode != 0:
        raise _ClaimInputError("git HEAD is unavailable")
    return completed.stdout.strip()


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


def _from_environment(env, root):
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
    head = (env.get(CLAIM_HEAD_ENV) or env.get("GITHUB_SHA")
            or _local_head(root))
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


def check_pr_claims(environ=None, root=ROOT):
    """Run the read-only claim checker when a PR body is available.

    Returns a dict with ``outcome`` in PASS/SKIP/FAIL and the exact ``line``
    to print.  No PR body is not a pass: the outcome is SKIP with a reason.
    """
    env = os.environ if environ is None else environ
    try:
        pull = _from_environment(env, root)
        if pull is None:
            pull = _from_event(env)
    except _ClaimInputError as exc:
        return _skip(str(exc))

    root_text = str(ROOT)
    if root_text not in sys.path:
        sys.path.insert(0, root_text)
    try:
        from tools.qa import pr_claim_check as pcc
    except ImportError as exc:
        return _skip("the claim checker is unavailable (%s)"
                     % exc.__class__.__name__)

    if pull["source"] == "GITHUB_EVENT_PATH":
        note = ("the pull_request event carries no check runs; check-green "
                "and test-count claims are unverifiable here")
    else:
        note = ("no check runs were supplied to the foundation check; "
                "check-green and test-count claims are unverifiable here")
    try:
        report = pcc.evaluate(pull["body"], _observations(pull, note),
                              pull["number"])
    except pcc.ClaimCheckError as exc:
        return _skip("the claim checker refused the input: %s" % exc)

    if report["status"] == pcc.STATUS_NO_CLAIMS:
        return _skip("NO_CLAIMS: the body makes no claim the checker "
                     "recognises")
    if report["contradicted_ids"]:
        return _fail(report)
    if report["counts"]["match"] == 0:
        return _skip("claims=%d but none could be checked from the available "
                     "observations (%d unverifiable)"
                     % (report["counts"]["total"],
                        report["counts"]["unverifiable"]))
    return _pass(report)


def main(environ=None, root=ROOT):
    issues = validate(root)
    claim = check_pr_claims(environ=environ, root=root)
    if claim["outcome"] == "SKIP":
        print(claim["line"])
    for issue in issues:
        print("FAIL:", issue, file=sys.stderr)
    if claim["outcome"] == "FAIL":
        print(claim["line"], file=sys.stderr)
    if issues or claim["outcome"] == "FAIL":
        return 1
    if claim["outcome"] == "PASS":
        print(claim["line"])
    print("PASS: foundation files, tagline, and local Markdown links")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
