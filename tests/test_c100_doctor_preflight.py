"""Tests for the merge-train preflight: five gates, one line each.

The preflight exists so a broken trunk is found before the merge train examines
twelve pull requests against it. These tests pin the two properties that make
it worth running:

* every gate reports PASS, WARN or FAIL *by name* - a gate that cannot run, or
  whose subject file is missing, is a FAIL and never a skip;
* the replay of ``df390347`` (the trunk that carried a conflict-marked
  ``rust.yml``) is a FAIL that names the file and the three line numbers, while
  a WARN keeps the exit code at zero.

Fixtures are synthetic trees under a temporary directory, except the replay
bytes, which are the real 5,442-byte file from that commit stored base64 - it
is stored encoded precisely so this repository's own conflict gate can keep
scanning the tree that contains the fixture.
"""
from __future__ import annotations

import base64
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "qa"))

import doctor_preflight as preflight  # noqa: E402

REPLAY = ROOT / "tests" / "fixtures" / "doctor_preflight" / "rust_yml_df390347.b64"

READ_BOUND_OK = """\
// The bounded read: the decision uses the bytes returned, not st_size.
class HostStatusProbe {
    static QString readBounded(const QString &path, qint64 limit,
                               QString *reason) {
        const QFileInfo info(path);
        if (!info.exists()) {
            *reason = QStringLiteral("file-absent");
            return QString();
        }
        if (!info.isFile()) {
            *reason = QStringLiteral("not-regular-file");
            return QString();
        }
        QFile file(path);
        if (!file.open(QIODevice::ReadOnly)) {
            *reason = QStringLiteral("file-unreadable");
            return QString();
        }
        const QByteArray data = file.read(limit + 1);
        file.close();
        if (data.size() > limit) {
            *reason = QStringLiteral("truncated");
        }
        return QString::fromLatin1(data);
    }
};
"""

READ_BOUND_STAT_GATE = READ_BOUND_OK.replace(
    "        QFile file(path);",
    "        if (info.size() > limit) {\n"
    "            *reason = QStringLiteral(\"file-too-large\");\n"
    "            return QString();\n"
    "        }\n"
    "        QFile file(path);")

READ_BOUND_UNBOUNDED = READ_BOUND_OK.replace(
    "const QByteArray data = file.read(limit + 1);",
    "const QByteArray data = file.readAll();")

READ_BOUND_NO_HELPER = "int main() { return 0; }\n"

# The shape this repository actually ships: the wrapper owns the path checks
# and the open, and hands the open device to the one function that owns the
# limit rule. Neither function transcribes the other's job.
READ_BOUND_DELEGATED = """\
// The path is opened once; the read bound is one function down.
class HostStatusProbe {
    static QString readDeviceBounded(QIODevice &device, qint64 limit,
                                     QString *reason) {
        const QByteArray data = device.read(limit + 1);
        if (data.size() > limit) {
            *reason = QStringLiteral("file-too-large");
            return QString();
        }
        return QString::fromLatin1(data);
    }

    static QString readBounded(const QString &path, qint64 limit,
                               QString *reason) {
        const QFileInfo info(path);
        if (!info.exists()) {
            *reason = QStringLiteral("file-absent");
            return QString();
        }
        QFile file(path);
        if (!file.open(QIODevice::ReadOnly)) {
            *reason = QStringLiteral("file-unreadable");
            return QString();
        }
        return readDeviceBounded(file, limit, reason);
    }
};
"""

READ_BOUND_DELEGATED_UNBOUNDED = READ_BOUND_DELEGATED.replace(
    "const QByteArray data = device.read(limit + 1);",
    "const QByteArray data = device.readAll();")

READ_BOUND_DELEGATED_STAT_GATE = READ_BOUND_DELEGATED.replace(
    "        QFile file(path);",
    "        if (info.size() > limit) {\n"
    "            *reason = QStringLiteral(\"file-too-large\");\n"
    "            return QString();\n"
    "        }\n"
    "        QFile file(path);")

READ_BOUND_DELEGATION_CYCLE = """\
static QString readBounded(const QString &path, qint64 limit,
                           QString *reason) {
    const QFileInfo info(path);
    return readDeviceBounded(path, limit, reason);
}

static QString readDeviceBounded(const QString &path, qint64 limit,
                                 QString *reason) {
    return readBounded(path, limit, reason);
}
"""

OVERLAY_MAIN = """\
static const QStringList &classicOverlayOrder() {
    static const QStringList order{
        QStringLiteral("menu"),
        QStringLiteral("launcher"),
        QStringLiteral("settings")
    };
    return order;
}

static int classicOverlayZ(const QString &id) {
    const int rank = classicOverlayRank(id);
    if (rank == 0)
        return 0;
    return 100 + (classicOverlayOrder().size() - rank);
}

static const ClassicOverlayEntry kClassicOverlayItems[] = {
    {"canopyApplicationLauncher", "launcher"},
    {"canopySettingsPanel", "settings"}
};
"""

MAIN_QML = """\
Item {
    id: root
    LauncherOverlay {
        id: appLauncher
        anchors.fill: parent
        z: 20
    }
    NotificationCenter {
        id: notificationCenter
        anchors.fill: parent
        z: 101
    }
}
"""

LAUNCHER_QML = 'Item {\n    objectName: "canopyApplicationLauncher"\n}\n'
SETTINGS_QML = 'Item {\n    objectName: "canopySettingsPanel"\n}\n'
CENTER_QML = 'Item {\n    objectName: "canopyNotificationCenterOverlay"\n}\n'

STUB_DOCTOR = """\
import json
import sys

REPORT = {
    "tool": "canopy-doctor",
    "verdict": "%(verdict)s",
    "counts": {"PASS": %(passed)d, "WARN": %(warned)d, "FAIL": %(failed)d},
    "checks": %(checks)s,
}
print(json.dumps(REPORT))
sys.exit(%(code)d)
"""

STUB_GUARD = """\
import hashlib
from pathlib import Path

PIN = ("%(sha)s", %(size)d)
RELATIVE = "%(relative)s"


def check(root, pins=None):
    selected = pins if pins is not None else {RELATIVE: PIN}
    problems = []
    for relative, (expected, size) in selected.items():
        path = Path(root) / relative
        if not path.is_file():
            problems.append("missing protected file: " + relative)
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            problems.append("SHA-256 mismatch: " + relative)
        elif len(data) != size:
            problems.append("wrong byte count: " + relative)
    return {"status": "FAIL" if problems else "PASS",
            "pin_tip_commit": "", "checked_files": len(selected),
            "problems": problems, "files": []}
"""


def build_tree(case, files):
    directory = tempfile.TemporaryDirectory()
    case.addCleanup(directory.cleanup)
    root = Path(directory.name)
    for relative, content in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8", newline="")
    return root


def clean_tree(case, **overrides):
    """A tree where all five gates pass, with any file replaced by keyword."""
    import hashlib

    asset = b"pinned bytes\n"
    files = {
        "README.md": "# Canopy\n",
        "tools/doctor.py": STUB_DOCTOR % {
            "verdict": "PASS", "passed": 3, "warned": 0, "failed": 0,
            "checks": [], "code": 0},
        "tools/protected_asset_guard.py": STUB_GUARD % {
            "sha": hashlib.sha256(asset).hexdigest(), "size": len(asset),
            "relative": "asset.bin"},
        "asset.bin": asset,
        "prototype/classic/main.cpp": READ_BOUND_OK + "\n" + OVERLAY_MAIN,
        "prototype/classic/Main.qml": MAIN_QML,
        "prototype/classic/LauncherOverlay.qml": LAUNCHER_QML,
        "prototype/classic/SettingsPanel.qml": SETTINGS_QML,
        "prototype/classic/NotificationCenter.qml": CENTER_QML,
    }
    files.update(overrides)
    return build_tree(case, files)


class ConflictMarkerGateTests(unittest.TestCase):
    def test_clean_tree_passes(self):
        root = build_tree(self, {"README.md": "# Canopy\n", "src/a.cpp": "int x;\n"})
        result = preflight.check_conflict_markers(root)
        self.assertEqual(result.status, preflight.PASS)
        self.assertIn("no conflict document", result.detail)

    def test_replay_of_df390347_names_the_file_and_the_three_lines(self):
        document = base64.decodebytes(REPLAY.read_bytes())
        root = build_tree(self, {".github/workflows/rust.yml": document})
        result = preflight.check_conflict_markers(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn(".github/workflows/rust.yml:1,84,167", result.detail)
        self.assertEqual(len(result.evidence), 3)
        self.assertIn("<<<<<<< HEAD", result.evidence[0])
        self.assertIn(">>>>>>> origin/integration/canopy-plasma6-20261127",
                      result.evidence[2])

    def test_a_fenced_quotation_of_a_conflict_is_not_a_conflict(self):
        document = ("# Merge sample\n\n```text\n"
                    "<<<<<<< HEAD\nname: a\n=======\nname: b\n"
                    ">>>>>>> origin/trunk\n```\n")
        root = build_tree(self, {"docs/sample.md": document})
        self.assertEqual(preflight.check_conflict_markers(root).status,
                         preflight.PASS)

    def test_a_markdown_setext_underline_is_not_a_conflict(self):
        root = build_tree(self, {"docs/notes.md": "Release Notes\n=======\n\nBody.\n"})
        self.assertEqual(preflight.check_conflict_markers(root).status,
                         preflight.PASS)

    def test_a_tree_with_no_files_fails_closed(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        result = preflight.check_conflict_markers(Path(directory.name))
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("no files", result.detail)

    def test_the_live_tree_has_no_conflict_documents(self):
        result = preflight.check_conflict_markers(ROOT)
        self.assertEqual(result.status, preflight.PASS, result.detail)


class PinFreshnessGateTests(unittest.TestCase):
    def test_matching_bytes_pass(self):
        result = preflight.check_pin_freshness(clean_tree(self))
        self.assertEqual(result.status, preflight.PASS, result.detail)
        self.assertIn("1/1", result.detail)

    def test_wrong_bytes_fail_and_name_the_file(self):
        root = clean_tree(self, **{"asset.bin": b"different bytes\n"})
        result = preflight.check_pin_freshness(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("asset.bin", result.detail)
        self.assertTrue(result.evidence)

    def test_a_missing_manifest_is_a_named_fail_not_a_skip(self):
        root = build_tree(self, {"asset.bin": b"pinned bytes\n"})
        result = preflight.check_pin_freshness(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("tools/protected_asset_guard.py", result.detail)

    def test_the_live_pins_match_their_bytes(self):
        result = preflight.check_pin_freshness(ROOT)
        self.assertEqual(result.status, preflight.PASS, result.detail)
        self.assertIn("12/12", result.detail)


class ReadBoundGateTests(unittest.TestCase):
    def test_the_contract_shape_passes(self):
        root = build_tree(self, {"prototype/classic/main.cpp": READ_BOUND_OK})
        result = preflight.check_read_bound(root)
        self.assertEqual(result.status, preflight.PASS, result.detail)
    # One row per former sibling method; the label is that method's name.
    READ_BOUND_REFUSAL_ROWS = (
        # label, tree the check runs over, expected status, needle in the detail
        ('test_a_missing_helper_is_a_named_fail',
         {"prototype/classic/main.cpp": READ_BOUND_NO_HELPER},
         preflight.FAIL, "readBounded"),
        ('test_an_unbounded_read_fails',
         {"prototype/classic/main.cpp": READ_BOUND_UNBOUNDED},
         preflight.FAIL, "no limit"),
        ('test_a_missing_source_is_a_named_fail',
         {"README.md": "# Canopy\n"}, preflight.FAIL,
         "prototype/classic/main.cpp"),
    )

    def test_read_bound_refusal_rows(self):
        for label, files, status, needle in self.READ_BOUND_REFUSAL_ROWS:
            with self.subTest(label):
                result = preflight.check_read_bound(build_tree(self, files))
                self.assertEqual(result.status, status)
                self.assertIn(needle, result.detail)

    def test_a_stat_size_gate_is_a_warn_at_its_line(self):
        root = build_tree(self, {"prototype/classic/main.cpp": READ_BOUND_STAT_GATE})
        result = preflight.check_read_bound(root)
        self.assertEqual(result.status, preflight.WARN)
        self.assertIn("QFileInfo::size()", result.detail)
        self.assertIn("#1035", result.detail)
        line = READ_BOUND_STAT_GATE.splitlines().index(
            "        if (info.size() > limit) {") + 1
        self.assertIn("prototype/classic/main.cpp:%d" % line, result.detail)




    def test_the_delegated_shape_passes_and_names_the_delegate(self):
        root = build_tree(self, {"prototype/classic/main.cpp": READ_BOUND_DELEGATED})
        result = preflight.check_read_bound(root)
        self.assertEqual(result.status, preflight.PASS, result.detail)
        # The PASS has to say where the rule lives, or a reviewer cannot check
        # the path the gate followed.
        self.assertIn("readDeviceBounded", result.detail)
        self.assertIn("limit + 1", result.detail)

    def test_a_delegate_that_reads_everything_still_fails(self):
        root = build_tree(
            self, {"prototype/classic/main.cpp": READ_BOUND_DELEGATED_UNBOUNDED})
        result = preflight.check_read_bound(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("no limit", result.detail)

    def test_a_stat_size_gate_inside_the_delegate_still_warns(self):
        root = build_tree(
            self, {"prototype/classic/main.cpp": READ_BOUND_DELEGATED_STAT_GATE})
        result = preflight.check_read_bound(root)
        self.assertEqual(result.status, preflight.WARN)
        self.assertIn("QFileInfo::size()", result.detail)
        # The line the WARN names is the one inside the function that owns the
        # rule, not the wrapper's signature.
        line = READ_BOUND_DELEGATED_STAT_GATE.splitlines().index(
            "        if (info.size() > limit) {") + 1
        self.assertIn("prototype/classic/main.cpp:%d" % line, result.detail)

    def test_a_delegation_cycle_is_a_named_fail_not_a_hang(self):
        root = build_tree(
            self, {"prototype/classic/main.cpp": READ_BOUND_DELEGATION_CYCLE})
        result = preflight.check_read_bound(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("never compares the bytes returned", result.detail)

    def test_the_live_tree_is_pass_or_a_named_warn(self):
        result = preflight.check_read_bound(ROOT)
        self.assertIn(result.status, (preflight.PASS, preflight.WARN), result.detail)
        if result.status == preflight.WARN:
            self.assertIn("#1035", result.detail)


class OverlayRegistryGateTests(unittest.TestCase):
    def test_one_order_and_matching_qml_pass(self):
        result = preflight.check_overlay_registry(clean_tree(self))
        self.assertEqual(result.status, preflight.PASS, result.detail)
        self.assertIn("2 overlays", result.detail)

    def test_a_registered_overlay_without_qml_carrier_fails(self):
        root = clean_tree(self, **{"prototype/classic/SettingsPanel.qml": ""})
        result = preflight.check_overlay_registry(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("canopySettingsPanel", result.detail)

    def test_a_second_stacking_authority_fails(self):
        main_qml = MAIN_QML.replace(
            "    NotificationCenter {",
            "    QuickControlsOverlay {\n        z: 120\n    }\n    NotificationCenter {")
        root = clean_tree(self, **{"prototype/classic/Main.qml": main_qml})
        result = preflight.check_overlay_registry(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("z: 120", result.detail)

    def test_the_order_and_the_registry_must_agree(self):
        broken = OVERLAY_MAIN.replace(
            '        QStringLiteral("settings")\n', "")
        root = clean_tree(self, **{
            "prototype/classic/main.cpp": READ_BOUND_OK + "\n" + broken})
        result = preflight.check_overlay_registry(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("disagree", result.detail)

    def test_the_live_registry_passes(self):
        result = preflight.check_overlay_registry(ROOT)
        self.assertEqual(result.status, preflight.PASS, result.detail)


class DoctorGateTests(unittest.TestCase):
    def test_a_warn_report_is_warn_and_exits_zero(self):
        root = clean_tree(self, **{"tools/doctor.py": STUB_DOCTOR % {
            "verdict": "WARN", "passed": 2, "warned": 1, "failed": 0,
            "checks": [{"check": "rust", "status": "WARN",
                        "detail": "cargo not found"}], "code": 0}})
        results = preflight.run_preflight(root)
        doctor = next(row for row in results if row.name == "doctor")
        self.assertEqual(doctor.status, preflight.WARN)
        self.assertIn("rust", doctor.detail)
        self.assertEqual(preflight.exit_code(results), 0)

    def test_a_missing_doctor_is_a_named_fail_not_a_skip(self):
        root = build_tree(self, {"README.md": "# Canopy\n"})
        result = preflight.check_doctor(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("tools/doctor.py", result.detail)

    def test_a_failing_doctor_row_fails_the_gate(self):
        root = build_tree(self, {"tools/doctor.py": STUB_DOCTOR % {
            "verdict": "FAIL", "passed": 2, "warned": 0, "failed": 1,
            "checks": [{"check": "cmake", "status": "FAIL",
                        "detail": "cmake not found"}], "code": 1}})
        result = preflight.check_doctor(root)
        self.assertEqual(result.status, preflight.FAIL)
        self.assertIn("cmake not found", result.detail)

    def test_a_gate_that_crashes_is_a_named_fail(self):
        def explode(_root):
            raise RuntimeError("boom")

        original = preflight.GATES
        preflight.GATES = (("exploding", explode),)
        self.addCleanup(setattr, preflight, "GATES", original)
        results = preflight.run_preflight(ROOT)
        self.assertEqual([row.name for row in results], ["exploding"])
        self.assertEqual(results[0].status, preflight.FAIL)
        self.assertIn("gate crashed", results[0].detail)


class PreflightReportTests(unittest.TestCase):
    def test_a_clean_tree_passes_and_exits_zero(self):
        results = preflight.run_preflight(clean_tree(self))
        self.assertEqual(preflight.counts(results)[preflight.FAIL], 0)
        self.assertEqual(preflight.exit_code(results), 0)

    def test_a_conflict_document_fails_and_exits_one(self):
        document = base64.decodebytes(REPLAY.read_bytes())
        root = clean_tree(self, **{".github/workflows/rust.yml": document})
        results = preflight.run_preflight(root)
        conflict = next(row for row in results
                        if row.name == "conflict-markers")
        self.assertEqual(conflict.status, preflight.FAIL)
        self.assertEqual(preflight.exit_code(results), 1)

    def test_a_warn_only_tree_exits_zero(self):
        root = clean_tree(self, **{
            "prototype/classic/main.cpp": READ_BOUND_STAT_GATE + "\n" + OVERLAY_MAIN})
        results = preflight.run_preflight(root)
        self.assertEqual(preflight.counts(results)[preflight.FAIL], 0)
        self.assertGreaterEqual(preflight.counts(results)[preflight.WARN], 1)
        self.assertEqual(preflight.exit_code(results), 0)

    def test_the_table_has_exactly_one_row_per_gate(self):
        results = preflight.run_preflight(clean_tree(self))
        out = io.StringIO()
        with redirect_stdout(out):
            print(preflight.render(ROOT, results))
        lines = [line for line in out.getvalue().splitlines()
                 if line[:1].isalpha() and "  " in line]
        rows = [line for line in lines
                if line.split()[0] in {name for name, _ in preflight.GATES}]
        self.assertEqual(len(rows), len(preflight.GATES))
        for row in rows:
            self.assertRegex(row, r"^\S+\s+(PASS|WARN|FAIL)\s+\S")

    def test_json_carries_every_gate_and_its_seconds(self):
        results = preflight.run_preflight(clean_tree(self))
        report = preflight.to_json(ROOT, results)
        self.assertEqual([gate["gate"] for gate in report["gates"]],
                         [name for name, _ in preflight.GATES])
        self.assertTrue(all("seconds" in gate for gate in report["gates"]))
        self.assertIn("wall_seconds", json.dumps(report))

    def test_main_returns_one_for_a_conflict_document(self):
        document = base64.decodebytes(REPLAY.read_bytes())
        root = clean_tree(self, **{".github/workflows/rust.yml": document})
        with redirect_stdout(io.StringIO()) as out:
            code = preflight.main(["--root", str(root)])
        self.assertEqual(code, 1)
        self.assertIn("VERDICT: FAIL", out.getvalue())

    def test_main_returns_zero_for_a_warn_only_tree(self):
        root = clean_tree(self, **{
            "prototype/classic/main.cpp": READ_BOUND_STAT_GATE + "\n" + OVERLAY_MAIN})
        with redirect_stdout(io.StringIO()) as out:
            code = preflight.main(["--root", str(root)])
        self.assertEqual(code, 0)
        self.assertIn("VERDICT: WARN", out.getvalue())


if __name__ == "__main__":
    unittest.main()
