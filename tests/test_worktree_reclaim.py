"""Contract tests for tools/qa/worktree_reclaim.py.

Every repository here is synthetic and lives under a temporary directory: no
real worktree of this checkout, no network, no build.  The tests pin the
decisions that would otherwise destroy somebody's work -- a locked tree, a
dirty tree, an unmerged tip, a local branch, a worktree nested inside another
-- and the one decision that reclaims space: a clean tree on a merged commit.

Run: python -m unittest tests.test_worktree_reclaim -v
"""

from __future__ import annotations

import atexit
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.qa import worktree_reclaim as wr
from tests.test_c100_subprocess_bounds import run_required

GIT_ID = ["-c", "user.name=reclaim", "-c", "user.email=reclaim@example.invalid"]


def path_key(path: str | Path) -> str:
    """The one spelling of a path this module compares on.

    ``git worktree list --porcelain`` prints ``C:/Users/...`` on Windows while
    ``str(Path(...))`` prints ``C:\\Users\\...``, and ``Decision.path`` keeps
    whichever spelling the registry gave it.  Both sides are folded here --
    ``os.path.normcase`` for case, forward slashes for the separator -- so a
    decision keyed by one spelling is found by the other.  This is written
    out rather than borrowed from ``worktree_reclaim.norm`` so the suite tests
    the tool's paths instead of agreeing with them by construction.
    """
    return os.path.normcase(os.path.abspath(str(path))).replace("\\", "/")


_TEMPLATE: Path | None = None


def _template() -> Path:
    """Build the fixture repository once per process; every test copies it.

    ``ApplyTest`` starts nine tests from the same pristine repository, and
    building it is about sixty ``git`` invocations.  The built bytes are the
    immutable fact those tests share; nothing that a test decides or mutates
    is cached here, and each test still owns a private copy it may destroy.
    """
    global _TEMPLATE
    if _TEMPLATE is None:
        directory = Path(tempfile.mkdtemp(prefix="reclaim-template-"))
        atexit.register(shutil.rmtree, directory, ignore_errors=True)
        Fixture(directory)
        _TEMPLATE = directory
    return _TEMPLATE


def _repoint(new_base: Path, old_base: Path) -> None:
    """Rewrite the absolute worktree links a copy inherited from ``old_base``.

    A worktree's location is recorded twice, in ``<tree>/.git`` and in
    ``<repo>/.git/worktrees/<id>/gitdir``, both absolute.  Without this the
    copy would still drive the template's worktrees: the first test that
    removed one would break every test after it.
    """
    pairs = ((str(old_base), str(new_base)),
             (old_base.as_posix(), new_base.as_posix()))
    pointers = [path for path in new_base.rglob(".git") if path.is_file()]
    pointers += sorted((new_base / "repo" / ".git" / "worktrees").glob("*/gitdir"))
    for pointer in pointers:
        text = pointer.read_text(encoding="utf-8")
        rewritten = text
        for old, new in pairs:
            rewritten = rewritten.replace(old, new)
        if rewritten != text:
            # Rewrite in place: a fresh O_TRUNC open of a copied link file is
            # refused on this host, while ``r+`` plus ``truncate`` is accepted
            # on every platform and keeps the file's identity.
            with pointer.open("r+", encoding="utf-8", newline="") as handle:
                handle.seek(0)
                handle.write(rewritten)
                handle.truncate()


class Fixture:
    """A repository with one of every worktree shape the tool must judge."""

    def __init__(self, base: Path, *, pristine: bool = False) -> None:
        self.base = base
        self.repo = base / "repo"
        self._declare_paths()
        if pristine:
            self._materialise()
            return
        self.repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "user.name", "reclaim")
        self.git("config", "user.email", "reclaim@example.invalid")
        self.write("src/app.txt", "one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("branch", "integration")
        self.git("checkout", "-q", "-b", "feat-merged")
        self.write("src/feature.txt", "merged\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "merged work")
        self.git("checkout", "-q", "integration")
        self.git("merge", "-q", "--ff-only", "feat-merged")
        self.git("checkout", "-q", "-b", "feat-unmerged", "main")
        self.write("src/headless.txt", "not merged\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "unmerged work")
        self.git("checkout", "-q", "main")

        self.add(self.detached, "integration", detach=True)
        self.add(self.branch, "integration", branch="merged-branch")
        self.add(self.unmerged, "feat-unmerged", branch="wip-branch")
        self.add(self.dirty, "integration", detach=True)
        self.write("src/app.txt", "edited by a human\n", root=self.dirty)
        self.add(self.untracked, "integration", detach=True)
        self.write("src/new_module.py", "print('live work')\n", root=self.untracked)
        self.add(self.buildonly, "integration", detach=True)
        self.write("build/obj.o", "binary\n", root=self.buildonly)
        self.add(self.busy, "integration", detach=True)
        self.write("build/.ninja_log", "build log\n", root=self.busy)
        self.add(self.crlf, "integration", detach=True)
        self.write("src/app.txt", "one\r\n", root=self.crlf)
        self.add(self.missing, "integration", detach=True)
        shutil.rmtree(self.missing)
        self.add(self.locked, "integration", detach=True)
        self.git("worktree", "lock", str(self.locked))
        self.add(self.outer, "integration", detach=True)
        self.add(self.inner, "integration", detach=True)
        self.write("src/inner.txt", "nested\n", root=self.inner)

    def _declare_paths(self) -> None:
        """Every path the fixture owns, in one place for build and copy."""
        self.detached = self.base / "wt-detached"
        self.branch = self.base / "wt-branch-merged"
        self.unmerged = self.base / "wt-unmerged"
        self.dirty = self.base / "wt-dirty"
        self.untracked = self.base / "wt-untracked"
        self.buildonly = self.base / "wt-buildonly"
        self.busy = self.base / "wt-busy"
        self.crlf = self.base / "wt-crlf"
        self.missing = self.base / "wt-missing"
        self.locked = self.base / "wt-locked"
        self.outer = self.base / "wt-outer"
        self.inner = self.base / "wt-outer" / "inner"

    def _materialise(self) -> None:
        """Copy the once-per-process template into ``self.base``, re-pointed.

        ``git worktree add`` records a worktree's absolute location twice --
        in ``<worktree>/.git`` and in ``<repo>/.git/worktrees/<id>/gitdir`` --
        so a plain copy would keep operating on the template.  A test that
        removes a worktree would then delete it out from under the next test,
        which is why ``_repoint`` is not optional.
        """
        source = _template()
        shutil.copytree(source, self.base, symlinks=True, dirs_exist_ok=True)
        _repoint(self.base, source)

    # -- helpers ---------------------------------------------------------
    def git(self, *args: str, cwd: Path | None = None):
        proc = run_required(["git", *GIT_ID, *args], 120,
                            label=f"git {args[0]}",
                            cwd=str(cwd or self.repo), text=True,
                            encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
        return proc.stdout

    def add(self, path: Path, start: str, *, branch: str | None = None,
            detach: bool = False) -> None:
        if branch:
            self.git("worktree", "add", "-q", "-b", branch, str(path), start)
        elif detach:
            self.git("worktree", "add", "-q", "--detach", str(path), start)
        else:
            self.git("worktree", "add", "-q", str(path), start)

    def write(self, relative: str, text: str, root: Path | None = None) -> Path:
        path = (root or self.repo) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def registered(self) -> set[str]:
        """The registry as ``git worktree list`` reports it, one key per path."""
        return {path_key(line[len("worktree "):])
                for line in self.git("worktree", "list", "--porcelain").splitlines()
                if line.startswith("worktree ")}

    def plan(self, *extra: str) -> dict[str, wr.Decision]:
        out = self.base / "plan.json"
        if out.exists():
            out.unlink()
        argv = ["--repo", str(self.repo), "--trunk", "integration",
                "--json", str(out), *extra]
        with mock.patch.object(wr, "probe_path_activity", return_value={}):
            wr.main(argv)
        payload = json.loads(out.read_text(encoding="utf-8"))
        return {path_key(d["path"]): wr.Decision(**d) for d in payload["decisions"]}


class BuildOutputTest(unittest.TestCase):
    def test_build_directories_are_build_output(self) -> None:
        for name in ("build", "build/", "build-startup/", "build.dir",
                     ".qt/", "CMakeFiles/", "cmake-build-debug/", "out/",
                     "build.ninja", "CMakeCache.txt"):
            self.assertTrue(wr.is_build_path(name), name)

    def test_source_directories_are_not_build_output(self) -> None:
        for name in ("src/", "tests/", "tools/", "docs/", "buildings/",
                     "output.txt", "prototype/classic/", ".github/"):
            self.assertFalse(wr.is_build_path(name), name)


class BuildActivityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="reclaim-busy-")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def touch(self, relative: str, age: float) -> None:
        path = Path(self.tmp) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
        stamp = os.stat(path).st_mtime + age
        os.utime(path, (stamp, stamp))

    def test_configured_build_written_just_now_is_busy(self) -> None:
        self.touch("build/.ninja_log", -30)
        self.assertTrue(wr.build_activity(self.tmp, 3600))

    def test_clock_skew_into_the_future_still_counts_as_busy(self) -> None:
        self.touch("build/.ninja_log", +120)
        self.assertTrue(wr.build_activity(self.tmp, 3600))

    def test_old_marker_is_not_busy(self) -> None:
        self.touch("build/.ninja_log", -7200)
        self.assertFalse(wr.build_activity(self.tmp, 3600))

    def test_unconfigured_build_directory_is_not_a_build(self) -> None:
        self.touch("build/obj.o", 0)
        self.assertFalse(wr.build_activity(self.tmp, 3600))


class PlanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="reclaim-plan-")
        cls.fx = Fixture(Path(cls.tmp))
        cls.decisions = cls.fx.plan()

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_primary_worktree_is_never_touched(self) -> None:
        d = self.decisions[path_key(self.fx.repo)]
        self.assertEqual((d.action, d.rule), (wr.KEEP, "primary"))

    def test_locked_is_kept_even_though_clean_and_merged(self) -> None:
        d = self.decisions[path_key(self.fx.locked)]
        self.assertEqual((d.action, d.rule), (wr.KEEP, "locked"))

    def test_clean_merged_detached_is_removable(self) -> None:
        d = self.decisions[path_key(self.fx.detached)]
        self.assertEqual((d.action, d.rule), (wr.REMOVE, "clean-merged"))
        self.assertFalse(d.force)

    def test_local_branch_is_skipped_by_default(self) -> None:
        d = self.decisions[path_key(self.fx.branch)]
        self.assertEqual((d.action, d.rule), (wr.SKIP, "local-branch"))

    def test_local_branch_is_removable_only_with_the_flag(self) -> None:
        allowed = self.fx.plan("--local-branches")
        d = allowed[path_key(self.fx.branch)]
        self.assertEqual((d.action, d.rule), (wr.REMOVE, "clean-merged"))

    def test_unmerged_tip_is_kept(self) -> None:
        d = self.decisions[path_key(self.fx.unmerged)]
        self.assertEqual((d.action, d.rule), (wr.KEEP, "unmerged"))

    def test_tracked_edit_is_kept(self) -> None:
        d = self.decisions[path_key(self.fx.dirty)]
        self.assertEqual((d.action, d.rule), (wr.KEEP, "dirty-tracked"))

    def test_untracked_source_is_kept(self) -> None:
        d = self.decisions[path_key(self.fx.untracked)]
        self.assertEqual((d.action, d.rule), (wr.KEEP, "dirty-untracked"))
        self.assertIn("src/new_module.py", d.detail)

    def test_build_only_dirt_is_removable_with_force(self) -> None:
        d = self.decisions[path_key(self.fx.buildonly)]
        self.assertEqual((d.action, d.rule), (wr.REMOVE, "clean-merged"))
        self.assertTrue(d.force)
        self.assertIn("build/", d.detail)

    def test_fresh_build_marker_is_kept(self) -> None:
        d = self.decisions[path_key(self.fx.busy)]
        self.assertEqual((d.action, d.rule), (wr.KEEP, "active-build"))

    def test_crlf_only_difference_is_not_uncommitted_work(self) -> None:
        d = self.decisions[path_key(self.fx.crlf)]
        self.assertEqual((d.action, d.rule), (wr.REMOVE, "clean-merged"))

    def test_missing_directory_is_pruned_not_removed(self) -> None:
        d = self.decisions[path_key(self.fx.missing)]
        self.assertEqual((d.action, d.rule), (wr.PRUNE, "missing-directory"))

    def test_nested_worktrees_are_both_kept(self) -> None:
        # Removing either side would delete a file the other registration owns.
        outer = self.decisions[path_key(self.fx.outer)]
        inner = self.decisions[path_key(self.fx.inner)]
        self.assertEqual((outer.action, outer.rule), (wr.KEEP, "nested-children"))
        self.assertEqual((inner.action, inner.rule), (wr.KEEP, "nested-in-parent"))

    def test_every_decision_prints_one_line(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), \
                mock.patch.object(wr, "probe_path_activity", return_value={}):
            wr.main(["--repo", str(self.fx.repo), "--trunk", "integration"])
        lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
        decisions = [ln for ln in lines if ln.split()[0] in
                     (wr.KEEP, wr.SKIP, wr.PRUNE, wr.REMOVE)]
        self.assertEqual(len(decisions), len(self.decisions))
        for line in decisions:
            self.assertRegex(line, r"^(KEEP|SKIP|PRUNE|REMOVE)\s{2,}\S+  rule=\S+")

    def test_summary_states_the_keeps_by_rule_and_what_is_reclaimable(self) -> None:
        # A dry run that names only what it would delete is silent about what
        # it would leave alone; the summary line must carry both.
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), \
                mock.patch.object(wr, "probe_path_activity", return_value={}):
            wr.main(["--repo", str(self.fx.repo), "--trunk", "integration"])
        summary = next(ln for ln in buf.getvalue().splitlines()
                       if ln.startswith("kept-dirty:"))
        counts: dict[str, int] = {}
        for d in self.decisions.values():
            counts[d.rule] = counts.get(d.rule, 0) + 1
        self.assertIn(f"kept-locked: {counts.get('locked', 0)}", summary)
        self.assertIn(f"kept-local-branch: {counts.get('local-branch', 0)}",
                      summary)
        dirty = counts.get("dirty-tracked", 0) + counts.get("dirty-untracked", 0)
        self.assertIn(f"kept-dirty: {dirty}", summary)
        reclaimable = sum(1 for d in self.decisions.values()
                          if d.action in (wr.REMOVE, wr.PRUNE))
        self.assertIn(f"reclaimable: {reclaimable} ", summary)

    def test_dry_run_changes_nothing(self) -> None:
        before = self.fx.git("worktree", "list", "--porcelain")
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(wr, "probe_path_activity", return_value={}):
            code = wr.main(["--repo", str(self.fx.repo), "--trunk", "integration"])
        self.assertEqual(code, 0)
        self.assertEqual(before, self.fx.git("worktree", "list", "--porcelain"))
        self.assertTrue(self.fx.detached.is_dir())


class ApplyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="reclaim-apply-")
        self.fx = Fixture(Path(self.tmp), pristine=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_tool(self, *extra: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(wr, "probe_path_activity", return_value={}):
            return wr.main(["--repo", str(self.fx.repo), "--trunk", "integration",
                            "--apply", *extra])

    def test_apply_removes_clean_merged_and_prunes_missing(self) -> None:
        before = len(wr.list_worktrees(str(self.fx.repo)))
        code = self.run_tool()
        self.assertEqual(code, 0)
        after = len(wr.list_worktrees(str(self.fx.repo)))
        # detached + build-only + CRLF-only removed, missing registration pruned
        self.assertEqual(before - after, 4)
        for path in (self.fx.detached, self.fx.buildonly, self.fx.crlf):
            self.assertFalse(path.exists(), path)
        self.assertFalse(self.fx.missing.exists())
        self.assertTrue(self.fx.dirty.is_dir())
        self.assertTrue(self.fx.untracked.is_dir())
        self.assertTrue(self.fx.locked.is_dir())
        self.assertTrue(self.fx.outer.is_dir() and self.fx.inner.is_dir())

    def test_removal_keeps_the_branch_ref(self) -> None:
        self.run_tool()
        self.assertIn("merged-branch", self.fx.git("branch", "--format=%(refname:short)"))
        # the pruned registration's branch is still a branch
        self.assertIn("feat-unmerged", self.fx.git("branch", "--format=%(refname:short)"))

    def test_build_only_worktree_is_removed_with_force(self) -> None:
        self.run_tool()
        self.assertFalse(self.fx.buildonly.exists())
        self.assertNotIn(path_key(self.fx.buildonly), self.fx.registered())

    def test_second_apply_is_a_no_op(self) -> None:
        self.run_tool()
        settled = self.fx.git("worktree", "list", "--porcelain")
        self.assertEqual(self.run_tool(), 0)
        self.assertEqual(settled, self.fx.git("worktree", "list", "--porcelain"))

    def test_locked_worktree_survives_a_dirty_tree(self) -> None:
        self.fx.write("src/app.txt", "uncommitted\n", root=self.fx.locked)
        self.run_tool("--local-branches")
        self.assertTrue(self.fx.locked.is_dir())
        self.assertIn(path_key(self.fx.locked), self.fx.registered())

    def test_local_branches_flag_removes_the_branch_worktree(self) -> None:
        self.assertIn(path_key(self.fx.branch), self.fx.registered())
        self.run_tool("--local-branches")
        self.assertFalse(self.fx.branch.exists())
        self.assertIn("merged-branch", self.fx.git("branch", "--format=%(refname:short)"))

    def test_guard_refuses_a_forced_removal_that_became_source_dirty(self) -> None:
        decisions = self.fx.plan()
        target = decisions[path_key(self.fx.buildonly)]
        self.assertTrue(target.force)
        self.fx.write("src/late.py", "arrived after the plan\n", root=self.fx.buildonly)
        refusal = wr.guard(str(self.fx.repo), target)
        self.assertIn("source", refusal)

    def test_guard_refuses_a_crlf_removal_that_became_a_real_edit(self) -> None:
        decisions = self.fx.plan()
        target = decisions[path_key(self.fx.crlf)]
        self.assertTrue(target.force)
        self.fx.write("src/app.txt", "one\ntwo, a real edit\n", root=self.fx.crlf)
        refusal = wr.guard(str(self.fx.repo), target)
        self.assertIn("tracked edits", refusal)

    def test_busy_process_naming_a_worktree_is_kept(self) -> None:
        trees = wr.list_worktrees(str(self.fx.repo))
        # The probe maps the path the registry printed, which on Windows is
        # `C:/...`; feed that spelling rather than `str(Path(...))`.
        detached = next(t for t in trees
                        if path_key(t.path) == path_key(self.fx.detached))
        busy = {detached.path: ["pid=4242 name=ninja.exe"]}
        for t in trees:
            t.exists = os.path.isdir(t.path)
        merged = wr.merged_commits(str(self.fx.repo), "integration")
        result = {path_key(d.path): d for d in wr.decide(trees, merged,
                                                        trunk="integration",
                                                        local_branches=False,
                                                        busy_processes=busy)}
        self.assertEqual(result[path_key(self.fx.detached)].rule, "busy-process")
        self.assertEqual(result[path_key(self.fx.buildonly)].rule, "clean-merged")


class PathSpellingTest(unittest.TestCase):
    """The registry and ``Path`` disagree on separators; the key must not."""

    def test_the_porcelain_and_native_spellings_are_one_key(self) -> None:
        # `git worktree list --porcelain` prints the first on Windows, the
        # second is what `str(Path(...))` renders there.  Both must index the
        # same decision, which is what a KeyError used to say they did not.
        porcelain = "C:/Users/x/wt-outer"
        native = "C:\\Users\\x\\wt-outer"
        self.assertEqual(path_key(porcelain), path_key(native))
        self.assertEqual(path_key(Path(porcelain)), path_key(porcelain))
        decisions = {path_key(porcelain): "removable"}
        self.assertEqual(decisions[path_key(native)], "removable")

    def test_folding_does_not_merge_a_path_with_its_children_or_neighbours(self) -> None:
        # The tool tests nesting with `startswith(norm(path) + "/")`; a fold
        # that merged a sibling or a child would hide work from the rules.
        self.assertNotEqual(path_key("C:/Users/x/wt-outer"),
                            path_key("C:/Users/x/wt-outer/inner"))
        self.assertNotEqual(path_key("C:/Users/x/wt-ou"),
                            path_key("C:/Users/x/wt-outer"))


if __name__ == "__main__":
    unittest.main()
