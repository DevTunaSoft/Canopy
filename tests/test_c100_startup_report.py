"""Contract tests for the bounded Classic startup-log parser and gate.

Every log here is synthetic and written under a temporary directory. No Qt
binary is launched, no guest is contacted, no network is used and no real
capture is claimed; these tests pin the parser's classification and refusal
behaviour, not runtime quality.

Run: python -m unittest tests.test_c100_startup_report -v
"""
import hashlib
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest

from tools.qa import startup_report as gate
from tests.subtest_tables_support import assert_one_rows, assert_rows

MARKER = gate.MARKER
CAP = gate.MAX_LOG_BYTES

ASSET_LINE = (
    "qrc:/Canopy/Classic/Wallpaper.qml:17:5: QML Image: Cannot open: "
    "file:prototype/classic/assets/approved/wallpaper/"
    "Canopy_Classic_Master_Wallpaper_1920x1080.png"
)
WARN_LINE = (
    "qt.qml.context: qrc:/Canopy/Classic/NotificationCenter.qml:255:13 "
    'Parameter "text" is not declared. Injection of parameters into signal '
    "handlers is deprecated. Use JavaScript functions with formal parameters "
    "instead."
)
STYLE_LINE = (
    "qrc:/Canopy/Classic/PreviewWindow.qml:627:29: QML QQuickRectangle: "
    "The current style does not support customization of this control "
    '(property: "background" item: QQuickRectangle(0x1, parent=0x0))'
)
ERROR_LINE = (
    "qrc:/Canopy/Classic/Main.qml:42:9: TypeError: Cannot read property "
    "'width' of null"
)
CLEAN_LOG = (
    "WINDOW_ACTIVATION_ADAPTER_LOADED\n"
    "CANOPY_QUICK_CONTROLS_HOST_INJECTED: in-process view() only\n"
    f"{MARKER}\n"
    "CANOPY_FILES_DOCK_NATIVE_LAUNCH_CONNECTED\n"
)


class StartupReportTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write(self, content, name="run.log"):
        path = self.dir / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_bytes(content.encode("utf-8"))
        return path

    def record(self, content, name="run.log"):
        return gate.build_record(str(self.write(content, name)))

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = gate.main([str(item) for item in argv])
        return code, out.getvalue(), err.getvalue()


class CleanStartTests(StartupReportTestCase):
    def test_clean_start_is_clean_and_complete(self):
        record = self.record(CLEAN_LOG)
        assert_rows(self, (
            ("record['verdict']", self.assertEqual, lambda: record['verdict'], lambda: 'clean'),
            ("record['completeness']", self.assertEqual, lambda: record['completeness'], lambda: 'complete'),
            ("record['reasons']", self.assertEqual, lambda: record['reasons'], lambda: []),
            ("record['failures']", self.assertEqual, lambda: record['failures'], lambda: []),
        ))

    def test_clean_start_counts_are_zero_and_marker_is_named(self):
        record = self.record(CLEAN_LOG)
        self.assertTrue(record["window_ready"]["present"])
        self.assertEqual(record["window_ready"]["count"], 1)
        self.assertEqual(record["window_ready"]["line"], 3)
        self.assertFalse(record["window_ready"]["timestamp_present"])
        assert_rows(self, (
            ("record['counts']['qml_warning']", self.assertEqual, lambda: record['counts']['qml_warning'], lambda: 0),
            ("record['counts']['qml_error']", self.assertEqual, lambda: record['counts']['qml_error'], lambda: 0),
            ("record['counts']['asset_open_failure']", self.assertEqual, lambda: record['counts']['asset_open_failure'], lambda: 0),
            ("record['counts']['warning_classes']", self.assertEqual, lambda: record['counts']['warning_classes'], lambda: {}),
        ))

    def test_check_mode_passes_a_clean_log(self):
        path = self.write(CLEAN_LOG)
        code, out, err = self.run_cli(path, "--check")
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: 0),
            ("'PASS: clean'", self.assertIn, lambda: 'PASS: clean', lambda: out),
            ("'FAIL'", self.assertNotIn, lambda: 'FAIL', lambda: out),
            ('err', self.assertEqual, lambda: err, lambda: ''),
        ))

    def test_schema_identity_and_notes_are_present(self):
        record = self.record(CLEAN_LOG)
        assert_rows(self, (
            ('record["schema"]', self.assertEqual, lambda: record["schema"], lambda: "canopy.startup-report"),
            ('record["schema_version"]', self.assertEqual, lambda: record["schema_version"], lambda: 1),
            ('record["tool"]', self.assertEqual, lambda: record["tool"], lambda: "tools/qa/startup_report.py"),
        ))
        self.assertTrue(record["notes"])
        self.assertEqual(record["source"]["byte_cap"], CAP)


class AssetFailureTests(StartupReportTestCase):
    def test_asset_failure_is_failed_and_counted(self):
        record = self.record(f"{MARKER}\n{ASSET_LINE}\n")
        assert_rows(self, (
            ('record["verdict"]', self.assertEqual, lambda: record["verdict"], lambda: "failed"),
            ('record["counts"]["asset_open_failure"]', self.assertEqual, lambda: record["counts"]["asset_open_failure"], lambda: 1),
            ('"asset_open_failure"', self.assertIn, lambda: "asset_open_failure", lambda: record["reasons"]),
        ))

    def test_asset_failure_detail_names_the_wallpaper(self):
        record = self.record(f"{MARKER}\n{ASSET_LINE}\n")
        self.assertEqual(len(record["failures"]), 1)
        failure = record["failures"][0]
        assert_rows(self, (
            ("failure['code']", self.assertEqual, lambda: failure['code'], lambda: 'asset_open_failure'),
            ("failure['line']", self.assertEqual, lambda: failure['line'], lambda: 2),
            ("'assets/approved/wallpaper/'", self.assertIn, lambda: 'assets/approved/wallpaper/', lambda: failure['detail']),
            ("'Cannot open:'", self.assertIn, lambda: 'Cannot open:', lambda: failure['detail']),
        ))

    def test_asset_failure_check_prints_one_line_and_exits_1(self):
        path = self.write(f"{MARKER}\n{ASSET_LINE}\n")
        code, out, err = self.run_cli(path, "--check")
        self.assertEqual(code, 1)
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("FAIL: asset_open_failure: line 2:"))

    def test_asset_failure_reason_missing_marker_reports_both(self):
        record = self.record(f"{ASSET_LINE}\n")
        codes = [item["code"] for item in record["failures"]]
        self.assertIn("asset_open_failure", codes)
        self.assertIn("window_ready_marker_missing", codes)


class QmlFindingTests(StartupReportTestCase):
    def test_qml_warning_is_warnings_not_clean(self):
        record = self.record(f"{MARKER}\n{WARN_LINE}\n")
        assert_rows(self, (
            ("record['verdict']", self.assertEqual, lambda: record['verdict'], lambda: 'warnings'),
            ("record['completeness']", self.assertEqual, lambda: record['completeness'], lambda: 'complete'),
            ("record['counts']['qml_warning']", self.assertEqual, lambda: record['counts']['qml_warning'], lambda: 1),
            ("record['counts']['qml_error']", self.assertEqual, lambda: record['counts']['qml_error'], lambda: 0),
            ("record['failures']", self.assertEqual, lambda: record['failures'], lambda: []),
        ))

    def test_qml_warning_classes_are_counted_per_class(self):
        log = f"{MARKER}\n{WARN_LINE}\n{WARN_LINE}\n{STYLE_LINE}\n"
        record = self.record(log)
        classes = record["counts"]["warning_classes"]
        assert_rows(self, (
            ("classes['parameter_injection_deprecated']", self.assertEqual, lambda: classes['parameter_injection_deprecated'], lambda: 2),
            ("classes['style_customization_unsupported']", self.assertEqual, lambda: classes['style_customization_unsupported'], lambda: 1),
            ("'other'", self.assertNotIn, lambda: 'other', lambda: classes),
            ("record['counts']['qml_warning']", self.assertEqual, lambda: record['counts']['qml_warning'], lambda: 3),
        ))

    def test_unclassified_qml_warning_falls_into_other(self):
        log = f"{MARKER}\nqml: Warning: qrc:/X.qml:9:1: something odd happened\n"
        record = self.record(log)
        self.assertEqual(record["counts"]["warning_classes"]["other"], 1)

    def test_qml_error_is_failed(self):
        record = self.record(f"{MARKER}\n{ERROR_LINE}\n")
        assert_rows(self, (
            ("record['verdict']", self.assertEqual, lambda: record['verdict'], lambda: 'failed'),
            ("record['counts']['qml_error']", self.assertEqual, lambda: record['counts']['qml_error'], lambda: 1),
            ("record['counts']['qml_warning']", self.assertEqual, lambda: record['counts']['qml_warning'], lambda: 0),
            ("record['failures'][0]['code']", self.assertEqual, lambda: record['failures'][0]['code'], lambda: 'qml_error'),
        ))

    def test_qml_error_check_mode_fails_with_one_line(self):
        path = self.write(f"{MARKER}\n{ERROR_LINE}\n")
        code, out, err = self.run_cli(path, "--check")
        self.assertEqual(code, 1)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertTrue(out.startswith("FAIL: qml_error: line 2:"))

    def test_warnings_only_log_passes_check_mode(self):
        path = self.write(f"{MARKER}\n{WARN_LINE}\n")
        code, out, err = self.run_cli(path, "--check")
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: 0),
            ('"PASS: warnings"', self.assertIn, lambda: "PASS: warnings", lambda: out),
            ('err', self.assertEqual, lambda: err, lambda: ""),
        ))

    def test_engine_failure_without_qml_location_is_an_error(self):
        log = f"{MARKER}\n{gate.QML_ENGINE_FAILURE}\n"
        record = self.record(log)
        self.assertEqual(record["counts"]["qml_error"], 1)
        self.assertEqual(record["verdict"], "failed")


class MarkerDisciplineTests(StartupReportTestCase):
    def test_missing_marker_is_incomplete_not_clean(self):
        record = self.record("CANOPY_FILES_DOCK_NATIVE_LAUNCH_CONNECTED\n")
        self.assertEqual(record["verdict"], "failed")
        self.assertEqual(record["completeness"], "incomplete")
        self.assertFalse(record["window_ready"]["present"])
        self.assertEqual(record["window_ready"]["count"], 0)

    def test_missing_marker_names_its_reason(self):
        record = self.record("nothing useful here\n")
        self.assertEqual(record["reasons"], ["window_ready_marker_missing"])
        self.assertIn("not clean", record["failures"][0]["detail"])

    def test_duplicate_markers_are_refused(self):
        record = self.record(f"{MARKER}\n{MARKER}\n")
        assert_rows(self, (
            ("record['verdict']", self.assertEqual, lambda: record['verdict'], lambda: 'failed'),
            ("record['completeness']", self.assertEqual, lambda: record['completeness'], lambda: 'refused'),
            ("record['window_ready']['count']", self.assertEqual, lambda: record['window_ready']['count'], lambda: 2),
            ("'window_ready_marker_duplicated'", self.assertIn, lambda: 'window_ready_marker_duplicated', lambda: record['reasons']),
        ))

    def test_duplicate_markers_fail_check_mode(self):
        path = self.write(f"{MARKER}\n{MARKER}\n")
        code, out, err = self.run_cli(path, "--check")
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: 1),
            ('"FAIL: window_ready_marker_duplicated:"', self.assertIn, lambda: "FAIL: window_ready_marker_duplicated:", lambda: out),
            ('"lines 1, 2"', self.assertIn, lambda: "lines 1, 2", lambda: out),
        ))

    def test_missing_marker_fails_check_mode(self):
        path = self.write("CANOPY_FILES_DOCK_NATIVE_LAUNCH_CONNECTED\n")
        code, out, err = self.run_cli(path, "--check")
        self.assertEqual(code, 1)
        self.assertIn("FAIL: window_ready_marker_missing:", out)

    def test_marker_lookalike_is_not_a_marker(self):
        record = self.record(f"{MARKER}_FAIL: boom\n{MARKER}2\n")
        assert_rows(self, (
            ('record["window_ready"]["count"]', self.assertEqual, lambda: record["window_ready"]["count"], lambda: 0),
            ('record["verdict"]', self.assertEqual, lambda: record["verdict"], lambda: "failed"),
            ('"window_ready_marker_missing"', self.assertIn, lambda: "window_ready_marker_missing", lambda: record["reasons"]),
        ))


class TruncationTests(StartupReportTestCase):
    def test_truncated_final_line_is_reported_not_dropped(self):
        record = self.record(f"CANOPY_QUICK_CONTROLS_HOST_INJECTED\n{MARKER}")
        self.assertTrue(record["truncated_final_line"])
        assert_rows(self, (
            ('record["completeness"]', self.assertEqual, lambda: record["completeness"], lambda: "incomplete"),
            ('"final_line_truncated"', self.assertIn, lambda: "final_line_truncated", lambda: record["reasons"]),
            ('record["verdict"]', self.assertEqual, lambda: record["verdict"], lambda: "warnings"),
        ))
        self.assertTrue(record["window_ready"]["present"])

    def test_truncated_final_line_is_still_parsed(self):
        record = self.record(f"{MARKER}\nexit code: 1")
        self.assertTrue(record["truncated_final_line"])
        self.assertTrue(record["exit"]["present"])
        self.assertEqual(record["exit"]["code"], 1)

    def test_truncated_final_line_alone_does_not_fail_check_mode(self):
        path = self.write(f"{MARKER}\nCANOPY_FILES_DOCK")
        code, out, err = self.run_cli(path, "--check")
        self.assertEqual(code, 0)
        self.assertIn("PASS: warnings", out)


class EncodingAndSizeTests(StartupReportTestCase):
    def test_non_utf8_byte_is_reported_and_never_clean(self):
        raw = f"{MARKER}\n".encode("utf-8") + b"\xff\xfe mangled line\n"
        record = self.record(raw)
        self.assertTrue(record["source"]["non_utf8"])
        assert_rows(self, (
            ('"non_utf8_byte_present"', self.assertIn, lambda: "non_utf8_byte_present", lambda: record["reasons"]),
            ('record["verdict"]', self.assertNotEqual, lambda: record["verdict"], lambda: "clean"),
            ('record["completeness"]', self.assertEqual, lambda: record["completeness"], lambda: "incomplete"),
        ))

    def test_non_utf8_record_hashes_raw_bytes(self):
        raw = f"{MARKER}\n".encode("utf-8") + b"\xff\n"
        record = self.record(raw)
        self.assertEqual(record["source"]["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertTrue(record["source"]["sha256_whole_file"])

    def test_empty_file_is_failed_with_log_empty(self):
        record = self.record(b"")
        assert_rows(self, (
            ("record['verdict']", self.assertEqual, lambda: record['verdict'], lambda: 'failed'),
            ("record['completeness']", self.assertEqual, lambda: record['completeness'], lambda: 'incomplete'),
            ("record['reasons']", self.assertEqual, lambda: record['reasons'], lambda: ['log_empty']),
            ("record['source']['bytes_read']", self.assertEqual, lambda: record['source']['bytes_read'], lambda: 0),
        ))

    def test_empty_file_hashes_the_known_empty_digest(self):
        record = self.record(b"")
        self.assertEqual(
            record["source"]["sha256"],
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )

    def test_oversized_file_is_refused_and_read_is_bounded(self):
        record = self.record(b"x" * (CAP + 4096))
        assert_rows(self, (
            ("record['verdict']", self.assertEqual, lambda: record['verdict'], lambda: 'failed'),
            ("record['completeness']", self.assertEqual, lambda: record['completeness'], lambda: 'refused'),
            ("record['reasons'][0]", self.assertEqual, lambda: record['reasons'][0], lambda: 'log_exceeds_byte_cap'),
            ("record['source']['bytes_read']", self.assertEqual, lambda: record['source']['bytes_read'], lambda: CAP),
            ("record['source']['size_bytes']", self.assertEqual, lambda: record['source']['size_bytes'], lambda: CAP + 4096),
        ))
        self.assertFalse(record["source"]["sha256_whole_file"])
        self.assertIsNone(record["truncated_final_line"])

    def test_oversized_counts_are_declared_as_prefix_only(self):
        record = self.record(b"x" * (CAP + 1))
        self.assertEqual(record["counts"]["counts_scope"], "prefix")
        self.assertIn("log_exceeds_byte_cap", [item["code"] for item in record["failures"]])


class TimingTests(StartupReportTestCase):
    def test_exit_code_and_marker_to_exit_ms(self):
        log = (
            "07:00:01.500 " + MARKER + "\n"
            "07:00:04.704 process exited with code 0\n"
        )
        record = self.record(log)
        self.assertTrue(record["exit"]["present"])
        self.assertEqual(record["exit"]["code"], 0)
        self.assertEqual(record["marker_to_exit_ms"], 3204)

    def test_exit_code_absent_yields_no_elapsed(self):
        record = self.record(CLEAN_LOG)
        assert_one_rows(self, (
            ('record["exit"]["present"]', self.assertFalse, lambda: record["exit"]["present"]),
            ('record["exit"]["code"]', self.assertIsNone, lambda: record["exit"]["code"]),
            ('record["marker_to_exit_ms"]', self.assertIsNone, lambda: record["marker_to_exit_ms"]),
        ))

    def test_exit_without_timestamp_yields_no_elapsed(self):
        log = "07:00:01.500 " + MARKER + "\nexit code: 0\n"
        record = self.record(log)
        self.assertEqual(record["exit"]["code"], 0)
        self.assertFalse(record["exit"]["timestamp_present"])
        self.assertIsNone(record["marker_to_exit_ms"])

    def test_marker_without_timestamp_yields_no_elapsed(self):
        log = MARKER + "\n07:00:04.704 exit code: 0\n"
        record = self.record(log)
        assert_one_rows(self, (
            ('record["exit"]["timestamp_present"]', self.assertTrue, lambda: record["exit"]["timestamp_present"]),
            ('record["window_ready"]["timestamp_present"]', self.assertFalse, lambda: record["window_ready"]["timestamp_present"]),
            ('record["marker_to_exit_ms"]', self.assertIsNone, lambda: record["marker_to_exit_ms"]),
        ))

    def test_clock_offsets_are_relative_and_may_precede_the_marker(self):
        log = (
            "07:00:00.250 " + WARN_LINE + "\n"
            "07:00:01.500 " + MARKER + "\n"
            "07:00:02.000 " + ASSET_LINE + "\n"
        )
        record = self.record(log)
        offsets = [(item["kind"], item["offset_ms"]) for item in record["findings"]]
        self.assertEqual(offsets, [("qml_warning", -1250), ("asset_open_failure", 500)])
        self.assertEqual(record["window_ready"]["timestamp_format"], "clock")

    def test_absolute_timestamps_are_emitted_only_as_deltas(self):
        log = (
            "2026-12-03T21:14:05.000 " + MARKER + "\n"
            "2026-12-03T21:14:07.250 process exited with code 1\n"
        )
        record = self.record(log)
        self.assertEqual(record["marker_to_exit_ms"], 2250)
        payload = json.dumps(record, sort_keys=True)
        assert_rows(self, (
            ('"2026-12-03"', self.assertNotIn, lambda: "2026-12-03", lambda: payload),
            ('"21:14"', self.assertNotIn, lambda: "21:14", lambda: payload),
            ('record["window_ready"]["timestamp_format"]', self.assertEqual, lambda: record["window_ready"]["timestamp_format"], lambda: "absolute"),
        ))

    def test_mixed_timestamp_shapes_give_null_offsets(self):
        log = "07:00:01.500 " + MARKER + "\n2026-12-03T21:14:07.250 exit code: 1\n"
        record = self.record(log)
        self.assertIsNone(record["marker_to_exit_ms"])

    def test_exit_timestamp_before_marker_is_named(self):
        log = (
            "07:00:09.000 " + MARKER + "\n"
            "07:00:08.000 process exited with code 0\n"
        )
        record = self.record(log)
        self.assertIsNone(record["marker_to_exit_ms"])
        self.assertIn("exit_timestamp_before_marker", record["reasons"])

    def test_unparseable_timestamp_is_not_guessed(self):
        log = "99:99:99.000 " + MARKER + "\n"
        record = self.record(log)
        self.assertTrue(record["window_ready"]["present"])
        self.assertFalse(record["window_ready"]["timestamp_present"])


class ProvenanceFieldTests(StartupReportTestCase):
    def test_binary_path_and_sha256_are_recorded(self):
        log = (
            "binary: /opt/canopy/bin/canopy-classic-spike\n"
            "CANOPY_BINARY_SHA256=" + "a1" * 32 + "\n"
            + MARKER + "\n"
        )
        record = self.record(log)
        assert_rows(self, (
            ('record["binary"]["path"]', self.assertEqual, lambda: record["binary"]["path"], lambda: "/opt/canopy/bin/canopy-classic-spike"),
            ('record["binary"]["sha256"]', self.assertEqual, lambda: record["binary"]["sha256"], lambda: "a1" * 32),
            ('record["binary"]["line"]', self.assertEqual, lambda: record["binary"]["line"], lambda: 1),
        ))

    def test_binary_sha256_absent_is_null(self):
        record = self.record(CLEAN_LOG)
        self.assertIsNone(record["binary"]["path"])
        self.assertIsNone(record["binary"]["sha256"])

    def test_build_commit_is_lowercased(self):
        commit = "2E09ABCB1D29297D1360C8734E941F8FD68B5731"
        record = self.record(f"CANOPY_BUILD_COMMIT={commit}\n{MARKER}\n")
        self.assertEqual(record["build_commit"], commit.lower())

    def test_malformed_sha256_is_ignored_not_truncated(self):
        record = self.record(f"CANOPY_BINARY_SHA256={'a' * 63}\n{MARKER}\n")
        self.assertIsNone(record["binary"]["sha256"])

    def test_malformed_build_commit_is_ignored(self):
        record = self.record(f"commit: {'z' * 40}\n{MARKER}\n")
        self.assertIsNone(record["build_commit"])


class RecordShapeTests(StartupReportTestCase):
    def test_findings_are_capped_but_counts_stay_exact(self):
        log = MARKER + "\n" + "\n".join([WARN_LINE] * 300) + "\n"
        record = self.record(log)
        self.assertEqual(record["counts"]["qml_warning"], 300)
        self.assertEqual(len(record["findings"]), gate.MAX_FINDINGS)
        self.assertTrue(record["findings_truncated"])
        self.assertEqual(
            record["counts"]["warning_classes"]["parameter_injection_deprecated"], 300
        )

    def test_record_json_is_deterministic(self):
        path = self.write(f"{MARKER}\n{WARN_LINE}\n")
        first = json.dumps(gate.build_record(str(path)), sort_keys=True)
        second = json.dumps(gate.build_record(str(path)), sort_keys=True)
        self.assertEqual(first, second)

    def test_json_output_has_no_crlf_and_matches_the_record(self):
        target = self.dir / "record.json"
        path = self.write(CLEAN_LOG)
        code, out, err = self.run_cli(path, "--json", target)
        self.assertEqual(code, 0)
        # --json is the quiet channel: the record goes to the file only.
        self.assertEqual(out, "")
        written = target.read_bytes()
        self.assertNotIn(b"\r\n", written)
        expected = json.dumps(gate.build_record(str(path)), indent=2, sort_keys=True) + "\n"
        self.assertEqual(written.decode("utf-8"), expected)
        self.assertEqual(json.loads(written)["verdict"], "clean")

    def test_missing_file_exits_2_without_a_record(self):
        code, out, err = self.run_cli(self.dir / "absent.log")
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: 2),
            ('out', self.assertEqual, lambda: out, lambda: ""),
            ('"not found"', self.assertIn, lambda: "not found", lambda: err),
        ))


if __name__ == "__main__":
    unittest.main()
