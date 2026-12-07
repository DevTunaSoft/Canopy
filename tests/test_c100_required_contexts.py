# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 Canopy contributors
"""Contract between .github/workflows/*.yml and the branch protection rules.

SYNTHETIC: this module reads repository YAML bytes and, only when the local
``gh`` CLI already happens to be authenticated, one read-only branch-protection
response. It runs no build, no VM and no CI job.

Check-context rule applied here (the rule GitHub uses to name an Actions check
run, and the rule the tests assert against):

    context(job) = "<workflow name> / <job name>"   when the workflow sets a
                                                   top-level ``name:``
                 = "<job name>"                    otherwise
    <job name>   = the job's ``name:`` when present, else its ``jobs:`` key id.

GitHub *displays* the workflow-prefixed form in the UI, but the branch
protection API stores the check run's own name, which is the bare ``<job
name>`` segment. That is verified against the live rule below: the contexts
returned by the protection endpoint are ``foundation``, ``qt-evidence`` and
``fake-gio-launch-fixture`` -- bare job names, with no workflow prefix. So a
declared required context matches a job when it equals either the bare job
name or the prefixed display context.

REQUIRED_CONTEXTS below is a COMMITTED MIRROR, not a live read. It mirrors:

    GET /repos/DevTunaSoft/Canopy/branches/integration/canopy-plasma6-20261127/protection
    required_status_checks.contexts  (app_id 15368 = GitHub Actions)

Because it is committed, it CAN DRIFT from the live rule: if branch protection
gains or drops a context, this module keeps asserting the old list until a
human edits it. ``test_live_branch_protection_matches_committed_mirror``
compares against the live rule when ``gh`` is available and reports the drift;
otherwise it skips and says plainly that only the mirror was checked. Set
``CANOPY_REQUIRE_LIVE_PROTECTION=1`` to turn that skip into a failure where a
live read is expected.
"""
from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:  # direct execution: tests/ is sys.path[0], the package is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"

INTEGRATION_BRANCH = "integration/canopy-plasma6-20261127"
REPO_SLUG = "DevTunaSoft/Canopy"
LIVE_READ_TIMEOUT = 30

# Mirror of branch protection on integration/canopy-plasma6-20261127
# (required_status_checks.contexts, app_id 15368). This is a committed copy and
# can drift from the live rule; see the module docstring.
REQUIRED_CONTEXTS: tuple[str, ...] = (
    "foundation",
    "qt-evidence",
    "fake-gio-launch-fixture",
)


# ---------------------------------------------------------------------------
# Dependency-free YAML subset reader.
#
# Supports the constructs the workflows use: block mappings and sequences,
# flow sequences/mappings, quoted scalars, comments and block scalars (``|``,
# ``>``). It raises ValueError on duplicate keys, tab indentation or a
# malformed indentation step instead of guessing, so a workflow that grows a
# construct this reader cannot represent fails the contract loudly.
# ---------------------------------------------------------------------------
_BLOCK_MARKERS = {"|", ">", "|-", ">-", "|+", ">+"}


def _strip_comment(text: str) -> str:
    quote = ""
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or text[index - 1] in " \t"):
            return text[:index].rstrip()
    return text.rstrip()


def _split_top_level(text: str, separator: str = ",") -> list[str]:
    parts: list[str] = []
    depth = 0
    quote = ""
    current: list[str] = []
    for char in text:
        if quote:
            current.append(char)
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
            current.append(char)
        elif char in "[{":
            depth += 1
            current.append(char)
        elif char in "]}":
            depth -= 1
            current.append(char)
        elif char == separator and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _unquote(text: str) -> str:
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        inner = text[1:-1]
        if text[0] == "'":
            return inner.replace("''", "'")
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return text


def _scalar(text: str) -> Any:
    text = text.strip()
    if not text:
        return None
    if text in ("null", "Null", "NULL", "~"):
        return None
    if text.startswith("[") and text.endswith("]"):
        return [_scalar(part) for part in _split_top_level(text[1:-1])]
    if text.startswith("{") and text.endswith("}"):
        result: dict[str, Any] = {}
        for part in _split_top_level(text[1:-1]):
            key, sep, value = _split_key(part)
            if not sep:
                raise ValueError(f"malformed flow mapping entry: {part!r}")
            result[key] = _scalar(value)
        return result
    return _unquote(text)


def _split_key(text: str) -> tuple[str, bool, str]:
    """Split ``key: value`` at the first top-level colon followed by space/end."""
    quote = ""
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
        elif char == ":" and (index + 1 == len(text) or text[index + 1] in " \t"):
            return _unquote(text[:index].strip()), True, text[index + 1 :].strip()
    return text.strip(), False, ""


def _looks_like_mapping(text: str) -> bool:
    key, has_sep, _ = _split_key(text)
    return bool(has_sep and key and not key.startswith("-"))


class _YamlReader:
    def __init__(self, text: str) -> None:
        self.lines = text.splitlines()
        self.index = 0

    def at_end(self) -> bool:
        return self._peek() is None

    def _peek(self) -> tuple[int, str] | None:
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            if not raw.strip() or raw.lstrip().startswith("#"):
                self.index += 1
                continue
            stripped = raw.lstrip(" ")
            if stripped.startswith("\t"):
                raise ValueError(f"tab indentation at line {self.index + 1}")
            return len(raw) - len(stripped), _strip_comment(stripped)
        return None

    def parse(self) -> Any:
        head = self._peek()
        if head is None:
            return None
        node = self.parse_node(head[0])
        if not self.at_end():
            raise ValueError(f"unexpected content at line {self.index + 1}")
        return node

    def parse_node(self, indent: int) -> Any:
        head = self._peek()
        if head is None:
            return None
        if head[1].startswith("-"):
            return self.parse_sequence(indent)
        return self.parse_mapping(indent)

    def parse_sequence(self, indent: int) -> list[Any]:
        items: list[Any] = []
        while True:
            head = self._peek()
            if head is None or head[0] < indent:
                return items
            if head[0] != indent or not head[1].startswith("-"):
                if head[0] > indent:
                    raise ValueError(f"bad indentation at line {self.index + 1}")
                return items
            text = head[1][1:].strip()
            if not text:
                self.index += 1
                child = self._peek()
                items.append(
                    self.parse_node(child[0])
                    if child is not None and child[0] > indent
                    else None
                )
                continue
            if _looks_like_mapping(text):
                raw = self.lines[self.index]
                column = len(raw) - len(raw.lstrip(" "))
                # Re-point the dash line at the mapping content column so the
                # item's keys sit at a normal mapping indent.
                self.lines[self.index] = raw[:column] + " " + raw[column + 1 :]
                items.append(self.parse_mapping(self._content_indent(self.index)))
                continue
            self.index += 1
            items.append(_scalar(text))

    def _content_indent(self, line_number: int) -> int:
        raw = self.lines[line_number]
        return len(raw) - len(raw.lstrip(" "))

    def parse_mapping(self, indent: int) -> dict[str, Any]:
        result: dict[str, Any] = {}
        while True:
            head = self._peek()
            if head is None or head[0] < indent:
                return result
            if head[0] > indent:
                raise ValueError(f"bad indentation at line {self.index + 1}")
            if head[1].startswith("-"):
                return result
            key, has_sep, rest = _split_key(head[1])
            if not has_sep:
                raise ValueError(f"expected 'key: value' at line {self.index + 1}")
            if key in result:
                raise ValueError(f"duplicate key {key!r} at line {self.index + 1}")
            self.index += 1
            if rest in _BLOCK_MARKERS:
                result[key] = self._consume_block_scalar(indent, rest)
            elif rest:
                result[key] = _scalar(rest)
            else:
                child = self._peek()
                if child is not None and child[0] > indent:
                    result[key] = self.parse_node(child[0])
                elif child is not None and child[0] == indent and child[1].startswith("-"):
                    result[key] = self.parse_sequence(indent)
                else:
                    result[key] = None

    def _consume_block_scalar(self, indent: int, marker: str) -> str:
        body: list[str] = []
        block_indent: int | None = None
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            if not raw.strip():
                body.append("")
                self.index += 1
                continue
            column = len(raw) - len(raw.lstrip(" "))
            if column <= indent:
                break
            if block_indent is None:
                block_indent = column
            body.append(raw[min(block_indent, column) :])
            self.index += 1
        while body and not body[-1]:
            body.pop()
        if marker.startswith(">"):
            text = " ".join(part.strip() for part in body if part.strip())
        else:
            text = "\n".join(body)
        if not text or marker.endswith("-"):
            return text
        return text + "\n"


def parse_yaml(text: str) -> Any:
    """Parse the YAML subset used by Canopy workflows."""
    return _YamlReader(text).parse()


# ---------------------------------------------------------------------------
# Workflow model.
# ---------------------------------------------------------------------------
def _as_sequence(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(str(item) for item in value if item is not None)
    raise ValueError(f"expected a scalar or sequence, got {type(value).__name__}")


@dataclass(frozen=True)
class PullRequestTrigger:
    present: bool
    branches: tuple[str, ...] = ()
    branches_ignore: tuple[str, ...] = ()
    path_filtered: bool = False

    def targets(self, branch: str = INTEGRATION_BRANCH) -> bool:
        """True when a pull_request event against ``branch`` starts the workflow."""
        if not self.present:
            return False
        if self.branches_ignore and any(
            fnmatch.fnmatchcase(branch, pattern) for pattern in self.branches_ignore
        ):
            return False
        if self.branches:
            return any(
                fnmatch.fnmatchcase(branch, pattern) for pattern in self.branches
            )
        return True


@dataclass(frozen=True)
class Job:
    path: str
    workflow_name: str | None
    job_id: str
    name: str | None
    pull_request: PullRequestTrigger

    @property
    def bare_context(self) -> str:
        """Check name GitHub stores in branch protection: job name or job id."""
        return self.name or self.job_id

    @property
    def context(self) -> str:
        """Display context: workflow name prefix when the workflow sets one."""
        if self.workflow_name:
            return f"{self.workflow_name} / {self.bare_context}"
        return self.bare_context

    def describe(self) -> str:
        return f"{self.context!r} (job id {self.job_id!r}, {self.path})"


@dataclass(frozen=True)
class Workflow:
    path: str
    name: str | None
    triggers: dict[str, Any]
    jobs: tuple[Job, ...]

    @property
    def pull_request(self) -> PullRequestTrigger:
        return _pull_request_trigger(self.triggers)

    @property
    def events(self) -> tuple[str, ...]:
        return tuple(self.triggers)


def _pull_request_trigger(triggers: dict[str, Any]) -> PullRequestTrigger:
    if "pull_request" not in triggers:
        return PullRequestTrigger(present=False)
    config = triggers["pull_request"]
    if config is None:
        return PullRequestTrigger(present=True)
    if not isinstance(config, dict):
        raise ValueError(f"pull_request trigger must be a mapping, got {config!r}")
    return PullRequestTrigger(
        present=True,
        branches=_as_sequence(config.get("branches")),
        branches_ignore=_as_sequence(config.get("branches-ignore")),
        path_filtered=(
            config.get("paths") is not None
            or config.get("paths-ignore") is not None
        ),
    )


def _normalise_triggers(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, str):
        return {value: None}
    if isinstance(value, list):
        return {str(item): None for item in value}
    if isinstance(value, dict):
        return value
    raise ValueError(f"unsupported 'on' value: {value!r}")


def load_workflow(path: Path, root: Path = ROOT) -> Workflow:
    data = parse_yaml(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: workflow root must be a mapping")
    triggers = _normalise_triggers(data.get("on"))
    name = data.get("name")
    if name is not None and not isinstance(name, str):
        raise ValueError(f"{path}: workflow name must be a scalar")
    jobs_data = data.get("jobs") or {}
    if not isinstance(jobs_data, dict):
        raise ValueError(f"{path}: 'jobs' must be a mapping")
    pull_request = _pull_request_trigger(triggers)
    relative = path.relative_to(root).as_posix()
    jobs = []
    for job_id, body in jobs_data.items():
        if body is None:
            body = {}
        if not isinstance(body, dict):
            raise ValueError(f"{path}: job {job_id!r} must be a mapping")
        job_name = body.get("name")
        if job_name is not None and not isinstance(job_name, str):
            raise ValueError(f"{path}: job {job_id!r} name must be a scalar")
        jobs.append(
            Job(
                path=relative,
                workflow_name=name,
                job_id=str(job_id),
                name=job_name,
                pull_request=pull_request,
            )
        )
    return Workflow(
        path=relative, name=name, triggers=triggers, jobs=tuple(jobs)
    )


def load_workflows(directory: Path = WORKFLOW_DIR, root: Path = ROOT) -> tuple[Workflow, ...]:
    files = sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix in (".yml", ".yaml")
    )
    return tuple(load_workflow(path, root=root) for path in files)


# ---------------------------------------------------------------------------
# Contract audit.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ContractAudit:
    required: tuple[str, ...]
    produced: dict[str, tuple[Job, ...]]
    matched: dict[str, tuple[Job, ...]]
    missing: tuple[str, ...]
    unrequired: dict[str, tuple[Job, ...]]
    push_only: tuple[str, ...]
    path_filtered: tuple[str, ...]

    def report(self) -> str:
        lines = ["required contexts:"]
        for context in self.required:
            jobs = self.matched.get(context, ())
            if not jobs:
                lines.append(f"  MISSING {context!r}: no job produces this context")
                continue
            for job in jobs:
                lines.append(f"  {context!r} <- {job.describe()}")
        lines.append("unrequired contexts (reported so a rename cannot vanish):")
        if not self.unrequired:
            lines.append("  (none)")
        for context, jobs in sorted(self.unrequired.items()):
            for job in jobs:
                lines.append(f"  UNREQUIRED {context!r} <- job id {job.job_id!r} ({job.path})")
        return "\n".join(lines)


def audit(
    workflows: tuple[Workflow, ...],
    required: tuple[str, ...] = REQUIRED_CONTEXTS,
    branch: str = INTEGRATION_BRANCH,
) -> ContractAudit:
    produced: dict[str, tuple[Job, ...]] = {}
    for workflow in workflows:
        for job in workflow.jobs:
            produced.setdefault(job.context, ())
            produced[job.context] += (job,)

    matched: dict[str, tuple[Job, ...]] = {}
    for context in required:
        matched[context] = tuple(
            job
            for workflow in workflows
            for job in workflow.jobs
            if job.bare_context == context or job.context == context
        )

    unrequired: dict[str, tuple[Job, ...]] = {}
    for context, jobs in produced.items():
        if not any(job.bare_context in required or job.context in required for job in jobs):
            unrequired[context] = jobs

    missing = tuple(context for context in required if not matched[context])
    push_only = tuple(
        context
        for context in required
        if matched[context]
        and not any(job.pull_request.targets(branch) for job in matched[context])
    )
    path_filtered = tuple(
        context
        for context in required
        if matched[context] and any(job.pull_request.path_filtered for job in matched[context])
    )
    return ContractAudit(
        required=required,
        produced=produced,
        matched=matched,
        missing=missing,
        unrequired=unrequired,
        push_only=push_only,
        path_filtered=path_filtered,
    )


def live_required_contexts() -> tuple[str, ...] | None:
    """Read the live required contexts, or None when no read is possible.

    Uses the already-authenticated ``gh`` CLI; never prompts and never takes a
    token. Any failure returns None so the caller can skip and say the list is
    a committed mirror.
    """
    if os.environ.get("CANOPY_LIVE_PROTECTION_OFF") == "1":
        return None
    if shutil.which("gh") is None:
        return None
    for _ in range(2):
        try:
            # run_bounded, not subprocess.run(timeout=): gh execs helpers of its
            # own, and a bound that kills only the direct child either hangs on
            # the inherited pipe or leaks the tree (test_c100_subprocess_tree_bound).
            completed = run_bounded(
                [
                    "gh",
                    "api",
                    f"repos/{REPO_SLUG}/branches/{INTEGRATION_BRANCH}/protection",
                    "--jq",
                    ".required_status_checks.contexts",
                ],
                LIVE_READ_TIMEOUT,
                label="gh api branch protection",
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if completed.returncode != 0:
            return None
        try:
            data = json.loads(completed.stdout)
        except ValueError:
            continue
        if isinstance(data, list):
            return tuple(str(item) for item in data)
    return None


# ---------------------------------------------------------------------------
# Fixtures.
# ---------------------------------------------------------------------------
FIXTURE_PRODUCING = """\
name: CI checks
on:
  pull_request:
jobs:
  foundation:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run foundation
        run: python tools/check_foundation.py
"""

FIXTURE_RENAMED = """\
name: CI checks
on:
  pull_request:
jobs:
  foundation:
    name: foundation-renamed
    runs-on: ubuntu-latest
    steps:
      - run: python tools/check_foundation.py
"""

FIXTURE_JOB_ID_FALLBACK = """\
on:
  pull_request:
jobs:
  qt-evidence:
    runs-on: ubuntu-24.04
    steps:
      - run: echo evidence
"""

FIXTURE_PREFIXED = """\
name: Foundation checks
on:
  pull_request:
    branches: [main, integration/canopy-*]
jobs:
  foundation:
    name: foundation
    runs-on: ubuntu-latest
    steps:
      - run: true
"""

FIXTURE_PUSH_ONLY = """\
name: Push-only gate
on:
  push:
    branches: [integration/canopy-plasma6-20261127]
jobs:
  fake-gio-launch-fixture:
    runs-on: ubuntu-24.04
    steps:
      - run: true
"""

FIXTURE_PATH_FILTERED = """\
name: Path filtered
on:
  pull_request:
    paths:
      - 'tools/**'
jobs:
  foundation:
    runs-on: ubuntu-latest
    steps:
      - run: true
"""

FIXTURE_WRONG_BRANCH = """\
name: Main only
on:
  pull_request:
    branches: [main]
jobs:
  foundation:
    runs-on: ubuntu-latest
    steps:
      - run: true
"""


def _workflow_from_text(text: str, name: str = "fixture.yml") -> Workflow:
    """Build a Workflow from inline YAML without touching the working tree."""
    data = parse_yaml(text)
    if not isinstance(data, dict):
        raise ValueError("fixture root must be a mapping")
    triggers = _normalise_triggers(data.get("on"))
    workflow_name = data.get("name")
    pull_request = _pull_request_trigger(triggers)
    jobs = []
    for job_id, body in (data.get("jobs") or {}).items():
        body = body or {}
        jobs.append(
            Job(
                path=f".github/workflows/{name}",
                workflow_name=workflow_name,
                job_id=str(job_id),
                name=body.get("name"),
                pull_request=pull_request,
            )
        )
    return Workflow(
        path=f".github/workflows/{name}",
        name=workflow_name,
        triggers=triggers,
        jobs=tuple(jobs),
    )


# ---------------------------------------------------------------------------
# Tests: reader and context rule.
# ---------------------------------------------------------------------------
class ContextRuleTests(unittest.TestCase):
    def test_job_name_is_used_when_present(self):
        workflow = _workflow_from_text(FIXTURE_PREFIXED)
        job = workflow.jobs[0]
        self.assertEqual(job.bare_context, "foundation")
        self.assertEqual(job.context, "Foundation checks / foundation")

    def test_job_id_is_the_fallback_when_no_name(self):
        workflow = _workflow_from_text(FIXTURE_JOB_ID_FALLBACK)
        job = workflow.jobs[0]
        self.assertIsNone(job.name)
        self.assertEqual(job.bare_context, "qt-evidence")

    def test_workflow_without_a_name_has_no_prefix(self):
        workflow = _workflow_from_text(FIXTURE_JOB_ID_FALLBACK)
        job = workflow.jobs[0]
        self.assertEqual(job.context, "qt-evidence")

    def test_workflow_name_prefix_is_applied(self):
        workflow = _workflow_from_text(FIXTURE_PREFIXED)
        self.assertEqual(workflow.name, "Foundation checks")
        self.assertTrue(workflow.jobs[0].context.startswith("Foundation checks / "))
        self.assertTrue(workflow.jobs[0].context.endswith("/ foundation"))

    def test_reader_handles_block_scalars_flow_lists_and_comments(self):
        data = parse_yaml(
            """\
name: Sample  # trailing comment
on:
  pull_request:
    branches: [main, 'integration/canopy-*']
jobs:
  build:
    steps:
      - name: Multi-line
        run: |
          echo one
          echo "two: not a key"
      - uses: actions/checkout@v4
"""
        )
        self.assertEqual(data["name"], "Sample")
        self.assertEqual(
            data["on"]["pull_request"]["branches"],
            ["main", "integration/canopy-*"],
        )
        steps = data["jobs"]["build"]["steps"]
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0]["name"], "Multi-line")
        self.assertIn("two: not a key", steps[0]["run"])
        self.assertEqual(steps[1]["uses"], "actions/checkout@v4")

    def test_reader_rejects_duplicate_keys(self):
        with self.assertRaises(ValueError):
            parse_yaml("name: one\nname: two\n")


# ---------------------------------------------------------------------------
# Tests: contract behaviour on fixtures.
# ---------------------------------------------------------------------------
class ContractFixtureTests(unittest.TestCase):
    def test_required_context_produced_by_pull_request_job(self):
        result = audit((_workflow_from_text(FIXTURE_PRODUCING),), ("foundation",))
        self.assertEqual(result.missing, ())
        self.assertEqual(len(result.matched["foundation"]), 1)
        self.assertTrue(result.matched["foundation"][0].pull_request.targets())
        self.assertEqual(result.push_only, ())

    def test_required_context_missing_is_named(self):
        result = audit((_workflow_from_text(FIXTURE_PRODUCING),), ("foundation", "qt-evidence"))
        self.assertEqual(result.missing, ("qt-evidence",))
        self.assertIn("MISSING 'qt-evidence'", result.report())

    def test_renamed_job_drifts_into_unrequired_report(self):
        result = audit((_workflow_from_text(FIXTURE_RENAMED),), ("foundation",))
        self.assertEqual(result.missing, ("foundation",))
        self.assertIn("CI checks / foundation-renamed", result.unrequired)
        self.assertNotIn("CI checks / foundation", result.produced)
        self.assertIn("UNREQUIRED 'CI checks / foundation-renamed'", result.report())

    def test_bare_required_context_matches_prefixed_display_context(self):
        result = audit((_workflow_from_text(FIXTURE_PREFIXED),), ("foundation",))
        job = result.matched["foundation"][0]
        self.assertEqual(job.context, "Foundation checks / foundation")
        self.assertEqual(result.missing, ())
        self.assertEqual(result.unrequired, {})

    def test_push_only_workflow_is_reported(self):
        result = audit((_workflow_from_text(FIXTURE_PUSH_ONLY),), ("fake-gio-launch-fixture",))
        self.assertEqual(result.missing, ())
        self.assertEqual(result.push_only, ("fake-gio-launch-fixture",))
        self.assertFalse(
            result.matched["fake-gio-launch-fixture"][0].pull_request.present
        )

    def test_path_filtered_pull_request_is_reported(self):
        result = audit((_workflow_from_text(FIXTURE_PATH_FILTERED),), ("foundation",))
        self.assertEqual(result.path_filtered, ("foundation",))
        self.assertTrue(result.produced)
        self.assertEqual(result.push_only, ())

    def test_pull_request_branch_filter_is_evaluated(self):
        main_only = _workflow_from_text(FIXTURE_WRONG_BRANCH)
        self.assertFalse(main_only.pull_request.targets(INTEGRATION_BRANCH))
        integration_only = _workflow_from_text(FIXTURE_PREFIXED)
        self.assertTrue(integration_only.pull_request.targets(INTEGRATION_BRANCH))
        self.assertTrue(integration_only.pull_request.targets("main"))

    def test_job_id_fallback_context_is_matchable(self):
        result = audit((_workflow_from_text(FIXTURE_JOB_ID_FALLBACK),), ("qt-evidence",))
        self.assertEqual(result.missing, ())
        self.assertEqual(result.matched["qt-evidence"][0].job_id, "qt-evidence")

    def test_every_produced_context_is_required_or_reported(self):
        workflows = (
            _workflow_from_text(FIXTURE_PRODUCING, "a.yml"),
            _workflow_from_text(FIXTURE_RENAMED, "b.yml"),
        )
        result = audit(workflows, ("foundation",))
        reported = set(result.unrequired)
        self.assertEqual(reported, {"CI checks / foundation-renamed"})
        covered = reported | {
            context
            for context, jobs in result.produced.items()
            if any(job.bare_context in result.required for job in jobs)
        }
        self.assertEqual(covered, set(result.produced))
        self.assertEqual(len(result.produced), len(reported) + 1)


# ---------------------------------------------------------------------------
# Tests: the real workflow tree.
# ---------------------------------------------------------------------------
class RealTreeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflows = load_workflows()
        cls.result = audit(cls.workflows)

    def test_every_workflow_file_is_parsed(self):
        files = sorted(
            path.name
            for path in WORKFLOW_DIR.iterdir()
            if path.suffix in (".yml", ".yaml")
        )
        self.assertEqual(len(self.workflows), len(files))
        self.assertEqual(len(self.workflows), 7)
        self.assertEqual(
            sorted(workflow.path for workflow in self.workflows),
            [f".github/workflows/{name}" for name in files],
        )

    def test_every_workflow_has_a_name_and_at_least_one_job(self):
        for workflow in self.workflows:
            with self.subTest(path=workflow.path):
                self.assertTrue(workflow.name)
                self.assertTrue(workflow.jobs)

    def test_real_tree_job_and_context_count(self):
        jobs = [job for workflow in self.workflows for job in workflow.jobs]
        self.assertEqual(len(jobs), 7)
        self.assertEqual(len(self.result.produced), 7)

    def test_required_contexts_are_produced_by_the_tree(self):
        self.assertEqual(self.result.missing, ())
        for context in REQUIRED_CONTEXTS:
            with self.subTest(context=context):
                self.assertIn(context, self.result.matched)
                self.assertGreaterEqual(len(self.result.matched[context]), 1)

    def test_required_contexts_come_from_pull_request_workflows(self):
        self.assertEqual(self.result.push_only, ())
        for context in REQUIRED_CONTEXTS:
            with self.subTest(context=context):
                jobs = self.result.matched[context]
                self.assertTrue(
                    any(job.pull_request.present for job in jobs),
                    self.result.report(),
                )
                self.assertTrue(
                    any(job.pull_request.targets(INTEGRATION_BRANCH) for job in jobs),
                    self.result.report(),
                )

    def test_required_workflows_are_not_path_filtered(self):
        self.assertEqual(
            self.result.path_filtered,
            (),
            "a required check behind a paths: filter is silently absent on most PRs",
        )

    def test_required_workflows_trigger_on_pull_request_without_push_only_dependency(self):
        for context in REQUIRED_CONTEXTS:
            with self.subTest(context=context):
                job = self.result.matched[context][0]
                workflow = self.workflows_by_path(job.path)
                self.assertIn("pull_request", workflow.events)
                self.assertTrue(workflow.pull_request.present)
                self.assertEqual(
                    workflow.pull_request.branches,
                    (),
                    "required check must run on every pull_request target",
                )

    def test_workflow_lookup_by_path_finds_the_producer(self):
        job = self.result.matched[REQUIRED_CONTEXTS[0]][0]
        self.assertIs(self.workflows_by_path(job.path).jobs[0], job)

    @classmethod
    def workflows_by_path(cls, path: str) -> Workflow:
        return next(workflow for workflow in cls.workflows if workflow.path == path)

    def test_unrequired_contexts_are_reported_by_name(self):
        self.assertEqual(
            set(self.result.unrequired),
            {
                "Classic preview user-menu registration / desktop-menu",
                "Pins / Pin audit and pin-kind contract",
                "Canopy read-only engineering supervisor / Review PR health (read only)",
                "Rust (canopy-core, canopy-contracts, canopy-evidence)"
                " / cargo test / fmt / clippy (ubuntu-latest)",
            },
        )
        report = self.result.report()
        self.assertIn("desktop-menu", report)
        self.assertIn("Review PR health (read only)", report)
        self.assertIn("cargo test / fmt / clippy (ubuntu-latest)", report)
        for context, jobs in self.result.unrequired.items():
            with self.subTest(context=context):
                self.assertTrue(jobs)
                self.assertIn(f"UNREQUIRED {context!r}", report)

    def test_no_job_context_collides_across_workflows(self):
        bare = [job.bare_context for workflow in self.workflows for job in workflow.jobs]
        self.assertEqual(len(bare), len(set(bare)), "duplicate check names collide")

    def test_contexts_found_per_workflow_are_the_expected_set(self):
        found = {
            workflow.path: [job.context for job in workflow.jobs]
            for workflow in self.workflows
        }
        self.assertEqual(
            found,
            {
                ".github/workflows/classic-launch-fixture.yml": [
                    "Classic fake-GIO launch fixture (synthetic, not Mint)"
                    " / fake-gio-launch-fixture"
                ],
                ".github/workflows/classic-qt.yml": [
                    "Classic Qt build and runtime evidence / qt-evidence"
                ],
                ".github/workflows/classic-user-menu.yml": [
                    "Classic preview user-menu registration / desktop-menu"
                ],
                ".github/workflows/foundation.yml": ["Foundation checks / foundation"],
                ".github/workflows/pins.yml": ["Pins / Pin audit and pin-kind contract"],
                ".github/workflows/review-supervisor.yml": [
                    "Canopy read-only engineering supervisor / Review PR health (read only)"
                ],
                ".github/workflows/rust.yml": [
                    "Rust (canopy-core, canopy-contracts, canopy-evidence)"
                    " / cargo test / fmt / clippy (ubuntu-latest)"
                ],
            },
        )


class RealTreeDriftTests(unittest.TestCase):
    """Mutates a temporary copy of the real workflows; never the working tree."""

    def test_renaming_a_real_job_surfaces_missing_and_unrequired(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            copy = root / "workflows"
            shutil.copytree(WORKFLOW_DIR, copy)
            path = copy / "classic-qt.yml"
            source = path.read_text(encoding="utf-8")
            drifted = source.replace("\n  qt-evidence:\n", "\n  qt-evidence-v2:\n", 1)
            self.assertNotEqual(source, drifted, "drift mutation did not apply")
            path.write_text(drifted, encoding="utf-8")
            result = audit(load_workflows(directory=copy, root=root))
        self.assertEqual(result.missing, ("qt-evidence",))
        self.assertIn(
            "Classic Qt build and runtime evidence / qt-evidence-v2", result.unrequired
        )
        self.assertIn("MISSING 'qt-evidence'", result.report())
        self.assertIn(
            "UNREQUIRED 'Classic Qt build and runtime evidence / qt-evidence-v2'",
            result.report(),
        )

    def test_removing_pull_request_from_a_real_workflow_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            copy = root / "workflows"
            shutil.copytree(WORKFLOW_DIR, copy)
            path = copy / "classic-launch-fixture.yml"
            source = path.read_text(encoding="utf-8")
            drifted = source.replace("on:\n  pull_request:\n", "on:\n", 1)
            self.assertNotEqual(source, drifted, "trigger mutation did not apply")
            path.write_text(drifted, encoding="utf-8")
            result = audit(load_workflows(directory=copy, root=root))
        self.assertEqual(result.push_only, ("fake-gio-launch-fixture",))
        self.assertIn("fake-gio-launch-fixture", result.matched)


class LiveProtectionTests(unittest.TestCase):
    def test_live_branch_protection_matches_committed_mirror(self):
        live = live_required_contexts()
        if live is None:
            if os.environ.get("CANOPY_REQUIRE_LIVE_PROTECTION") == "1":
                self.fail(
                    "live branch protection could not be read; the required "
                    f"context list {REQUIRED_CONTEXTS!r} is an unverified committed mirror"
                )
            self.skipTest(
                "live branch protection unavailable (no authenticated gh): "
                f"{REQUIRED_CONTEXTS!r} is a committed mirror and can drift"
            )
        self.assertEqual(sorted(live), sorted(REQUIRED_CONTEXTS))
        for context in live:
            with self.subTest(context=context):
                self.assertIn(context, REQUIRED_CONTEXTS)


if __name__ == "__main__":
    unittest.main()
