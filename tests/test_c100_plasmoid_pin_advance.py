"""Pin-advance and manifest-proof tests for the native Plasma package builder.

SYNTHETIC: temporary git repositories, temporary staged packages and on-disk
byte checks only. No compiler, Qt, plasma, VM, install, release or visual
claim is made here.

These tests exist because the shipped applet's binary was still built from the
2026-11-18 pin while the trunk had moved on: the manifest was green and the
package was stale. They pin the advancement contract - one named commit
constant, a proven checkout, a complete manifest and a verify mode that fails
closed - so the next advance is one edit, not an archaeology exercise.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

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
    result = subprocess.run(["git", "-C", str(root), *args],
                            capture_output=True, text=True)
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


def _synthetic_source(tmp: Path) -> Path:
    """A source tree with the real approved assets and a minimal sidecar."""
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
    return source


def _artifact(tmp: Path) -> tuple[dict, Path]:
    """Stage and package a synthetic artifact through the builder's own code."""
    source = _synthetic_source(tmp)
    assets, gates = bb._verify_assets(source)
    assets = dict(assets)
    assets["_gates"] = gates
    assets["tree_sha"] = TREE
    assets["commit"] = PINNED_COMMIT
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


class PinTests(unittest.TestCase):
    def test_default_pin_names_the_trunk_commit(self):
        self.assertEqual(bb.DEFAULT_SOURCE_PIN.commit, PINNED_COMMIT)
        self.assertTrue(bc.is_hex40(bb.DEFAULT_SOURCE_PIN.commit))
        self.assertEqual(bb.DEFAULT_SOURCE_PIN.chosen_utc, "2026-12-03")

    def test_pin_reason_states_why_it_was_chosen(self):
        reason = bb.DEFAULT_SOURCE_PIN.reason
        self.assertGreater(len(reason), 40)
        self.assertIn("ec910d7a", reason)
        self.assertIn("trunk", reason.lower())
        self.assertIn("2026-12-03", reason)

    def test_pin_is_one_named_constant_with_one_derived_default(self):
        self.assertEqual(bb.DEFAULT_SOURCE_COMMIT, bb.DEFAULT_SOURCE_PIN.commit)
        parser = bb._build_parser()
        self.assertEqual(parser.get_default("source_sha"),
                         bb.DEFAULT_SOURCE_PIN.commit)
        source = (TOOLS / "build_baseline.py").read_text(encoding="utf-8")
        # The pin literal appears in exactly one place (the constant).
        self.assertEqual(source.count(PINNED_COMMIT), 1)

    def test_pin_commit_is_a_real_commit_in_this_repository(self):
        shallow = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--is-shallow-repository"],
            capture_output=True, text=True)
        if shallow.returncode != 0:
            self.skipTest("git history unavailable")
        if shallow.stdout.strip() == "true":
            self.skipTest("shallow checkout cannot prove commit ancestry")
        present = subprocess.run(
            ["git", "-C", str(ROOT), "cat-file", "-e",
             "%s^{commit}" % PINNED_COMMIT],
            capture_output=True, text=True)
        self.assertEqual(present.returncode, 0,
                         "default pin %s is not a commit in this repository"
                         % PINNED_COMMIT)


class CheckoutProofTests(unittest.TestCase):
    def test_clean_checkout_at_the_requested_commit_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            commit = _init_repo(repo)
            _write_sidecar(repo)
            proof = bb.verify_checkout(repo, commit)
            self.assertEqual(proof["commit"], commit)
            self.assertTrue(proof["clean"])
            self.assertFalse(proof["shallow"])
            self.assertEqual(proof["proof"], "git_head_tree_and_clean_status")

    def test_dirty_checkout_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            commit = _init_repo(repo)
            _write_sidecar(repo)
            (repo / "app.txt").write_text("changed\n", encoding="utf-8")
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_checkout(repo, commit)
            self.assertIn("dirty", str(caught.exception))

    def test_untracked_file_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            commit = _init_repo(repo)
            _write_sidecar(repo)
            (repo / "leftover.o").write_bytes(b"object")
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_checkout(repo, commit)
            self.assertIn("dirty", str(caught.exception))

    def test_sidecar_commit_mismatch_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            _init_repo(repo)
            _write_sidecar(repo)
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_checkout(repo, PREVIOUS_COMMIT)
            self.assertIn("!=", str(caught.exception))

    def test_binary_from_the_wrong_commit_is_refused_before_staging(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            first = _init_repo(repo)
            first_tree = _git(repo, "rev-parse", "HEAD^{tree}")
            (repo / "app.txt").write_text("two\n", encoding="utf-8")
            _git(repo, "commit", "-qam", "second")
            # Sidecar claims the first commit, checkout is now the second.
            _write_sidecar(repo, commit=first, tree=first_tree)
            out = Path(temporary) / "out"
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                code = bb.main(["--source", str(repo), "--out", str(out),
                                "--source-sha", first])
            self.assertEqual(code, 1)
            self.assertIn("not the requested commit", stderr.getvalue())
            self.assertFalse((out / "stage").exists(),
                             "nothing may be staged from a wrong commit")

    def test_shallow_checkout_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            origin = Path(temporary) / "origin"
            commit = _init_repo(origin)
            clone = Path(temporary) / "clone"
            clone.mkdir()
            subprocess.run(["git", "init", "-q", str(clone)], check=True)
            subprocess.run(["git", "-C", str(clone), "remote", "add",
                            "origin", str(origin)], check=True)
            subprocess.run(["git", "-C", str(clone), "fetch", "-q", "--depth",
                            "1", "origin", commit], check=True)
            subprocess.run(["git", "-C", str(clone), "checkout", "-q",
                            "FETCH_HEAD"], check=True)
            _write_sidecar(clone)
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_checkout(clone, commit)
            self.assertIn("shallow", str(caught.exception))

    def test_source_content_drift_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            commit = _init_repo(repo)
            sidecar = _write_sidecar(repo)
            # Rewrite the sidecar so git stays clean but content no longer matches.
            sidecar["files"]["app.txt"] = "0" * 64
            (repo / "SOURCE_ID.json").write_text(
                json.dumps(sidecar, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_checkout(repo, commit)
            self.assertIn("content drift", str(caught.exception))


class ManifestProofTests(unittest.TestCase):
    def test_manifest_carries_every_required_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            manifest = json.loads((out / "MANIFEST.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["source"]["commit"], PINNED_COMMIT)
            self.assertEqual(manifest["source"]["tree"], TREE)
            self.assertEqual(manifest["binary"]["sha256"],
                             bc.sha256_bytes(STUB_BINARY))
            self.assertEqual(len(manifest["approved_assets"]["icons"]), 8)
            self.assertEqual(manifest["approved_assets"]["wallpaper"]["sha256"],
                             bc.APPROVED_WALLPAPER_SHA256)
            self.assertEqual(manifest["tool_versions"]["ninja"], "1.13.2")
            for field in bb.REQUIRED_MANIFEST_FIELDS:
                self.assertIsNotNone(bb._lookup(manifest, field), field)

    def test_write_manifest_refuses_a_missing_tool_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            path = out / "MANIFEST.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            path.unlink()
            del manifest["tool_versions"]["ninja"]
            with self.assertRaises(bb.BuildError) as caught:
                bb.write_manifest(out, manifest)
            self.assertIn("tool_versions.ninja", str(caught.exception))
            self.assertFalse(path.exists(), "a refused manifest must not be written")

    def test_write_manifest_refuses_a_null_field(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            path = out / "MANIFEST.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            path.unlink()
            manifest["approved_assets"]["wallpaper"]["sha256"] = None
            with self.assertRaises(bb.BuildError):
                bb.write_manifest(out, manifest)
            self.assertFalse(path.exists())

    def test_staged_binary_hash_must_appear_in_the_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            manifest = json.loads((out / "MANIFEST.json").read_text(encoding="utf-8"))
            manifest["binary"]["sha256"] = "0" * 64
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_staged_binary(result["root"], manifest)
            self.assertIn("does not appear in the manifest", str(caught.exception))

    def test_tool_version_probe_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = str(Path(temporary) / "no-such-cmake")
            with self.assertRaises(bb.BuildError) as caught:
                bb.collect_tool_versions(cmake=missing)
            self.assertIn("tool version probe failed", str(caught.exception))

    def test_iconset_digest_is_order_independent(self):
        pins = {"icons/b.png": "b" * 64, "icons/a.png": "a" * 64}
        reversed_pins = dict(reversed(list(pins.items())))
        self.assertEqual(bb.iconset_sha256(pins), bb.iconset_sha256(reversed_pins))
        changed = dict(pins, **{"icons/a.png": "c" * 64})
        self.assertNotEqual(bb.iconset_sha256(pins), bb.iconset_sha256(changed))


class VerifyModeTests(unittest.TestCase):
    def test_verify_passes_on_the_artifact_the_builder_just_produced(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            summary = bb.verify_package(out, expected_commit=PINNED_COMMIT)
            self.assertEqual(summary["verdict"], "PASS")
            self.assertEqual(summary["source_commit"], PINNED_COMMIT)
            self.assertEqual(summary["archive_sha256"], result["archive_sha256"])
            self.assertGreaterEqual(len(summary["checks"]), 7)

    def test_verify_accepts_the_archive_file_with_its_sibling_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            summary = bb.verify_package(result["archive"])
            self.assertEqual(summary["verdict"], "PASS")

    def test_verify_fails_when_one_manifest_hash_is_wrong(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))

            def tamper(manifest):
                manifest["package"]["members"][0]["sha256"] = "0" * 64

            _mutate_manifest(out, tamper)
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_package(out)
            self.assertIn("verify:member_sha256_mismatch:",
                          str(caught.exception))

    def test_verify_fails_when_the_binary_hash_is_wrong(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            _mutate_manifest(out, lambda m: m["binary"].update(sha256="0" * 64))
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_package(out)
            self.assertIn("verify:binary_sha256_mismatch", str(caught.exception))

    def test_verify_fails_when_the_archive_bytes_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            with open(result["archive"], "ab") as stream:
                stream.write(b"tamper")
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_package(out)
            self.assertIn("verify:archive_sha256_mismatch", str(caught.exception))

    def test_verify_fails_when_an_icon_hash_is_wrong(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))

            def tamper(manifest):
                first = sorted(manifest["approved_assets"]["icons"])[0]
                manifest["approved_assets"]["icons"][first] = "1" * 64

            _mutate_manifest(out, tamper)
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_package(out)
            self.assertIn("verify:icon_sha256_mismatch:", str(caught.exception))

    def test_verify_fails_when_a_tool_version_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            _mutate_manifest(out, lambda m: m["tool_versions"].pop("cmake"))
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_package(out)
            self.assertIn("verify:manifest_incomplete", str(caught.exception))
            self.assertIn("tool_versions.cmake", str(caught.exception))

    def test_verify_fails_on_a_wrong_expected_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            with self.assertRaises(bb.BuildError) as caught:
                bb.verify_package(out, expected_commit=PREVIOUS_COMMIT)
            self.assertIn("verify:source_commit_mismatch", str(caught.exception))

    def test_verify_command_line_reports_pass_and_fail_by_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, out = _artifact(Path(temporary))
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                code = bb.main(["--verify", str(out)])
            self.assertEqual(code, 0)
            self.assertIn("VERIFY_PASS", stdout.getvalue())
            _mutate_manifest(out, lambda m: m["package"].update(archive_sha256="2" * 64))
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                code = bb.main(["--verify", str(out)])
            self.assertEqual(code, 1)
            self.assertIn("VERIFY_FAIL: verify:archive_sha256_mismatch",
                          stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
