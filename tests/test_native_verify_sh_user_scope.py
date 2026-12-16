"""User-scope contract for tools/native/templates/verify.sh (#1387).

SYNTHETIC: a local bash harness with a stub kpackagetool6, a temporary HOME
and a synthetic 22-member package. No install, VM, CI, release, approval or
visual claim is made here.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "tools/native/templates/verify.sh"
WALLPAPER = (ROOT / "prototype/classic/assets/approved"
             / "wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png")
PLUGIN = "org.kde.plasma.canopyclassic"
PAYLOAD_COUNT = 22
BASH = shutil.which("bash")


class VerifyShSourceContract(unittest.TestCase):
    """The template keeps every payload check and a user-scope default."""

    @classmethod
    def setUpClass(cls):
        cls.text = TEMPLATE.read_text(encoding="utf-8")

    def test_bare_invocation_defaults_to_the_user_home(self):
        self.assertIn('STATE="${1:-$HOME}"', self.text)
        self.assertNotIn('STATE="${1:-}"', self.text)
        self.assertNotIn('"/verify_show.txt"', self.text)
        self.assertIn('> "$STATE/verify_show.txt"', self.text)
        self.assertIn('cp "$INSTALLED_PATH/metadata.json" "$STATE/verify_metadata.json"',
                      self.text)

    def test_payload_and_failure_checks_are_unchanged(self):
        self.assertIn("set -euo pipefail", self.text)
        self.assertEqual(self.text.count("sha256sum -c SHA256SUMS"), 1)
        self.assertIn(r"Plugin[[:space:]]*: org\.kde\.plasma\.canopyclassic", self.text)
        self.assertIn("Canopy_Classic_Master_Wallpaper_1920x1080.png", self.text)
        self.assertIn("8c6cab50a0977fc129c0d2a20523d9361646f36da66f2f3f2b2436a0d9001381",
                      self.text)
        self.assertIn("METADATA_IDENTITY_OK", self.text)
        self.assertIn("VERIFY_PASS: package identity and approved wallpaper hash match",
                      self.text)
        self.assertNotIn("|| true", self.text)


class VerifyShHarness(unittest.TestCase):
    """Actually run a shipped-copy verify.sh with stubs, as a non-root user."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        if not WALLPAPER.is_file():
            raise unittest.SkipTest("approved wallpaper fixture is not present")

    def _fixture(self):
        holder = tempfile.mkdtemp(prefix="canopy-verify-sh-user-scope-")
        self.addCleanup(shutil.rmtree, holder, True)
        base = Path(holder)
        home, package = base / "home", base / "package"
        (home / ".config").mkdir(parents=True)
        wall_dir = package / "contents/approved/wallpaper"
        wall_dir.mkdir(parents=True)
        (home / ".config/plasma-org.kde.plasma.desktop-appletsrc").write_text(
            "[wallpaper]\nimage=%s\n" % WALLPAPER.name, encoding="utf-8")
        shutil.copyfile(WALLPAPER, wall_dir / WALLPAPER.name)
        shutil.copyfile(TEMPLATE, package / "verify.sh")
        (package / "verify.sh").chmod(0o755)
        (package / "metadata.json").write_text(
            '{"KPackageStructure":"Plasma/Applet",'
            '"X-Plasma-API-Minimum-Version":"6.0",'
            '"KPlugin":{"Id":"%s"}}\n' % PLUGIN, encoding="utf-8")
        names = ["contents/approved/wallpaper/" + WALLPAPER.name]
        names += ["payload/file-%02d.bin" % i for i in range(1, PAYLOAD_COUNT)]
        for name in names[1:]:
            path = package / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(("payload-%s\n" % name).encode("ascii"))
        lines = ["%s  %s" % (__import__("hashlib").sha256(
            (package / name).read_bytes()).hexdigest(), name) for name in names]
        (package / "SHA256SUMS").write_text("\n".join(lines) + "\n",
                                            encoding="ascii", newline="\n")
        wrapper = base / "run.sh"
        wrapper.write_text(
            "#!/usr/bin/env bash\n"
            "export HOME=\"$1\"\nshift\n"
            "kpackagetool6() { printf 'Plugin : %s\\nPath : %s\\n' "
            "'" + PLUGIN + "' \"$PKG\"; }\n"
            "export PKG\nexport -f kpackagetool6\n"
            "cd \"$PKG\" || exit 9\nbash ./verify.sh \"$@\"\n",
            newline="\n", encoding="utf-8")
        wrapper.chmod(0o755)
        return base, home, package, wrapper, names

    def _run(self, home, package, wrapper, *args):
        root_files = {name: Path("/" + name).exists()
                      for name in ("verify_show.txt", "verify_metadata.json")}
        env = os.environ.copy()
        env["PKG"] = package.as_posix()
        try:
            return run_bounded([BASH, wrapper.as_posix(), home.as_posix(), *args], 60,
                               env=env, cwd=package.as_posix(),
                               capture_output=True, text=True)
        finally:
            for name, existed in root_files.items():
                path = Path("/" + name)
                if not existed and path.exists():
                    path.unlink()

    def test_bare_invocation_writes_user_scope_and_passes_every_payload_check(self):
        _base, home, package, wrapper, _names = self._fixture()
        result = self._run(home, package, wrapper)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VERIFY_PASS", result.stdout)
        checks = re.findall(r"^.+: OK$", result.stdout, flags=re.MULTILINE)
        self.assertEqual(len(checks), PAYLOAD_COUNT, result.stdout)
        show = (home / "verify_show.txt").read_text(encoding="utf-8")
        self.assertIn("Plugin : " + PLUGIN, show)
        self.assertIn('"Id":"%s"' % PLUGIN,
                      (home / "verify_metadata.json").read_text(encoding="utf-8"))

    def test_explicit_state_dir_is_still_honoured(self):
        base, home, package, wrapper, _names = self._fixture()
        state = base / "state"
        state.mkdir()
        result = self._run(home, package, wrapper, state.as_posix())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VERIFY_PASS", result.stdout)
        self.assertTrue((state / "verify_show.txt").is_file())
        self.assertFalse((home / "verify_show.txt").exists())

    def test_payload_digest_mismatch_still_fails_before_any_diagnostics(self):
        _base, home, package, wrapper, names = self._fixture()
        (package / names[1]).write_bytes(b"tampered\n")
        result = self._run(home, package, wrapper)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("VERIFY_PASS", result.stdout)
        self.assertIn("FAILED", result.stdout + result.stderr)
        self.assertFalse((home / "verify_show.txt").exists())


if __name__ == "__main__":
    unittest.main()
