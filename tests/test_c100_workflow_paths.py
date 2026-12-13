"""Contract: every repository path a workflow names must exist at HEAD.

A workflow step that references a path nobody added still runs, and its check
can pass or fail for a reason unrelated to the change it claims to gate.  This
test scans every workflow under ``.github/workflows`` for repository paths in
``run:`` bodies and ``with:`` inputs, then requires each path to exist in the
committed tree.

An allowlist entry is a contract, not a convenience.  It must carry a reason,
and when it names a pull request the PR must still be open: if that PR closes
or merges without the path appearing, the allowance is broken and the test
fails.

Two inverse contracts keep the workflows honest about their own contents:

* every crate listed in ``rust/Cargo.toml`` must be admitted by the Rust
  workflow's no-third-party-dependency assertion, and
* every tool the pins workflow executes must be named by its fail-closed guard
  step (checked only when that workflow is present in the tree).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import tomllib
import unittest
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT, WORKFLOW_DIR = Path(__file__).resolve().parents[1], Path(".github/workflows")

# A token is a repository path when it starts with a source tree we own, or
# when it has both a separator and a file extension.  Generated output trees
# are runtime products, not checked-in paths, and absolute or URL tokens are
# never repository-relative.
PATH_PREFIXES = (
    "tools/",
    "tests/",
    "docs/",
    "prototype/",
    "canopy_features/",
    "rust/",
)
GENERATED_PREFIXES = (
    "build/",
    "test-artifacts/",
    "target/",
    "dist/",
    "node_modules/",
    "coverage/",
    ".git/",
)
EXTENSION, PATH_CHARS, TOKEN_SPLIT = (
    re.compile(r"\.[A-Za-z0-9]+$"),
    re.compile(r"^[A-Za-z0-9_./+-]+$"),
    re.compile(r"[\s'\"`,;()\[\]|&<>]+"),
)


@dataclass(frozen=True)
class AllowlistEntry:
    """A path that is knowingly absent because another PR adds it."""

    workflow: str
    path: str
    reason: str
    pr: int | None = None


ALLOWLIST = (
    AllowlistEntry(
        workflow=".github/workflows/pins.yml",
        path="tools/qa/pin_audit.py",
        reason=(
            "The pins workflow runs this read-only audit tool and fails closed "
            "when it is absent; the tool is added by PR #890."
        ),
        pr=890,
    ),
    AllowlistEntry(
        workflow=".github/workflows/pins.yml",
        path="tests/test_c100_pin_kind_contract.py",
        reason=(
            "The pins workflow runs this contract test and fails closed when it "
            "is absent; the test is added by PR #899."
        ),
        pr=899,
    ),
)

# The pins workflow is added by this sibling PR.  While it is open, its
# absence from the current tree is legitimate; the guard contract arms as soon
# as the workflow lands.
PINS_WORKFLOW = ".github/workflows/pins.yml"
PINS_WORKFLOW_PR = 904


@dataclass(frozen=True)
class Reference:
    workflow: str
    line: int
    kind: str
    path: str


def _yaml_blocks(lines: list[str]):
    """Yield (key, line_number, text) for run:/with: payload lines.

    The parser is deliberately line-based and dependency-free: CI installs no
    YAML library, and the workflows use only the block forms handled here.
    """
    index = 0
    while index < len(lines):
        match = re.match(r"^(\s*)(run|with):\s*(.*)$", lines[index])
        if not match:
            index += 1
            continue
        indent, key, rest = len(match.group(1).expandtabs()), match.group(2), match.group(3)
        if rest not in ("", "|", ">", "|-", ">-", "|+", ">+"):
            yield key, index + 1, rest
            index += 1
            continue
        index += 1
        while index < len(lines):
            line = lines[index]
            if not line.strip():
                index += 1
                continue
            current = len(line) - len(line.lstrip(" "))
            if current <= indent:
                break
            yield key, index + 1, line
            index += 1


def _tokens(text: str):
    """Split one shell/YAML payload line into candidate path tokens."""
    if text.lstrip().startswith("#"):
        return
    text = re.sub(r"(^|\s)#.*$", "", text)
    for raw in TOKEN_SPLIT.split(text):
        token = raw.strip().strip("'\"`")
        token = token.rstrip("\\")
        if "=" in token and token.startswith("-"):
            token = token.split("=", 1)[1]
        if token.startswith("./"):
            token = token[2:]
        token = token.rstrip(":,;")
        if not token or not PATH_CHARS.match(token):
            continue
        if token.startswith(("-", "/", "~", ".")):
            continue
        if token.startswith(GENERATED_PREFIXES):
            continue
        prefixed = token.startswith(PATH_PREFIXES)
        if not (prefixed or ("/" in token and EXTENSION.search(token))):
            continue
        yield token


def scan_workflow_references(root: Path) -> list[Reference]:
    """Return every repository-path reference in every workflow under root."""
    root = root.resolve()
    references: list[Reference] = []
    workflow_dir = root / WORKFLOW_DIR
    if not workflow_dir.is_dir():
        return references
    for workflow in sorted(workflow_dir.glob("*.yml")) + sorted(
        workflow_dir.glob("*.yaml")
    ):
        relative, text = workflow.relative_to(root).as_posix(), workflow.read_text(encoding="utf-8")
        for kind, line_number, payload in _yaml_blocks(text.splitlines()):
            for path in _tokens(payload):
                references.append(Reference(relative, line_number, kind, path))
    return references


class HeadTree:
    """Answers existence queries against committed HEAD, not the worktree.

    ``git ls-tree`` gives exact-case names, so a case-only match that works on
    a Windows checkout but fails on the Linux runner is still a failure.  A
    non-git scratch copy falls back to the filesystem.
    """

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.files: set[str] | None = None
        try:
            result = subprocess.run(
                ["git", "-C", str(self.root), "ls-tree", "-r", "--name-only", "HEAD"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            result = None
        if result is not None and result.returncode == 0:
            self.files = {name for name in result.stdout.splitlines() if name}

    def exists(self, path: str) -> bool:
        if self.files is None:
            return (self.root / path).exists()
        if path in self.files:
            return True
        prefix = path.rstrip("/") + "/"
        return any(name.startswith(prefix) for name in self.files)


def _allowlisted(reference: Reference) -> bool:
    return any(
        entry.workflow == reference.workflow and entry.path == reference.path
        for entry in ALLOWLIST
    )


def missing_reference_errors(root: Path, references=None) -> list[str]:
    """Return one named failure per referenced path that HEAD does not have."""
    root = root.resolve()
    if references is None:
        references = scan_workflow_references(root)
    tree = HeadTree(root)
    errors: list[str] = []
    for reference in references:
        if _allowlisted(reference):
            continue
        target = (root / reference.path).resolve()
        if not target.is_relative_to(root):
            errors.append(
                f"{reference.workflow}:{reference.line}: {reference.kind} step "
                f"references repository path '{reference.path}' which escapes "
                "the repository root"
            )
            continue
        if not tree.exists(reference.path):
            errors.append(
                f"{reference.workflow}:{reference.line}: {reference.kind} step "
                f"references repository path '{reference.path}' which does not "
                "exist at HEAD"
            )
    return errors


def _pr_still_open(pr: int) -> tuple[bool, str]:
    """Return (open, detail) for a PR using the public GitHub REST API."""
    url = f"https://api.github.com/repos/DevTunaSoft/Canopy/pulls/{pr}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "canopy-workflow-path-contract",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.load(response)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as error:
        raise AssertionError(
            f"cannot verify allowlist PR #{pr} is still open: {error}"
        ) from error
    state, merged_at = data.get("state"), data.get("merged_at")
    return state == "open" and merged_at is None, f"state={state} merged_at={merged_at}"


def _steps(text: str):
    """Yield (name, start_line, step_text) for each workflow step."""
    lines = text.splitlines()
    starts: list[tuple[int, str]] = []
    for number, line in enumerate(lines):
        match = re.match(r"^\s*-\s+name:\s*(.+?)\s*$", line)
        if match:
            starts.append((number, match.group(1).strip("'\"")))
    for position, (start, name) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        yield name, start + 1, "\n".join(lines[start:end])


def _pins_guard_errors(text: str) -> list[str]:
    """Every tool executed by the pins workflow must be named by its guard."""
    steps = list(_steps(text))
    guard = next(
        (step for step in steps if "Require both pin tools" in step[0]), None
    )
    if guard is None:
        return ["pins workflow has no 'Require both pin tools (fail closed)' step"]
    _, guard_line, guard_text = guard
    match = re.search(r"for\s+tool\s+in\s+([^;]+);", guard_text)
    if not match:
        return [f"pins workflow guard step at line {guard_line} names no tools"]
    guarded = set(match.group(1).split())

    errors: list[str] = []
    invocation = re.compile(
        r"\bpython3?\s+(?:-m\s+unittest\s+)?([A-Za-z0-9_][A-Za-z0-9_./-]*)"
    )
    for name, start_line, step_text in steps:
        if name == guard[0]:
            continue
        for found in invocation.finditer(step_text):
            tool = found.group(1)
            if tool.startswith("tests.") and "/" not in tool:
                tool = "tests/" + tool[len("tests.") :].replace(".", "/") + ".py"
            if not (tool.startswith(("tools/", "tests/")) and tool.endswith(".py")):
                continue
            if tool not in guarded:
                line = start_line + step_text.count("\n", 0, found.start())
                errors.append(
                    f"pins workflow executes '{tool}' at line {line} but its "
                    "fail-closed guard step does not name it"
                )
    return errors


class WorkflowPathContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ.get("CANOPY_REPO_ROOT", REPO_ROOT)).resolve()
        cls.workflows, cls.references = (
            sorted((cls.root / WORKFLOW_DIR).glob("*.y*ml")),
            scan_workflow_references(cls.root),
        )
        print(
            f"\nworkflow-path contract: {len(cls.references)} path references "
            f"across {len(cls.workflows)} workflows"
        )

    def test_reference_scan_is_not_vacuous(self):
        self.assertGreaterEqual(
            len(self.workflows), 6, "workflow discovery found too few workflows"
        )
        self.assertGreaterEqual(
            len(self.references),
            15,
            "path extraction found too few references; the parser is broken",
        )

    def test_every_referenced_repository_path_exists_at_head(self):
        errors = missing_reference_errors(self.root, self.references)
        self.assertEqual(
            [],
            errors,
            "Workflow steps reference repository paths nobody added:\n"
            + "\n".join(errors),
        )

    def test_allowlist_entries_are_reasoned_contracts(self):
        for entry in ALLOWLIST:
            self.assertTrue(
                entry.reason.strip(),
                f"allowlist entry {entry.workflow}:{entry.path} has no reason",
            )
            self.assertIsInstance(entry.workflow, str)
            self.assertIsInstance(entry.path, str)
            if entry.pr is None:
                continue
            if (self.root / entry.path).exists():
                # The other PR already delivered the path: the reference is
                # self-sufficient and this allowance has nothing left to do.
                continue
            open_now, detail = _pr_still_open(entry.pr)
            self.assertTrue(
                open_now,
                f"allowlist contract broken for {entry.workflow}:{entry.path}: "
                f"PR #{entry.pr} is no longer open ({detail}) but the path is "
                "still missing at HEAD",
            )

    def test_each_allowlist_entry_matches_a_real_reference(self):
        """An entry must match a reference in its workflow once that exists.

        Entries are keyed to a workflow file.  While the workflow is absent
        from this branch the entry is armed for that sibling PR; once the
        workflow lands, a typo or a reference that was removed must not leave a
        dormant allowance behind.
        """
        referenced = {
            (reference.workflow, reference.path) for reference in self.references
        }
        for entry in ALLOWLIST:
            self.assertTrue(
                entry.workflow.startswith(".github/workflows/"),
                f"allowlist entry {entry.path} names a non-workflow file",
            )
            self.assertFalse(
                entry.path.startswith("/") or ".." in Path(entry.path).parts,
                f"allowlist entry {entry.path} escapes the repository",
            )
            if not (self.root / entry.workflow).is_file():
                continue
            self.assertIn(
                (entry.workflow, entry.path),
                referenced,
                f"allowlist entry {entry.workflow}:{entry.path} does not match "
                "any path referenced by that workflow",
            )

    def test_rust_dependency_assertion_names_every_workspace_crate(self):
        cargo = self.root / "rust" / "Cargo.toml"
        self.assertTrue(cargo.is_file(), "rust/Cargo.toml is missing")
        workspace = tomllib.loads(cargo.read_text(encoding="utf-8"))["workspace"]
        members = workspace["members"]
        self.assertTrue(members, "rust workspace lists no members")

        workflow = self.root / WORKFLOW_DIR / "rust.yml"
        self.assertTrue(workflow.is_file(), ".github/workflows/rust.yml is missing")
        text = workflow.read_text(encoding="utf-8")
        assertion = next(
            (
                step
                for step in _steps(text)
                if "third-party dependencies" in step[0]
            ),
            None,
        )
        self.assertIsNotNone(
            assertion,
            "rust.yml has no 'Assert the workspace has no third-party dependencies' step",
        )
        name, start_line, step_text = assertion
        filter_match = re.search(r"grep\s+-Ev\s+'([^']*canopy-[^']*)'", step_text)
        self.assertIsNotNone(
            filter_match,
            f"rust.yml step '{name}' at line {start_line} has no crate allowlist filter",
        )
        pattern, filter_line = (
            filter_match.group(1),
            start_line + step_text.count("\n", 0, filter_match.start()),
        )

        for member in members:
            crate_manifest = self.root / "rust" / member / "Cargo.toml"
            self.assertTrue(
                crate_manifest.is_file(),
                f"workspace member '{member}' has no Cargo.toml",
            )
            package = tomllib.loads(crate_manifest.read_text(encoding="utf-8"))["package"]
            crate = package["name"]
            self.assertRegex(
                f"{crate} v",
                pattern,
                f"rust.yml:{filter_line}: crate '{crate}' from rust/Cargo.toml is "
                f"not admitted by the dependency assertion {pattern!r}",
            )

    def test_pins_workflow_guard_names_every_tool_it_runs(self):
        workflow = self.root / PINS_WORKFLOW
        if not workflow.is_file():
            open_now, detail = _pr_still_open(PINS_WORKFLOW_PR)
            self.assertTrue(
                open_now,
                f"{PINS_WORKFLOW} is missing at HEAD and PR "
                f"#{PINS_WORKFLOW_PR}, which adds it, is no longer open "
                f"({detail}); the fail-closed guard contract has no subject",
            )
            return
        errors = _pins_guard_errors(workflow.read_text(encoding="utf-8"))
        self.assertEqual([], errors, "\n".join(errors))

    def test_missing_path_failure_names_file_line_and_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflows = root / WORKFLOW_DIR
            workflows.mkdir(parents=True)
            (workflows / "bogus.yml").write_text(
                "jobs:\n"
                "  check:\n"
                "    steps:\n"
                "      - name: Run a tool nobody added\n"
                "        run: |\n"
                "          python tools/qa/definitely_not_added.py --check\n",
                encoding="utf-8",
            )
            errors = missing_reference_errors(root)
            self.assertEqual(1, len(errors), errors)
            self.assertIn(".github/workflows/bogus.yml:6", errors[0])
            self.assertIn("tools/qa/definitely_not_added.py", errors[0])
            self.assertIn("does not exist at HEAD", errors[0])


if __name__ == "__main__":
    unittest.main()
