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

No test here needs libdbus-1 or a compiler: the probe is injected, and the
compiler search is answered by the fakes below.

    python -m unittest tests.test_c100_notification_harness_toolchain -v
"""
from __future__ import annotations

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


class VerdictWiringTests(unittest.TestCase):
    """The verdict the selector returns is what the end-to-end tests act on."""

    def setUp(self):
        saved = os.environ.get("CC")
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

    def test_a_broken_cc_is_never_a_skip(self):
        os.environ["CC"] = EXISTING_COMPILER
        with mock.patch.object(notify_source, "_probe_link",
                               lambda compiler, flags: (False, MISMATCH_OUTPUT)):
            caps = notify_source.capabilities()
        self.assertEqual(caps["verdict"], "broken")
        self.assertFalse(caps["available"])
        self.assertIn(EXISTING_COMPILER, caps["reason"])
        # None is what makes the module fail instead of skipping.
        self.assertIsNone(notify_source.skip_reason())

    def test_a_host_without_libdbus_skips_with_its_reason(self):
        os.environ.pop("CC", None)
        with mock.patch.object(notify_source, "_dbus_flags",
                               lambda pkg_config: ("", None)), \
                mock.patch.object(notify_source, "_gcc_in", lambda value: None), \
                mock.patch.object(notify_source, "_bin",
                                  lambda name: (EXISTING_COMPILER
                                                if name == "gcc" else
                                                "C:/fake/" + name + ".exe")):
            caps = notify_source.capabilities()
            reason = notify_source.skip_reason()
        self.assertEqual(caps["verdict"], "unavailable")
        self.assertIsNotNone(reason)
        self.assertIn("no libdbus-1", reason)

    def test_a_ready_host_reports_available_and_no_skip_reason(self):
        os.environ.pop("CC", None)
        with mock.patch.object(notify_source, "_probe_link",
                               lambda compiler, flags: (True, "")):
            caps = notify_source.capabilities()
            reason = notify_source.skip_reason()
        if caps["gcc"] is None:
            self.skipTest("no gcc on this host to select")
        self.assertEqual(caps["verdict"], "ready", caps["reason"])
        self.assertTrue(notify_source.available())
        self.assertIsNone(reason)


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
