"""Contract tests for tools/qa/read_bounded_callers.py on synthetic fragments.

Every case builds a tiny C++ fragment in memory.  None of these tests reads
this repository's ``main.cpp``, so the classifications stay stable when a real
caller is added or removed.  The audit's own inventory is reported separately
in docs/evidence/READ_BOUNDED_CALLERS_20261204.md.

The fragment declares the post-#1035 contract: ``readBounded`` returns the
``limit``-byte prefix and sets reason ``truncated``; ``readFailed`` is false
for that reason.  One case uses the pre-#1035 shape to prove the contract
detector changes the classification.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tools.qa import read_bounded_callers as rb
from tools.qa import doctor_preflight as dp

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"
AUDIT_TOOL = ROOT / "tools" / "qa" / "read_bounded_callers.py"

READ_BOUNDED = """\
static QString readBounded(const QString &path, qint64 limit,
                           QString *reason) {
    const QByteArray data = file.read(limit + 1);
    const bool truncated = data.size() > limit;
    const QByteArray kept = truncated ? data.left(limit) : data;
    if (truncated)
        *reason = QStringLiteral("truncated");
    return QString::fromLatin1(kept);
}
static bool readFailed(const QString &reason) {
    return !reason.isEmpty() && reason != QStringLiteral("truncated");
}
static QStringList listBounded(const QString &path, QString *reason) {
    const QStringList names = dir.entryList(QDir::AllEntries, QDir::Name);
    if (names.size() > 64) {
        *reason = QStringLiteral("file-too-large");
        return QStringList();
    }
    return names;
}
"""

OLD_READ_BOUNDED = """\
static QString readBounded(const QString &path, qint64 limit,
                           QString *reason) {
    const QByteArray data = file.read(limit + 1);
    if (data.size() > limit) {
        *reason = QStringLiteral("file-too-large");
        return QString();
    }
    return QString::fromLatin1(data);
}
"""


def probe(body: str, extra: str = "") -> str:
    """Wrap a probe body in the helper declarations."""
    return READ_BOUNDED + extra + "\nReading probe() const {\n" + body + "\n}\n"


def route_body(reason_check: str, parse: str | None = None) -> str:
    parse = parse or (
        "    for (const QString &line : route.split(QLatin1Char('\\n'))) {\n"
        "        const QStringList fields = line.simplified().split(' ');\n"
        "        if (fields.size() != 11)\n"
        "            continue;\n"
        "    }\n"
    )
    return (
        "    QString reason;\n"
        "    const QString route = readBounded(\n"
        "        QStringLiteral(\"/proc/net/route\"), 8192, &reason);\n"
        + reason_check + "\n" + parse
        + "    return Reading();"
    )


def site(body: str, extra: str = "") -> dict:
    report = rb.analyze_source(probe(body, extra))
    sites = [entry for entry in report["sites"]
             if entry["helper"] == "readBounded"]
    assert len(sites) == 1, report
    return sites[0]


class ClassificationTests(unittest.TestCase):
    def test_reason_checked_emptiness(self) -> None:
        entry = site(route_body("    if (!reason.isEmpty())\n        return;"))
        self.assertEqual(entry["classification"], "reason-checked")
        self.assertEqual(entry["reason_check"], "emptiness")
        self.assertFalse(entry["truncated_return_usable"])

    def test_truncation_ignored_read_failed(self) -> None:
        entry = site(route_body("    if (readFailed(reason))\n        return;"))
        self.assertEqual(entry["classification"], "truncation-ignored")
        self.assertEqual(entry["reason_check"], "read_failed")
        self.assertTrue(entry["truncated_return_usable"])
        self.assertEqual(entry["parse"], "line-split")

    def test_reason_ignored_entirely_no_check(self) -> None:
        entry = site(route_body("    (void)reason;"))
        self.assertEqual(entry["classification"], "reason-ignored-entirely")
        self.assertEqual(entry["reason_check"], "none")

    def test_reason_ignored_entirely_value_emptiness_only(self) -> None:
        # The caller checks only the *returned string's* emptiness, not the
        # reason: a non-empty truncated prefix is treated as a whole file.
        body = (
            "    QString reason;\n"
            "    const QString route = readBounded(\n"
            "        QStringLiteral(\"/proc/net/route\"), 8192, &reason);\n"
            "    if (route.isEmpty())\n"
            "        return;\n"
            "    for (const QString &line : route.split('\\n')) {\n"
            "        if (line.isEmpty())\n"
            "            continue;\n"
            "    }\n"
            "    return Reading();"
        )
        entry = site(body)
        self.assertEqual(entry["classification"], "reason-ignored-entirely")
        self.assertEqual(entry["reason_check"], "none")
        self.assertEqual(entry["parse"], "line-split")

    def test_explicit_truncated_is_reason_checked(self) -> None:
        entry = site(route_body(
            "    if (reason == QStringLiteral(\"truncated\"))\n"
            "        return;"))
        self.assertEqual(entry["classification"], "reason-checked")
        self.assertEqual(entry["reason_check"], "explicit")
        self.assertFalse(entry["truncated_return_usable"])

    def test_read_failed_without_consuming_the_return_is_fine(self) -> None:
        body = (
            "    QString reason;\n"
            "    readBounded(QStringLiteral(\"/proc/net/route\"), 8192, "
            "&reason);\n"
            "    if (readFailed(reason))\n"
            "        return;\n"
            "    return Reading();"
        )
        entry = site(body)
        self.assertEqual(entry["return_use"], "discarded")
        self.assertEqual(entry["classification"], "reason-checked")


class LimitTests(unittest.TestCase):
    def operstate_body(self, limit: int, check: str) -> str:
        return (
            "    QString reason;\n"
            "    const QString state = readBounded(\n"
            "        QStringLiteral(\"/sys/class/net/\") + name\n"
            "            + QStringLiteral(\"/operstate\"), %d, &reason);\n"
            % limit
            + check + "\n"
            "    if (state.trimmed() == QStringLiteral(\"up\"))\n"
            "        return Reading();\n"
            "    return Reading();"
        )

    def test_unreachable_operstate_limit(self) -> None:
        entry = site(self.operstate_body(
            32, "    if (readFailed(reason))\n        return;"))
        self.assertEqual(entry["classification"], "unreachable")
        self.assertEqual(entry["proven_max"], 15)
        self.assertEqual(
            entry["path"], "/sys/class/net/{}/operstate")

    def test_unreachable_capacity_limit(self) -> None:
        body = (
            "    QString reason;\n"
            "    const QString capacity = readBounded(\n"
            "        base + QStringLiteral(\"/capacity\"), 16, &reason);\n"
            "    if (readFailed(reason))\n"
            "        return;\n"
            "    const int percent = capacity.toInt(&ok);\n"
            "    return Reading();"
        )
        entry = site(body, extra=(
            "    const QString base = QStringLiteral(\"/sys/class/power_supply/\")\n"
            "        + name;\n"))
        # `base` is declared in the extra block before the probe, so the
        # resolver has to follow the assignment.
        self.assertEqual(entry["path"], "/sys/class/power_supply/{}/capacity")
        self.assertEqual(entry["classification"], "unreachable")
        self.assertEqual(entry["proven_max"], 4)

    def test_limit_equal_to_proven_max_is_unreachable(self) -> None:
        body = (
            "    QString reason;\n"
            "    const QString capacity = readBounded(\n"
            "        QStringLiteral(\"/sys/class/power_supply/BAT0/capacity\"),"
            " 4, &reason);\n"
            "    if (readFailed(reason))\n"
            "        return;\n"
            "    const int percent = capacity.toInt(&ok);\n"
            "    return Reading();"
        )
        entry = site(body)
        self.assertEqual(entry["classification"], "unreachable")

    def test_limit_below_proven_max_stays_a_risk(self) -> None:
        body = (
            "    QString reason;\n"
            "    const QString capacity = readBounded(\n"
            "        QStringLiteral(\"/sys/class/power_supply/BAT0/capacity\"),"
            " 2, &reason);\n"
            "    if (readFailed(reason))\n"
            "        return;\n"
            "    const int percent = capacity.toInt(&ok);\n"
            "    return Reading();"
        )
        entry = site(body)
        self.assertEqual(entry["classification"], "truncation-ignored")
        self.assertEqual(entry["proven_max"], 4)

    def test_proc_route_has_no_proven_max(self) -> None:
        entry = site(route_body("    if (readFailed(reason))\n        return;"))
        self.assertIsNone(entry["proven_max"])
        self.assertEqual(entry["classification"], "truncation-ignored")


class SiblingAndScanTests(unittest.TestCase):
    def test_list_bounded_caller_is_reason_checked(self) -> None:
        body = (
            "    QString reason;\n"
            "    const QStringList names = listBounded(\n"
            "        QStringLiteral(\"/sys/class/net\"), &reason);\n"
            "    if (!reason.isEmpty())\n"
            "        return;\n"
            "    return Reading();"
        )
        report = rb.analyze_source(probe(body))
        entries = [entry for entry in report["sites"]
                   if entry["helper"] == "listBounded"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["classification"], "reason-checked")
        self.assertEqual(entries[0]["limit"], 64)

    def test_definition_is_not_a_call_site(self) -> None:
        report = rb.analyze_source(READ_BOUNDED)
        self.assertEqual(report["call_sites"], 0)

    def test_comment_is_not_a_call_site(self) -> None:
        report = rb.analyze_source(
            READ_BOUNDED + "// readBounded(path, 1, &reason);\n")
        self.assertEqual(report["call_sites"], 0)

    def test_string_literal_is_not_a_call_site(self) -> None:
        report = rb.analyze_source(
            READ_BOUNDED + 'void logIt() { qWarning() << "readBounded(x)"; }\n')
        self.assertEqual(report["call_sites"], 0)

    def test_line_number_points_at_the_call(self) -> None:
        body = route_body("    if (readFailed(reason))\n        return;")
        fragment = probe(body)
        offset = fragment.index("const QString route = readBounded(")
        expected = fragment.count("\n", 0, offset) + 1
        entry = site(body)
        self.assertEqual(entry["line"], expected)

    def test_contract_detection(self) -> None:
        self.assertEqual(
            rb.contract_of(READ_BOUNDED)["name"], "truncation-prefix")
        self.assertEqual(
            rb.contract_of(OLD_READ_BOUNDED)["name"], "refuse-over-limit")

    def test_old_contract_caller_is_not_truncation_ignored(self) -> None:
        fragment = OLD_READ_BOUNDED + (
            "\nReading probe() const {\n"
            "    QString reason;\n"
            "    const QString route = readBounded(\n"
            "        QStringLiteral(\"/proc/net/route\"), 8192, &reason);\n"
            "    if (!reason.isEmpty())\n"
            "        return;\n"
            "    return Reading();\n"
            "}\n")
        report = rb.analyze_source(fragment)
        self.assertEqual(report["contract"]["name"], "refuse-over-limit")
        self.assertEqual(report["sites"][0]["classification"], "reason-checked")

    def test_mixed_fragment_counts(self) -> None:
        body = (
            "    QString reason;\n"
            "    const QString route = readBounded(\n"
            "        QStringLiteral(\"/proc/net/route\"), 8192, &reason);\n"
            "    if (readFailed(reason))\n"
            "        return;\n"
            "    QString other;\n"
            "    const QString state = readBounded(\n"
            "        QStringLiteral(\"/sys/class/net/eth0/operstate\"), 32, "
            "&other);\n"
            "    if (readFailed(other))\n"
            "        return;\n"
            "    QString third;\n"
            "    const QString last = readBounded(\n"
            "        QStringLiteral(\"/tmp/last\"), 8, &third);\n"
            "    if (!last.isEmpty())\n"
            "        return;\n"
            "    return Reading();"
        )
        report = rb.analyze_source(probe(body))
        self.assertEqual(report["call_sites"], 3)
        self.assertEqual(report["counts"]["truncation-ignored"], 1)
        self.assertEqual(report["counts"]["unreachable"], 1)
        self.assertEqual(report["counts"]["reason-ignored-entirely"], 1)

    def test_summary_shape(self) -> None:
        report = rb.analyze_source(probe(
            route_body("    if (readFailed(reason))\n        return;")))
        summary = rb.summary(report)
        self.assertEqual(summary["contract"], "truncation-prefix")
        self.assertEqual(summary["by_helper"]["readBounded"], 1)
        self.assertEqual(
            set(summary["counts"]), set(rb.CLASSES))

    def test_json_mode_is_valid_json(self) -> None:
        import tempfile
        from pathlib import Path
        fragment = probe(route_body(
            "    if (readFailed(reason))\n        return;"))
        with tempfile.TemporaryDirectory(prefix="rb-callers-") as directory:
            source = Path(directory) / "main.cpp"
            source.write_text(fragment, encoding="utf-8")
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(rb.main(["json", "--source", str(source)]), 0)
        payload = json.loads(stream.getvalue())
        self.assertEqual(payload["call_sites"], 1)
        self.assertEqual(payload["sites"][0]["classification"],
                         "truncation-ignored")


REPAIRED_ROUTE = (
    "    QString reason;\n"
    "    QString route = readBounded(\n"
    "        QStringLiteral(\"/proc/net/route\"), 8192, &reason);\n"
    "    constexpr qint64 kRetryLimit = 1024 * 1024;\n"
    "    if (reason == QStringLiteral(\"truncated\")) {\n"
    "        reason.clear();\n"
    "        route = readBounded(\n"
    "            QStringLiteral(\"/proc/net/route\"), kRetryLimit, &reason);\n"
    "    }\n"
    "    if (!reason.isEmpty())\n"
    "        return;\n"
    "    return Reading();"
)


class RetryRepairTests(unittest.TestCase):
    def test_a_gated_retry_is_repaired_and_names_the_bound(self) -> None:
        entry = site(REPAIRED_ROUTE)
        self.assertEqual(entry["classification"], "repaired-retry")
        self.assertTrue(entry["honours_truncation"])
        self.assertEqual(entry["retry_limit"], 1024 * 1024)
        self.assertEqual(entry["retry_bound"], "1 MiB")
        self.assertFalse(entry["truncated_return_usable"])

    def test_a_retry_without_a_post_gate_is_not_a_repair(self) -> None:
        body = REPAIRED_ROUTE.replace(
            "    if (!reason.isEmpty())\n        return;\n", "")
        report = rb.analyze_source(probe(body))
        classes = [entry["classification"] for entry in report["sites"]]
        self.assertNotIn("repaired-retry", classes)
        self.assertGreaterEqual(report["unhonoured"], 1)

    def test_a_retry_at_a_smaller_bound_is_not_a_repair(self) -> None:
        body = REPAIRED_ROUTE.replace("1024 * 1024", "4096")
        report = rb.analyze_source(probe(body))
        self.assertNotIn("repaired-retry",
                         [entry["classification"] for entry in report["sites"]])

    def test_a_retry_to_a_different_path_is_not_paired(self) -> None:
        body = REPAIRED_ROUTE.replace(
            "QStringLiteral(\"/proc/net/route\"), kRetryLimit",
            "QStringLiteral(\"/proc/other\"), kRetryLimit")
        report = rb.analyze_source(probe(body))
        self.assertNotIn("repaired-retry",
                         [entry["classification"] for entry in report["sites"]])

    def test_a_constexpr_bound_is_resolved_not_guessed(self) -> None:
        source = ("constexpr qint64 kCardsRetryLimit = 64 * 1024;\n"
                  "readBounded(path, kCardsRetryLimit, &reason);\n")
        self.assertEqual(
            rb.limit_of("kCardsRetryLimit", source, len(source)), 64 * 1024)
        self.assertEqual(rb.human_bytes(65536), "64 KiB")
        self.assertEqual(rb.human_bytes(1024 * 1024), "1 MiB")
        self.assertEqual(rb.human_bytes(32), "32 B")


class RealTreeCallSiteTests(unittest.TestCase):
    """The trunk inventory, measured from main.cpp rather than a PR body."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.report = rb.analyze(MAIN_CPP)
        cls.sites = {
            (entry["enclosing_function"], entry["path"]): entry
            for entry in cls.report["sites"]
        }

    def test_the_inventory_is_eight_sites_and_none_unhonoured(self) -> None:
        self.assertEqual(self.report["contract"]["name"], "truncation-prefix")
        self.assertEqual(self.report["call_sites"], 8)
        self.assertEqual(self.report["unhonoured"], 0)
        self.assertEqual(self.report["counts"]["truncation-ignored"], 0)
        self.assertEqual(self.report["counts"]["reason-ignored-entirely"], 0)

    def test_every_call_site_has_the_expected_verdict(self) -> None:
        expected = {
            ("probeNetwork", "/proc/net/route"): "repaired-retry",
            ("networkFromOperstate", "/sys/class/net"): "reason-checked",
            ("networkFromOperstate", "/sys/class/net/{}/operstate"): "unreachable",
            ("probeAudio", "/proc/asound/cards"): "repaired-retry",
            ("probePower", "/sys/class/power_supply"): "reason-checked",
            ("probePower", "/sys/class/power_supply/{}/type"): "unreachable",
            ("probePower", "/sys/class/power_supply/{}/capacity"): "unreachable",
            ("probePower", "/sys/class/power_supply/{}/status"): "unreachable",
        }
        self.assertEqual(set(self.sites), set(expected))
        for key, verdict in expected.items():
            with self.subTest(site=key):
                self.assertEqual(self.sites[key]["classification"], verdict)
                self.assertTrue(self.sites[key]["honours_truncation"])

    def test_probe_network_is_repaired_at_one_mebibyte(self) -> None:
        entry = self.sites[("probeNetwork", "/proc/net/route")]
        self.assertEqual(entry["classification"], "repaired-retry")
        self.assertEqual(entry["limit"], 8192)
        self.assertEqual(entry["retry_limit"], 1048576)
        self.assertEqual(entry["retry_bound"], "1 MiB")
        self.assertEqual(entry["reason_check"], "explicit")

    def test_probe_audio_is_repaired_at_64_kib(self) -> None:
        entry = self.sites[("probeAudio", "/proc/asound/cards")]
        self.assertEqual(entry["classification"], "repaired-retry")
        self.assertEqual(entry["limit"], 4096)
        self.assertEqual(entry["retry_limit"], 65536)
        self.assertEqual(entry["retry_bound"], "64 KiB")
        self.assertEqual(entry["reason_check"], "explicit")

    def test_sysfs_sites_are_unreachable_not_passed(self) -> None:
        expected = {
            "/sys/class/net/{}/operstate": 15,
            "/sys/class/power_supply/{}/type": 9,
            "/sys/class/power_supply/{}/capacity": 4,
            "/sys/class/power_supply/{}/status": 13,
        }
        for path, maximum in expected.items():
            with self.subTest(path=path):
                entry = self.sites[("networkFromOperstate", path)] \
                    if path.startswith("/sys/class/net") \
                    else self.sites[("probePower", path)]
                self.assertEqual(entry["classification"], "unreachable")
                self.assertEqual(entry["proven_max"], maximum)
                self.assertIn("proven maximum", entry["note"])

    def test_list_bounded_callers_are_reason_checked(self) -> None:
        for path in ("/sys/class/net", "/sys/class/power_supply"):
            with self.subTest(path=path):
                entry = next(entry for entry in self.report["sites"]
                             if entry["helper"] == "listBounded"
                             and entry["path"] == path)
                self.assertEqual(entry["classification"], "reason-checked")


def _doctor_tree(main_text: str) -> tempfile.TemporaryDirectory:
    directory = tempfile.TemporaryDirectory(prefix="rbflip-")
    root = Path(directory.name)
    (root / "prototype" / "classic").mkdir(parents=True)
    (root / "tools" / "qa").mkdir(parents=True)
    (root / "prototype" / "classic" / "main.cpp").write_text(
        main_text, encoding="utf-8")
    shutil.copyfile(AUDIT_TOOL, root / "tools" / "qa" / "read_bounded_callers.py")
    return directory


def _strip_repairs(text: str) -> str:
    import re
    pattern = re.compile(
        r"\n        constexpr qint64 k\w+ = [^;]+;\n"
        r"        if \(reason == QStringLiteral\(\"truncated\"\)\) \{\n"
        r".*?\n        \}\n", re.S)
    return pattern.sub("\n", text)


class DoctorRowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.main = MAIN_CPP.read_text(encoding="utf-8")

    def _run(self, main_text: str):
        directory = _doctor_tree(main_text)
        self.addCleanup(directory.cleanup)
        return dp.check_read_bound(Path(directory.name))

    def test_the_live_row_passes_and_names_both_bounds(self) -> None:
        result = dp.check_read_bound(ROOT)
        self.assertEqual(result.status, dp.PASS, result.detail)
        self.assertIn("8 call sites", result.detail)
        self.assertIn("probeNetwork() /proc/net/route at 1 MiB", result.detail)
        self.assertIn("probeAudio() /proc/asound/cards at 64 KiB", result.detail)
        self.assertIn("4 unreachable", result.detail)

    def test_the_row_fails_when_a_repair_is_removed(self) -> None:
        stripped = _strip_repairs(self.main)
        self.assertNotEqual(stripped, self.main)
        result = self._run(stripped)
        self.assertEqual(result.status, dp.FAIL)
        self.assertIn("not repaired-retry", result.detail)

    def test_the_row_fails_when_the_retry_bound_is_wrong(self) -> None:
        wrong = self.main.replace("1024 * 1024", "512 * 1024", 1)
        result = self._run(wrong)
        self.assertEqual(result.status, dp.FAIL)
        self.assertIn("512 KiB", result.detail)
        self.assertIn("1 MiB", result.detail)

    def test_the_row_fails_on_a_new_ignoring_site_with_its_line(self) -> None:
        addition = (
            "\nReading probeExtra() const {\n"
            "    QString reason;\n"
            "    const QString extra = readBounded(\n"
            "        QStringLiteral(\"/proc/extra\"), 64, &reason);\n"
            "    if (readFailed(reason))\n"
            "        return unavailable();\n"
            "    for (const QString &line : extra.split(QLatin1Char('\\n'))) {\n"
            "        if (line.isEmpty())\n"
            "            continue;\n"
            "    }\n"
            "    return Reading();\n"
            "}\n")
        source = self.main + addition
        offset = source.index("const QString extra = readBounded(")
        line = source.count("\n", 0, offset) + 1
        result = self._run(source)
        self.assertEqual(result.status, dp.FAIL)
        self.assertIn("ignore truncation", result.detail)
        self.assertIn("prototype/classic/main.cpp:%d" % line, result.detail)
        self.assertTrue(any("truncation-ignored" in row for row in result.evidence))

    def test_the_row_is_fail_not_warn_for_the_pre_1035_shape(self) -> None:
        old = (
            "static QString readBounded(const QString &path, qint64 limit,\n"
            "                           QString *reason) {\n"
            "    const QFileInfo info(path);\n"
            "    if (info.size() > limit) {\n"
            "        *reason = QStringLiteral(\"file-too-large\");\n"
            "        return QString();\n"
            "    }\n"
            "    const QByteArray data = file.read(limit + 1);\n"
            "    if (data.size() > limit) {\n"
            "        *reason = QStringLiteral(\"file-too-large\");\n"
            "        return QString();\n"
            "    }\n"
            "    return QString::fromLatin1(data);\n"
            "}\n")
        line = old.splitlines().index("    if (info.size() > limit) {") + 1
        result = self._run(old)
        self.assertEqual(result.status, dp.FAIL)
        self.assertNotEqual(result.status, dp.WARN)
        self.assertIn("#1035", result.detail)
        self.assertIn("prototype/classic/main.cpp:%d" % line, result.detail)

    def test_the_row_fails_when_the_audit_tool_is_missing(self) -> None:
        directory = _doctor_tree(self.main)
        self.addCleanup(directory.cleanup)
        (Path(directory.name) / "tools" / "qa" /
         "read_bounded_callers.py").unlink()
        result = dp.check_read_bound(Path(directory.name))
        self.assertEqual(result.status, dp.FAIL)
        self.assertIn("read_bounded_callers.py", result.detail)


if __name__ == "__main__":
    unittest.main()
