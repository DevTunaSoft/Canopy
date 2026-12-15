"""The Classic host self-tests must report the rows they actually render.

``--self-test-quick-controls-host`` and ``--self-test-settings`` exist so a
human can ask the compiled shell "are your rows honest?" without a desktop
session. Each used to answer with a verdict that was not derived from the row
it was judging: the quick-controls fixture demanded a *control's* disclosure
("privileged host changes are not performed") as the session row's *status*
line, and the settings fixture compared five unlabelled counts against the
7/3 shape one panel revision happened to have. Both now derive their verdict
from the fact the row reports, and both exit non-zero when a row disagrees.

Run by module name -- these tests start the compiled GUI binary, so they are
not part of a quiet source-only pass:

    python -m unittest tests.test_classic_host_self_test_rows

The binary is this tree's own build: ``CANOPY_CLASSIC_BINARY`` when set, else
``build/classic/canopy-classic-spike[.exe]``. When it is absent the module
builds it from an already-configured build directory, and skips with a named
reason only when it cannot be built here at all.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # imported from inside tests/
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIRS = (ROOT / "build" / "classic", ROOT / "build")
BINARY_NAMES = ("canopy-classic-spike", "canopy-classic-spike.exe")

# The sentence the old quick-controls fixture demanded for the session row. It
# is the session *control's* disclosure; a status line may never be one.
CONTROL_DISCLOSURE = "privileged host changes are not performed"

# The panel's canonical saved sentence: preferences_store.py DISCLOSURE_SAVED,
# mirrored by savedDisclosure() in the compiled shell. A row that reports a
# saved preference legitimately renders this prefix, so the closed vocabulary
# below must include it; refusal rows still have to say "Unavailable — ".
SAVED_DISCLOSURE = "Saved in the XDG config directory; "



def _decode(data: bytes) -> str:
    """Qt writes qInfo() through the local 8-bit code page on Windows."""
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _find_binary() -> Path | None:
    override = os.environ.get("CANOPY_CLASSIC_BINARY")
    if override and Path(override).is_file():
        return Path(override)
    for directory in BUILD_DIRS:
        for name in BINARY_NAMES:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


def _build_binary() -> tuple[Path | None, str]:
    """Build the spike from a configured build directory, or say why not."""
    configured = [d for d in BUILD_DIRS
                  if (d / "build.ninja").is_file() or (d / "Makefile").is_file()]
    if not configured:
        return None, ("no configured build directory (looked for build/classic "
                      "and build); configure it with: cmake -S prototype/classic "
                      "-B build/classic -G Ninja")
    cmake = shutil.which("cmake")
    if not cmake:
        return None, "cmake is not on PATH, so the spike cannot be built here"
    # cmake drives ninja and the compilers: a timed subprocess.run() here would
    # leave grandchildren running past the deadline (test_c100_subprocess_tree_bound).
    # Binary mode keeps Qt's console-codepage bytes intact for _decode(): a text
    # mode decode would fail on 0xb7 and leave the captured pipe as None.
    completed = run_bounded(
        [cmake, "--build", str(configured[0]), "--target", "canopy-classic-spike",
         "-j1"],
        timeout=1800, cwd=ROOT, text=False,
    )
    binary = _find_binary()
    if completed.returncode != 0 or binary is None:
        tail = _decode((completed.stdout or b"") + (completed.stderr or b""))[-600:]
        return None, ("canopy-classic-spike could not be built here "
                      f"(cmake --build exit {completed.returncode}): {tail}")
    return binary, ""


class HostSelfTestRows(unittest.TestCase):
    """Runs the compiled host self-tests and reads the rows they report."""

    binary: Path

    @classmethod
    def setUpClass(cls):
        binary = _find_binary()
        if binary is None:
            binary, reason = _build_binary()
            if binary is None:
                raise unittest.SkipTest(reason)
        cls.binary = binary

    def run_self_test(self, *arguments: str, fault: int | None = None):
        environment = dict(os.environ)
        environment.setdefault("QT_QPA_PLATFORM", "offscreen")
        # A Windows GUI-subsystem build writes nothing without this.
        environment.setdefault("QT_FORCE_STDERR_LOGGING", "1")
        environment.pop("CANOPY_SELFTEST_ROW_FAULT", None)
        if fault is not None:
            # Self-test-only hook: poisons one rendered row before the fixture
            # verifies it, so the non-zero exit is observed rather than assumed.
            environment["CANOPY_SELFTEST_ROW_FAULT"] = str(fault)
        with tempfile.TemporaryDirectory() as lock:
            # A private single-instance lock per invocation. The binary refuses
            # to start while another instance holds the default lock -- on a
            # developer host that is the running Canopy app, which would turn
            # every run here into exit 3 and hide the rows behind a startup
            # refusal. Each invocation gets its own lock file instead.
            environment["CANOPY_SINGLE_INSTANCE_LOCK"] = str(
                Path(lock) / "canopy-classic-spike.lock")
            # The classic binary launches applications, so its child can spawn.
            completed = run_bounded(
                [str(self.binary), *arguments], timeout=180, env=environment,
                text=False,
            )
        return completed.returncode, _decode(
            (completed.stdout or b"") + (completed.stderr or b"")).replace(
            "\r\n", "\n").replace("\r", "\n")

    # -- quick controls ----------------------------------------------------

    def quick_controls_rows(self, output: str) -> dict[str, str]:
        rows: dict[str, str] = {}
        for line in output.splitlines():
            if not line.startswith("QUICK_CONTROLS_HOST_ROW:"):
                continue
            for domain, text in re.findall(r'(\w+)="([^"]*)"', line):
                rows[domain] = text
        return rows

    def test_quick_controls_rows_name_the_facts_they_report(self):
        code, output = self.run_self_test("--self-test-quick-controls-host")
        self.assertEqual(code, 0, f"binary={self.binary}\n{output}")
        self.assertIn("QUICK_CONTROLS_HOST_SELF_TEST_PASS", output)
        self.assertNotIn("QUICK_CONTROLS_HOST_FIXTURE_FAIL", output)
        rows = self.quick_controls_rows(output)
        self.assertEqual(sorted(rows), ["audio", "network", "power", "session"])
        # The delivered payload, rendered.
        self.assertEqual(rows["network"], "Connected")
        self.assertEqual(rows["audio"], "Sound on · Volume 42%")
        self.assertEqual(rows["power"], "On battery · Brightness 68%")
        # The session row has no delivered observation: its sentence must be
        # the probe's own answer, never the control's disclosure.
        self.assertNotIn(CONTROL_DISCLOSURE, rows["session"])
        self.assertNotEqual(rows["session"], "Unavailable")
        unobserved = "QUICK_CONTROLS_HOST_SESSION: unobserved" in output
        # Which answer is honest is decided by the environment, not by the
        # probe's preference: with neither variable exported this shell has no
        # session fact, so "Active" would be a state it never read.
        exported = any(os.environ.get(name) for name in
                       ("XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP"))
        self.assertEqual(
            unobserved, not exported,
            "the session row claimed an observation on a host that exported no "
            "XDG_SESSION_TYPE/XDG_CURRENT_DESKTOP, or denied one it could read")
        if unobserved:
            self.assertEqual(rows["session"],
                             "Unavailable — no session status was observed",
                             "an unobserved session must say which fact is "
                             "missing, in the panel's own words")
        else:
            self.assertIn("QUICK_CONTROLS_HOST_SESSION: observed as ", output)
            observed = output.split("QUICK_CONTROLS_HOST_SESSION: observed as ",
                                    1)[1].split(" — this host", 1)[0]
            self.assertTrue(rows["session"].startswith(observed), rows["session"])
        # The fixture also proves it rejects a dishonest row.
        self.assertIn("QUICK_CONTROLS_HOST_NEGATIVE_CONTROL: rejected a", output)

    # -- settings ----------------------------------------------------------

    def settings_rows(self, output: str):
        rows = []
        pattern = re.compile(
            # The badge is a closed vocabulary that contains a hyphen
            # ("Read-only"), so \w+ would silently drop every read-only row
            # from the parse and make the census disagree with the rows.
            r'^SETTINGS_ROW: (?P<title>.+?) badge=(?P<badge>[\w-]+) '
            r'visible=(?P<visible>yes|no) choices=(?P<choices>\d+) '
            r'enabled=(?P<enabled>\d+) sentence="(?P<sentence>.*)"$', re.M)
        for match in pattern.finditer(output):
            rows.append({
                "title": match.group("title"),
                "badge": match.group("badge"),
                "visible": match.group("visible") == "yes",
                "choices": int(match.group("choices")),
                "enabled": int(match.group("enabled")),
                "sentence": match.group("sentence"),
            })
        return rows

    def test_settings_rows_are_disclosed_or_settable(self):
        code, output = self.run_self_test("--self-test-settings")
        self.assertEqual(code, 0, f"binary={self.binary}\n{output}")
        self.assertIn("SETTINGS_FIXTURE_PASS", output)
        self.assertNotIn("SETTINGS_FIXTURE_FAIL", output)
        rows = self.settings_rows(output)
        self.assertTrue(rows, output)
        self.assertEqual(len({row["title"] for row in rows}), len(rows),
                         "a row repeats another row's name")
        for row in rows:
            with self.subTest(row=row["title"]):
                self.assertIn(row["badge"],
                              {"Read-only", "Editable", "Unavailable"})
                self.assertTrue(
                    row["sentence"].startswith("Unavailable — ")
                    or row["sentence"].startswith("Saved for the host")
                    or row["sentence"].startswith(SAVED_DISCLOSURE),
                    row["sentence"])
                if row["choices"]:
                    self.assertGreater(row["enabled"], 0,
                                       "a row draws choices it cannot set")
                    self.assertFalse(row["visible"],
                                     "a row draws choices and a placeholder "
                                     "badge at once")
                else:
                    self.assertTrue(row["visible"],
                                    "a row with no choices hides its badge")
        # The panel reads one store. A row may not claim there is no store
        # while another row reports a preference saved in it.
        if any(row["sentence"].startswith("Saved for the host")
               or row["sentence"].startswith(SAVED_DISCLOSURE)
               for row in rows):
            for row in rows:
                with self.subTest(row=row["title"]):
                    self.assertNotIn("no persisted preference store",
                                     row["sentence"])
        # The census in the pass line is the scene's own count.
        census = re.search(r"SETTINGS_FIXTURE_PASS: (\d+) rows, (\d+) with "
                           r"settable choices", output)
        self.assertIsNotNone(census, output)
        assert census is not None  # narrows the type for the assertions below
        self.assertEqual(int(census.group(1)), len(rows))
        self.assertEqual(int(census.group(2)),
                         sum(1 for row in rows if row["choices"]))

    # -- the guard has teeth ----------------------------------------------

    def test_a_dishonest_row_fails_the_self_test(self):
        for flag, fault in (("--self-test-quick-controls-host", 3),
                            ("--self-test-settings", 0)):
            with self.subTest(flag=flag):
                honest, output = self.run_self_test(flag)
                self.assertEqual(honest, 0, f"binary={self.binary}\n{output}")
                code, poisoned = self.run_self_test(flag, fault=fault)
                self.assertNotEqual(code, 0,
                                    "a dishonest row must fail the self-test:\n"
                                    + poisoned)
                self.assertIn("FIXTURE_FAIL", poisoned)
                self.assertIn("CANOPY_SELFTEST_ROW_FAULT", poisoned)
                self.assertNotIn("SELF_TEST_PASS", poisoned,
                                 "a failing self-test must not also report a pass")


if __name__ == "__main__":
    unittest.main()
