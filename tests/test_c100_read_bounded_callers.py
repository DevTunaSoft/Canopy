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
import unittest

from tools.qa import read_bounded_callers as rb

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

    # Post-delegation shape: single owner in the delegate, wrapper
    # delegates.  The wrapper body no longer names ``truncated``.
    # Before the delegation the definition was ``readBounded`` itself;
    # on trunk the limit rule is ``readDeviceBounded`` and ``readBounded``
    # is the path wrapper.  Both shapes are pinned because the audit must
    # follow whichever owner the source declares.
    DELEGATED_READ_BOUNDED = """\
static QString readDeviceBounded(QIODevice &device, qint64 limit,
                                 QString *reason) {
    const QByteArray data = device.read(limit + 1);
    const bool truncated = data.size() > limit;
    const QByteArray kept =
        truncated ? data.left(static_cast<qsizetype>(limit)) : data;
    reason->clear();
    if (truncated)
        *reason = QStringLiteral("truncated");
    return QString::fromLatin1(kept);
}
static QString readBounded(const QString &path, qint64 limit,
                           QString *reason) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly)) {
        *reason = QStringLiteral("file-unreadable");
        return QString();
    }
    const QString value = readDeviceBounded(file, limit, reason);
    file.close();
    return value;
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

    def test_delegated_contract_is_truncation_prefix(self) -> None:
        # Trunk shape: the wrapper delegates, so its own body never
        # mentions "truncated".  The detector must follow the delegate.
        self.assertEqual(
            rb.contract_of(self.DELEGATED_READ_BOUNDED)["name"],
            "truncation-prefix")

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

    def test_guarded_retry_is_reason_checked(self) -> None:
        # Trunk shape for the two whole-file probes: first read at the
        # caller's limit, one re-read at a stated ceiling inside
        # ``if (reason == "truncated") { ... }``, then
        # ``if (!reason.isEmpty()) return unavailable();`` before the parse.
        # The retry's own statement has no following check of its own --
        # the enclosing guard is its reason handling, and the emptiness
        # test after the block decides whether the retry value is parsed.
        # Without the look-back both calls read as unchecked.
        body = (
            "    QString reason;\n"
            "    QString route = readBounded(\n"
            "        QStringLiteral(\"/proc/net/route\"), 8192, &reason);\n"
            "    if (reason == QStringLiteral(\"truncated\")) {\n"
            "        reason.clear();\n"
            "        route = readBounded(\n"
            "            QStringLiteral(\"/proc/net/route\"), 1024 * 1024, "
            "&reason);\n"
            "    }\n"
            "    if (!reason.isEmpty())\n"
            "        return unavailable();\n"
            "    for (const QString &line : route.split('\\n')) {\n"
            "        if (line.simplified().split(' ').size() != 11)\n"
            "            continue;\n"
            "    }\n"
            "    return Reading();"
        )
        report = rb.analyze_source(probe(body))
        entries = [entry for entry in report["sites"]
                   if entry["helper"] == "readBounded"]
        self.assertEqual(len(entries), 2)
        for entry in entries:
            with self.subTest(line=entry["line"]):
                self.assertEqual(
                    entry["classification"], "reason-checked")

    def test_unguarded_retry_is_reason_ignored(self) -> None:
        # Boundary of the look-back: a second read with no enclosing
        # truncated guard and no following emptiness/readFailed check is
        # still reason-ignored-entirely.  The guard credit must not leak
        # across an unguarded block.
        body = (
            "    QString reason;\n"
            "    QString route = readBounded(\n"
            "        QStringLiteral(\"/proc/net/route\"), 8192, &reason);\n"
            "    if (!reason.isEmpty())\n"
            "        return unavailable();\n"
            "    route = readBounded(\n"
            "        QStringLiteral(\"/proc/net/route\"), 1024 * 1024, "
            "&reason);\n"
            "    for (const QString &line : route.split('\\n')) {\n"
            "        continue;\n"
            "    }\n"
            "    return Reading();"
        )
        report = rb.analyze_source(probe(body))
        entries = [entry for entry in report["sites"]
                   if entry["helper"] == "readBounded"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["classification"], "reason-checked")
        self.assertEqual(
            entries[1]["classification"], "reason-ignored-entirely")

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


if __name__ == "__main__":
    unittest.main()
