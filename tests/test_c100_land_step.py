"""C100: one merge-plan step, executed or refused — never half-executed.

Every test builds a real git repository under a temporary directory: a bare
origin, a trunk, a branch, and the five pin tables the planner reads.  No test
talks to GitHub and no test reaches the network; the merge button is a fixture
that records what it was asked to do.
"""
from __future__ import annotations

import atexit
import hashlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

from tools.qa import land_step, merge_plan

TRUNK = "integration/canopy-plasma6-20261127"
FEATURE = "feat/settings-panel-20261204"

PANEL_V1 = """import QtQuick 2.15
Item {
    property bool opened: false
    // The rendered half starts at the line below.
    visible: opened
    Rectangle {
        color: "#101010"
        Accessible.role: Accessible.Pane
    }
}
"""

OVERLAY_V1 = """import QtQuick 2.15
Item {
    property bool opened: false
    visible: opened
    Rectangle {
        color: "#101010"
    }
}
"""

STATUS_MODULE = '''"""fixture pin module: the projection is this module's own function."""
import hashlib

BASE_VISUAL_PROJECTION_SHA256 = {
    "Panel.qml":
        "{panel}",
    "Overlay.qml":
        "{overlay}",
}


def visual_projection(source: str) -> str:
    out = [line for line in source.replace("\\r\\n", "\\n").split("\\n")
           if "Accessible." not in line]
    return "\\n".join(out)
'''

RENDERED_MODULE = '''"""fixture pin module: the rendered half is this module's own function."""
import hashlib

RENDERED_VISUAL_SHA256 = {
    "Panel.qml":
        "{panel}",
}


def rendered_visual_half(source: str) -> str:
    lines = source.replace("\\r\\n", "\\n").split("\\n")
    for index, line in enumerate(lines):
        if line.strip() == "visible: opened":
            return "\\n".join(lines[index:])
    raise AssertionError("no rendered visual boundary")
'''

DISPLAY_MODULE = '''"""fixture pin module: whole-file sha256, the module's own hashlib."""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MERGED_SHA256 = {
    "src/display.py":
        "{digest}",
}
'''

QT_SOURCE_MODULE = '''"""fixture pin module: the blob id inside a test method."""
import hashlib


class ClassicQtSourceTests:
    def test_restored_geometry_leaves_approved_visual_blobs_unchanged(self):
        pinned = {
            "art/Icon.png": "{blob}",
        }
        for relative, expected in pinned.items():
            assert relative and expected
'''

GUARD_MODULE = '''"""fixture guard: sha256_file() is the derivation."""
import hashlib


def sha256_file(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


PROTECTED_FILES = {
    "art/owner.png": ("{digest}", {size}),
}
'''

MANIFEST = json.dumps({
    "schema_version": 1,
    "icons": [{"name": "Icon", "path": "icons/Icon.png", "sha256": "8" * 64}],
    "wallpaper": {"path": "wallpaper/Wave.png", "sha256": "9" * 64},
}, indent=2)

ICON_BYTES = b"\x89PNG\r\n\x1a\nicon"
OWNER_BYTES = b"owner-bytes"


def fill(template: str, **values) -> str:
    """Placeholder substitution: the fixtures contain literal braces."""
    for key, value in values.items():
        template = template.replace("{%s}" % key, str(value))
    return template


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def projection(text: str) -> str:
    return "\n".join(line for line in text.replace("\r\n", "\n").split("\n")
                     if "Accessible." not in line)


def rendered_half(text: str) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    for index, line in enumerate(lines):
        if line.strip() == "visible: opened":
            return "\n".join(lines[index:])
    raise AssertionError("no rendered visual boundary")


def pin_digests(panel: str, overlay: str) -> dict[str, str]:
    return {
        "panel_projection": sha256(projection(panel).encode("utf-8")),
        "overlay_projection": sha256(projection(overlay).encode("utf-8")),
        "panel_rendered": sha256(rendered_half(panel).encode("utf-8")),
    }


#: A local git call is a few objects on disk; 60 s is a hang ceiling.
GIT_TIMEOUT_SECONDS = 60


def git(root: Path, *arguments: str, check: bool = True) -> str:
    # The tree-wide contract (tests/test_c100_subprocess_bounds.py) forbids a
    # bare subprocess.run in a test module: an unbounded child can wedge the
    # runner. run_bounded never raises on a non-zero exit, which is what
    # `check=False` meant here, and it kills the tree on the bound.
    completed = run_bounded(["git", "-C", str(root), *arguments],
                            GIT_TIMEOUT_SECONDS, label="git " + " ".join(arguments))
    if check and completed.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(arguments),
                                                   completed.stderr))
    return completed.stdout.strip()


_TEMPLATE: Path | None = None


def _template() -> Path:
    """Build the repository once per process; tests copy it in a fraction of
    the time it takes to initialise, commit and push eight times over."""
    global _TEMPLATE
    if _TEMPLATE is None:
        directory = Path(tempfile.mkdtemp(prefix="landstep-template-"))
        atexit.register(shutil.rmtree, directory, ignore_errors=True)
        builder = Fixture.__new__(Fixture)
        builder.root = directory
        builder.origin = directory / "origin.git"
        builder.work = directory / "work"
        builder.feature_wt = directory / "feature"
        builder.digests = pin_digests(PANEL_V1, OVERLAY_V1)
        builder._build()
        _TEMPLATE = directory
    return _TEMPLATE


class Fixture:
    """A bare origin plus a working clone that holds the trunk."""

    def __init__(self, root: Path):
        self.root = root
        self.origin = root / "origin.git"
        self.work = root / "work"
        self.feature_wt = root / "feature"
        self.digests = pin_digests(PANEL_V1, OVERLAY_V1)
        shutil.copytree(_template(), root, dirs_exist_ok=True)
        git(self.work, "remote", "set-url", "origin", str(self.origin))
        self.base = git(self.work, "rev-parse", "HEAD")

    # -- construction --------------------------------------------------

    def _build(self) -> None:
        self.origin.mkdir(parents=True)
        git(self.origin, "init", "--bare", "-b", TRUNK)
        self.work.mkdir()
        git(self.work, "init", "-b", TRUNK)
        self._configure(self.work)
        self._write_tree(PANEL_V1, OVERLAY_V1, self.digests)
        git(self.work, "add", "-A")
        git(self.work, "commit", "-m", "trunk: the pinned tree")
        self._write_blob_pin()
        git(self.work, "add", "-A")
        git(self.work, "commit", "-m", "pins: blob ids for the committed art")
        git(self.work, "remote", "add", "origin", str(self.origin))
        git(self.work, "push", "-u", "origin", TRUNK)
        self.base = git(self.work, "rev-parse", "HEAD")

    def _configure(self, repo: Path) -> None:
        git(repo, "config", "user.name", "Land Step Fixture")
        git(repo, "config", "user.email", "landstep@example.invalid")
        git(repo, "config", "commit.gpgsign", "false")

    def _write_tree(self, panel: str, overlay: str,
                    digests: dict[str, str], protected: bytes = OWNER_BYTES,
                    display: bytes = b"SENTINEL = 1\n") -> None:
        files = {
            "prototype/classic/Panel.qml": panel,
            "prototype/classic/Overlay.qml": overlay,
            "src/display.py": display.decode("utf-8"),
            "tests/test_classic_status_a11y.py": fill(
                STATUS_MODULE, panel=digests["panel_projection"],
                overlay=digests["overlay_projection"]),
            "tests/test_nd041_native_settings_controls_wiring.py": fill(
                RENDERED_MODULE, panel=digests["panel_rendered"]),
            "tests/test_native_display_response.py": fill(
                DISPLAY_MODULE, digest=sha256(display)),
            "tests/test_classic_qt_source.py": fill(QT_SOURCE_MODULE, blob="0" * 40),
            "tools/protected_asset_guard.py": fill(
                GUARD_MODULE, digest=sha256(protected), size=len(protected)),
            merge_plan.MANIFEST_PATH: MANIFEST,
        }
        for relative, text in files.items():
            path = self.work / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        for relative, data in (("art/Icon.png", ICON_BYTES),
                               ("art/owner.png", protected)):
            path = self.work / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def _write_blob_pin(self) -> None:
        blob = git(self.work, "hash-object", "art/Icon.png")
        path = self.work / "tests/test_classic_qt_source.py"
        path.write_text(fill(QT_SOURCE_MODULE, blob=blob), encoding="utf-8")

    # -- branch work ---------------------------------------------------

    def branch(self, name: str = FEATURE) -> str:
        git(self.work, "checkout", "-b", name, self.base)
        return name

    def edit_panel(self, content: str, *, refresh: bool = False) -> None:
        (self.work / "prototype/classic/Panel.qml").write_text(content, encoding="utf-8")
        if refresh:
            digests = pin_digests(content, OVERLAY_V1)
            self._write_tree(content, OVERLAY_V1, digests)
            self._write_blob_pin()

    def commit(self, message: str = "feat(classic): move the panel") -> str:
        git(self.work, "add", "-A")
        git(self.work, "commit", "-m", message)
        return git(self.work, "rev-parse", "HEAD")

    def publish(self, name: str = FEATURE, push: bool = False) -> str:
        """The branch exists locally; a push is only needed when a test reads
        the remote ref, and a local push costs seconds on a slow disk."""
        if push:
            git(self.work, "push", "-u", "origin", name)
        return git(self.work, "rev-parse", name)

    def advance_trunk(self, overlay: str) -> str:
        """A second trunk commit that moves a different panel's pin."""
        git(self.work, "checkout", TRUNK)
        (self.work / "prototype/classic/Overlay.qml").write_text(overlay, encoding="utf-8")
        digests = pin_digests(PANEL_V1, overlay)
        self._write_tree(PANEL_V1, overlay, digests)
        self._write_blob_pin()
        self.commit("fix(classic): move the overlay")
        git(self.work, "push", "origin", TRUNK)
        return git(self.work, "rev-parse", "HEAD")

    def advance_trunk_panel(self, panel: str) -> str:
        """A second trunk commit that moves the *same* panel's pin."""
        git(self.work, "checkout", TRUNK)
        (self.work / "prototype/classic/Panel.qml").write_text(panel, encoding="utf-8")
        digests = pin_digests(panel, OVERLAY_V1)
        self._write_tree(panel, OVERLAY_V1, digests)
        self._write_blob_pin()
        self.commit("fix(classic): move the panel on the trunk")
        git(self.work, "push", "origin", TRUNK)
        return git(self.work, "rev-parse", "HEAD")

    def stray_commit(self) -> str:
        """A trunk commit this plan did not cause."""
        git(self.work, "checkout", TRUNK)
        (self.work / "docs").mkdir(exist_ok=True)
        (self.work / "docs/STRAY.md").write_text("someone else\n", encoding="utf-8")
        self.commit("docs: a commit the plan never ordered")
        git(self.work, "push", "origin", TRUNK)
        return git(self.work, "rev-parse", "HEAD")

    def merge_feature(self) -> str:
        """Land the branch on the trunk the way the merge button would."""
        git(self.work, "checkout", TRUNK)
        git(self.work, "merge", "--no-ff", "-m",
            "Merge pull request #1 from %s" % FEATURE, FEATURE)
        git(self.work, "push", "origin", TRUNK)
        return git(self.work, "rev-parse", "HEAD")

    def worktree_for(self, name: str = FEATURE) -> Path:
        if git(self.work, "rev-parse", "--abbrev-ref", "HEAD") == name:
            git(self.work, "checkout", TRUNK)
        git(self.work, "worktree", "add", str(self.feature_wt), name)
        return self.feature_wt

    # -- plans ---------------------------------------------------------

    def queue(self, *, files=("prototype/classic/Panel.qml",), head_oid="",
              merge_state="CLEAN",
              checks=(("foundation", "pass"),)) -> dict:
        return {
            "trunk": TRUNK,
            "pull_requests": [{
                "number": 1, "base": TRUNK, "head": FEATURE,
                "files": list(files), "merge_state": merge_state,
                "head_oid": head_oid,
                "checks": [{"name": name, "bucket": bucket}
                           for name, bucket in checks],
            }],
        }

    def plan_file(self, directory: Path, **kwargs) -> tuple[Path, merge_plan.Plan]:
        queue = directory / "queue.json"
        queue.write_text(json.dumps(self.queue(**kwargs)), encoding="utf-8")
        snapshot, plan = land_step.build_snapshot(self.work, TRUNK, [1], fixture=queue)
        path = directory / "plan.json"
        path.write_text(json.dumps(plan.to_json(), indent=2), encoding="utf-8")
        return path, plan

    def snapshot(self, plan: merge_plan.Plan) -> land_step.Snapshot:
        return land_step.Snapshot.from_plan(plan)


def pr(number: int = 1, base: str = TRUNK, head: str = FEATURE,
       head_oid: str = "", draft: bool = False) -> merge_plan.PullRequest:
    return merge_plan.PullRequest(number=number, base=base, head=head,
                                  head_oid=head_oid, draft=draft)


def snap(steps, pull=pr(), trunk_tip="", trunk=TRUNK, blocked=False) -> land_step.Snapshot:
    return land_step.Snapshot(trunk=trunk, trunk_tip=trunk_tip, steps=list(steps),
                              prs={pull.number: pull}, blocked=blocked,
                              reasons=["#1 blocked by a test"] if blocked else [])


def merge_step(index: int = 1, number: int = 1) -> merge_plan.Step:
    return merge_plan.Step(index=index, action=merge_plan.MERGE, pr=number)


def refresh_step(index: int = 1, pin: str = "BASE_VISUAL_PROJECTION_SHA256",
                 number: int = 1) -> merge_plan.Step:
    return merge_plan.Step(index=index, action=merge_plan.REFRESH, pr=number, pin=pin,
                           file=land_step.derivation_for(pin).module)


def sync_step(index: int = 1, number: int = 1) -> merge_plan.Step:
    return merge_plan.Step(index=index, action=merge_plan.SYNC, pr=number)


def checks(*rows) -> dict:
    return {"pull_requests": [{"number": 1, "head_oid": "a" * 40,
                               "merge_state": "CLEAN",
                               "checks": [{"name": name, "bucket": bucket}
                                          for name, bucket in rows]}]}


class FixtureCase(unittest.TestCase):
    """One temporary repository per test, copied from a cached template."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.fx = Fixture(self.dir)

    def landing(self, snapshot, github=None, worktree: Path | None = None,
                fixture: Path | None = None) -> land_step.Landing:
        git = land_step.Git(worktree or self.fx.work)
        return land_step.Landing(self.fx.work, snapshot, git,
                                 github or land_step.GitHubFixture(checks()),
                                 worktree=worktree, fixture=fixture)

    def cli(self, *arguments: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = land_step.main(list(arguments))
        return code, out.getvalue() + err.getvalue()


class ReadOnlyCase(FixtureCase):
    """A shared repository for tests that never write to it."""

    fixture: Fixture

    @classmethod
    def setUpClass(cls) -> None:
        cls._class_tmp = tempfile.TemporaryDirectory()
        cls.fixture = Fixture(Path(cls._class_tmp.name))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._class_tmp.cleanup()

    def setUp(self) -> None:
        self.fx = type(self).fixture
        self.dir = self.fx.root


class DerivationTests(FixtureCase):
    def test_every_planned_pin_kind_has_a_derivation(self):
        kinds = {spec.kind for spec in merge_plan.PIN_SPECS}
        self.assertEqual(kinds, set(land_step.BY_KIND))
        for spec in merge_plan.PIN_SPECS:
            self.assertIn(spec.key, land_step.derivations())

    def test_unknown_pin_refuses_instead_of_guessing(self):
        with self.assertRaises(land_step.Refusal) as raised:
            land_step.derivation_for("NOT_A_PIN")
        self.assertEqual(raised.exception.code, land_step.EXIT_REFRESH_REFUSED)
        self.assertIn("no derivation is registered", str(raised.exception))

    def test_projection_comes_from_the_modules_own_function(self):
        spec = land_step.derivation_for("BASE_VISUAL_PROJECTION_SHA256")
        computed, _ = land_step.derive_table(self.fx.work, spec,
                                             ["Panel.qml", "Overlay.qml"])
        module = land_step.import_pin_module(self.fx.work, spec.module)
        expected = hashlib.sha256(
            module.visual_projection(PANEL_V1).encode("utf-8")).hexdigest()
        self.assertEqual(computed["Panel.qml"], expected)
        self.assertEqual(computed["Panel.qml"], self.fx.digests["panel_projection"])

    def test_rendered_half_comes_from_the_modules_own_function(self):
        spec = land_step.derivation_for("RENDERED_VISUAL_SHA256")
        computed, _ = land_step.derive_table(self.fx.work, spec, ["Panel.qml"])
        self.assertEqual(computed["Panel.qml"], self.fx.digests["panel_rendered"])

    def test_protected_asset_returns_the_digest_and_the_byte_count(self):
        spec = land_step.derivation_for("PROTECTED_FILES")
        computed, sizes = land_step.derive_table(self.fx.work, spec, ["art/owner.png"])
        self.assertEqual(computed["art/owner.png"], sha256(OWNER_BYTES))
        self.assertEqual(sizes["art/owner.png"], len(OWNER_BYTES))

    def test_blob_pin_is_the_committed_blob_id(self):
        spec = land_step.derivation_for("pinned")
        computed, _ = land_step.derive_table(self.fx.work, spec, ["art/Icon.png"])
        self.assertEqual(computed["art/Icon.png"],
                         git(self.fx.work, "rev-parse", "HEAD:art/Icon.png"))

    def test_a_missing_projection_function_refuses(self):
        path = self.fx.work / "tests/test_nd041_native_settings_controls_wiring.py"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "def rendered_visual_half", "def renamed_visual_half"), encoding="utf-8")
        spec = land_step.derivation_for("RENDERED_VISUAL_SHA256")
        with self.assertRaises(land_step.Refusal) as raised:
            land_step.derive_table(self.fx.work, spec, ["Panel.qml"])
        self.assertIn("no derivation function", str(raised.exception))


class RewriteTests(FixtureCase):
    def test_rewrite_moves_only_the_named_digest(self):
        path = self.fx.work / "tests/test_classic_status_a11y.py"
        before = path.read_text(encoding="utf-8")
        after = land_step.render_pin_table(
            before, "BASE_VISUAL_PROJECTION_SHA256", "",
            {"Panel.qml": "f" * 64})
        table = land_step.table_literal(after, "BASE_VISUAL_PROJECTION_SHA256")
        self.assertEqual(table["Panel.qml"], "f" * 64)
        self.assertEqual(table["Overlay.qml"], self.fx.digests["overlay_projection"])
        self.assertIn('"""fixture pin module', after)
        self.assertIn("def visual_projection", after)

    def test_rewrite_keeps_comments_and_layout(self):
        path = self.fx.work / "tests/test_classic_status_a11y.py"
        before = path.read_text(encoding="utf-8")
        before = before.replace('    "Panel.qml":',
                                '    # a comment that must survive\n    "Panel.qml":')
        after = land_step.render_pin_table(
            before, "BASE_VISUAL_PROJECTION_SHA256", "", {"Panel.qml": "e" * 64})
        self.assertIn("# a comment that must survive", after)
        self.assertEqual(after.count("\n"), before.count("\n"))

    def test_rewrite_can_move_the_protected_byte_count(self):
        path = self.fx.work / "tools/protected_asset_guard.py"
        before = path.read_text(encoding="utf-8")
        after = land_step.render_pin_table(
            before, "PROTECTED_FILES", "", {"art/owner.png": "d" * 64},
            {"art/owner.png": 99})
        table = land_step.table_literal(after, "PROTECTED_FILES")
        self.assertEqual(table["art/owner.png"], ("d" * 64, 99))

    def test_rewrite_refuses_a_missing_entry(self):
        path = self.fx.work / "tests/test_classic_status_a11y.py"
        with self.assertRaises(land_step.Refusal):
            land_step.render_pin_table(path.read_text(encoding="utf-8"),
                                       "BASE_VISUAL_PROJECTION_SHA256", "",
                                       {"Nope.qml": "0" * 64})

    def test_rewrite_refuses_crlf(self):
        with self.assertRaises(land_step.Refusal):
            land_step.render_pin_table(
                'X = {\r\n    "a": "1",\r\n}\r\n', "X", "", {"a": "2"})

    def test_rewrite_fails_closed_when_the_table_is_absent(self):
        with self.assertRaises(land_step.Refusal):
            land_step.table_literal("Y = 1\n", "X")


class StalePlanTests(FixtureCase):
    def test_a_stale_trunk_refuses_before_any_step_condition(self):
        plan_file, plan = self.fx.plan_file(self.dir)
        self.fx.stray_commit()
        code, text = self.cli("1", "--step", "1", "--repo", str(self.fx.work),
                              "--plan", str(plan_file),
                              "--fixture", str(self.dir / "queue.json"))
        self.assertEqual(code, land_step.EXIT_STALE_PLAN)
        self.assertIn("STALE PLAN", text)
        self.assertIn(plan.trunk_tip[:8], text)

    def test_a_stale_plan_names_both_shas_and_reprints(self):
        plan_file, plan = self.fx.plan_file(self.dir)
        self.fx.stray_commit()
        landing = self.landing(land_step.Snapshot.load(plan_file),
                               fixture=self.dir / "queue.json")
        outcome = landing.execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_STALE_PLAN)
        self.assertIn(plan.trunk_tip[:8], outcome.message)
        self.assertIn("re-printed plan", outcome.message)
        self.assertIn("PLAN OK", outcome.message)

    def test_the_plans_own_merge_does_not_make_it_stale(self):
        self.fx.branch()
        self.fx.edit_panel(PANEL_V2)
        self.fx.commit("feat(classic): move the panel")
        self.fx.publish()
        plan_file, _ = self.fx.plan_file(self.dir, head_oid=self.fx.publish())
        snapshot = land_step.Snapshot.load(plan_file)
        self.fx.merge_feature()
        outcome = self.landing(snapshot).execute(1, 2)
        self.assertEqual(outcome.code, land_step.EXIT_OK, outcome.message)

    def test_a_foreign_merge_on_the_trunk_makes_it_stale(self):
        self.fx.branch()
        self.fx.edit_panel(PANEL_V2)
        self.fx.commit("feat(classic): move the panel")
        head = self.fx.publish()
        plan_file, _ = self.fx.plan_file(self.dir, head_oid=head)
        snapshot = land_step.Snapshot.load(plan_file)
        self.fx.stray_commit()
        outcome = self.landing(snapshot).execute(1, 2)
        self.assertEqual(outcome.code, land_step.EXIT_STALE_PLAN)
        self.assertIn("which this plan did not cause", outcome.message)

    def test_a_plan_without_a_trunk_sha_refuses(self):
        landing = self.landing(snap([merge_step()], trunk_tip=""),
                               fixture=self.dir / "queue.json")
        outcome = landing.execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_STALE_PLAN)
        self.assertIn("does not record the trunk SHA", outcome.message)

    def test_an_absent_trunk_refuses(self):
        landing = self.landing(snap([merge_step()], trunk_tip="a" * 40,
                                    trunk="integration/does-not-exist"))
        outcome = landing.execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_STALE_PLAN)
        self.assertIn("not present locally", outcome.message)


class StepSelectionTests(ReadOnlyCase):
    def test_a_step_belongs_to_its_pull_request(self):
        landing = self.landing(snap([merge_step(1, 1), merge_step(2, 2)],
                                    pull=pr(1)),
                               fixture=self.dir / "queue.json")
        outcome = landing.execute(1, 2)
        self.assertEqual(outcome.code, land_step.EXIT_USAGE)
        self.assertIn("step 2 is MERGE #2, not #1", outcome.message)

    def test_a_missing_step_refuses(self):
        landing = self.landing(snap([merge_step()]), fixture=self.dir / "queue.json")
        outcome = landing.execute(1, 4)
        self.assertEqual(outcome.code, land_step.EXIT_USAGE)
        self.assertIn("no step 4", outcome.message)

    def test_a_blocked_plan_executes_nothing(self):
        landing = self.landing(snap([merge_step()], blocked=True),
                               fixture=self.dir / "queue.json")
        outcome = landing.execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_PLAN_BLOCKED)
        self.assertIn("the plan is blocked", outcome.message)

    def test_apply_on_a_merge_needs_i_mean_it(self):
        github = land_step.GitHubFixture(checks(("foundation", "pass")))
        landing = self.landing(snap([merge_step()], trunk_tip=self.fx.base),
                               github=github)
        outcome = landing.execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_USAGE)
        self.assertIn("--i-mean-it", outcome.message)
        self.assertEqual(github.merged, [])


class MergeStepTests(ReadOnlyCase):
    def ready(self, **rows) -> land_step.GitHubFixture:
        return land_step.GitHubFixture(checks(("foundation", "pass"),
                                              ("classic-qt", "pass")))

    def test_a_dry_run_prints_the_command_and_merges_nothing(self):
        github = self.ready()
        pull = pr(head_oid="a" * 40)
        outcome = self.landing(snap([merge_step()], pull=pull, trunk_tip=self.fx.base),
                               github=github).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_OK, outcome.message)
        self.assertIn("gh pr merge 1 --merge --match-head-commit " + "a" * 40,
                      outcome.message)
        self.assertEqual(github.merged, [])

    def test_apply_merges_the_exact_head(self):
        github = self.ready()
        pull = pr(head_oid="a" * 40)
        outcome = self.landing(snap([merge_step()], pull=pull, trunk_tip=self.fx.base),
                               github=github).execute(1, 1, apply=True, i_mean_it=True)
        self.assertEqual(outcome.code, land_step.EXIT_OK, outcome.message)
        self.assertEqual(github.merged, [(1, "a" * 40)])

    def test_a_moved_head_refuses(self):
        github = self.ready()
        pull = pr(head_oid="b" * 40)
        outcome = self.landing(snap([merge_step()], pull=pull, trunk_tip=self.fx.base),
                               github=github).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_MERGE_REFUSED)
        self.assertIn("the head moved after planning", outcome.message)
        self.assertIn("bbbbbbbb", outcome.message)
        self.assertEqual(github.merged, [])

    def test_a_failing_required_check_refuses(self):
        github = land_step.GitHubFixture(checks(("foundation", "pass"),
                                                ("classic-qt", "fail")))
        outcome = self.landing(
            snap([merge_step()], pull=pr(head_oid="a" * 40), trunk_tip=self.fx.base),
            github=github).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_MERGE_REFUSED)
        self.assertIn("classic-qt is FAIL", outcome.message)
        self.assertIn("1 of 2 required checks are not success", outcome.message)

    def test_a_pending_check_is_not_success(self):
        github = land_step.GitHubFixture(checks(("foundation", "pending")))
        outcome = self.landing(
            snap([merge_step()], pull=pr(head_oid="a" * 40), trunk_tip=self.fx.base),
            github=github).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_MERGE_REFUSED)
        self.assertIn("foundation is PENDING", outcome.message)

    def test_no_required_checks_refuses(self):
        github = land_step.GitHubFixture(checks())
        outcome = self.landing(
            snap([merge_step()], pull=pr(head_oid="a" * 40), trunk_tip=self.fx.base),
            github=github).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_MERGE_REFUSED)
        self.assertIn("no required checks", outcome.message)

    def test_a_dirty_merge_state_refuses(self):
        data = checks(("foundation", "pass"))
        data["pull_requests"][0]["merge_state"] = "BLOCKED"
        github = land_step.GitHubFixture(data)
        outcome = self.landing(
            snap([merge_step()], pull=pr(head_oid="a" * 40), trunk_tip=self.fx.base),
            github=github).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_MERGE_REFUSED)
        self.assertIn("mergeStateStatus is BLOCKED, not CLEAN", outcome.message)

    def test_a_draft_refuses(self):
        github = self.ready()
        outcome = self.landing(
            snap([merge_step()], pull=pr(head_oid="a" * 40, draft=True),
                 trunk_tip=self.fx.base), github=github).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_MERGE_REFUSED)
        self.assertIn("is a draft", outcome.message)

    def test_a_refusal_never_reaches_the_merge_button(self):
        github = land_step.GitHubFixture(checks(("foundation", "fail")))
        self.landing(snap([merge_step()], pull=pr(head_oid="a" * 40),
                          trunk_tip=self.fx.base),
                     github=github).execute(1, 1, apply=True, i_mean_it=True)
        self.assertEqual(github.merged, [])


PANEL_V2 = PANEL_V1.replace("#101010", "#202020")
# The trunk moves the same file in a *different* region: Panel.qml merges, the
# one-line pin entry for it does not.
PANEL_TRUNK = PANEL_V1.replace(
    "    property bool opened: false",
    "    property bool opened: false\n    // trunk-only property; a different hunk")
OVERLAY_V2 = OVERLAY_V1.replace("#101010", "#303030")


class SyncStepTests(FixtureCase):
    def behind(self) -> tuple[land_step.Snapshot, str]:
        """A branch and a trunk that both moved the same panel, in a different
        hunk: the panel merges, its one-line pin entry conflicts."""
        self.fx.branch()
        self.fx.edit_panel(PANEL_V2, refresh=True)
        head = self.fx.commit("feat(classic): move the panel")
        self.fx.publish()
        trunk = self.fx.advance_trunk_panel(PANEL_TRUNK)
        return snap([sync_step(1), merge_step(2)], pull=pr(head_oid=head),
                    trunk_tip=trunk), head

    def test_a_sync_dry_run_lists_the_merge_and_the_resolution(self):
        snapshot, _ = self.behind()
        worktree = self.fx.worktree_for()
        outcome = self.landing(snapshot, worktree=worktree).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_OK, outcome.message)
        self.assertIn("merge --no-ff --no-commit " + TRUNK, outcome.message)
        self.assertIn("tests/test_classic_status_a11y.py", outcome.message)
        self.assertIn("take the trunk value of BASE_VISUAL_PROJECTION_SHA256",
                      outcome.message)

    def test_a_pin_table_conflict_is_resolved_to_the_trunk_digest(self):
        snapshot, _ = self.behind()
        worktree = self.fx.worktree_for()
        outcome = self.landing(snapshot, worktree=worktree).execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_OK, outcome.message)
        merged = land_step.table_literal(
            (worktree / "tests/test_classic_status_a11y.py").read_text("utf-8"),
            "BASE_VISUAL_PROJECTION_SHA256")
        trunk_table = land_step.table_literal(
            git(self.fx.work, "show", "%s:tests/test_classic_status_a11y.py" % TRUNK),
            "BASE_VISUAL_PROJECTION_SHA256")
        self.assertEqual(merged, trunk_table)
        self.assertNotIn(self.fx.digests["panel_projection"], merged.values())
        # The branch's own content survived; only the pin rows were taken.
        both = (worktree / "prototype/classic/Panel.qml").read_text("utf-8")
        self.assertIn("#202020", both)
        self.assertIn("trunk-only property", both)

    def test_the_sync_commit_is_a_merge_of_the_trunk(self):
        snapshot, head = self.behind()
        worktree = self.fx.worktree_for()
        self.landing(snapshot, worktree=worktree).execute(1, 1, apply=True)
        parents = git(worktree, "rev-list", "--parents", "-n", "1", "HEAD").split()
        self.assertEqual(len(parents), 3)
        self.assertEqual(parents[1], head)
        self.assertEqual(parents[2], git(self.fx.work, "rev-parse", TRUNK))

    def test_a_content_conflict_refuses_and_aborts(self):
        self.fx.branch()
        self.fx.edit_panel(PANEL_V2, refresh=True)
        head = self.fx.commit("feat(classic): move the panel")
        self.fx.publish()
        trunk = self.fx.advance_trunk_panel(PANEL_V1.replace("#101010", "#404040"))
        worktree = self.fx.worktree_for()
        outcome = self.landing(
            snap([sync_step(1), merge_step(2)], pull=pr(head_oid=head),
                 trunk_tip=trunk), worktree=worktree).execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_SYNC_REFUSED)
        self.assertIn("prototype/classic/Panel.qml", outcome.message)
        self.assertIn("not a pin table", outcome.message)
        self.assertNotIn("<<<<<<<", (worktree / "prototype/classic/Panel.qml").read_text("utf-8"))
        self.assertEqual(git(worktree, "rev-parse", "HEAD"), head)

    def test_the_wrong_worktree_refuses(self):
        snapshot, _ = self.behind()
        outcome = self.landing(snapshot, worktree=self.fx.work).execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_SYNC_REFUSED)
        self.assertIn("must be synced in a worktree with", outcome.message)

    def test_a_dirty_worktree_refuses(self):
        snapshot, _ = self.behind()
        worktree = self.fx.worktree_for()
        (worktree / "prototype/classic/Panel.qml").write_text("half a merge\n",
                                                              encoding="utf-8")
        outcome = self.landing(snapshot, worktree=worktree).execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_SYNC_REFUSED)
        self.assertIn("uncommitted path", outcome.message)


class RefreshStepTests(FixtureCase):
    def merged(self) -> tuple[land_step.Snapshot, str]:
        """The branch is merged; the pin still records the pre-merge bytes."""
        self.fx.branch()
        self.fx.edit_panel(PANEL_V2)
        head = self.fx.commit("feat(classic): move the panel")
        self.fx.publish()
        tip = self.fx.merge_feature()
        pull = pr(head_oid=head)
        return snap([refresh_step(1, "BASE_VISUAL_PROJECTION_SHA256"),
                     refresh_step(2, "RENDERED_VISUAL_SHA256")],
                    pull=pull, trunk_tip=tip), tip

    def test_a_refresh_dry_run_prints_the_delta_and_writes_nothing(self):
        snapshot, _ = self.merged()
        before = (self.fx.work / "tests/test_classic_status_a11y.py").read_text("utf-8")
        outcome = self.landing(snapshot).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_OK, outcome.message)
        new = pin_digests(PANEL_V2, OVERLAY_V1)["panel_projection"]
        self.assertIn(new, outcome.message)
        self.assertIn(self.fx.digests["panel_projection"], outcome.message)
        self.assertEqual(
            (self.fx.work / "tests/test_classic_status_a11y.py").read_text("utf-8"),
            before)
        self.assertEqual(git(self.fx.work, "status", "--porcelain"), "")

    def test_a_refresh_commits_only_the_pin_file(self):
        snapshot, tip = self.merged()
        outcome = self.landing(snapshot).execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_OK, outcome.message)
        touched = git(self.fx.work, "show", "--name-only", "--format=", "HEAD").split()
        self.assertEqual(touched, ["tests/test_classic_status_a11y.py"])
        self.assertEqual(git(self.fx.work, "rev-parse", "HEAD~1"), tip)
        self.assertIn("chore(pins): refresh BASE_VISUAL_PROJECTION_SHA256",
                      git(self.fx.work, "log", "-1", "--format=%s"))

    def test_the_refreshed_pin_matches_the_merged_bytes(self):
        snapshot, _ = self.merged()
        self.landing(snapshot).execute(1, 1, apply=True)
        table = land_step.table_literal(
            (self.fx.work / "tests/test_classic_status_a11y.py").read_text("utf-8"),
            "BASE_VISUAL_PROJECTION_SHA256")
        expected = pin_digests(PANEL_V2, OVERLAY_V1)
        self.assertEqual(table["Panel.qml"], expected["panel_projection"])
        self.assertEqual(table["Overlay.qml"], expected["overlay_projection"])

    def test_a_no_op_refresh_refuses(self):
        self.fx.branch()
        self.fx.edit_panel(PANEL_V2, refresh=True)
        head = self.fx.commit("feat(classic): move the panel")
        self.fx.publish()
        tip = self.fx.merge_feature()
        pull = pr(head_oid=head)
        outcome = self.landing(
            snap([merge_step(1), refresh_step(2, "BASE_VISUAL_PROJECTION_SHA256")],
                 pull=pull, trunk_tip=tip)).execute(1, 2)
        self.assertEqual(outcome.code, land_step.EXIT_REFRESH_REFUSED)
        self.assertIn("would change nothing", outcome.message)
        self.assertIn("all 2 recorded value(s) already match", outcome.message)

    def test_a_refresh_on_a_branch_tree_refuses(self):
        self.fx.branch()
        self.fx.edit_panel(PANEL_V2)
        self.fx.commit("feat(classic): move the panel")
        worktree = self.fx.worktree_for()
        outcome = self.landing(
            snap([refresh_step(1)], trunk_tip=self.fx.base),
            worktree=worktree).execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_REFRESH_REFUSED)
        self.assertIn("but the merged trunk is", outcome.message)

    def test_a_refresh_from_a_stale_tree_refuses(self):
        snapshot, _ = self.merged()
        self.fx.stray_commit()
        outcome = self.landing(snapshot).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_STALE_PLAN)
        self.assertIn("which this plan did not cause", outcome.message)

    def test_a_refresh_with_a_dirty_tree_refuses(self):
        snapshot, _ = self.merged()
        (self.fx.work / "src/display.py").write_text("SENTINEL = 2\n", encoding="utf-8")
        outcome = self.landing(snapshot).execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_REFRESH_REFUSED)
        self.assertIn("the pin covers committed bytes", outcome.message)

    def test_an_owner_approved_pin_is_not_refreshed_by_default(self):
        _snapshot, tip = self.merged()
        outcome = self.landing(
            snap([refresh_step(1, "PROTECTED_FILES")], trunk_tip=tip)).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_REFRESH_REFUSED)
        self.assertIn("owner-approved bytes", outcome.message)
        self.assertIn("--owner-approved", outcome.message)

    def test_an_owner_approved_pin_moves_with_the_recorded_decision(self):
        (self.fx.work / "art/owner.png").write_bytes(b"owner-bytes-v2")
        self.fx.commit("art: owner-approved replacement")
        git(self.fx.work, "push", "origin", TRUNK)
        tip = git(self.fx.work, "rev-parse", "HEAD")
        landing = land_step.Landing(
            self.fx.work, snap([refresh_step(1, "PROTECTED_FILES")], trunk_tip=tip),
            land_step.Git(self.fx.work), land_step.GitHubFixture(checks()),
            owner_approved="the owner approved the v2 mark in #1")
        outcome = landing.execute(1, 1, apply=True)
        self.assertEqual(outcome.code, land_step.EXIT_OK, outcome.message)
        self.assertIn("owner decision: the owner approved the v2 mark in #1",
                      git(self.fx.work, "log", "-1", "--format=%b"))
        table = land_step.table_literal(
            (self.fx.work / "tools/protected_asset_guard.py").read_text("utf-8"),
            "PROTECTED_FILES")
        self.assertEqual(table["art/owner.png"][0], sha256(b"owner-bytes-v2"))

    def test_a_refresh_without_a_derivation_refuses(self):
        _snapshot, tip = self.merged()
        step = merge_plan.Step(index=1, action=merge_plan.REFRESH, pr=1,
                               pin="MADE_UP_SHA256", file="tests/whatever.py")
        outcome = self.landing(snap([step], trunk_tip=tip)).execute(1, 1)
        self.assertEqual(outcome.code, land_step.EXIT_REFRESH_REFUSED)
        self.assertIn("no derivation is registered", outcome.message)


class CommandLineTests(FixtureCase):
    def test_dry_run_exit_zero_and_no_write(self):
        plan_file, _ = self.fx.plan_file(self.dir, head_oid="a" * 40)
        before = git(self.fx.work, "rev-parse", "HEAD")
        code, text = self.cli("1", "--step", "1", "--repo", str(self.fx.work),
                              "--plan", str(plan_file),
                              "--fixture", str(self.dir / "queue.json"))
        self.assertEqual(code, land_step.EXIT_OK, text)
        self.assertIn("would run:", text)
        self.assertIn("match-head-commit", text)
        self.assertEqual(git(self.fx.work, "rev-parse", "HEAD"), before)

    def test_stale_plan_exits_three(self):
        plan_file, _ = self.fx.plan_file(self.dir, head_oid="a" * 40)
        self.fx.stray_commit()
        code, text = self.cli("1", "--step", "1", "--repo", str(self.fx.work),
                              "--plan", str(plan_file),
                              "--fixture", str(self.dir / "queue.json"))
        self.assertEqual(code, land_step.EXIT_STALE_PLAN, text)
        self.assertIn("STALE PLAN", text)

    def test_a_malformed_plan_is_a_usage_error(self):
        path = self.dir / "broken.json"
        path.write_text('{"steps": [{"step": 2, "action": "MERGE", "pr": 1}]}',
                        encoding="utf-8")
        code, text = self.cli("1", "--step", "2", "--repo", str(self.fx.work),
                              "--plan", str(path))
        self.assertEqual(code, land_step.EXIT_USAGE)
        self.assertIn("not 1..1 in order", text)

    def test_an_unreadable_plan_is_a_usage_error(self):
        code, text = self.cli("1", "--step", "1", "--repo", str(self.fx.work),
                              "--plan", str(self.dir / "absent.json"))
        self.assertEqual(code, land_step.EXIT_USAGE)
        self.assertIn("cannot read plan", text)

    def test_json_outcome_is_machine_readable(self):
        plan_file, _ = self.fx.plan_file(self.dir, head_oid="a" * 40)
        code, text = self.cli("1", "--step", "1", "--repo", str(self.fx.work),
                              "--plan", str(plan_file),
                              "--fixture", str(self.dir / "queue.json"), "--json")
        self.assertEqual(code, land_step.EXIT_OK, text)
        payload = json.loads(text)
        self.assertEqual(payload["code"], 0)
        self.assertEqual(payload["step"], 1)
        self.assertFalse(payload["applied"])


if __name__ == "__main__":
    unittest.main()
