"""Trunk health contract: a merged change must be validated at the merge commit.

Background: the trunk once went red for half an hour because one merged file
carried CRLF. The pull request was green at its head, the merge was clean, and
nothing re-validated the merge commit, so sixty-six merged pull requests and
thirty merge-train refusals inherited a redness nobody had been told about.

This module states that contract in one place, cheaply:

1. every workflow that targets ``pull_request`` at the integration branch also
   targets ``push`` at that branch (a merged change is validated at the merge
   commit, not only at the pull's head);
2. the three required contexts (``foundation``, ``qt-evidence``,
   ``fake-gio-launch-fixture``) produce a check run for the trunk's latest
   commit, and none of those completed runs is red;
3. no required job hides failure behind ``continue-on-error`` and no required
   job is filtered out of a push to the integration branch by ``paths``.

Design constraints:

* YAML is parsed as text. PyYAML is not imported; the workflows use a small
  structural subset (mappings, block/flow sequences, scalars).
* At most one ``gh`` API call per test process. The check-run view is a mirror
  of branch protection and can drift, so the live assertions skip cleanly when
  ``gh``, auth, the network or the local remote-tracking ref is unavailable,
  and the skip message says so. A GitHub runner checks out shallowly, so the
  live half skips there on the missing ``origin/<branch>`` ref as well as on
  missing ``GH_TOKEN``; the structural assertions still run, and the live half
  is the local pre-merge gate (``gh auth status``, then this file).
* The parsers/auditors are pure functions so fixture YAML can exercise every
  branch without touching ``.github``.
"""
from pathlib import Path
import json
import shutil
import subprocess
import unittest
from fnmatch import fnmatchcase

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"
INTEGRATION_BRANCH = "integration/canopy-plasma6-20261127"

# Required branch-protection contexts and the workflow/job that must provide
# them (docs/CI_DEPENDENCY_MANIFEST.md).
REQUIRED_CONTEXTS = {
    "foundation": ("foundation.yml", "foundation"),
    "qt-evidence": ("classic-qt.yml", "qt-evidence"),
    "fake-gio-launch-fixture": ("classic-launch-fixture.yml", "fake-gio-launch-fixture"),
}

# Pull-request-only workflows that are deliberately not required contexts.
# A key here is still a gap for contract 1; it is recorded, not silently lost.
KNOWN_PR_ONLY = {
    "classic-user-menu.yml": (
        "desktop-menu runs only on pull_request; it is not a required context, "
        "so a merge cannot be blocked by it, but its failures also go unseen "
        "at the merge commit"
    ),
    "pins.yml": (
        "Pins runs only on pull_request; it is not a required context, so a "
        "merge cannot be blocked by it, but a stale pin it would have caught "
        "also goes unseen at the merge commit"
    ),
}

EXPECTED_WORKFLOW_COUNT = 7
EXPECTED_PR_WORKFLOW_COUNT = 6
DRIFT_NOTE = "the check-run mirror can drift from branch protection and lag the commit"

# Only job-level (indent 4) and step-level (indent 8) keys are inspected.
# Deeper indentation is `run:` block content and is not structural.
CONTINUE_ON_ERROR_INDENTS = (4, 8)


class WorkflowParseError(ValueError):
    """A workflow's trigger block is outside the supported text subset."""


class Gap:
    """One place where a pull request is validated but a merge is not."""

    def __init__(self, file, kind, detail, required=False):
        self.file = file
        self.kind = kind
        self.detail = detail
        self.required = required

    def __str__(self):
        where = "required context" if self.required else "not a required context"
        return f"{self.file}: {self.detail} ({where})"

    def __repr__(self):
        return f"Gap({self.file!r}, {self.kind!r}, {self.detail!r}, required={self.required!r})"


# ---------------------------------------------------------------------------
# Minimal YAML text reader
# ---------------------------------------------------------------------------

def _strip_comment(value):
    """Cut a trailing ' #' comment, respecting single and double quotes."""
    quote = None
    for index, char in enumerate(value):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "#" and index and value[index - 1] in " \t":
            return value[:index].rstrip()
    return value


def _entries(text):
    """Return (indent, stripped_line, lineno) for structural lines only."""
    entries = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        leading = line[: len(line) - len(line.lstrip(" \t"))]
        if "\t" in leading:
            # YAML forbids tabs for indentation; treat the line as body text.
            continue
        entries.append((len(leading), _strip_comment(line.strip()), number))
    return entries


def _unquote(text):
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def _flow_items(text):
    inner = text.strip()[1:-1]
    return [_unquote(item.strip()) for item in inner.split(",") if item.strip()]


def _scalar(text):
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        return _flow_items(text)
    lowered = _unquote(text).lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    return _unquote(text)


def _parse_sequence(entries, start, indent):
    items = []
    index = start
    while index < len(entries) and entries[index][0] == indent:
        raw = entries[index][1]
        if not raw.startswith("- "):
            break
        item = raw[2:].strip()
        if ":" in item:
            key, _, value = item.partition(":")
            items.append({key.strip(): _scalar(value)})
            index += 1
        else:
            items.append(_scalar(item))
            index += 1
            # A block scalar/mapping under a sequence item is body text here.
            while index < len(entries) and entries[index][0] > indent:
                index += 1
    return items, index


def _parse_mapping(entries, start, indent):
    mapping = {}
    index = start
    while index < len(entries):
        line_indent, raw, lineno = entries[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            raise WorkflowParseError(f"unexpected indentation at line {lineno}: {raw!r}")
        if ":" not in raw:
            raise WorkflowParseError(f"expected 'key:' at line {lineno}: {raw!r}")
        key, _, value = raw.partition(":")
        key = _unquote(key.strip())
        value = value.strip()
        index += 1
        if value:
            mapping[key] = _scalar(value)
        elif index < len(entries) and entries[index][0] > indent:
            child_indent = entries[index][0]
            if entries[index][1].startswith("- "):
                mapping[key], index = _parse_sequence(entries, index, child_indent)
            else:
                mapping[key], index = _parse_mapping(entries, index, child_indent)
        else:
            mapping[key] = None
    return mapping, index


def _job_blocks(entries):
    """Map job id -> its structural lines (job-level and step-level keys)."""
    jobs = {}
    start = None
    for index, (indent, raw, _) in enumerate(entries):
        if indent == 0 and raw.split(":", 1)[0].strip() == "jobs":
            start = index + 1
            break
    if start is None:
        return jobs
    index = start
    while index < len(entries):
        indent, raw, lineno = entries[index]
        if indent == 0:
            break
        if indent != 2:
            raise WorkflowParseError(f"job id must sit at indent 2 (line {lineno}): {raw!r}")
        job_id = _unquote(raw.split(":", 1)[0].strip())
        block = []
        index += 1
        while index < len(entries) and entries[index][0] > 2:
            block.append(entries[index])
            index += 1
        jobs[job_id] = block
    return jobs


def parse_workflow(text):
    """Parse the parts of a workflow this contract needs: name, on, jobs."""
    entries = _entries(text)
    name = None
    for indent, raw, _ in entries:
        if indent == 0 and raw.split(":", 1)[0].strip() == "name":
            name = _unquote(raw.split(":", 1)[1].strip())
            break

    on_index = None
    for index, (indent, raw, _) in enumerate(entries):
        if indent == 0 and raw.split(":", 1)[0].strip() == "on":
            on_index = index
            break
    if on_index is None:
        raise WorkflowParseError("no top-level 'on:' trigger block")

    inline = entries[on_index][1].split(":", 1)[1].strip()
    if inline:
        declared = _scalar(inline)
        if isinstance(declared, str):
            triggers = {declared: None}
        elif isinstance(declared, list):
            triggers = {str(item): None for item in declared}
        else:
            raise WorkflowParseError(f"unsupported inline 'on:' value: {inline!r}")
    else:
        block = []
        index = on_index + 1
        while index < len(entries) and entries[index][0] > 0:
            block.append(entries[index])
            index += 1
        if not block:
            triggers = {}
        else:
            triggers, consumed = _parse_mapping(block, 0, block[0][0])
            if consumed != len(block):
                raise WorkflowParseError("trigger block did not parse to the end")
    return {"name": name, "on": triggers, "jobs": _job_blocks(entries)}


def load_workflows(directory=WORKFLOW_DIR):
    """Return {filename: parsed workflow} for every *.yml in the directory."""
    workflows = {}
    for path in sorted(Path(directory).glob("*.yml")):
        workflows[path.name] = parse_workflow(path.read_text(encoding="utf-8"))
    return workflows


# ---------------------------------------------------------------------------
# Contract auditors (pure functions over parsed workflows)
# ---------------------------------------------------------------------------

def _trigger_names(workflow):
    return workflow["on"]


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def trigger_targets(trigger, branch=INTEGRATION_BRANCH):
    """True when this trigger fires for `branch` (no branch filter means any)."""
    if not isinstance(trigger, dict):
        return True
    branches = trigger.get("branches")
    if branches is not None:
        return any(fnmatchcase(branch, str(pattern)) for pattern in _as_list(branches))
    ignored = trigger.get("branches-ignore")
    if ignored is not None:
        return not any(fnmatchcase(branch, str(pattern)) for pattern in _as_list(ignored))
    return True


def path_filters(trigger):
    """The path filters on a trigger, if any (either one makes a check skippable)."""
    if not isinstance(trigger, dict):
        return {}
    return {key: trigger[key] for key in ("paths", "paths-ignore") if key in trigger}


def continue_on_error_lines(block):
    """Truthy `continue-on-error` keys in a job block, with their indent."""
    hits = []
    for indent, raw, lineno in block:
        if indent not in CONTINUE_ON_ERROR_INDENTS:
            continue
        if raw.split(":", 1)[0].strip() != "continue-on-error":
            continue
        value = raw.split(":", 1)[1].strip() if ":" in raw else ""
        if _scalar(value) is True:
            hits.append((indent, lineno))
    return hits


def trigger_covers(triggers, name, branch=INTEGRATION_BRANCH):
    """True when the workflow declares `name` and it fires for `branch`.

    A declared trigger with no configuration (`pull_request:`) covers every
    branch, so presence must be tested with `in`, not with a None check.
    """
    if name not in triggers:
        return False
    return trigger_targets(triggers[name], branch)


def audit_pull_request_parity(workflows):
    """Gaps where a workflow gates a PR to the trunk but never validates a push."""
    gaps = []
    for filename, workflow in sorted(workflows.items()):
        triggers = _trigger_names(workflow)
        if not trigger_covers(triggers, "pull_request"):
            continue
        if "push" not in triggers:
            gaps.append(Gap(
                filename,
                "push-missing",
                "runs on pull_request to the integration branch but has no push "
                "trigger, so the merge commit is never validated",
                required=filename in {file for file, _ in REQUIRED_CONTEXTS.values()},
            ))
            continue
        if not trigger_covers(triggers, "push"):
            push = triggers["push"]
            branches = _as_list(push.get("branches")) if isinstance(push, dict) else []
            gaps.append(Gap(
                filename,
                "push-branch-excluded",
                "push trigger does not include "
                f"{INTEGRATION_BRANCH} (branches: {branches or 'none'}), so the "
                "merge commit is never validated",
                required=filename in {file for file, _ in REQUIRED_CONTEXTS.values()},
            ))
    return gaps


def audit_required_contexts(workflows, contexts=None):
    """Problems that make a required context skippable or silently non-blocking."""
    problems = []
    providers = {}
    for filename, workflow in workflows.items():
        for job_id in workflow["jobs"]:
            providers.setdefault(job_id, []).append(filename)

    selected = REQUIRED_CONTEXTS if contexts is None else {
        name: REQUIRED_CONTEXTS[name] for name in contexts
    }
    for context, (filename, job_id) in selected.items():
        workflow = workflows.get(filename)
        if workflow is None:
            problems.append(f"{context}: workflow {filename} is missing")
            continue
        if job_id not in workflow["jobs"]:
            problems.append(f"{context}: job {job_id!r} is missing from {filename}")
            continue
        if len(providers.get(context, [])) > 1:
            problems.append(
                f"{context}: provided by several workflows {sorted(providers[context])}; "
                "a required context must come from exactly one"
            )

        triggers = workflow["on"]
        if not trigger_covers(triggers, "pull_request"):
            problems.append(f"{context}: no pull_request trigger covers {INTEGRATION_BRANCH}")
        elif path_filters(triggers["pull_request"]):
            problems.append(
                f"{context}: pull_request trigger is path-filtered "
                f"({sorted(path_filters(triggers['pull_request']))}), so a PR can skip "
                "the required check"
            )

        if "push" not in triggers:
            problems.append(f"{context}: no push trigger in {filename}")
        elif not trigger_covers(triggers, "push"):
            problems.append(f"{context}: push trigger does not cover {INTEGRATION_BRANCH}")
        elif path_filters(triggers["push"]):
            problems.append(
                f"{context}: push trigger is path-filtered "
                f"({sorted(path_filters(triggers['push']))}), "
                "so a merge commit can skip the required check"
            )

        for indent, lineno in continue_on_error_lines(workflow["jobs"][job_id]):
            scope = "job" if indent == 4 else "step"
            problems.append(
                f"{context}: {scope} uses continue-on-error (line {lineno}); "
                "a failing required check can be reported as green"
            )
    return problems


# ---------------------------------------------------------------------------
# Trunk check-run lookup (at most one `gh api` call)
# ---------------------------------------------------------------------------

def _run(argv, cwd):
    try:
        proc = subprocess.run(
            argv, cwd=str(cwd), capture_output=True, text=True, timeout=20, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - host dependent
        return 127, "", str(exc)
    return proc.returncode, proc.stdout, proc.stderr


def repo_slug(root=ROOT, run=None):
    """owner/repo from `origin`, or None when it is not a GitHub remote."""
    run = run or _run
    code, out, _ = run(["git", "remote", "get-url", "origin"], root)
    if code != 0:
        return None
    url = out.strip()
    if url.startswith("git@") and ":" in url:
        path = url.split(":", 1)[1]
    else:
        marker = "github.com/"
        if marker not in url:
            return None
        path = url.split(marker, 1)[1]
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[: -len(".git")]
    return path if path.count("/") == 1 else None


def trunk_check_runs(root=ROOT, branch=INTEGRATION_BRANCH, which=None, run=None):
    """Check runs for the trunk's latest commit, or a skip reason.

    Returns {"status": "ok"|"skip", "sha", "checks", "reason"}. A skip is not a
    pass: it means the mirror could not be read, and the caller must skip.
    """
    which = which or shutil.which
    run = run or _run
    result = {"status": "skip", "sha": None, "checks": [], "reason": ""}

    if not which("gh"):
        result["reason"] = f"gh CLI is not installed; {DRIFT_NOTE}"
        return result

    code, out, err = run(["git", "rev-parse", "--verify", f"origin/{branch}"], root)
    if code != 0 or not out.strip():
        result["reason"] = (
            f"no local origin/{branch} ref ({err.strip()[:120] or 'git rev-parse failed'}); "
            f"a shallow checkout needs `git fetch origin {branch}`; {DRIFT_NOTE}"
        )
        return result
    sha = out.strip().splitlines()[0]
    result["sha"] = sha

    slug = repo_slug(root, run=run)
    if slug is None:
        result["reason"] = f"origin is not a GitHub repository; {DRIFT_NOTE}"
        return result

    code, out, err = run(["gh", "api", f"repos/{slug}/commits/{sha}/check-runs"], root)
    if code != 0:
        result["reason"] = (
            "gh api is unavailable or unauthenticated "
            f"({err.strip().splitlines()[-1][:120] if err.strip() else 'no stderr'}); "
            f"{DRIFT_NOTE}"
        )
        return result
    try:
        payload = json.loads(out)
    except ValueError:
        result["reason"] = f"gh api returned unparseable JSON; {DRIFT_NOTE}"
        return result

    checks = []
    for item in payload.get("check_runs") or []:
        if isinstance(item, dict) and item.get("name"):
            checks.append({
                "name": item["name"],
                "status": item.get("status"),
                "conclusion": item.get("conclusion"),
            })
    result["status"] = "ok"
    result["checks"] = checks
    return result


def required_context_problems(checks):
    """Missing or non-successful completed required contexts at the trunk commit."""
    by_name = {check["name"]: check for check in checks}
    problems = []
    for context in REQUIRED_CONTEXTS:
        check = by_name.get(context)
        if check is None:
            problems.append(f"{context}: no check run at the trunk's latest commit")
        elif check.get("status") == "completed" and check.get("conclusion") != "success":
            problems.append(
                f"{context}: completed {check.get('conclusion')} at the trunk — the trunk is red"
            )
    return problems


_TRUNK_RESULT = None


def cached_trunk_check_runs(root=ROOT):
    """One `gh` call per test process, shared by the live assertions."""
    global _TRUNK_RESULT
    if _TRUNK_RESULT is None:
        _TRUNK_RESULT = trunk_check_runs(root)
    return _TRUNK_RESULT


# ---------------------------------------------------------------------------
# Fixture workflows
# ---------------------------------------------------------------------------

FIXTURE_PARITY = """\
name: fixture parity
on:
  pull_request:
  push:
    branches: [main, integration/canopy-plasma6-20261127]
  workflow_dispatch:
jobs:
  foundation:
    runs-on: ubuntu-latest
    steps:
      - run: python tools/check_foundation.py
"""

FIXTURE_PR_ONLY = """\
name: fixture pr only
# push was never added here
on:
  pull_request:
    paths:
      - 'tools/desktop_menu.py'
  workflow_dispatch:
jobs:
  desktop-menu:
    runs-on: ubuntu-latest
    steps:
      - run: python -m unittest tests.test_classic_preview_menu -v
"""

FIXTURE_PUSH_OTHER_BRANCH = """\
name: fixture push elsewhere
on:
  pull_request:
  push:
    branches: [main]
jobs:
  foundation:
    steps:
      - run: python tools/check_foundation.py
"""

FIXTURE_MASKED_REQUIRED_JOB = """\
name: fixture masked
on:
  pull_request:
  push:
    branches: [integration/canopy-plasma6-20261127]
jobs:
  foundation:
    continue-on-error: true
    steps:
      - run: python tools/check_foundation.py
"""

FIXTURE_MASKED_STEP = """\
name: fixture masked step
on:
  pull_request:
  push:
    branches: [integration/canopy-plasma6-20261127]
jobs:
  foundation:
    steps:
      - name: contract
        continue-on-error: true
        run: python tools/check_foundation.py
"""

FIXTURE_PUSH_PATH_FILTER = """\
name: fixture filtered push
on:
  pull_request:
  push:
    branches: [integration/canopy-plasma6-20261127]
    paths:
      - 'tools/check_foundation.py'
jobs:
  foundation:
    steps:
      - run: python tools/check_foundation.py
"""

FIXTURE_NO_PUSH = """\
name: fixture no push
on:
  pull_request:
jobs:
  qt-evidence:
    steps:
      - run: echo build
"""

FIXTURE_COMMENTED_PUSH = """\
name: fixture commented push
on:
  pull_request:
#  push:
#    branches: [integration/canopy-plasma6-20261127]
jobs:
  foundation:
    steps:
      - run: python tools/check_foundation.py
"""


class TriggerParsingTests(unittest.TestCase):
    def test_parses_block_triggers_and_flow_branch_list(self):
        workflow = parse_workflow(FIXTURE_PARITY)
        self.assertEqual(set(workflow["on"]), {"pull_request", "push", "workflow_dispatch"})
        self.assertEqual(
            workflow["on"]["push"]["branches"],
            ["main", INTEGRATION_BRANCH],
        )
        self.assertIsNone(workflow["on"]["workflow_dispatch"])
        self.assertIn("foundation", workflow["jobs"])

    def test_parses_inline_trigger_list(self):
        workflow = parse_workflow("name: x\non: [push, pull_request]\njobs: {}\n")
        self.assertEqual(set(workflow["on"]), {"push", "pull_request"})

    def test_entries_ignore_comments_and_blank_lines(self):
        entries = _entries(FIXTURE_COMMENTED_PUSH)
        raws = [raw for _, raw, _ in entries]
        self.assertNotIn("push:", raws)
        self.assertFalse(any(raw.startswith("#") for raw in raws))

    def test_strip_comment_respects_quotes(self):
        self.assertEqual(_strip_comment("on: push  # trailing"), "on: push")
        self.assertEqual(_strip_comment('name: "a # b"'), 'name: "a # b"')

    def test_rejects_missing_trigger_block(self):
        with self.assertRaises(WorkflowParseError):
            parse_workflow("name: no triggers\njobs: {}\n")


class PullRequestParityTests(unittest.TestCase):
    def test_push_run_present_is_clean(self):
        gaps = audit_pull_request_parity({"foundation.yml": parse_workflow(FIXTURE_PARITY)})
        self.assertEqual(gaps, [])

    def test_push_run_missing_names_the_workflow_and_context(self):
        gaps = audit_pull_request_parity(
            {"classic-user-menu.yml": parse_workflow(FIXTURE_PR_ONLY)}
        )
        self.assertEqual([gap.file for gap in gaps], ["classic-user-menu.yml"])
        self.assertEqual(gaps[0].kind, "push-missing")
        self.assertIn("pull_request", gaps[0].detail)
        self.assertIn("merge commit", gaps[0].detail)
        self.assertFalse(gaps[0].required)

    def test_commented_out_push_does_not_count(self):
        gaps = audit_pull_request_parity(
            {"foundation.yml": parse_workflow(FIXTURE_COMMENTED_PUSH)}
        )
        self.assertEqual([gap.kind for gap in gaps], ["push-missing"])

    def test_push_limited_to_another_branch_is_a_gap(self):
        gaps = audit_pull_request_parity(
            {"foundation.yml": parse_workflow(FIXTURE_PUSH_OTHER_BRANCH)}
        )
        self.assertEqual([gap.kind for gap in gaps], ["push-branch-excluded"])
        self.assertIn(INTEGRATION_BRANCH, gaps[0].detail)

    def test_glob_branch_pattern_covers_the_integration_branch(self):
        workflow = parse_workflow(
            "name: x\non:\n  pull_request:\n  push:\n    branches: ['integration/**']\n"
            "jobs:\n  foundation:\n    steps:\n      - run: echo\n"
        )
        self.assertTrue(trigger_targets(workflow["on"]["push"]))
        self.assertEqual(audit_pull_request_parity({"x.yml": workflow}), [])

    def test_push_only_workflow_is_not_a_parity_gap(self):
        workflow = parse_workflow(
            "name: x\non:\n  push:\n    branches: [main]\n"
            "jobs:\n  supervisor:\n    steps:\n      - run: echo\n"
        )
        self.assertEqual(audit_pull_request_parity({"x.yml": workflow}), [])


class RequiredContextTests(unittest.TestCase):
    def _required(self, filename, text, context="foundation"):
        return audit_required_contexts({filename: parse_workflow(text)}, contexts=(context,))

    def test_compliant_required_context_has_no_problems(self):
        problems = self._required("foundation.yml", FIXTURE_PARITY)
        self.assertEqual(problems, [])

    def test_continue_on_error_on_required_job_is_reported(self):
        problems = self._required("foundation.yml", FIXTURE_MASKED_REQUIRED_JOB)
        self.assertTrue(any("foundation" in problem for problem in problems))
        self.assertTrue(any("continue-on-error" in problem for problem in problems))
        self.assertTrue(any("job uses" in problem for problem in problems))

    def test_continue_on_error_on_required_step_is_reported(self):
        problems = self._required("foundation.yml", FIXTURE_MASKED_STEP)
        self.assertTrue(any("step uses continue-on-error" in problem for problem in problems))

    def test_continue_on_error_false_is_allowed(self):
        text = FIXTURE_MASKED_REQUIRED_JOB.replace(
            "continue-on-error: true", "continue-on-error: false"
        )
        self.assertEqual(self._required("foundation.yml", text), [])

    def test_push_path_filter_on_required_context_is_reported(self):
        problems = self._required("foundation.yml", FIXTURE_PUSH_PATH_FILTER)
        self.assertTrue(any("push trigger is path-filtered" in problem for problem in problems))
        self.assertTrue(any("paths" in problem for problem in problems))

    def test_pull_request_path_filter_on_required_context_is_reported(self):
        text = FIXTURE_PARITY.replace(
            "  pull_request:\n",
            "  pull_request:\n    paths:\n      - 'tools/check_foundation.py'\n",
        )
        problems = self._required("foundation.yml", text)
        self.assertTrue(any("pull_request trigger is path-filtered" in problem for problem in problems))

    def test_required_workflow_without_push_is_reported(self):
        problems = self._required("classic-qt.yml", FIXTURE_NO_PUSH, context="qt-evidence")
        self.assertTrue(any("no push trigger" in problem for problem in problems))

    def test_renamed_required_job_is_reported(self):
        text = FIXTURE_PARITY.replace("  foundation:\n", "  foundation-renamed:\n")
        problems = self._required("foundation.yml", text)
        self.assertTrue(any("missing from foundation.yml" in problem for problem in problems))

    def test_duplicate_required_context_provider_is_reported(self):
        duplicate = FIXTURE_PARITY.replace("name: fixture parity", "name: duplicate")
        problems = audit_required_contexts({
            "foundation.yml": parse_workflow(FIXTURE_PARITY),
            "foundation-copy.yml": parse_workflow(duplicate),
        }, contexts=("foundation",))
        self.assertTrue(any("several workflows" in problem for problem in problems))


class TrunkCheckRunTests(unittest.TestCase):
    SHA = "1dc8f2516986da667e6b9e1ada3641c55675b4b4"

    def _run_factory(self, payload=None, gh_rc=0, git_rc=0, git_out=None):
        calls = []

        def runner(argv, cwd):
            calls.append(list(argv))
            if argv[:2] == ["git", "remote"]:
                return 0, "https://github.com/DevTunaSoft/Canopy.git\n", ""
            if argv[:2] == ["git", "rev-parse"]:
                return git_rc, (git_out if git_out is not None else self.SHA + "\n"), ""
            if argv[:1] == ["gh"]:
                if gh_rc != 0:
                    return gh_rc, "", "gh: authentication required\n"
                return 0, json.dumps(payload or {}), ""
            raise AssertionError(f"unexpected command {argv}")

        return runner, calls

    def test_gh_absent_skips_and_says_the_mirror_can_drift(self):
        result = trunk_check_runs(which=lambda name: None, run=None)
        self.assertEqual(result["status"], "skip")
        self.assertIn("gh CLI is not installed", result["reason"])
        self.assertIn("drift", result["reason"])
        self.assertEqual(result["checks"], [])

    def test_unauthenticated_gh_skips_cleanly(self):
        runner, _ = self._run_factory(gh_rc=4)
        result = trunk_check_runs(which=lambda name: "/usr/bin/gh", run=runner)
        self.assertEqual(result["status"], "skip")
        self.assertIn("unauthenticated", result["reason"])
        self.assertIn("drift", result["reason"])

    def test_unresolvable_branch_skips_cleanly(self):
        runner, _ = self._run_factory(git_rc=128)
        result = trunk_check_runs(which=lambda name: "/usr/bin/gh", run=runner)
        self.assertEqual(result["status"], "skip")
        self.assertIn("no local origin/", result["reason"])
        self.assertIn("shallow checkout", result["reason"])
        self.assertIn("drift", result["reason"])

    def test_check_runs_are_parsed_and_named(self):
        payload = {"total_count": 3, "check_runs": [
            {"name": "foundation", "status": "completed", "conclusion": "success"},
            {"name": "qt-evidence", "status": "completed", "conclusion": "success"},
            {"name": "fake-gio-launch-fixture", "status": "completed", "conclusion": "success"},
        ]}
        runner, calls = self._run_factory(payload=payload)
        result = trunk_check_runs(which=lambda name: "/usr/bin/gh", run=runner)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["sha"], self.SHA)
        self.assertEqual({check["name"] for check in result["checks"]},
                         set(REQUIRED_CONTEXTS))
        self.assertEqual(required_context_problems(result["checks"]), [])
        self.assertEqual(sum(1 for argv in calls if argv[:1] == ["gh"]), 1)

    def test_missing_required_context_is_a_problem(self):
        checks = [
            {"name": "foundation", "status": "completed", "conclusion": "success"},
            {"name": "qt-evidence", "status": "in_progress", "conclusion": None},
        ]
        problems = required_context_problems(checks)
        self.assertEqual(len(problems), 1)
        self.assertIn("fake-gio-launch-fixture", problems[0])
        self.assertIn("no check run", problems[0])

    def test_failed_required_context_makes_the_trunk_red(self):
        checks = [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name in REQUIRED_CONTEXTS
        ]
        checks[0]["conclusion"] = "failure"
        problems = required_context_problems(checks)
        self.assertEqual(len(problems), 1)
        self.assertIn("foundation", problems[0])
        self.assertIn("red", problems[0])

    def test_in_progress_required_context_is_not_yet_red(self):
        checks = [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name in REQUIRED_CONTEXTS
        ]
        checks[1] = {"name": "qt-evidence", "status": "in_progress", "conclusion": None}
        self.assertEqual(required_context_problems(checks), [])

    def test_repo_slug_parsing(self):
        self.assertEqual(repo_slug(run=lambda argv, cwd: (
            0, "git@github.com:DevTunaSoft/Canopy.git\n", "")), "DevTunaSoft/Canopy")
        self.assertEqual(repo_slug(run=lambda argv, cwd: (
            0, "https://github.com/DevTunaSoft/Canopy.git\n", "")), "DevTunaSoft/Canopy")
        self.assertIsNone(repo_slug(run=lambda argv, cwd: (0, "file:///tmp/x\n", "")))


class RealTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflows = load_workflows()
        cls.triggers = {name: sorted(workflow["on"]) for name, workflow in cls.workflows.items()}

    def test_workflow_inventory_matches_the_pinned_counts(self):
        self.assertEqual(
            sorted(self.workflows), sorted(p.name for p in WORKFLOW_DIR.glob("*.yml"))
        )
        self.assertEqual(len(self.workflows), EXPECTED_WORKFLOW_COUNT,
                         "workflow count changed; update the pinned count with the new file")
        pr_workflows = [
            name for name, workflow in self.workflows.items()
            if "pull_request" in workflow["on"]
        ]
        self.assertEqual(len(pr_workflows), EXPECTED_PR_WORKFLOW_COUNT)
        self.assertNotIn("review-supervisor.yml", pr_workflows)

    def test_each_workflow_has_the_pinned_trigger_set(self):
        self.assertEqual(self.triggers, {
            "classic-launch-fixture.yml": ["pull_request", "push", "workflow_dispatch"],
            "classic-qt.yml": ["pull_request", "push", "workflow_dispatch"],
            "classic-user-menu.yml": ["pull_request", "workflow_dispatch"],
            "foundation.yml": ["pull_request", "push", "workflow_dispatch"],
            "pins.yml": ["pull_request", "workflow_dispatch"],
            "review-supervisor.yml": ["push", "schedule", "workflow_dispatch"],
            "rust.yml": ["pull_request", "push"],
        })

    def test_required_contexts_resolve_to_unfiltered_push_and_pull_runs(self):
        self.assertEqual(
            audit_required_contexts(self.workflows), [],
            "a required context is missing, path-filtered or masked by continue-on-error",
        )
        self.assertEqual(len(REQUIRED_CONTEXTS), 3)
        providers = {
            context: (filename, job_id)
            for context, (filename, job_id) in REQUIRED_CONTEXTS.items()
        }
        for context, (filename, job_id) in providers.items():
            self.assertIn(job_id, self.workflows[filename]["jobs"])
            push = self.workflows[filename]["on"].get("push")
            self.assertTrue(trigger_targets(push), f"{context} does not run on trunk pushes")

    def test_no_workflow_masks_a_required_job_with_continue_on_error(self):
        masked = {
            name: continue_on_error_lines(workflow["jobs"][job_id])
            for name, workflow in self.workflows.items()
            for job_id in workflow["jobs"]
            if job_id in REQUIRED_CONTEXTS and continue_on_error_lines(workflow["jobs"][job_id])
        }
        self.assertEqual(masked, {})
        self.assertEqual(
            sum(
                len(continue_on_error_lines(block))
                for workflow in self.workflows.values()
                for block in workflow["jobs"].values()
            ),
            0,
            "continue-on-error appeared in a workflow; a required check could go green while red",
        )

    def test_pull_request_only_workflows_are_the_documented_gaps(self):
        gaps = audit_pull_request_parity(self.workflows)
        self.assertEqual(
            {gap.file for gap in gaps}, set(KNOWN_PR_ONLY),
            "a pull_request workflow stopped or started running on push; update the "
            "allowlist in this test so the gap stays visible, or remove it when fixed",
        )
        for gap in gaps:
            self.assertFalse(gap.required, f"required context gap: {gap}")
            self.assertIn(gap.file, KNOWN_PR_ONLY)
            self.assertEqual(gap.kind, "push-missing")
            self.assertIn("merge commit", gap.detail)

    def test_trunk_required_contexts_have_check_runs(self):
        result = cached_trunk_check_runs()
        if result["status"] == "skip":
            self.skipTest(result["reason"])
        names = {check["name"] for check in result["checks"]}
        self.assertEqual(
            names & set(REQUIRED_CONTEXTS), set(REQUIRED_CONTEXTS),
            f"trunk {result['sha']} is missing required check runs: "
            f"{sorted(set(REQUIRED_CONTEXTS) - names)}",
        )

    def test_trunk_has_no_red_required_context(self):
        result = cached_trunk_check_runs()
        if result["status"] == "skip":
            self.skipTest(result["reason"])
        problems = required_context_problems(result["checks"])
        self.assertEqual(
            problems, [],
            f"trunk {result['sha']} is not green: " + "; ".join(problems),
        )


if __name__ == "__main__":
    unittest.main()
