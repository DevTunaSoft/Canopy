"""The train must not land a stacked child before its parent.

Every test here is offline: the repository is a real git repo in a temporary
directory, and the GitHub client is a deterministic stand-in that performs the
merge on the trunk ref so ancestry after a merge is genuine. Nothing fetches,
nothing pushes, no network is touched.

The hole these tests close: admission used to ask only whether a pull request's
base *string* was the trunk, so a child retargeted to the trunk while its parent
was still open was admitted and the trunk received a feature's tail without its
head. Admission now reads commit ancestry and range diffs from already-fetched
refs and refuses with ``STACKED_ON_OPEN_PARENT``.
"""
from __future__ import annotations

import atexit
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "qa"))

from merge_train import (  # noqa: E402
    EventLog,
    GitStackProbe,
    MergeResult,
    MergeTrain,
    PullRequest,
    REFUSAL_REASONS,
    StackProbeError,
    SyncResult,
    TrainLimits,
    NO_CONSOLE_FLAGS,
    carried_paths,
    format_report,
)

TRUNK = "integration/canopy-plasma6-20261127"
FIXED_TS = "2026-12-04T00:00:00+00:00"

PARENT = 1085
CHILD = 1094
GRANDCHILD = 1103
INDEPENDENT = 1201


# ---------------------------------------------------------------------------
# A real, local git repository
# ---------------------------------------------------------------------------


class FixtureRepo:
    """One tiny repo per test: trunk plus branches, all commits real objects."""

    #: git subcommands that cannot move a ref or a commit.  Every other one
    #: clears the resolved-head cache below, so the cache cannot outlive the
    #: write that changed the answer.
    READ_ONLY = frozenset({"rev-parse", "rev-list", "diff", "cat-file", "ls-tree",
                           "show", "log", "status", "merge-base"})

    def __init__(self, root: Path, *, _head_ref: str = TRUNK) -> None:
        self.root = root
        self._heads: dict[str, str] = {}
        root.mkdir(parents=True, exist_ok=True)
        config = root.parent / "empty-gitconfig"
        config.write_text("", encoding="utf-8")
        self.env = dict(os.environ)
        self.env.update({
            "GIT_CONFIG_GLOBAL": str(config),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_AUTHOR_DATE": "2026-12-01T00:00:00+00:00",
            "GIT_COMMITTER_DATE": "2026-12-01T00:00:00+00:00",
        })
        if (root / ".git").is_dir():
            # A per-test copy of the shared template (see TempRepoTest):
            # adopting it skips the init/write/commit a fresh repo pays
            # for. HEAD is put where the caller records a fresh build
            # ends, so the copy starts from the same state.
            desired = "ref: refs/heads/" + _head_ref
            current = (root / ".git" / "HEAD").read_text(encoding="utf-8").strip()
            if current != desired:
                self.checkout(_head_ref)
            return
        self.git("init", "-q", "-b", TRUNK)
        self.write("base.txt", "base\n")
        self.write("shared.txt", "".join("line %02d\n" % n for n in range(1, 21)))
        self.commit("initial trunk")

    # -- plumbing ----------------------------------------------------------

    def git(self, *args: str) -> subprocess.CompletedProcess:
        if args and args[0] not in self.READ_ONLY:
            self._heads.clear()
        proc = subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8",
            errors="surrogateescape", env=self.env, check=False, timeout=120,
            stdin=subprocess.DEVNULL, creationflags=NO_CONSOLE_FLAGS,
        )
        if proc.returncode != 0:
            raise AssertionError(
                "git %s failed (%d): %s" % (" ".join(args), proc.returncode, proc.stderr)
            )
        return proc

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--no-gpg-sign", "-m", message)
        return self.head()

    def head(self, ref: str = "HEAD") -> str:
        """The commit ``ref`` names, resolved once until this repo writes.

        One decision asks for the same ref a dozen times and none of those
        answers can differ; ``git`` drops this cache on every subcommand that
        is not read-only, so a commit, checkout, merge or ``update-ref`` is
        never answered from the value it replaced.
        """
        cached = self._heads.get(ref)
        if cached is None:
            cached = self._heads[ref] = self.git("rev-parse", ref).stdout.strip()
        return cached

    def start_branch(self, name: str, at: str) -> None:
        self.git("checkout", "-q", "-B", name, at)

    def checkout(self, name: str) -> None:
        self.git("checkout", "-q", name)

    def merge(self, branch: str) -> str:
        self.git("checkout", "-q", TRUNK)
        self.git("merge", "--no-ff", "-q", "--no-edit", branch)
        return self.head()

    def paths(self, spec: str) -> tuple[str, ...]:
        raw = self.git("diff", "--name-only", "--no-renames", "-z", spec, "--").stdout
        return tuple(part for part in raw.split("\x00") if part)


# ---------------------------------------------------------------------------
# Deterministic client over the fixture
# ---------------------------------------------------------------------------


class FixturePull:
    def __init__(self, number: int, base: str, head_ref: str, *,
                 state: str = "OPEN", draft: bool = False,
                 checks: str = "success", conflict: bool = False) -> None:
        self.number = number
        self.base = base
        self.head_ref = head_ref
        self.state = state
        self.draft = draft
        self.checks = checks
        self.conflict = conflict
        self.synced_trunk: str | None = None
        self.head_sha: str | None = None
        self.paths_override: tuple[str, ...] | None = None


class FixtureClient:
    """The five capabilities, backed by real refs; merges really move the trunk."""

    def __init__(self, repo: FixtureRepo) -> None:
        self.repo = repo
        self.pulls: dict[int, FixturePull] = {}
        self.sync_calls: list[tuple[int, str, str]] = []
        self.merge_calls: list[tuple[int, str]] = []
        self.path_calls: list[int] = []

    def add(self, number: int, head_ref: str, base: str = TRUNK, **kwargs) -> FixturePull:
        pull = FixturePull(number, base, head_ref, **kwargs)
        self.pulls[number] = pull
        return pull

    def head_of(self, pull: FixturePull) -> str:
        if pull.head_sha is not None:
            return pull.head_sha
        return self.repo.head(pull.head_ref)

    def trunk_head(self) -> str:
        return self.repo.head(TRUNK)

    def pull(self, number: int) -> PullRequest:
        pull = self.pulls[number]
        head = self.head_of(pull)
        state = self._state(pull)
        return PullRequest(
            number=pull.number,
            state=pull.state,
            draft=pull.draft,
            base=pull.base,
            head=head,
            head_ref=pull.head_ref,
            mergeable="CONFLICTING" if state == "dirty" else "MERGEABLE",
            merge_state=state,
        )

    def _state(self, pull: FixturePull) -> str:
        if pull.state != "OPEN":
            return "unknown"
        if pull.draft:
            return "draft"
        if pull.conflict:
            return "dirty"
        if pull.synced_trunk != self.repo.head(TRUNK):
            return "behind"
        return "clean" if pull.checks == "success" else "blocked"

    def changed_paths(self, number: int) -> tuple[str, ...]:
        self.path_calls.append(number)
        pull = self.pulls[number]
        if pull.paths_override is not None:
            return pull.paths_override
        base = self.repo.head(pull.base)
        return self.repo.paths("%s...%s" % (base, self.head_of(pull)))

    def sync_branch(self, number: int, *, expected_head: str, trunk_sha: str) -> SyncResult:
        pull = self.pulls[number]
        self.sync_calls.append((number, expected_head, trunk_sha))
        head = self.head_of(pull)
        if head != expected_head:
            return SyncResult("STALE", head)
        if pull.synced_trunk == trunk_sha:
            return SyncResult("UP_TO_DATE", head)
        # The fixture does not rewrite branches: record the sync the way an
        # up-to-date branch would report it, so admission can proceed.
        pull.synced_trunk = trunk_sha
        return SyncResult("UP_TO_DATE", head)

    def merge(self, number: int, *, expected_head: str) -> MergeResult:
        pull = self.pulls[number]
        head = self.head_of(pull)
        self.merge_calls.append((number, expected_head))
        if head != expected_head:
            return MergeResult(False, "HEAD_CHANGED")
        if self._state(pull) != "clean":
            return MergeResult(False, "NOT_CLEAN")
        pull.state = "MERGED"
        merge_commit = self.repo.merge(pull.head_ref)
        return MergeResult(True, "MERGED", merge_commit)


class ManualClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class Harness:
    def __init__(self, repo: FixtureRepo, client: FixtureClient, *,
                 probe: bool = True, dry_run: bool = False,
                 max_merges: int = 10, stack_probe=None) -> None:
        self.stream = io.StringIO()
        self.events = EventLog(stream=self.stream, wall_clock=lambda: FIXED_TS)
        self.clock = ManualClock()
        if stack_probe is not None:
            self.probe = stack_probe
        elif probe:
            self.probe = GitStackProbe(repo.root, TRUNK)
        else:
            self.probe = None
        self.train = MergeTrain(
            client, TRUNK,
            TrainLimits(max_concurrent=4, max_merges=max_merges, poll_interval_s=1.0),
            events=self.events, dry_run=dry_run,
            clock=self.clock, sleep=self.clock.sleep,
            stack_probe=self.probe,
        )
        self.client = client

    def run(self, *numbers: int):
        return self.train.run(list(numbers))

    def jsonl(self) -> list[dict]:
        return [json.loads(line) for line in self.stream.getvalue().splitlines()]

    def named(self, events: list[dict], name: str) -> list[dict]:
        return [event for event in events if event["event"] == name]


def refused(result, number: int) -> dict | None:
    for row in result.refused:
        if row["pr"] == number:
            return row
    return None


def merged_numbers(result) -> list[int]:
    return [row["pr"] for row in result.merged]


def _read_refs(root: Path) -> dict[str, str]:
    """Branch name -> sha for a repo on disk, loose refs over packed ones."""
    git_dir = root / ".git"
    refs: dict[str, str] = {}
    if not git_dir.is_dir():
        return refs
    packed = git_dir / "packed-refs"
    if packed.is_file():
        for line in packed.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line and line[0] not in "#^":
                sha, _, ref = line.partition(" ")
                if ref.startswith("refs/heads/"):
                    refs[ref[len("refs/heads/"):]] = sha.strip()
    heads = git_dir / "refs" / "heads"
    if heads.is_dir():
        for path in heads.rglob("*"):
            if path.is_file():
                content = path.read_text(encoding="utf-8", errors="ignore").strip()
                if content and not content.startswith("ref:"):
                    refs[path.relative_to(heads).as_posix()] = content.splitlines()[0].strip()
    return refs


_TEMPLATE_ROOT: Path | None = None


def _stack_template() -> Path:
    """The one StackFixture repo every test copies, built once per process."""
    global _TEMPLATE_ROOT
    if _TEMPLATE_ROOT is not None and (_TEMPLATE_ROOT / ".git").is_dir():
        return _TEMPLATE_ROOT
    root = Path(tempfile.mkdtemp(prefix="trainstack-template-"))
    StackFixture(root)
    _TEMPLATE_ROOT = root
    atexit.register(shutil.rmtree, root, True)
    return root


class StackFixture:
    """trunk -> parent -> child, plus branches that are genuinely independent."""

    def __init__(self, root: Path) -> None:
        refs = _read_refs(root)
        needed = (TRUNK, "feat/parent", "feat/child", "feat/independent")
        if all(name in refs for name in needed):
            # A copy of the shared template: the same refs the build
            # recorded, already checked out where a fresh build ends.
            # Adopt the copy instead of rebuilding it.
            self.repo = FixtureRepo(root, _head_ref="feat/independent")
            self.trunk = refs[TRUNK]
            self.parent = refs["feat/parent"]
            self.child = refs["feat/child"]
            self.independent = refs["feat/independent"]
            return
        self.repo = FixtureRepo(root)
        self.trunk = self.repo.head()
        self.repo.start_branch("feat/parent", self.trunk)
        self.repo.write("parent.txt", "parent\n")
        self.repo.write("shared.txt", "".join(
            ("line 01 parent\n" if n == 1 else "line %02d\n" % n) for n in range(1, 21)))
        self.parent = self.repo.commit("parent changes shared.txt and adds parent.txt")

        self.repo.start_branch("feat/child", self.parent)
        self.repo.write("child.txt", "child\n")
        self.child = self.repo.commit("child adds child.txt")

        self.repo.start_branch("feat/independent", self.trunk)
        self.repo.write("independent.txt", "independent\n")
        self.independent = self.repo.commit("independent adds its own file")

    def client(self) -> FixtureClient:
        client = FixtureClient(self.repo)
        client.add(PARENT, "feat/parent", TRUNK)
        client.add(CHILD, "feat/child", TRUNK)
        client.add(INDEPENDENT, "feat/independent", TRUNK)
        return client


class TempRepoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _stack_template()

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="trainstack-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        shutil.copytree(_stack_template(), self.tmp, dirs_exist_ok=True)


# ---------------------------------------------------------------------------
# The probe: ancestry and range diffs
# ---------------------------------------------------------------------------


class ProbeTests(TempRepoTest):
    def test_contains_is_commit_ancestry_not_head_equality(self):
        fixture = StackFixture(self.tmp)
        probe = GitStackProbe(fixture.repo.root, TRUNK)

        self.assertTrue(probe.contains(fixture.parent, fixture.child))
        self.assertFalse(probe.contains(fixture.child, fixture.parent))
        self.assertTrue(probe.contains(fixture.trunk, fixture.child))

    def test_range_paths_lists_the_parent_files_a_child_carries(self):
        fixture = StackFixture(self.tmp)
        probe = GitStackProbe(fixture.repo.root, TRUNK)

        self.assertEqual(
            set(probe.range_paths(fixture.trunk, fixture.child)),
            {"parent.txt", "shared.txt", "child.txt"},
        )

    def test_direct_diff_excludes_files_inherited_from_the_parent(self):
        fixture = StackFixture(self.tmp)
        probe = GitStackProbe(fixture.repo.root, TRUNK)

        self.assertEqual(probe.diff_paths(fixture.parent, fixture.child), ("child.txt",))

    def test_parent_range_diff_is_its_own_change_only(self):
        fixture = StackFixture(self.tmp)
        probe = GitStackProbe(fixture.repo.root, TRUNK)

        self.assertEqual(
            set(probe.range_paths(fixture.trunk, fixture.parent)),
            {"parent.txt", "shared.txt"},
        )

    def test_rename_is_reported_by_both_names(self):
        repo = FixtureRepo(self.tmp)
        trunk = repo.head()
        repo.start_branch("feat/rename", trunk)
        repo.git("mv", "base.txt", "renamed.txt")
        renamed = repo.commit("rename base.txt")
        probe = GitStackProbe(repo.root, TRUNK)

        # --no-renames means the old path is still visible: a rename in the
        # parent cannot hide the file from the carried-path comparison.
        self.assertEqual(set(probe.range_paths(trunk, renamed)), {"base.txt", "renamed.txt"})

    def test_unresolved_head_raises_instead_of_answering(self):
        repo = FixtureRepo(self.tmp)
        probe = GitStackProbe(repo.root, TRUNK)

        with self.assertRaises(StackProbeError) as caught:
            probe.contains("0" * 40, repo.head())
        self.assertIn("REF_UNRESOLVED", str(caught.exception))

    def test_remote_tracking_ref_is_a_fallback(self):
        repo = FixtureRepo(self.tmp)
        trunk = repo.head()
        repo.git("update-ref", "refs/remotes/origin/feat/pushed-only", trunk)
        probe = GitStackProbe(repo.root, TRUNK)

        self.assertEqual(probe.resolve("feat/pushed-only"), trunk)

    def test_shallow_clone_is_refused_not_treated_as_independent(self):
        repo = FixtureRepo(self.tmp / "source")
        clone = self.tmp / "shallow"
        subprocess.run(
            ["git", "clone", "-q", "--no-local", "--depth", "1",
             str(repo.root), str(clone)],
            capture_output=True, text=True, env=repo.env, check=True, timeout=180,
            stdin=subprocess.DEVNULL, creationflags=NO_CONSOLE_FLAGS,
        )
        probe = GitStackProbe(clone, TRUNK)

        with self.assertRaises(StackProbeError) as caught:
            probe.contains(repo.head(TRUNK), repo.head(TRUNK))
        self.assertIn("SHALLOW_REPOSITORY", str(caught.exception))

    def test_repeated_questions_touch_git_once(self):
        fixture = StackFixture(self.tmp)

        class CountingProbe(GitStackProbe):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.runs: list[tuple[str, ...]] = []

            def _run(self, args, **kwargs):
                self.runs.append(tuple(args))
                return super()._run(args, **kwargs)

        probe = CountingProbe(fixture.repo.root, TRUNK)
        first = probe.contains(fixture.parent, fixture.child)
        second = probe.contains(fixture.parent, fixture.child)

        self.assertTrue(first and second)
        self.assertEqual(sum(1 for run in probe.runs if run[0] == "rev-list"), 1)


class CarriedPathTests(unittest.TestCase):
    def test_a_path_both_branches_rewrite_is_not_carried(self):
        self.assertEqual(carried_paths(["shared.txt"], ["shared.txt"], ["shared.txt"]), [])

    def test_an_inherited_path_is_carried(self):
        self.assertEqual(
            carried_paths(["a.txt", "child.txt"], ["a.txt"], ["child.txt"]),
            ["a.txt"],
        )


# ---------------------------------------------------------------------------
# Admission: refuse the child, name the parent
# ---------------------------------------------------------------------------


class StackedAdmissionTests(TempRepoTest):
    def test_child_of_an_open_parent_is_refused(self):
        fixture = StackFixture(self.tmp)
        harness = Harness(fixture.repo, fixture.client())

        result = harness.run(PARENT, CHILD)

        row = refused(result, CHILD)
        self.assertIsNotNone(row)
        self.assertEqual(row["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertEqual(row["parent"], PARENT)
        self.assertEqual(row["basis"], "COMMIT_ANCESTRY")
        self.assertEqual(row["parent_head"], fixture.parent)
        self.assertNotIn(CHILD, merged_numbers(result))

    def test_refusal_names_the_missing_parent_in_stdout_and_event_log(self):
        fixture = StackFixture(self.tmp)
        harness = Harness(fixture.repo, fixture.client())

        result = harness.run(PARENT, CHILD)

        event = [e for e in harness.named(result.events, "pr_refused") if e["pr"] == CHILD][0]
        self.assertEqual(event["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertEqual(event["parent"], PARENT)
        self.assertIn("stacked on open #%d" % PARENT, format_report(result, TRUNK))
        written = [row for row in harness.jsonl() if row["event"] == "pr_refused"]
        self.assertEqual(written[-1]["parent"], PARENT)
        summary = harness.named(result.events, "run_summary")[-1]
        self.assertIn(
            {"pr": CHILD, "reason": "STACKED_ON_OPEN_PARENT", "parent": PARENT,
             "parent_head": fixture.parent, "basis": "COMMIT_ANCESTRY"},
            summary["refused"],
        )

    def test_refused_child_is_never_synced_or_merged(self):
        fixture = StackFixture(self.tmp)
        client = fixture.client()
        harness = Harness(fixture.repo, client)

        harness.run(PARENT, CHILD)

        self.assertNotIn(CHILD, [call[0] for call in client.sync_calls])
        self.assertNotIn(CHILD, [call[0] for call in client.merge_calls])

    def test_retargeted_child_is_refused_even_though_its_base_is_the_trunk(self):
        fixture = StackFixture(self.tmp)
        client = fixture.client()
        self.assertEqual(client.pulls[CHILD].base, TRUNK)
        harness = Harness(fixture.repo, client)

        result = harness.run(PARENT, CHILD)

        row = refused(result, CHILD)
        self.assertEqual(row["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertEqual(row["parent"], PARENT)
        self.assertNotIn("base", row)

    def test_retargeted_child_is_refused_by_carried_paths_when_the_parent_was_rebased(self):
        repo = FixtureRepo(self.tmp)
        trunk = repo.head()
        repo.start_branch("feat/parent-old", trunk)
        repo.write("parent.txt", "parent\n")
        repo.write("shared.txt", "".join(
            ("line 01 parent\n" if n == 1 else "line %02d\n" % n) for n in range(1, 21)))
        old_parent = repo.commit("parent change, original commits")

        repo.start_branch("feat/child", old_parent)
        repo.write("child.txt", "child\n")
        child = repo.commit("child adds child.txt")

        # The parent was rebased: same content, new commits. Ancestry no longer
        # connects it to the child, so only the carried-path rule can see it.
        repo.start_branch("feat/parent-new", trunk)
        repo.write("parent.txt", "parent\n")
        repo.write("shared.txt", "".join(
            ("line 01 parent\n" if n == 1 else "line %02d\n" % n) for n in range(1, 21)))
        new_parent = repo.commit("parent change, rebased after review")

        client = FixtureClient(repo)
        client.add(PARENT, "feat/parent-new", TRUNK)
        client.add(CHILD, "feat/child", TRUNK)
        harness = Harness(repo, client)

        result = harness.run(PARENT, CHILD)

        row = refused(result, CHILD)
        self.assertEqual(row["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertEqual(row["parent"], PARENT)
        self.assertEqual(row["basis"], "CARRIED_PATHS")
        self.assertIn("shared.txt", row["paths"])
        self.assertIn("parent.txt", row["paths"])
        self.assertIn(child, {repo.head("feat/child")})
        self.assertNotEqual(new_parent, old_parent)

    def test_same_child_is_admitted_once_its_parent_has_merged(self):
        fixture = StackFixture(self.tmp)
        client = fixture.client()
        first = Harness(fixture.repo, client)
        refused_run = first.run(PARENT, CHILD)

        self.assertEqual(refused(refused_run, CHILD)["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertEqual(client.pulls[PARENT].state, "MERGED")

        # The child's head did not move; what changed is that the trunk now
        # contains the parent. Its range diff no longer carries parent files.
        probe = GitStackProbe(fixture.repo.root, TRUNK)
        self.assertTrue(probe.contains(fixture.parent, fixture.repo.head()))
        self.assertNotIn("parent.txt", probe.range_paths(fixture.repo.head(), fixture.child))

        second = Harness(fixture.repo, client)
        admitted = second.run(PARENT, CHILD)

        self.assertIsNone(refused(admitted, CHILD))
        self.assertIn(CHILD, merged_numbers(admitted))

    def test_genuinely_independent_pr_is_admitted(self):
        fixture = StackFixture(self.tmp)
        harness = Harness(fixture.repo, fixture.client())

        result = harness.run(PARENT, INDEPENDENT)

        self.assertIsNone(refused(result, INDEPENDENT))
        self.assertIn(INDEPENDENT, merged_numbers(result))

    def test_two_independent_prs_editing_one_file_in_different_places_are_admitted(self):
        fixture = StackFixture(self.tmp)
        repo = fixture.repo
        trunk = fixture.trunk

        repo.start_branch("feat/top", trunk)
        repo.write("shared.txt", "".join(
            ("line 01 top\n" if n == 1 else "line %02d\n" % n) for n in range(1, 21)))
        top = repo.commit("top edits line one")

        repo.start_branch("feat/bottom", trunk)
        repo.write("shared.txt", "".join(
            ("line 20 bottom\n" if n == 20 else "line %02d\n" % n) for n in range(1, 21)))
        bottom = repo.commit("bottom edits line twenty")

        client = FixtureClient(repo)
        client.add(1301, "feat/top", TRUNK)
        client.add(1302, "feat/bottom", TRUNK)
        harness = Harness(repo, client)

        result = harness.run(1301, 1302)

        self.assertEqual(result.refused, [])
        self.assertEqual(sorted(merged_numbers(result)), [1301, 1302])
        self.assertNotEqual(top, bottom)

    def test_grandchild_names_the_nearest_open_parent_not_the_root(self):
        fixture = StackFixture(self.tmp)
        repo = fixture.repo
        repo.start_branch("feat/grandchild", fixture.child)
        repo.write("grandchild.txt", "grandchild\n")
        repo.commit("grandchild adds its file")

        client = fixture.client()
        client.add(GRANDCHILD, "feat/grandchild", TRUNK)
        harness = Harness(repo, client)

        result = harness.run(PARENT, CHILD, GRANDCHILD)

        row = refused(result, GRANDCHILD)
        self.assertEqual(row["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertEqual(row["parent"], CHILD)

    def test_identical_heads_in_two_queued_pulls_are_refused(self):
        fixture = StackFixture(self.tmp)
        client = fixture.client()
        client.add(1400, "feat/child", TRUNK)
        harness = Harness(fixture.repo, client)

        result = harness.run(CHILD, 1400)

        row = refused(result, 1400)
        self.assertEqual(row["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertEqual(row["parent"], CHILD)


# ---------------------------------------------------------------------------
# Fail closed, dry run, the old rule, and cost
# ---------------------------------------------------------------------------


class EvidenceUnavailableTests(TempRepoTest):
    def test_unfetched_peer_head_refuses_rather_than_guessing(self):
        fixture = StackFixture(self.tmp)
        client = fixture.client()
        # A head that is not in the object database and a branch that does not
        # exist: no local evidence, so no admission.
        missing = client.add(1500, "feat/never-fetched", TRUNK)
        missing.head_sha = "ab" * 20
        missing.paths_override = ("foreign.txt",)
        harness = Harness(fixture.repo, client)

        result = harness.run(INDEPENDENT, 1500)

        row = refused(result, INDEPENDENT)
        self.assertEqual(row["reason"], "STACK_EVIDENCE_UNAVAILABLE")
        self.assertIn("REF_UNRESOLVED", row["detail"])
        self.assertNotIn(INDEPENDENT, merged_numbers(result))

    def test_missing_probe_is_announced_in_run_start(self):
        fixture = StackFixture(self.tmp)
        harness = Harness(fixture.repo, fixture.client(), probe=False)

        result = harness.run(INDEPENDENT)

        start = harness.named(result.events, "run_start")[0]
        self.assertEqual(start["stack_guard"], "absent")

    def test_local_probe_is_announced_in_run_start(self):
        fixture = StackFixture(self.tmp)
        harness = Harness(fixture.repo, fixture.client())

        result = harness.run(INDEPENDENT)

        self.assertEqual(harness.named(result.events, "run_start")[0]["stack_guard"], "local")


class OldRuleControlTests(TempRepoTest):
    def test_the_base_string_alone_admits_the_stacked_child(self):
        """The control the hole depended on: base == trunk, so WRONG_BASE passes."""
        fixture = StackFixture(self.tmp)
        client = fixture.client()
        self.assertEqual(client.pulls[CHILD].base, TRUNK)
        harness = Harness(fixture.repo, client, probe=False)

        result = harness.run(PARENT, CHILD)

        self.assertIsNone(refused(result, CHILD))
        self.assertIn(CHILD, merged_numbers(result))

    def test_the_same_queue_refuses_the_child_with_the_guard(self):
        fixture = StackFixture(self.tmp)
        client = fixture.client()
        self.assertEqual(client.pulls[CHILD].base, TRUNK)
        harness = Harness(fixture.repo, client)

        result = harness.run(PARENT, CHILD)

        self.assertEqual(refused(result, CHILD)["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertNotIn(CHILD, merged_numbers(result))


class DryRunTests(TempRepoTest):
    def test_dry_run_refuses_the_stacked_child_and_writes_nothing(self):
        fixture = StackFixture(self.tmp)
        client = fixture.client()
        harness = Harness(fixture.repo, client, dry_run=True)

        result = harness.run(PARENT, CHILD)

        self.assertEqual(refused(result, CHILD)["reason"], "STACKED_ON_OPEN_PARENT")
        self.assertEqual(client.sync_calls, [])
        self.assertEqual(client.merge_calls, [])
        self.assertTrue(any(e["event"] == "pr_refused" for e in result.events))


class CostTests(TempRepoTest):
    def test_no_network_call_per_pair_and_no_probe_fetching(self):
        fixture = StackFixture(self.tmp)
        repo = fixture.repo
        for index, number in enumerate((1601, 1602, 1603, 1604), start=1):
            branch = "feat/independent-%d" % index
            repo.start_branch(branch, fixture.trunk)
            repo.write("independent-%d.txt" % index, "own file %d\n" % index)
            repo.commit("independent %d" % index)

        class CountingProbe(GitStackProbe):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.runs: list[tuple[str, ...]] = []

            def _run(self, args, **kwargs):
                self.runs.append(tuple(args))
                return super()._run(args, **kwargs)

        client = FixtureClient(repo)
        for index, number in enumerate((1601, 1602, 1603, 1604), start=1):
            client.add(number, "feat/independent-%d" % index, TRUNK)
        probe = CountingProbe(repo.root, TRUNK)
        harness = Harness(repo, client, stack_probe=probe)

        result = harness.run(1601, 1602, 1603, 1604)

        self.assertEqual(result.refused, [])
        # One diff per pull request, never one per pair.
        self.assertEqual(sorted(client.path_calls), [1601, 1602, 1603, 1604])
        # The probe reads local refs only: no fetch, no ls-remote, no push.
        self.assertFalse([
            run for run in probe.runs
            if run[0] in {"fetch", "ls-remote", "push", "remote"}
        ])
        # Ancestry comes from one history read per head, never one per pair.
        self.assertLessEqual(
            sum(1 for run in probe.runs if run[0] == "rev-list"), 6)


class TokenTests(unittest.TestCase):
    def test_both_new_decisions_are_named_refusal_reasons(self):
        self.assertIn("STACKED_ON_OPEN_PARENT", REFUSAL_REASONS)
        self.assertIn("STACK_EVIDENCE_UNAVAILABLE", REFUSAL_REASONS)

    def test_report_prints_the_parent_and_basis(self):
        result = type("Result", (), {
            "stop_reason": "CLEARED", "merged": [], "timed_out": [], "skipped": [],
            "elapsed_s": 1.0, "events": [],
            "refused": [{"pr": 1094, "reason": "STACKED_ON_OPEN_PARENT",
                         "parent": 1085, "basis": "COMMIT_ANCESTRY"}],
        })()

        self.assertIn("stacked on open #1085", format_report(result, TRUNK))


if __name__ == "__main__":
    unittest.main()
