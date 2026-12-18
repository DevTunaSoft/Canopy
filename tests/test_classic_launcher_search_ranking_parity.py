"""Pin the overlay's search order to ``LauncherModel::filter``'s, end to end.

Why this exists
---------------
``LauncherOverlay.qml`` kept every search match in catalogue order, and Enter
launches ``filteredApps[0]`` through ``selectedName()``.  The order therefore
*is* the launch decision.  With ``"Terminal Emulator"`` ahead of ``"Term"`` in
the catalogue, typing ``term`` highlighted and launched "Terminal Emulator";
the same query through ``LauncherModel::filter()`` - which ranks exact over
prefix over substring and already existed in ``LauncherModel.h`` - returns
"Term", because nothing in QML used it.

What this pins
--------------
One query table, asked of both sides inside one build: the real
``LauncherOverlay.qml`` created in a real ``QQmlEngine`` (offscreen, the same
way the state and notification probes load it) reports the order it renders and
the name Enter would launch; ``LauncherModel::filter()`` reports the same two
facts for the same catalogue and query.  They must agree entry for entry, in
count and in selection.  The table lives in Python, once, and is handed to the
compiled probe as JSON, so a query added here is asked of both sides in the
same run - the two orderings cannot drift apart silently.

The gate is behavioural: reverting the ranking turn in the overlay to a plain
catalogue-order filter makes ``test_overlay_and_model_agree_on_every_query``
fail on the "term" row, with no source text asserted.

Two differences between the two sides are measured here rather than assumed,
and are reported, not "fixed" in this change:

* the overlay's key is JS ``toLowerCase`` (its frozen search contract); the
  model's is ``toCaseFolded``.  ``test_non_ascii_titles_agree_with_the_model``
  asks both sides about non-ASCII titles and fails if they stop agreeing, and
  ``test_final_sigma_match_divergence_is_named`` states the one query where
  they already disagree (a word-final ς) so neither side can move it quietly.
* ``LauncherModel::MaxResults`` (64) truncates the model's list; the grid shows
  every match.  ``test_result_cap_is_a_prefix_not_parity`` pins that boundary
  above 64 matches.

No desktop, account, Mint guest, network, asset or dock state is touched.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
from tests.compiled_probe_cache import cached_build
from tests.qt_toolchain_support import build_failure_report, toolchain_env
from tests.qt_toolchain_support import qt_toolchain as _toolchain

ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "prototype" / "classic" / "LauncherOverlay.qml"
MODEL = ROOT / "prototype" / "classic" / "LauncherModel.h"
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"
OVERLAY = ROOT / "prototype" / "classic" / "LauncherOverlay.qml"
EXPORT_AUDIT = ROOT / "rust" / "canopy-launch" / "tests" / "export_callers.rs"

# LauncherModel::MaxResults, restated here because the table must stay under it
# for the order comparison to be about order and not about truncation.  The
# header is asserted to still declare it, so a change to the ceiling fails
# loudly rather than silently truncating the comparison.
LauncherModelMaxResults = 64

# A catalogue shaped like a real desktop-entry snapshot: an earlier entry whose
# title contains "term" and the entry the user actually types.  Every name here
# is fold-equivalent under toLowerCase and toCaseFolded, so an order difference
# can only come from ranking.
CATALOGUE = (
    "Terminal Emulator",
    "Files",
    "Term",
    "Terminal",
    "Settings",
    "Text Editor",
    "Firefox",
    "System Monitor",
)

# The shared table.  Exact titles, prefixes, substrings, all-matching keys,
# case variants, surrounding whitespace, a hyphenated phrase, input that both
# sides must reject, and the empty query (explicit catalogue browsing).
QUERIES = (
    "term",
    "Term",
    "terminal",
    "TERMINAL EMULATOR",
    "files",
    "file",
    "text editor",
    "TEXT EDITOR",
    "  Text Editor  ",
    "e",
    "t",
    "con",
    "no-such-application",
    "a" * 129,
    "file\n",
    "",
    "   ",
)

# The defect: a short exact title that is a substring of an earlier entry.
# (query, the title the user typed)
EXACT_QUERIES = (
    ("term", "Term"),
    ("terminal", "Terminal"),
    ("Term", "Term"),
    ("files", "Files"),
    ("TEXT EDITOR", "Text Editor"),
)

# Titles only reach the launcher: LauncherCatalogModel::applications() maps one
# "title" key per row and the snapshot wire is "app_id<TAB>title".  A row that
# also carries description text is used to show a description is not searched.
DESCRIBED_CATALOGUE = (
    {"title": "Files", "description": "Browse your documents and folders"},
    {"title": "Terminal Emulator", "description": "Run commands in a terminal"},
)
DESCRIBED_QUERIES = ("documents", "commands", "Files", "Terminal Emulator")

# Above LauncherModel::MaxResults the model's list is a prefix of the grid's.
CAP_CATALOGUE = tuple("Application %03d" % index for index in range(80))
CAP_QUERIES = ("application",)

# Non-ASCII titles, to check the two key functions in practice: the overlay's
# key is JS ``toLowerCase`` and the model's is ``toCaseFolded``.  If they ever
# disagree about whether a title matches, the two orderings cannot be pinned to
# each other and this case fails by name instead of being quietly dropped.
UNICODE_CATALOGUE = ("Straße", "Firefox", "İstanbul", "Σίσυφος", "Ångström")
UNICODE_QUERIES = ("STRASSE", "straße", "istanbul", "İSTANBUL", "σίσυφος",
                   "ångström", "ÅNGSTRÖM")
# Measured divergence, not assumed: JS toLowerCase keeps a word-final sigma as
# ς while QString::toCaseFolded folds it to σ, so the model matches this query
# and the overlay does not.  That is a difference in *which* titles match, not
# in how matches are ordered, and it predates the ranking; it is pinned below
# by name so neither side can change it silently.  Fixing it would mean handing
# a casefold to QML, which the frozen QML search contract does not have.
UNICODE_FINAL_SIGMA_QUERY = "σίσυφοσ"

PROBE = r'''
#include "LauncherModel.h"

#include <QCoreApplication>
#include <QFile>
#include <QGuiApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQmlExpression>
#include <QQmlProperty>
#include <QVariantList>
#include <QVariantMap>
#include <cstdio>

static void line(const QString &text)
{
    fputs(text.toUtf8().constData(), stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

static QString stateToken(LauncherModel::State state)
{
    switch (state) {
    case LauncherModel::State::Browse: return QStringLiteral("browse");
    case LauncherModel::State::Search: return QStringLiteral("search");
    case LauncherModel::State::Rejected: break;
    }
    return QStringLiteral("rejected");
}

static QStringList titles(const QVariantList &rows)
{
    QStringList out;
    for (const QVariant &row : rows)
        out.append(row.toMap().value(QStringLiteral("title")).toString());
    return out;
}

// The bridge shape the compiled host registers for canopyLauncherCatalog: a
// constant ``active`` and an invokable ``applications()``.  Built from QML so
// the probe needs no moc, and installed as the same context property name the
// overlay reads, so the overlay takes its real host code path.
static const char *BRIDGE_QML =
    "import QtQuick 2.0\n"
    "QtObject {\n"
    "    property bool active: true\n"
    "    property var rows: []\n"
    "    function applications() { return rows }\n"
    "}\n";

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 3) {
        line(QStringLiteral("USAGE probe <LauncherOverlay.qml> <cases.json>"));
        return 2;
    }

    QFile file(QString::fromLocal8Bit(argv[2]));
    if (!file.open(QIODevice::ReadOnly)) {
        line(QStringLiteral("CASES_ERROR cannot open ") + file.fileName());
        return 2;
    }
    const QJsonObject document = QJsonDocument::fromJson(file.readAll()).object();
    const QJsonArray cases = document.value(QStringLiteral("cases")).toArray();
    if (cases.isEmpty()) {
        line(QStringLiteral("CASES_ERROR no cases"));
        return 2;
    }

    QQmlEngine engine;
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySystemLaunchEnabled"), false);

    QQmlComponent bridgeComponent(&engine);
    bridgeComponent.setData(BRIDGE_QML,
                            QUrl(QStringLiteral("qrc:/canopyLauncherProbeBridge.qml")));
    if (bridgeComponent.isError()) {
        line(QStringLiteral("QML_ERROR bridge ") + bridgeComponent.errorString());
        return 2;
    }
    QObject *bridge = bridgeComponent.create();
    if (!bridge) {
        line(QStringLiteral("QML_ERROR bridge create failed"));
        return 2;
    }
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyLauncherCatalog"), bridge);

    QQmlComponent component(&engine,
                            QUrl::fromLocalFile(QString::fromLocal8Bit(argv[1])));
    if (component.isError()) {
        line(QStringLiteral("QML_ERROR ") + component.errorString());
        return 2;
    }
    QObject *overlay = component.create();
    if (!overlay) {
        line(QStringLiteral("QML_ERROR overlay create failed"));
        return 2;
    }

    QJsonArray caseResults;
    for (const QJsonValue &caseValue : cases) {
        const QJsonObject caseObject = caseValue.toObject();
        const QJsonArray rows = caseObject.value(QStringLiteral("catalogue")).toArray();

        QVariantList catalogue;
        QStringList names;
        for (const QJsonValue &rowValue : rows) {
            const QJsonObject row = rowValue.toObject();
            QVariantMap entry;
            for (auto it = row.begin(); it != row.end(); ++it)
                entry.insert(it.key(), it.value().toVariant());
            catalogue.append(entry);
            names.append(row.value(QStringLiteral("title")).toString());
        }
        bridge->setProperty("rows", catalogue);

        QJsonArray queryResults;
        for (const QJsonValue &queryValue : caseObject.value(
                 QStringLiteral("queries")).toArray()) {
            const QString query = queryValue.toString();

            const bool written = QQmlProperty(overlay, QStringLiteral("searchQuery"))
                                     .write(query);
            QCoreApplication::processEvents();

            QJsonObject qml;
            qml.insert(QStringLiteral("written"), written);
            qml.insert(QStringLiteral("order"),
                       QJsonArray::fromStringList(
                           titles(QQmlProperty(overlay, QStringLiteral("filteredApps"))
                                      .read().toList())));
            qml.insert(QStringLiteral("count"),
                       QQmlProperty(overlay, QStringLiteral("filteredCount"))
                           .read().toInt());
            qml.insert(QStringLiteral("state"),
                       QQmlProperty(overlay, QStringLiteral("queryState"))
                           .read().toString());
            QQmlExpression selected(qmlContext(overlay), overlay,
                                    QStringLiteral("selectedName()"));
            qml.insert(QStringLiteral("enter"), selected.evaluate().toString());
            QQmlExpression index(qmlContext(overlay), overlay,
                                 QStringLiteral("selectedIndex"));
            qml.insert(QStringLiteral("selected"), index.evaluate().toInt());

            // The model's own answer for the same catalogue and query.  An
            // empty query is explicit browsing on both sides.
            LauncherModel::View view = query.trimmed().isEmpty()
                ? LauncherModel::browse(names)
                : LauncherModel::filter(query, names);
            QJsonObject model;
            model.insert(QStringLiteral("state"), stateToken(view.state));
            QJsonArray modelOrder;
            for (const LauncherModel::Match &match : view.results)
                modelOrder.append(match.name);
            model.insert(QStringLiteral("order"), modelOrder);
            model.insert(QStringLiteral("count"), view.count());
            model.insert(QStringLiteral("enter"), view.selectedName());
            model.insert(QStringLiteral("selected"), view.selectedIndex);

            QJsonObject row;
            row.insert(QStringLiteral("query"), query);
            row.insert(QStringLiteral("qml"), qml);
            row.insert(QStringLiteral("model"), model);
            queryResults.append(row);
        }

        QJsonObject caseRow;
        caseRow.insert(QStringLiteral("name"), caseObject.value(QStringLiteral("name")));
        caseRow.insert(QStringLiteral("catalogue"), QJsonArray::fromStringList(names));
        caseRow.insert(QStringLiteral("results"), queryResults);
        caseResults.append(caseRow);
    }

    QJsonObject root;
    root.insert(QStringLiteral("cases"), caseResults);
    line(QString::fromUtf8(QJsonDocument(root).toJson(QJsonDocument::Compact)));
    return 0;
}
'''


def cases() -> dict:
    """The one shared table, in the shape the compiled probe reads."""
    return {
        "cases": [
            {
                "name": "catalogue",
                "catalogue": [{"title": title} for title in CATALOGUE],
                "queries": list(QUERIES),
            },
            {
                "name": "described",
                "catalogue": list(DESCRIBED_CATALOGUE),
                "queries": list(DESCRIBED_QUERIES),
            },
            {
                "name": "cap",
                "catalogue": [{"title": title} for title in CAP_CATALOGUE],
                "queries": list(CAP_QUERIES),
            },
            {
                "name": "unicode",
                "catalogue": [{"title": title} for title in UNICODE_CATALOGUE],
                "queries": list(UNICODE_QUERIES) + [UNICODE_FINAL_SIGMA_QUERY],
            },
        ]
    }


def _rows(payload: dict, name: str) -> dict:
    for case in payload["cases"]:
        if case["name"] == name:
            return {row["query"]: row for row in case["results"]}
    raise AssertionError("probe reported no case named " + name)


class LauncherRankingContractTests(unittest.TestCase):
    """Checks that need no compiled probe: the table, and its referent."""

    def test_table_covers_the_defect_and_both_rejections(self):
        keys = [query.strip().casefold() for query in QUERIES
                if query.strip() and len(query) <= 128 and query.isprintable()]
        self.assertIn("term", keys)
        # Every EXACT_QUERIES query is in the shared table, so the parity test
        # asks the compiled probe about it too.
        for query, _title in EXACT_QUERIES:
            self.assertIn(query, QUERIES, query)
        # The table's match counts stay under the model's result cap, so the
        # order comparison is about order and not about truncation.
        for query in QUERIES:
            matches = [title for title in CATALOGUE
                       if query.strip().casefold()
                       and query.strip().casefold() in title.casefold()]
            self.assertLessEqual(len(matches), LauncherModelMaxResults, query)
        # Stage 2 product wire, as a source contract only: the compiled
        # bridge calls the Rust kernel and the caller audit names that bridge.
        # The compiled kernel leg is Stage 1's separate carrier and is neither
        # duplicated nor edited here.
        host = MAIN_CPP.read_text(encoding="utf-8")
        audit = EXPORT_AUDIT.read_text(encoding="utf-8")
        self.assertIn(
            '#ifdef CANOPY_RUST_LAUNCH\n#include "canopy_launch.h"\n#endif', host)
        self.assertIn(
            "Q_INVOKABLE QStringList rank(const QString &query) const", host)
        self.assertIn("canopy_launch_rank(key.constData(), titles.constData()", host)
        product, _, probe_only = audit.partition("const PROBE_ONLY:")
        self.assertIn('("canopy_launch_rank", "main.cpp")', product)
        self.assertIn('"canopy_launch_rank_reads",', probe_only)
        self.assertNotIn('"canopy_launch_rank",', probe_only)

    def test_model_header_still_declares_the_three_tiers(self):
        header = MODEL.read_text(encoding="utf-8")
        for needle in (
            "if (folded == key)", "else if (folded.startsWith(key))",
            "else if (folded.contains(key))", "std::stable_sort",
        ):
            self.assertIn(needle, header, needle)
        self.assertIn("MaxResults = %d" % LauncherModelMaxResults, header)
        # The shipped QML asks the compiled bridge first, but keeps its own
        # tier implementation for OFF builds, probes and fail-closed answers.
        overlay = OVERLAY.read_text(encoding="utf-8")
        self.assertIn("canopyLauncherCatalog.rank(searchKey, names)", overlay)
        self.assertIn(
            'if (queryState === "browse") return applications.slice()', overlay)
        self.assertIn('typeof canopyLauncherCatalog !== "undefined"', overlay)
        for needle in ("matchExact: 3", "matchPrefix: 2", "matchSubstring: 1",
                       "function matchScore(title, key)"):
            self.assertIn(needle, overlay, needle)


@unittest.skipUnless(_toolchain(), "Qt 6 C++ toolchain not available")
class LauncherRankingParityTests(unittest.TestCase):
    """One compile, one run, both orderings measured against each other."""

    @classmethod
    def setUpClass(cls):
        cls.payload = cls._measure()

    @classmethod
    def _measure(cls) -> dict:
        tool = _toolchain()
        if tool is None:  # pragma: no cover - the decorator skips first
            raise unittest.SkipTest("Qt 6 C++ toolchain not available")
        gpp, includes, libs = tool
        with tempfile.TemporaryDirectory(prefix="canopy-launcher-ranking-") as folder:
            workspace = Path(folder)
            source = workspace / "probe.cpp"
            source.write_text(PROBE, encoding="utf-8")
            cases_path = workspace / "cases.json"
            cases_path.write_text(json.dumps(cases()), encoding="utf-8")
            binary = workspace / "probe.exe"

            include_args = ["-I" + includes]
            for module in ("QtCore", "QtGui", "QtQml", "QtQuick"):
                module_dir = Path(includes) / module
                if module_dir.is_dir():
                    include_args.append("-I" + str(module_dir))
            compile_cmd = [gpp, "-std=c++17", "-fPIC", *include_args,
                           "-I" + str(MODEL.parent), str(source),
                           "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Gui",
                           "-lQt6Core", "-o", str(binary)]

            def compile_once():
                built = cached_build(
                    compile_cmd, cwd=str(workspace), env=toolchain_env(gpp),
                    label="g++ compiled launcher ranking parity probe",
                    run=lambda argv: run_required(
                        argv, 180, cwd=str(workspace), text=False,
                        label="g++ compiled launcher ranking parity probe",
                        env=toolchain_env(gpp)))
                built.stdout = (built.stdout or b"") + (built.stderr or b"")
                return built

            built = compile_once()
            if built.returncode != 0 and not built.stdout.strip():
                # A compiler that emits no diagnostic under a loaded suite is
                # not a toolchain failure claim; retry once, then fail by name.
                time.sleep(2)
                built = compile_once()
            if built.returncode != 0:
                raise AssertionError(build_failure_report(
                    compile_cmd, built.stdout.decode("utf-8", "replace"),
                    compiler=gpp, libs=libs, returncode=built.returncode,
                    context="the compiled launcher ranking parity probe did not build"))

            env = toolchain_env(gpp)
            env["QT_QPA_PLATFORM"] = "offscreen"
            env["QT_FORCE_STDERR_LOGGING"] = "1"
            env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
            env.pop("DISPLAY", None)
            # bounds: leaf probe - this child is the compiled probe whose C++
            # source is a constant in this module; that source has no QProcess,
            # std::system or popen, and it loads one QML file offscreen, so it
            # cannot spawn.
            run = subprocess.run([str(binary), str(QML), str(cases_path)],
                                 env=env, cwd=str(workspace),
                                 stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=120,
                                 check=False)
            output = run.stdout.decode("utf-8", "replace").strip().splitlines()
            if run.returncode != 0 or not output:
                raise AssertionError(
                    "launcher ranking parity probe exited %d\n%s"
                    % (run.returncode, "\n".join(output[-40:])))
            payload = json.loads(output[-1])

        if len(payload["cases"]) != len(cases()["cases"]):
            raise AssertionError("probe reported %d cases, table has %d"
                                 % (len(payload["cases"]), len(cases()["cases"])))
        return payload

    def test_overlay_and_model_agree_on_every_query(self):
        rows = _rows(self.payload, "catalogue")
        self.assertEqual(len(rows), len(QUERIES))
        for query in QUERIES:
            row = rows[query]
            with self.subTest(query=query or "<empty>"):
                self.assertTrue(row["qml"]["written"], "searchQuery rejected")
                self.assertEqual(row["qml"]["order"], row["model"]["order"],
                                 "order differs for %r" % query)
                self.assertEqual(row["qml"]["count"], row["model"]["count"])
                self.assertEqual(row["qml"]["enter"], row["model"]["enter"],
                                 "Enter would launch a different application "
                                 "for %r" % query)
                self.assertEqual(row["qml"]["selected"], row["model"]["selected"])
                self.assertEqual(row["qml"]["state"], row["model"]["state"])

    def test_the_typed_title_is_what_enter_launches(self):
        rows = _rows(self.payload, "catalogue")
        for query, expected in EXACT_QUERIES:
            row = rows[query]
            with self.subTest(query=query):
                self.assertEqual(row["qml"]["enter"], expected,
                                 "typing %r launched %r" % (query, row["qml"]["enter"]))
                self.assertEqual(row["qml"]["order"][0], expected)

    def test_exact_beats_prefix_beats_substring(self):
        row = _rows(self.payload, "catalogue")["term"]
        self.assertEqual(row["qml"]["order"],
                         ["Term", "Terminal Emulator", "Terminal"])

    def test_empty_query_browses_the_catalogue_and_enter_launches_the_first(self):
        rows = _rows(self.payload, "catalogue")
        for query in ("", "   "):
            row = rows[query]
            with self.subTest(query=query):
                self.assertEqual(row["qml"]["state"], "browse")
                self.assertEqual(row["qml"]["order"], list(CATALOGUE))
                self.assertEqual(row["qml"]["enter"], CATALOGUE[0])
                self.assertEqual(row["qml"]["enter"], row["model"]["enter"])

    def test_no_match_selects_nothing(self):
        row = _rows(self.payload, "catalogue")["no-such-application"]
        self.assertEqual(row["qml"]["count"], 0)
        self.assertEqual(row["qml"]["selected"], -1)
        self.assertEqual(row["qml"]["enter"], "")

    def test_rejected_input_fails_closed_on_both_sides(self):
        rows = _rows(self.payload, "catalogue")
        for query in ("a" * 129, "file\n"):
            row = rows[query]
            with self.subTest(query=str(len(query)) + " chars"):
                self.assertEqual(row["qml"]["state"], "rejected")
                self.assertEqual(row["qml"]["count"], 0)
                self.assertEqual(row["qml"]["enter"], "")
                self.assertEqual(row["model"]["state"], "rejected")
                self.assertEqual(row["model"]["count"], 0)

    def test_a_description_only_query_matches_nothing(self):
        rows = _rows(self.payload, "described")
        for query in ("documents", "commands"):
            with self.subTest(query=query):
                self.assertEqual(rows[query]["qml"]["count"], 0,
                                 "description text is not part of the catalogue")
                self.assertEqual(rows[query]["qml"]["enter"], "")
        # The same catalogue still matches on the title it does carry.
        self.assertEqual(rows["Files"]["qml"]["enter"], "Files")

    def test_result_cap_is_a_prefix_not_parity(self):
        row = _rows(self.payload, "cap")["application"]
        self.assertEqual(row["qml"]["count"], len(CAP_CATALOGUE))
        self.assertEqual(row["model"]["count"], LauncherModelMaxResults)
        self.assertEqual(row["model"]["order"],
                         row["qml"]["order"][:LauncherModelMaxResults])

    def test_non_ascii_titles_agree_with_the_model(self):
        """The two key functions agree on the titles this catalogue carries.

        The overlay folds with JS ``toLowerCase`` and the model with
        ``toCaseFolded``.  For a title to be pinnable at all, both must decide
        "match" the same way, so this asks the same questions of both and
        records the answer where it differs.
        """
        rows = _rows(self.payload, "unicode")
        for query in UNICODE_QUERIES:
            row = rows[query]
            with self.subTest(query=query):
                self.assertEqual(row["qml"]["order"], row["model"]["order"],
                                 "order differs for %r (%r vs %r)"
                                 % (query, row["qml"]["order"],
                                    row["model"]["order"]))
                self.assertEqual(row["qml"]["count"], row["model"]["count"])
                self.assertEqual(row["qml"]["enter"], row["model"]["enter"])

    def test_final_sigma_match_divergence_is_named(self):
        """A pre-existing match-set difference, measured and not fixed here.

        ``toCaseFolded`` folds a word-final ς to σ and ``toLowerCase`` does not,
        so the model matches this query and the overlay finds nothing.  The
        divergence is about *which* titles match; for the query both accept the
        two orderings agree, so the ranking pin above is unaffected.
        """
        row = _rows(self.payload, "unicode")[UNICODE_FINAL_SIGMA_QUERY]
        self.assertEqual(row["model"]["order"], ["Σίσυφος"])
        self.assertEqual(row["qml"]["order"], [])
        both = _rows(self.payload, "unicode")["σίσυφος"]
        self.assertEqual(both["qml"]["order"], both["model"]["order"])
        self.assertEqual(both["qml"]["enter"], "Σίσυφος")


if __name__ == "__main__":
    unittest.main()
