"""Total quick-controls power mapping and the sysfs read bound.

Two independent defects produced the empty power row measured on the guest:

1. ``readBounded()`` compared ``QFileInfo::size()`` with a 16/32-byte cap.
   Real sysfs attributes report ``st_size`` 4096 (one page) while a battery
   status is five bytes (``"Full\\n"``), so BAT0 was rejected as
   ``file-too-large`` before any status was parsed.
2. The mapper knew only ``charging``/``discharging``. ``Full``,
   ``Not charging``, ``Unknown`` and firmware spellings all fell through to a
   blank row, and "no battery" was indistinguishable from "unrecognised".

These tests execute the same Qt-free C++ mapping block that ``main.cpp`` uses,
through a compiled C++17 harness, and assert the production source contracts
for the read bound and the self-test path. No compositor, QML, host probe or
real ``/sys`` read is involved.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
import shutil
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from tests.test_c100_subprocess_bounds import run_bounded
from tests.subtest_tables_support import assert_rows, require_values

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"
UCRT64_BIN = "C:/msys64/ucrt64/bin"

BLOCK_BEGIN = "// BEGIN POWER_STATUS_MAPPING_BLOCK"
BLOCK_END = "// END POWER_STATUS_MAPPING_BLOCK"

HARNESS_BODY = r"""
#include <cctype>
#include <cstdio>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

%(block)s

static std::string hexEncode(const std::string &value)
{
    static const char *digits = "0123456789abcdef";
    std::string out;
    for (const unsigned char c : value) {
        out.push_back(digits[c >> 4]);
        out.push_back(digits[c & 0x0f]);
    }
    return out;
}

static std::string hexDecode(const std::string &value)
{
    std::string out;
    for (std::size_t i = 0; i + 1 < value.size(); i += 2) {
        const auto digit = [](char c) -> int {
            if (c >= '0' && c <= '9') return c - '0';
            if (c >= 'a' && c <= 'f') return c - 'a' + 10;
            if (c >= 'A' && c <= 'F') return c - 'A' + 10;
            return 0;
        };
        out.push_back(static_cast<char>((digit(value[i]) << 4)
                                        | digit(value[i + 1])));
    }
    return out;
}

int main(int argc, char **argv)
{
    if (argc > 1 && std::string(argv[1]) == "--selftest")
        return canopy_power::selfTest();

    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream fields(line);
        std::string present, readable, known, percent, raw;
        if (!std::getline(fields, present, '\t')
                || !std::getline(fields, readable, '\t')
                || !std::getline(fields, known, '\t')
                || !std::getline(fields, percent, '\t')
                || !std::getline(fields, raw, '\t'))
            return 2;
        const canopy_power::Row row = canopy_power::mapBatteryStatus(
            present == "1", readable == "1",
            raw == "-" ? std::string() : hexDecode(raw),
            known == "1", std::stoi(percent));
        std::printf("%s\t%s\t%s\t%d\t%d\t%d\t%d\t%d\t%d\t%s\t%s\n",
                    row.state, row.token, row.label,
                    row.present ? 1 : 0, row.readable ? 1 : 0,
                    row.onBattery ? 1 : 0, row.onMains ? 1 : 0,
                    row.percentKnown ? 1 : 0, row.percent,
                    hexEncode(row.raw).c_str(), hexEncode(row.row).c_str());
    }
    return 0;
}
"""


def _compiler():
    for name in ("CXX", "CC"):
        explicit = os.environ.get(name)
        if explicit and shutil.which(explicit):
            return shutil.which(explicit)
    for candidate in ("g++", "clang++", "c++"):
        found = shutil.which(candidate)
        if found:
            return found
    for candidate in (UCRT64_BIN + "/g++.exe",
                      "C:/msys64/mingw64/bin/g++.exe"):
        if Path(candidate).is_file():
            return candidate
    return None


def _environment():
    env = dict(os.environ)
    if Path(UCRT64_BIN).is_dir():
        normalized = os.path.normcase(os.path.normpath(UCRT64_BIN))
        entries = [entry for entry in env.get("PATH", "").split(os.pathsep)
                   if entry
                   and os.path.normcase(os.path.normpath(entry)) != normalized]
        env["PATH"] = os.pathsep.join([UCRT64_BIN] + entries)
    return env


def _mapping_block():
    source = MAIN_CPP.read_text(encoding="utf-8")
    start = source.index(BLOCK_BEGIN)
    end = source.index(BLOCK_END) + len(BLOCK_END)
    return source[start:end]


def _function_body(source, signature, terminator):
    start = source.index(signature)
    end = source.index(terminator, start)
    return source[start:end]


def _hex(value):
    return value.encode("utf-8").hex()


class _CompiledMapping:
    """Compile once and drive arbitrary cases through the production block."""

    harness = None
    binary = None
    error = None

    @classmethod
    def compile(cls):
        compiler = _compiler()
        if compiler is None:
            cls.error = "no C++17 compiler available"
            return
        cls.directory = tempfile.TemporaryDirectory(prefix="canopy-power-")
        root = Path(cls.directory.name)
        harness = root / "power_matrix_harness.cpp"
        harness.write_text(
            HARNESS_BODY.replace("%(block)s", _mapping_block()),
            encoding="utf-8")
        binary = root / "power_matrix_harness.exe"
        completed = run_bounded(
            [compiler, "-std=c++17", "-O2", str(harness), "-o", str(binary)],
            300, label="power-matrix harness build", env=_environment())
        if completed.returncode != 0:
            cls.error = completed.stderr[-2000:]
            return
        cls.harness = harness
        cls.binary = binary

    @classmethod
    def row(cls, present=True, readable=True, raw="Full\n",
            percent=100):
        if cls.binary is None:
            raise unittest.SkipTest(
                "power mapping harness not compiled: %s" % cls.error)
        known = percent is not None
        payload = "\t".join((
            "1" if present else "0",
            "1" if readable else "0",
            "1" if known else "0",
            str(percent) if known else "-1",
            _hex(raw) or "-",
        )) + "\n"
        completed = run_bounded(
            [str(cls.binary)], 120, label="power-matrix row",
            input=payload, env=_environment())
        if completed.returncode != 0:
            raise AssertionError(
                "mapping harness failed: %s" % completed.stderr[-1000:])
        fields = completed.stdout.rstrip("\n").split("\t")
        if len(fields) != 11:
            raise AssertionError("unexpected harness output: %r"
                                 % completed.stdout)
        return {
            "state": fields[0],
            "token": fields[1],
            "label": fields[2],
            "present": fields[3] == "1",
            "readable": fields[4] == "1",
            "on_battery": fields[5] == "1",
            "on_mains": fields[6] == "1",
            "percent_known": fields[7] == "1",
            "percent": int(fields[8]),
            "raw": bytes.fromhex(fields[9]).decode("utf-8"),
            "row": bytes.fromhex(fields[10]).decode("utf-8"),
        }


def setUpModule():
    _CompiledMapping.compile()


class PowerStatusMatrixTests(unittest.TestCase):
    """Every kernel status, percentage edge and reader failure."""

    def assert_row(self, row, state, token, label, on_battery, on_mains,
                   percent, text, present=True):
        require_values(self, row, (
            ('state', state),
            ('token', token),
            ('label', label),
            ('present', present),
            ('on_battery', on_battery),
            ('on_mains', on_mains),
            ('percent', percent),
            ('row', text),
        ))

    def test_charging_maps_to_the_published_charging_row(self):
        row = _CompiledMapping.row(raw="Charging\n", percent=58)
        self.assert_row(row, "charging", "charging", "Charging",
                        False, True, 58, "Charging · 58%")
        self.assertEqual(row["raw"], "Charging")

    def test_discharging_maps_to_the_published_on_battery_row(self):
        row = _CompiledMapping.row(raw="Discharging\n", percent=87)
        self.assert_row(row, "discharging", "discharging", "On battery",
                        True, False, 87, "On battery · 87%")

    def test_full_at_100_percent_reads_full_and_on_mains(self):
        row = _CompiledMapping.row(raw="Full\n", percent=100)
        self.assert_row(row, "full", "unknown", "Full",
                        False, True, 100, "Full · 100%")
        self.assertEqual(row["raw"], "Full")

    def test_not_charging_is_present_but_idle_not_empty(self):
        row = _CompiledMapping.row(raw="Not charging\n", percent=60)
        self.assert_row(row, "not-charging", "unknown", "Not charging",
                        False, True, 60, "Not charging · 60%")
        self.assertTrue(row["present"])
        self.assertEqual(row["raw"], "Not charging")

    def test_kernel_unknown_is_an_explicit_unknown_row(self):
        row = _CompiledMapping.row(raw="Unknown\n", percent=50)
        self.assert_row(row, "unknown", "unknown", "Unknown",
                        False, False, 50, "Unknown · 50%")

    def test_unrecognised_status_carries_the_raw_string(self):
        row = _CompiledMapping.row(raw="Vendor trickle\n", percent=73)
        self.assert_row(row, "unrecognised", "unknown", "Unknown",
                        False, False, 73,
                        'Unknown battery status "Vendor trickle" · 73%')
        self.assertEqual(row["raw"], "Vendor trickle")

    def test_absent_battery_is_its_own_explicit_row(self):
        row = _CompiledMapping.row(present=False, readable=False, raw="",
                                   percent=None)
        self.assert_row(row, "absent", "unknown", "No battery",
                        False, False, -1, "No battery present", present=False)
        self.assertFalse(row["present"])
        self.assertFalse(row["readable"])

    def test_absent_and_unrecognised_are_not_confusable(self):
        absent = _CompiledMapping.row(present=False, readable=False, raw="",
                                      percent=None)
        odd = _CompiledMapping.row(raw="Vendor trickle\n", percent=73)
        self.assertNotEqual(absent["present"], odd["present"])
        self.assertNotEqual(absent["state"], odd["state"])
        self.assertNotEqual(absent["row"], odd["row"])
        self.assertEqual(absent["row"], "No battery present")
        self.assertIn("Vendor trickle", odd["row"])
        self.assertTrue(odd["row"].startswith("Unknown battery status"))

    def test_unreadable_status_file_keeps_presence_and_percentage(self):
        row = _CompiledMapping.row(readable=False, raw="", percent=41)
        self.assert_row(row, "unknown", "unknown", "Unknown",
                        False, False, 41,
                        "Battery present · 41% · status unreadable")
        self.assertFalse(row["readable"])

    def test_empty_status_file_is_explicit_not_charging(self):
        row = _CompiledMapping.row(raw="\n", percent=20)
        self.assert_row(row, "unknown", "unknown", "Unknown",
                        False, False, 20,
                        "Battery present · 20% · status empty")

    def test_nonprintable_status_is_unreadable_not_rendered(self):
        row = _CompiledMapping.row(raw="\x01Full", percent=20)
        self.assert_row(row, "unknown", "unknown", "Unknown",
                        False, False, 20,
                        "Battery present · 20% · status unreadable")
        self.assertFalse(row["readable"])
        self.assertEqual(row["raw"], "")

    def test_trailing_newline_is_trimmed(self):
        with_newline = _CompiledMapping.row(raw="Full\n", percent=100)
        without = _CompiledMapping.row(raw="Full", percent=100)
        assert_rows(self, (
            ("row", self.assertEqual, lambda: with_newline["row"], lambda: "Full · 100%"),
            ("row #2", self.assertEqual, lambda: with_newline["row"], lambda: without["row"]),
            ("state", self.assertEqual, lambda: with_newline["state"], lambda: "full"),
        ))

    def test_surrounding_whitespace_is_trimmed(self):
        row = _CompiledMapping.row(raw="  Full  \n", percent=100)
        require_values(self, row, (
            ('state', "full"),
            ('raw', "Full"),
            ('row', "Full · 100%"),
        ))

    def test_internal_whitespace_is_collapsed(self):
        row = _CompiledMapping.row(raw="Not  charging\n", percent=60)
        require_values(self, row, (
            ('state', "not-charging"),
            ('raw', "Not charging"),
            ('row', "Not charging · 60%"),
        ))

    def test_status_match_is_case_insensitive(self):
        row = _CompiledMapping.row(raw="fUlL\n", percent=100)
        self.assertEqual(row["state"], "full")
        self.assertEqual(row["row"], "Full · 100%")

    def test_charging_percentage_edges(self):
        for percent in (0, 1, 99, 100):
            with self.subTest(percent=percent):
                row = _CompiledMapping.row(raw="Charging\n", percent=percent)
                self.assertEqual(row["percent"], percent)
                self.assertEqual(row["row"], "Charging · %d%%" % percent)
                self.assertFalse(row["on_battery"])
                self.assertTrue(row["on_mains"])

    def test_full_percentage_edges(self):
        for percent in (0, 1, 99, 100):
            with self.subTest(percent=percent):
                row = _CompiledMapping.row(raw="Full\n", percent=percent)
                self.assertEqual(row["percent"], percent)
                self.assertEqual(row["row"], "Full · %d%%" % percent)
                self.assertFalse(row["on_battery"])
                self.assertTrue(row["on_mains"])

    def test_not_charging_percentage_edges(self):
        for percent in (0, 1, 99, 100):
            with self.subTest(percent=percent):
                row = _CompiledMapping.row(raw="Not charging\n",
                                           percent=percent)
                self.assertEqual(row["percent"], percent)
                self.assertEqual(row["row"], "Not charging · %d%%" % percent)

    def test_unknown_percentage_edges(self):
        for percent in (0, 1, 99, 100):
            with self.subTest(percent=percent):
                row = _CompiledMapping.row(raw="Unknown\n", percent=percent)
                self.assertEqual(row["percent"], percent)
                self.assertEqual(row["row"], "Unknown · %d%%" % percent)

    def test_missing_percentage_omits_the_suffix(self):
        row = _CompiledMapping.row(raw="Full\n", percent=None)
        self.assertFalse(row["percent_known"])
        assert_rows(self, (
            ("percent", self.assertEqual, lambda: row["percent"], lambda: -1),
            ("row", self.assertEqual, lambda: row["row"], lambda: "Full"),
            ("state", self.assertEqual, lambda: row["state"], lambda: "full"),
        ))

    def test_out_of_range_percentage_is_not_trusted(self):
        for percent in (-1, 101, 150):
            with self.subTest(percent=percent):
                row = _CompiledMapping.row(raw="Full\n", percent=percent)
                self.assertFalse(row["percent_known"])
                self.assertEqual(row["percent"], -1)
                self.assertEqual(row["row"], "Full")

    def test_only_discharging_is_on_battery(self):
        cases = (("Charging\n", False), ("Discharging\n", True),
                 ("Full\n", False), ("Not charging\n", False),
                 ("Unknown\n", False), ("Vendor\n", False))
        for raw, expected in cases:
            with self.subTest(raw=raw.strip()):
                row = _CompiledMapping.row(raw=raw, percent=50)
                self.assertEqual(row["on_battery"], expected)

    def test_mains_states_are_charging_full_and_not_charging(self):
        for raw in ("Charging\n", "Full\n", "Not charging\n"):
            with self.subTest(raw=raw.strip()):
                self.assertTrue(_CompiledMapping.row(raw=raw, percent=50)
                                ["on_mains"])
        for raw in ("Discharging\n", "Unknown\n", "Vendor\n"):
            with self.subTest(raw=raw.strip()):
                self.assertFalse(_CompiledMapping.row(raw=raw, percent=50)
                                 ["on_mains"])

    def test_every_status_has_a_non_empty_row_and_percentage(self):
        cases = ("Charging\n", "Discharging\n", "Full\n", "Not charging\n",
                 "Unknown\n", "Vendor\n")
        rows = []
        for raw in cases:
            with self.subTest(raw=raw.strip()):
                row = _CompiledMapping.row(raw=raw, percent=47)
                self.assertTrue(row["row"])
                self.assertIn("47%", row["row"])
                rows.append(row["row"])
        self.assertEqual(len(rows), len(set(rows)),
                         "each status must be distinguishable")

    def test_tokens_stay_inside_the_published_qml_vocabulary(self):
        for raw in ("Charging\n", "Discharging\n", "Full\n", "Not charging\n",
                    "Unknown\n", "Vendor\n"):
            with self.subTest(raw=raw.strip()):
                self.assertIn(_CompiledMapping.row(raw=raw, percent=50)
                              ["token"], {"charging", "discharging", "unknown"})

    def test_charging_and_discharging_rows_are_byte_identical_to_before(self):
        # The pre-change mapper produced these exact two rows; no new wording
        # or percentage formatting may leak into them.
        self.assertEqual(
            _CompiledMapping.row(raw="Charging\n", percent=58)["row"],
            "Charging · 58%")
        self.assertEqual(
            _CompiledMapping.row(raw="Discharging\n", percent=87)["row"],
            "On battery · 87%")

    def test_self_test_path_reports_every_case_passing(self):
        if _CompiledMapping.binary is None:
            raise unittest.SkipTest(
                "power mapping harness not compiled: %s" % _CompiledMapping.error)
        completed = run_bounded(
            [str(_CompiledMapping.binary), "--selftest"], 120,
            label="power-matrix self-test", env=_environment())
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("POWER_STATUS_MATRIX_SELF_TEST_PASS", completed.stdout)
        cases = int(completed.stdout.rsplit("cases=", 1)[1].strip())
        self.assertGreaterEqual(cases, 16)


class ReadBoundRegressionTests(unittest.TestCase):
    """The sysfs st_size trap and the no-compositor self-test wiring."""

    @classmethod
    def setUpClass(cls):
        cls.source = MAIN_CPP.read_text(encoding="utf-8")
        start = cls.source.index("class QuickControlsHostStatusBackend final")
        end = cls.source.index("\n};", start)
        cls.backend = cls.source[start:end]

    def test_read_bound_does_not_compare_reported_stat_size(self):
        body = _function_body(self.source, "static QString readBounded(",
                              "\n    static QStringList listBounded(")
        self.assertNotIn("info.size()", body)
        self.assertNotIn("QFileInfo::size", body)
        self.assertIn("readDeviceBounded(file, limit, reason)", body)
        # The wrapper owns the four open-time states and nothing else. A stat
        # for a byte count, or a read of its own, would be a second copy of the
        # limit rule that the delegation exists to prevent.
        self.assertNotIn(".size()", body)
        self.assertNotIn(".read(", body)
        self.assertIn("file.close()", body)
        # Absence is decided before file-ness: swap them and a missing path
        # stops naming itself missing, which a caller cannot tell apart from
        # a device node it may not read.
        self.assertLess(body.index('QStringLiteral("file-absent")'),
                        body.index('QStringLiteral("not-regular-file")'))
        self.assertLess(body.index("if (!info.exists())"),
                        body.index("if (!info.isFile())"))
        # The four failure states stay four and stay named: a caller
        # must tell absent from unreadable from malformed.
        for token in ("file-absent", "not-regular-file",
                      "file-unreadable"):
            with self.subTest(token=token):
                self.assertEqual(
                    body.count('QStringLiteral("%s")' % token), 1)
        # One implementation in prototype/classic/, not one per file that reads
        # a path: a second copy is the drift this contract forbids.
        carriers = [path.name for path in sorted(MAIN_CPP.parent.rglob("*"))
                    if path.suffix in {".cpp", ".h"}
                    and "static QString readBounded("
                    in path.read_text(encoding="utf-8", errors="replace")]
        self.assertEqual(carriers, ["main.cpp"])
        self.assertEqual(self.source.count("static QString readBounded("), 1)

    def test_read_bound_bounds_the_bytes_actually_read(self):
        body = _function_body(self.source, "static QString readDeviceBounded(",
                              "\n    static QString readBounded(")
        self.assertIn("device.read(limit + 1)", body)
        self.assertIn("data.size() > limit", body)
        # Compared with the bytes the read returned, never with a
        # device-reported size before the read: that gate is the defect.
        self.assertGreater(body.index("data.size() > limit"),
                           body.index("device.read(limit + 1)"))
        self.assertNotIn("device.size()", body)
        # One owner for the bound: nobody else in the file reads a device.
        self.assertEqual(self.source.count("device.read(limit + 1)"), 1)
        # An over-limit read is truncation with a usable prefix, not a
        # file-too-large refusal: the caller decides what the bytes can carry.
        self.assertIn('QStringLiteral("truncated")', body)
        self.assertNotIn('QStringLiteral("file-too-large")', body)
        self.assertIn("data.left(", body)
        self.assertIn("fromLatin1(kept)", body)
        # Non-printable bytes are a named state, not a parsed value.
        self.assertIn('QStringLiteral("malformed-content")', body)
        # A stale reason would make a clean read look truncated: the delegate
        # clears it before it names the state.
        self.assertIn("reason->clear()", body)
        self.assertLess(body.index("reason->clear()"),
                        body.index('QStringLiteral("truncated")'))
        # Truncation is a state that carries bytes. The prefix still comes
        # back; an empty return here is the refusal this change removed.
        self.assertNotIn("return QString();",
                         body[body.index("if (truncated)"):])

    def test_truncation_is_a_state_not_a_failure(self):
        predicate = _function_body(self.source, "static bool readFailed(",
                                   "\n    static QStringList listBounded(")
        self.assertIn('reason != QStringLiteral("truncated")', predicate)
        self.assertIn("!reason.isEmpty()", predicate)
        # A single token may use its prefix, so its reader decides with the
        # predicate. A whole-file table may not: see the retry test below.
        for variable in ("typeReason", "capacityReason", "statusReason"):
            with self.subTest(variable=variable):
                self.assertIn("readFailed(%s)" % variable, self.source)
                self.assertNotIn("!%s.isEmpty()" % variable, self.source)

    def test_truncated_whole_file_reads_retry_once_at_a_stated_ceiling(self):
        # /proc/net/route and /proc/asound/cards are regenerated whole on open,
        # so one re-read at a larger bound is a fresh snapshot. A still-cut
        # retry is unobserved: never a status, never a row skipped as a value.
        for signature, path, limit, ceiling, constant in (
                ("Reading probeNetwork() const", "/proc/net/route", "8192",
                 "constexpr qint64 kRouteRetryLimit = 1024 * 1024;",
                 "kRouteRetryLimit"),
                ("Reading probeAudio() const", "/proc/asound/cards", "4096",
                 "constexpr qint64 kCardsRetryLimit = 64 * 1024;",
                 "kCardsRetryLimit")):
            with self.subTest(probe=signature):
                body = _function_body(self.source, signature, "\n    Reading probe")
                self.assertEqual(body.count('QStringLiteral("%s")' % path), 2)
                self.assertIn("), %s, &reason)" % limit, body)
                self.assertIn(ceiling, body)
                # Declared and used: a retry at the bound that just
                # truncated leaves a large table unobserved forever.
                self.assertEqual(body.count(constant), 2)
                # Truncation is a reason, never a rendered status token.
                self.assertNotIn('status = QStringLiteral("truncated")',
                                 body)
                self.assertEqual(
                    body.count('reason == QStringLiteral("truncated")'), 1)
                self.assertEqual(body.count("reason.clear()"), 1)
                self.assertNotIn("readFailed(reason)", body)
                guard = body.index("if (!reason.isEmpty())")
                self.assertLess(guard, body.index("static const QRegularExpression"))
                self.assertIn("return unavailable();", body[guard:][:80])

    def test_every_read_call_site_decides_with_its_reason(self):
        # A single token may use its prefix, so its reader decides with
        # readFailed(); a whole-file table gates on the reason itself above.
        # A new read that ignores its reason is the truncation defect again.
        calls = re.findall(r"readBounded\(\s*[^;]*?&(\w+)\)", self.source,
                           re.DOTALL)
        self.assertTrue(calls)
        for variable in calls:
            with self.subTest(variable=variable):
                self.assertTrue(
                    "readFailed(%s)" % variable in self.source
                    or "!%s.isEmpty()" % variable in self.source,
                    "%s never decides on the reason it was given" % variable)

    def test_status_and_capacity_caps_match_five_byte_sysfs_content(self):
        # Guest shape: "Full\n" is 5 bytes; "100\n" is 4 bytes. Both fit the
        # 32/16-byte caps once st_size (4096) is no longer trusted.
        assert_rows(self, (
            ("len(b\"Full\n\")", self.assertEqual, lambda: len(b"Full\n"), lambda: 5),
            ("len(b\"100\n\")", self.assertEqual, lambda: len(b"100\n"), lambda: 4),
            ("QStringLiteral(\"/status\"), 32", self.assertIn, lambda: 'QStringLiteral("/status"), 32', lambda: self.backend),
            ("QStringLiteral(\"/capacity\"), 16", self.assertIn, lambda: 'QStringLiteral("/capacity"), 16', lambda: self.backend),
        ))

    def test_self_test_simulates_a_page_sized_sysfs_attribute(self):
        body = _function_body(self.source, "static bool selfTestReadBound()",
                              "\n    }\n\nprivate:")
        self.assertIn("size() const override { return 4096; }", body)
        self.assertIn('QByteArrayLiteral("Full\\n")', body)
        # setData() only stores the bytes; a QBuffer reads nothing until it is
        # open, and a self-test that never opens it fails with
        # "device not open" before it proves the read bound.
        self.assertIn("shortDevice.open(QIODevice::ReadOnly)", body)
        self.assertIn("longDevice.open(QIODevice::ReadOnly)", body)
        self.assertLess(body.index("shortDevice.open(QIODevice::ReadOnly)"),
                        body.index("readDeviceBounded(shortDevice"))
        # The long page-sized device yields its 32-byte prefix and says so.
        assert_rows(self, (
            ("readDeviceBounded(shortDevice, 32, &reason)", self.assertIn, lambda: "readDeviceBounded(shortDevice, 32, &reason)", lambda: body),
            ("reason != QStringLiteral(\"truncated\")", self.assertIn, lambda: 'reason != QStringLiteral("truncated")', lambda: body),
            ("truncated.size() != 32", self.assertIn, lambda: "truncated.size() != 32", lambda: body),
        ))

    def test_power_matrix_self_test_runs_before_qguiandapp(self):
        main_start = self.source.index("int main(int argc, char *argv[]) {")
        main = self.source[main_start:]
        flag = main.index("--self-test-quick-controls-power-matrix")
        gui = main.index("QGuiApplication app(argc, argv);")
        self.assertLess(flag, gui)
        self.assertIn("canopy_power::selfTest()", main)
        self.assertIn("QuickControlsHostStatusBackend::selfTestReadBound()",
                      main)

    def test_probe_power_uses_the_total_mapper(self):
        probe = _function_body(self.source, "Reading probePower() const",
                               "\n    Reading probeSession() const")
        # A truncated status read still yields usable bytes, so the mapper is
        # told readable when readFailed() is false, not when reason is empty.
        assert_rows(self, (
            ("canopy_power::mapBatteryStatus(", self.assertIn, lambda: "canopy_power::mapBatteryStatus(", lambda: probe),
            ("!readFailed(statusReason)", self.assertIn, lambda: "!readFailed(statusReason)", lambda: probe),
            ("statusReason.isEmpty()", self.assertNotIn, lambda: "statusReason.isEmpty()", lambda: probe),
            ("rawStatus == QStringLiteral(\"charging\")", self.assertNotIn, lambda: 'rawStatus == QStringLiteral("charging")', lambda: probe),
            ("rawStatus == QStringLiteral(\"discharging\")", self.assertNotIn, lambda: 'rawStatus == QStringLiteral("discharging")', lambda: probe),
        ))

    def test_probe_power_keeps_presence_when_capacity_is_unreadable(self):
        probe = _function_body(self.source, "Reading probePower() const",
                               "\n    Reading probeSession() const")
        # A capacity failure must not return early as "no battery".
        capacity = probe[probe.index("capacityReason"):]
        capacity = capacity[:capacity.index("statusReason")]
        assert_rows(self, (
            ("return unavailable();", self.assertNotIn, lambda: "return unavailable();", lambda: capacity),
            ("percentKnown", self.assertIn, lambda: "percentKnown", lambda: capacity),
            ("mapBatteryStatus(", self.assertIn, lambda: "mapBatteryStatus(", lambda: probe),
        ))

    def test_view_exposes_the_total_power_metadata(self):
        view_start = self.backend.index(
            "Q_INVOKABLE QVariantMap view(const QString &domain) const")
        view = self.backend[view_start:self.backend.index("\nsignals:", view_start)]
        for key in ("power_present", "power_state", "power_state_label",
                    "power_row", "power_raw_status", "power_on_battery",
                    "power_on_mains"):
            with self.subTest(key=key):
                self.assertIn('QStringLiteral("%s")' % key, view)

    def test_python_provider_never_bounds_by_reported_stat_size(self):
        # The Python provider reads with os.read(limit + 1), so it was not the
        # rejecting layer. Prove it survives a 4096-byte st_size report.
        from canopy_features.quick_controls import host_status_provider

        with tempfile.TemporaryDirectory(prefix="canopy-sysfs-") as tmp:
            path = Path(tmp) / "status"
            path.write_bytes(b"Full\n")
            fake = SimpleNamespace(st_mode=stat.S_IFREG, st_size=4096)
            with mock.patch.object(host_status_provider.os, "stat",
                                   return_value=fake), \
                    mock.patch.object(host_status_provider.os, "fstat",
                                      return_value=fake):
                self.assertEqual(host_status_provider._read(str(path), 32),
                                 "Full\n")
        source = Path(host_status_provider.__file__).read_text(encoding="utf-8")
        assert_rows(self, (
            ("st_size >", self.assertNotIn, lambda: "st_size >", lambda: source),
            ("pre.st_size", self.assertNotIn, lambda: "pre.st_size", lambda: source),
            ("os.read(descriptor, limit + 1 - total)", self.assertIn, lambda: "os.read(descriptor, limit + 1 - total)", lambda: source),
        ))


if __name__ == "__main__":
    unittest.main()
