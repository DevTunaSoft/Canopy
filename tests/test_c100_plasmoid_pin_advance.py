"""Pin-advance and manifest-proof tests for the native Plasma package builder.

SYNTHETIC: temporary git repositories, temporary staged packages and on-disk
byte checks only. No compiler, Qt, plasma, VM, install, release or visual
claim is made here.

These tests exist because the shipped applet's binary was still built from the
2026-11-18 pin while the trunk had moved on: the manifest was green and the
package was stale. They pin the advancement contract - one named commit
constant, a proven checkout, a complete manifest and a verify mode that fails
closed - so the next advance is one edit, not an archaeology exercise.

A refusal that differs from its sibling only in what it damages is a row of a
table, not a sibling method.  Every row calls ``setUp()`` before it runs, so a
row never inherits the package, repository or manifest an earlier row damaged.
"""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

#: Every child here is a local, single-shot git command on a temporary
#: repository (init, rev-parse, cat-file, one-commit fetch), measured well
#: under a second on a loaded host.  30 s is a hang ceiling, not a budget:
#: the child is killed with its tree instead of holding the suite.
GIT_TIMEOUT_SECONDS = 30

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools" / "native"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import baseline_common as bc  # noqa: E402
import build_baseline as bb  # noqa: E402

PINNED_COMMIT = "8eb66b2ed2b957116f243ed044b006905658a1c1"
PREVIOUS_COMMIT = "ec910d7a7275296ecbc8b5e5c459d356205165d1"
TREE = "3c6110a77e9e34be367a4d11b29c3d6a13138bab"
STUB_BINARY = b"stub-binary-not-executed"
TOOL_VERSIONS = {
    "builder": bb.BUILDER_ID,
    "python": "3.14.9",
    "cmake": "cmake version 4.2.3",
    "ninja": "1.13.2",
    "git": "git version 2.47.0",
    "host_platform": "synthetic-test-host",
}


def _git(root: Path, *args: str) -> str:
    result = run_required(["git", "-C", str(root), *args], GIT_TIMEOUT_SECONDS,
                          label="git %s" % " ".join(args))
    if result.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), result.stderr))
    return result.stdout.strip()


def _init_repo(root: Path) -> str:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "user.name", "Canopy Test")
    (root / "app.txt").write_text("one\n", encoding="utf-8")
    (root / "prototype/classic").mkdir(parents=True)
    (root / "prototype/classic/CMakeLists.txt").write_text("project(canopy)\n",
                                                           encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "first")
    return _git(root, "rev-parse", "HEAD")


def _write_sidecar(root: Path, *, commit: str | None = None,
                   tree: str | None = None) -> dict:
    commit = commit or _git(root, "rev-parse", "HEAD")
    tree = tree or _git(root, "rev-parse", "HEAD^{tree}")
    return bb.write_source_id(root, commit, tree, root / "SOURCE_ID.json")


def _drift_sidecar(root: Path) -> None:
    """Rewrite the sidecar so git stays clean but its content no longer matches."""
    sidecar = json.loads((root / "SOURCE_ID.json").read_text(encoding="utf-8"))
    sidecar["files"]["app.txt"] = "0" * 64
    (root / "SOURCE_ID.json").write_text(
        json.dumps(sidecar, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _artifact(tmp: Path) -> tuple[dict, Path]:
    """Stage and package a synthetic tree with the real approved assets."""
    source = tmp / "source"
    shutil.copytree(ROOT / "prototype/classic/assets/approved",
                    source / "prototype/classic/assets/approved")
    shutil.copytree(ROOT / "prototype/classic/assets/brand",
                    source / "prototype/classic/assets/brand")
    (source / "SOURCE_ID.json").write_text(
        json.dumps({"schema": bb.SOURCE_ID_SCHEMA, "commit": PINNED_COMMIT,
                    "tree": TREE, "files": {"x": "y"}, "file_count": 1},
                   sort_keys=True) + "\n",
        encoding="utf-8")
    assets, gates = bb._verify_assets(source)
    assets = dict(assets, _gates=gates, tree_sha=TREE, commit=PINNED_COMMIT)
    binary = tmp / "canopy-classic-spike"
    binary.write_bytes(STUB_BINARY)
    checkout = {
        "commit": PINNED_COMMIT, "tree": TREE, "file_count": 760,
        "proof": "git_head_tree_and_clean_status", "clean": True,
        "shallow": False, "gates": list(gates),
    }
    out = tmp / "out"
    with redirect_stdout(io.StringIO()):
        result = bb.package_artifact(
            source=source, tools=TOOLS, out=out, binary=binary,
            binary_sha=bc.sha256_bytes(STUB_BINARY), binary_origin="prebuilt",
            assets=assets, checkout=checkout, tool_versions=dict(TOOL_VERSIONS),
            logs=[], commands={"build": "x", "compile": "x", "install": "x",
                               "verify": "x", "uninstall": "x"})
    return result, out


def _mutate_manifest(out: Path, mutate) -> dict:
    path = out / "MANIFEST.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    mutate(manifest)
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    return manifest


def _grow_archive(out: Path) -> None:
    """Append bytes to the package archive, so its recorded digest no longer holds."""
    archive = next((Path(out) / "dist").glob("*.tar.gz"))
    archive.write_bytes(archive.read_bytes() + b"tamper")


class RefusalAssertions(unittest.TestCase):
    """Ask a builder entry point to refuse, and read the reason it gave."""

    def refusal(self, call, *arguments, **keywords) -> str:
        with self.assertRaises(bb.BuildError) as caught:
            call(*arguments, **keywords)
        return str(caught.exception)


class ArtifactFixture(RefusalAssertions):
    """One packaged artifact and one temp directory per test, rebuilt per row."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.result, self.out = _artifact(Path(self.tmp.name))


class PinTests(unittest.TestCase):
    """One named pin constant, with a date, a reason, and a commit that exists."""

    def test_the_pin_names_the_trunk_commit_and_states_why(self):
        pin = bb.DEFAULT_SOURCE_PIN
        self.assertEqual(bb.DEFAULT_SOURCE_COMMIT, pin.commit)
        self.assertEqual(pin.commit, PINNED_COMMIT)
        self.assertTrue(bc.is_hex40(pin.commit))
        self.assertEqual(pin.chosen_utc, "2026-12-03")
        self.assertGreater(len(pin.reason), 40)
        for fragment in ("ec910d7a", "2026-12-03", "trunk"):
            self.assertIn(fragment, pin.reason.lower())
        parser = bb._build_parser()
        self.assertEqual(parser.get_default("source_sha"), pin.commit)
        source = (TOOLS / "build_baseline.py").read_text(encoding="utf-8")
        # The pin literal appears in exactly one place (the constant).
        self.assertEqual(source.count(PINNED_COMMIT), 1)

    def test_pin_commit_is_a_real_commit_in_this_repository(self):
        shallow = run_required(
            ["git", "-C", str(ROOT), "rev-parse", "--is-shallow-repository"],
            GIT_TIMEOUT_SECONDS, label="git rev-parse --is-shallow-repository")
        if shallow.returncode != 0 or shallow.stdout.strip() == "true":
            self.skipTest("git history is unavailable or shallow: %r"
                          % (shallow.stderr or shallow.stdout))
        present = run_required(
            ["git", "-C", str(ROOT), "cat-file", "-e", "%s^{commit}" % PINNED_COMMIT],
            GIT_TIMEOUT_SECONDS, label="git cat-file -e %s" % PINNED_COMMIT)
        self.assertEqual(present.returncode, 0,
                         "default pin %s is not a commit in this repository"
                         % PINNED_COMMIT)


class CheckoutProofTests(RefusalAssertions):
    """A checkout is proven by its commit, tree and clean status, or refused."""

    #: (label, damage to a pristine repository or ``None``, message fragment,
    #: commit to request when it is not the one the sidecar names)
    REFUSALS = (
        ("dirty worktree",
         lambda repo: (repo / "app.txt").write_text("changed\n", encoding="utf-8"),
         "dirty", None),
        ("untracked file",
         lambda repo: (repo / "leftover.o").write_bytes(b"object"), "dirty", None),
        ("sidecar names another commit", None, "!=", PREVIOUS_COMMIT),
        ("sidecar content drift", _drift_sidecar, "content drift", None),
    )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.commit = _init_repo(self.repo)
        _write_sidecar(self.repo)

    def test_clean_checkout_at_the_requested_commit_passes(self):
        proof = bb.verify_checkout(self.repo, self.commit)
        self.assertEqual((proof["commit"], proof["clean"], proof["shallow"],
                          proof["proof"]),
                         (self.commit, True, False,
                          "git_head_tree_and_clean_status"))

    def test_a_checkout_that_does_not_prove_the_commit_is_refused(self):
        for label, damage, fragment, requested in self.REFUSALS:
            with self.subTest(label):
                self.setUp()  # each row needs a pristine repository of its own
                if damage is not None:
                    damage(self.repo)
                self.assertIn(fragment, self.refusal(
                    bb.verify_checkout, self.repo, requested or self.commit))

    def test_binary_from_the_wrong_commit_is_refused_before_staging(self):
        first, first_tree = self.commit, _git(self.repo, "rev-parse", "HEAD^{tree}")
        (self.repo / "app.txt").write_text("two\n", encoding="utf-8")
        _git(self.repo, "commit", "-qam", "second")
        # Sidecar claims the first commit, checkout is now the second.
        _write_sidecar(self.repo, commit=first, tree=first_tree)
        out, stderr = Path(self.tmp.name) / "out", io.StringIO()
        with redirect_stderr(stderr):
            code = bb.main(["--source", str(self.repo), "--out", str(out),
                            "--source-sha", first])
        self.assertEqual((code, (out / "stage").exists(),
                          "not the requested commit" in stderr.getvalue()),
                         (1, False, True), stderr.getvalue())

    def test_shallow_checkout_is_refused(self):
        origin, clone = Path(self.tmp.name) / "origin", Path(self.tmp.name) / "clone"
        commit = _init_repo(origin)
        clone.mkdir()
        for argv, label in (
            (["git", "init", "-q", str(clone)], "git init"),
            (["git", "-C", str(clone), "remote", "add", "origin", str(origin)],
             "git remote add"),
            (["git", "-C", str(clone), "fetch", "-q", "--depth", "1",
              "origin", commit], "git fetch --depth 1"),
            (["git", "-C", str(clone), "checkout", "-q", "FETCH_HEAD"],
             "git checkout FETCH_HEAD"),
        ):
            done = run_required(argv, GIT_TIMEOUT_SECONDS, label=label)
            self.assertEqual(done.returncode, 0, "%s failed: %s" % (label, done.stderr))
        _write_sidecar(clone)
        self.assertIn("shallow", self.refusal(bb.verify_checkout, clone, commit))


class ManifestProofTests(ArtifactFixture):
    """The written manifest names its source, binary and tooling, completely."""

    #: Dotted manifest field -> the value the pin fixes it to.
    IDENTITY_ROWS = (
        ("source.commit", PINNED_COMMIT),
        ("source.tree", TREE),
        ("binary.sha256", bc.sha256_bytes(STUB_BINARY)),
        ("approved_assets.wallpaper.sha256", bc.APPROVED_WALLPAPER_SHA256),
        ("tool_versions.ninja", "1.13.2"),
    )

    #: (label, damage to the manifest dict, field the refusal must name)
    REFUSALS = (
        ("missing tool version",
         lambda manifest: manifest["tool_versions"].pop("ninja"),
         "tool_versions.ninja"),
        ("null wallpaper hash",
         lambda manifest: manifest["approved_assets"]["wallpaper"].update(sha256=None),
         "wallpaper"),
    )

    def test_manifest_carries_every_required_identity(self):
        manifest = json.loads((self.out / "MANIFEST.json").read_text(encoding="utf-8"))
        for field, expected in self.IDENTITY_ROWS:
            self.assertEqual(bb._lookup(manifest, field), expected)
        self.assertEqual(len(manifest["approved_assets"]["icons"]), 8)
        for field in bb.REQUIRED_MANIFEST_FIELDS:
            self.assertIsNotNone(bb._lookup(manifest, field), field)

    def test_write_manifest_refuses_a_missing_or_null_field(self):
        for label, damage, expected in self.REFUSALS:
            with self.subTest(label):
                self.setUp()  # each row needs an untouched manifest of its own
                path = self.out / "MANIFEST.json"
                manifest = json.loads(path.read_text(encoding="utf-8"))
                path.unlink()
                damage(manifest)
                self.assertIn(expected,
                              self.refusal(bb.write_manifest, self.out, manifest))
                self.assertFalse(path.exists(),
                                 "a refused manifest must not be written")

    def test_staged_binary_hash_must_appear_in_the_manifest(self):
        manifest = json.loads((self.out / "MANIFEST.json").read_text(encoding="utf-8"))
        manifest["binary"]["sha256"] = "0" * 64
        self.assertIn("does not appear in the manifest", self.refusal(
            bb.verify_staged_binary, self.result["root"], manifest))

    def test_tool_version_probe_fails_closed(self):
        missing = str(Path(self.tmp.name) / "no-such-cmake")
        self.assertIn("tool version probe failed",
                      self.refusal(bb.collect_tool_versions, cmake=missing))

    def test_iconset_digest_is_order_independent(self):
        pins = {"icons/b.png": "b" * 64, "icons/a.png": "a" * 64}
        self.assertEqual(bb.iconset_sha256(pins),
                         bb.iconset_sha256(dict(reversed(list(pins.items())))))
        self.assertNotEqual(bb.iconset_sha256(pins),
                            bb.iconset_sha256(dict(pins, **{"icons/a.png": "c" * 64})))


class VerifyModeTests(ArtifactFixture):
    """Verify mode proves a package, and fails closed with a named reason."""

    #: (label, damage to a fresh package, the verifying entry point, fragments)
    TAMPER_ROWS = (
        ("verify:member_sha256_mismatch:",
         lambda out: _mutate_manifest(
             out, lambda m: m["package"]["members"][0].update(sha256="0" * 64)),
         bb.verify_package, ("verify:member_sha256_mismatch:",)),
        ("verify:binary_sha256_mismatch",
         lambda out: _mutate_manifest(out, lambda m: m["binary"].update(sha256="0" * 64)),
         bb.verify_package, ("verify:binary_sha256_mismatch",)),
        ("verify:icon_sha256_mismatch:",
         # Corrupt the first icon in whatever order the manifest wrote them.
         lambda out: _mutate_manifest(
             out, lambda m: m["approved_assets"]["icons"].update(
                 {sorted(m["approved_assets"]["icons"])[0]: "1" * 64})),
         bb.verify_package, ("verify:icon_sha256_mismatch:",)),
        ("verify:manifest_incomplete",
         lambda out: _mutate_manifest(out, lambda m: m["tool_versions"].pop("cmake")),
         bb.verify_package, ("verify:manifest_incomplete", "tool_versions.cmake")),
        ("test_verify_fails_when_the_archive_bytes_change", _grow_archive,
         bb.verify_package, ("verify:archive_sha256_mismatch",)),
        ("test_verify_fails_on_a_wrong_expected_commit", None,
         lambda out: bb.verify_package(out, expected_commit=PREVIOUS_COMMIT),
         ("verify:source_commit_mismatch",)),
    )

    def test_verify_passes_on_the_package_and_on_its_archive(self):
        summary = bb.verify_package(self.out, expected_commit=PINNED_COMMIT)
        self.assertEqual((summary["verdict"], summary["source_commit"],
                          summary["archive_sha256"]),
                         ("PASS", PINNED_COMMIT, self.result["archive_sha256"]))
        self.assertGreaterEqual(len(summary["checks"]), 7)
        self.assertEqual(bb.verify_package(self.result["archive"])["verdict"], "PASS")

    def test_verify_fails_closed_with_a_named_reason(self):
        for label, damage, verify, fragments in self.TAMPER_ROWS:
            with self.subTest(label):
                self.setUp()  # each row needs an untampered package
                if damage is not None:
                    damage(self.out)
                message = self.refusal(verify, self.out)
                for fragment in fragments:
                    self.assertIn(fragment, message)

    def test_verify_command_line_reports_pass_and_fail_by_name(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(bb.main(["--verify", str(self.out)]), 0)
        self.assertIn("VERIFY_PASS", stdout.getvalue())
        _mutate_manifest(self.out, lambda m: m["package"].update(archive_sha256="2" * 64))
        with redirect_stderr(stderr):
            self.assertEqual(bb.main(["--verify", str(self.out)]), 1)
        self.assertIn("VERIFY_FAIL: verify:archive_sha256_mismatch", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
