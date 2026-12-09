"""Contract tests for the private-bus harness's compiler selection.

The fake notification service is compiled once against the host's ``dbus-1``
flags.  On a host where ``PATH``'s ``gcc`` comes from one MSYS2 prefix
(WinLibs mingw64) and the flags name another (UCRT64), the link fails on
symbols the driver expects and the library does not define.  Six end-to-end
tests then failed as if the product were broken.

The harness answers three ways, and these tests pin each one:

* ``ready``       -- a compiler linked the flags; the tests run.
* ``unavailable`` -- nothing on this host links them; the tests **skip** with
                     that sentence.
* ``broken``      -- ``CC`` names a compiler that cannot link; the tests
                     **fail** and name the compiler.  A named compiler is a
                     decision, so it is never silently replaced, and a present
                     toolchain with a missing artefact is never a skip.

No test here needs libdbus-1, a compiler or a ``dbus-1.pc`` file: the probe is
injected and every install layout is a directory the test creates.  That is
what makes the verdicts the same on this Windows host and on a distribution
where ``gcc`` and libdbus-1 are both system-wide.

    python -m unittest tests.test_c100_notification_harness_toolchain -v
"""
from __future__ import annotations

import ast
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from tools.qa import notification_source as notify_source

#: A linker failure of the shape this host produces for the mismatch.
MISMATCH_OUTPUT = """\
C:/msys64/ucrt64/lib/libdbus-1.dll.a(dbus-message.o):dbus-message.c:(.text+0x1):
undefined reference to `_setjmp'
undefined reference to `dbus_error_init'
collect2.exe: error: ld returned 1 exit status
"""

EXISTING_COMPILER = sys.executable  # any real file: the probe is injected


def _probe(linked):
    """A probe that links for the named compilers and fails for the rest."""
    calls = []

    def probe(compiler, flags):
        calls.append((str(compiler), flags))
        if compiler in linked:
            return True, ""
        return False, MISMATCH_OUTPUT

    probe.calls = calls
    return probe


class Layout:
    """A temporary dbus-1 install: header, library and the driver beside them."""

    def __init__(self, libdir="lib"):
        self._tmp = tempfile.TemporaryDirectory(prefix="canopy-dbus-prefix-")
        self.root = Path(self._tmp.name)
        header = self.root / "include" / "dbus-1.0" / "dbus" / "dbus.h"
        header.parent.mkdir(parents=True)
        header.write_text("", encoding="utf-8")
        library = self.root / libdir
        library.mkdir(parents=True)
        (library / "libdbus-1.so").write_text("", encoding="utf-8")
        (self.root / "bin").mkdir()
        self.driver = self.root / "bin" / "gcc"
        self.driver.write_text("", encoding="utf-8")
        self.prefix = str(self.root).replace("\\", "/")
        self.libdir = str(library).replace("\\", "/")

    def flags(self):
        return ("-I%s/include/dbus-1.0 -L%s -ldbus-1"
                % (self.prefix, self.libdir))

    def cleanup(self):
        self._tmp.cleanup()


class CompilerSelectionTests(unittest.TestCase):
    def setUp(self):
        self.flags = "-IC:/msys64/ucrt64/include/dbus-1.0 -LC:/msys64/ucrt64/lib -ldbus-1"
        self.prefix = "C:/msys64/ucrt64"
        self.sibling = "C:/msys64/ucrt64/bin/gcc.exe"
        self.path_gcc = "C:/winlibs/mingw64/bin/gcc.exe"

    def _select(self, *, explicit=None, linked=(), prefix=None):
        probe = _probe(linked)
        with mock.patch.object(notify_source, "_gcc_in",
                               lambda value: (self.sibling
                                              if value == self.prefix else None)), \
                mock.patch.object(notify_source, "_bin",
                                  lambda name: self.path_gcc if name == "gcc"
                                  else None):
            chosen, verdict, reason = notify_source._selected_compiler(
                self.flags, prefix if prefix is not None else self.prefix,
                explicit, probe=probe)
        return chosen, verdict, reason, probe

    # -- the primary path ---------------------------------------------------
    def test_the_compiler_beside_libdbus_is_tried_first_and_wins(self):
        chosen, verdict, reason, probe = self._select(linked={self.sibling})
        self.assertEqual(chosen, self.sibling)
        self.assertEqual(verdict, "ready")
        self.assertEqual(reason, "")
        # It never bothered the PATH driver that mismatches.
        self.assertEqual([call[0] for call in probe.calls], [self.sibling])

    def test_a_mismatched_path_gcc_does_not_prevent_a_link(self):
        # Exactly this host: PATH gcc fails, the UCRT64 sibling links.
        chosen, verdict, reason, probe = self._select(linked={self.sibling})
        self.assertNotEqual(chosen, self.path_gcc)
        self.assertEqual(verdict, "ready", reason)
        self.assertEqual(len(probe.calls), 1)

    def test_path_gcc_is_used_when_the_prefix_has_no_driver(self):
        probe = _probe({self.path_gcc})
        with mock.patch.object(notify_source, "_gcc_in", lambda value: None), \
                mock.patch.object(notify_source, "_bin",
                                  lambda name: self.path_gcc if name == "gcc"
                                  else None):
            chosen, verdict, reason = notify_source._selected_compiler(
                self.flags, self.prefix, None, probe=probe)
        self.assertEqual(chosen, self.path_gcc)
        self.assertEqual(verdict, "ready", reason)

    # -- the honest skip ----------------------------------------------------
    def test_no_compiler_links_is_a_skip_with_the_stated_reason(self):
        chosen, verdict, reason, _ = self._select(linked=set())
        self.assertEqual(verdict, "unavailable")
        self.assertTrue(reason.startswith(
            "no libdbus-1 for the selected compiler:"), reason)
        # The sentence names what was tried and why it failed.
        self.assertIn(self.sibling, reason)
        self.assertIn(self.path_gcc, reason)
        self.assertIn("undefined reference to", reason)
        self.assertIn("dbus_error_init", reason)

    def test_no_libdbus_flags_is_a_skip_not_a_failure(self):
        with mock.patch.object(notify_source, "_gcc_in", lambda value: None), \
                mock.patch.object(notify_source, "_bin",
                                  lambda name: self.path_gcc if name == "gcc"
                                  else None):
            chosen, verdict, reason = notify_source._selected_compiler(
                "", None, None, probe=_probe(set()))
        self.assertEqual(verdict, "unavailable")
        self.assertIn("no libdbus-1", reason)

    def test_no_compiler_at_all_is_a_skip(self):
        with mock.patch.object(notify_source, "_gcc_in", lambda value: None), \
                mock.patch.object(notify_source, "_bin", lambda name: None):
            chosen, verdict, reason = notify_source._selected_compiler(
                self.flags, self.prefix, None, probe=_probe(set()))
        self.assertEqual(verdict, "unavailable")
        self.assertIn("no C compiler", reason)

    # -- the honest failure -------------------------------------------------
    def test_a_named_cc_that_links_is_used(self):
        chosen, verdict, reason, probe = self._select(
            explicit=EXISTING_COMPILER, linked={EXISTING_COMPILER})
        self.assertEqual(chosen, EXISTING_COMPILER)
        self.assertEqual(verdict, "ready", reason)

    def test_a_named_cc_that_cannot_link_fails_and_names_itself(self):
        chosen, verdict, reason, _ = self._select(
            explicit=EXISTING_COMPILER, linked=set())
        self.assertEqual(verdict, "broken")
        self.assertIn(EXISTING_COMPILER, reason)
        self.assertIn("cannot link dbus-1", reason)
        self.assertIn("undefined reference to", reason)
        self.assertIn("dbus_error_init", reason)
        self.assertIn("link line:", reason)

    def test_a_named_cc_that_cannot_link_is_not_replaced_by_a_working_one(self):
        # The sibling links; CC does not.  Silently overriding CC is what hid
        # the mismatch in the first place, so it must stay broken.
        chosen, verdict, reason, probe = self._select(
            explicit=EXISTING_COMPILER, linked={self.sibling})
        self.assertEqual(chosen, EXISTING_COMPILER)
        self.assertEqual(verdict, "broken")
        self.assertEqual([call[0] for call in probe.calls],
                         [EXISTING_COMPILER])

    def test_a_named_cc_that_is_not_a_file_fails_instead_of_skipping(self):
        with mock.patch.object(notify_source, "_gcc_in", lambda value: None), \
                mock.patch.object(notify_source, "_bin", lambda name: None):
            chosen, verdict, reason = notify_source._selected_compiler(
                self.flags, self.prefix, "C:/nowhere/gcc.exe",
                probe=_probe(set()))
        self.assertEqual(verdict, "broken")
        self.assertIn("not an executable", reason)


class LayoutTests(unittest.TestCase):
    """The probe finds an install from its files, never from a fixed path."""

    def setUp(self):
        self.layout = Layout()
        self.addCleanup(self.layout.cleanup)

    def test_the_prefix_is_found_from_its_header_and_library(self):
        flags, prefix = notify_source._dbus_flags(None, (str(self.layout.driver),))
        self.assertEqual(prefix, self.layout.prefix)
        self.assertIn("-I%s/include/dbus-1.0" % self.layout.prefix, flags)
        self.assertIn("-L" + self.layout.libdir, flags)
        self.assertIn("-ldbus-1", flags)

    def test_a_multiarch_library_directory_is_found(self):
        layout = Layout("lib/x86_64-linux-gnu")
        self.addCleanup(layout.cleanup)
        flags, prefix = notify_source._dbus_flags(None, (str(layout.driver),))
        self.assertEqual(prefix, layout.prefix)
        self.assertIn("-L" + layout.libdir, flags)

    def test_the_driver_in_the_prefix_is_the_one_tried_first(self):
        flags, prefix = notify_source._dbus_flags(None, (str(self.layout.driver),))
        probe = _probe({str(self.layout.driver)})
        chosen, verdict, reason = notify_source._selected_compiler(
            flags, prefix, None, probe=probe)
        self.assertEqual(chosen, str(self.layout.driver))
        self.assertEqual(verdict, "ready", reason)

    def test_the_probe_never_reads_a_fixed_prefix(self):
        """The flags and the driver come from what is installed, not a constant."""
        source = Path(notify_source.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        guarded = ("_dbus_flags", "_libdbus_for_prefix", "_gcc_in",
                   "_selected_compiler")
        found = {node.name: {name.id for name in ast.walk(node)
                             if isinstance(name, ast.Name)}
                 for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef) and node.name in guarded}
        self.assertEqual(sorted(found), sorted(guarded))
        for name, used in found.items():
            self.assertNotIn("_HOST_TOOL_PREFIX", used, name)


class VerdictWiringTests(unittest.TestCase):
    """The verdict the selector returns is what the end-to-end tests act on."""

    def setUp(self):
        saved = os.environ.get("CC")
        self.layout = Layout()
        self.addCleanup(self.layout.cleanup)
        notify_source._LINK_PROBES.clear()
        notify_source._CAPABILITIES.clear()

        def restore():
            if saved is None:
                os.environ.pop("CC", None)
            else:
                os.environ["CC"] = saved
            notify_source._LINK_PROBES.clear()
            notify_source._CAPABILITIES.clear()

        self.addCleanup(restore)

    def _caps(self, links, *, flags=None):
        """capabilities() with the host's own libdbus install replaced."""
        flags = self.layout.flags() if flags is None else flags

        def dbus_flags(pkg_config, compilers=()):
            return flags, self.layout.prefix if flags else None

        def probe(compiler, flags_text):
            return links, "" if links else MISMATCH_OUTPUT

        with mock.patch.object(notify_source, "_dbus_flags", dbus_flags), \
                mock.patch.object(notify_source, "_bin",
                                  lambda name: (str(self.layout.driver)
                                                if name == "gcc"
                                                else EXISTING_COMPILER)), \
                mock.patch.object(notify_source, "_probe_link", probe):
            return notify_source.capabilities()

    def test_a_broken_cc_is_never_a_skip(self):
        os.environ["CC"] = EXISTING_COMPILER
        caps = self._caps(False)
        self.assertEqual(caps["verdict"], "broken")
        self.assertFalse(caps["available"])
        self.assertIn(EXISTING_COMPILER, caps["reason"])
        # None is what makes the module fail instead of skipping.
        self.assertIsNone(notify_source.skip_reason())

    def test_a_ready_host_reports_available_and_no_skip_reason(self):
        os.environ.pop("CC", None)
        caps = self._caps(True)
        self.assertEqual(caps["verdict"], "ready", caps["reason"])
        self.assertTrue(notify_source.available())
        self.assertIsNone(notify_source.skip_reason())

    def test_a_host_without_libdbus_skips_with_its_reason(self):
        os.environ.pop("CC", None)
        caps = self._caps(True, flags="")
        self.assertEqual(caps["verdict"], "unavailable")
        reason = notify_source.skip_reason()
        self.assertIsNotNone(reason)
        self.assertIn("no libdbus-1", reason)


class PrefixParseTests(unittest.TestCase):
    def test_the_prefix_is_the_parent_of_the_lib_directory(self):
        self.assertEqual(
            Path(notify_source._prefix_of_flags(
                "-IC:/msys64/ucrt64/include/dbus-1.0 "
                "-LC:/msys64/ucrt64/lib -ldbus-1")).name, "ucrt64")

    def test_flags_without_a_lib_directory_have_no_prefix(self):
        self.assertIsNone(notify_source._prefix_of_flags("-ldbus-1"))

    def test_the_undefined_symbol_is_what_a_failure_names(self):
        summary = notify_source._link_failure_summary(MISMATCH_OUTPUT)
        self.assertEqual(
            summary,
            "undefined reference to _setjmp, dbus_error_init")

    def test_a_silent_failure_says_so_instead_of_printing_nothing(self):
        self.assertEqual(notify_source._link_failure_summary(""),
                         "no output on either stream")

    def test_a_missing_header_is_quoted_over_compilation_terminated(self):
        output = ("probe.c:1:10: fatal error: dbus/dbus.h: No such file or "
                  "directory\ncompilation terminated.\n")
        self.assertEqual(notify_source._link_failure_summary(output),
                         "probe.c:1:10: fatal error: dbus/dbus.h: No such "
                         "file or directory")


if __name__ == "__main__":
    unittest.main()
