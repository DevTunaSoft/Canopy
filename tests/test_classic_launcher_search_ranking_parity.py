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

The Rust kernel leg
-------------------
A third leg now asks the shipped ``canopy_launch_rank`` C API the same table
and pins its order, Enter target and call counter against the two above.  It
is *measured*, not wired: the QML ranking still decides Enter in the product,
``canopy_launch_rank`` stays ``PROBE_ONLY``, and no pin is refreshed here.  The
accepted divergences are named, never silently averaged away:

* D1 - fuzzy/subsequence tier: rich Python only; not a shipped ranking tier.
* D2 - within-tier keys (substring position, folded length, folded name): rich
  Python only; CPP = QML = kernel keep catalogue order within a tier.
* D3 - cap: ``LauncherModel::MaxResults`` (64) truncates the model while QML and
  the kernel have no cap.  ``test_result_cap_is_a_prefix_not_parity`` records
  it by name.
* D4 - fold: sharp-s / final-sigma.  JS ``toLowerCase`` and Rust
  ``to_lowercase`` differ from ``toCaseFolded`` on a word-final sigma;
  ``test_final_sigma_match_divergence_is_named`` records it by name.

The catalogue table below is chosen so none of D1-D4/cap/fold can fire in the
three parity methods; those methods assert equality exactly, not an average.

No desktop, account, Mint guest, network, asset or dock state is touched.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded, run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded, run_required
from tests.compiled_probe_cache import cached_build
from tests.qt_toolchain_support import build_failure_report, toolchain_env
from tests.qt_toolchain_support import qt_toolchain as _toolchain

ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "prototype" / "classic" / "LauncherOverlay.qml"
MODEL = ROOT / "prototype" / "classic" / "LauncherModel.h"
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"
OVERLAY = ROOT / "prototype" / "classic" / "LauncherOverlay.qml"
EXPORT_AUDIT = ROOT / "rust" / "canopy-launch" / "tests" / "export_callers.rs"

# The Rust C API leg: built from the capi crate's own release staticlib, linked
# into this probe exactly as rust/canopy-launch-capi/tests/rank_parity_driver.py
# links its proven C caller.  These are build inputs, never product wiring.
CAPI_ROOT = ROOT / "rust" / "canopy-launch-capi"
CAPI_INCLUDE = CAPI_ROOT / "include"
CAPI_STATICLIB = CAPI_ROOT / "target" / "release" / "libcanopy_launch_capi.a"
NATIVE_LIBS = ("-lws2_32", "-luserenv", "-lntdll", "-lsynchronization")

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
#include "canopy_launch.h"

#include <cstdint>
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

// The Rust-kernel leg.  Mirrors the corpus rules in
// tools/qa/launcher_rank_probe.py: a title that is empty, over 256 chars or
// carries a control char cannot be newline-framed, so it is skipped; both
// buffers are NUL-terminated because the C API reads C strings.  The counter
// is read around the single call, so a leg that ranked from its own copy
// cannot pass.  A negative count fails closed (capi.rs:1005-1017): never read
// a truncated ranking as an empty one.
static QStringList kernelOrder(const QString &query, const QStringList &names,
                               int *readsDelta, int *countOut)
{
    QByteArray joined;
    for (const QString &name : names) {
        if (name.isEmpty() || name.size() > 256)
            continue;
        bool control = false;
        for (int i = 0; i < name.size(); ++i) {
            const ushort code = name.at(i).unicode();
            if (code < 0x20 || code == 0x7f) { control = true; break; }
        }
        if (control)
            continue;
        joined.append(name.toUtf8());
        joined.append('\n');
    }
    joined.append('\0');

    const QByteArray key = query.toUtf8();
    static char out[1 << 20];
    out[0] = '\0';
    const uint64_t before = canopy_launch_rank_reads();
    const int count = canopy_launch_rank(key.constData(), joined.constData(),
                                         out, sizeof(out));
    const uint64_t after = canopy_launch_rank_reads();
    *readsDelta = static_cast<int>(after - before);
    *countOut = count;

    QStringList ordered;
    if (count < 0)   // fail closed; out[0] is NUL on this path
        return ordered;
    QByteArray cursor(out);
    for (int i = 0; i < count && !cursor.isEmpty(); ++i) {
        const int nl = cursor.indexOf('\n');
        const QByteArray field = nl < 0 ? cursor : cursor.left(nl);
        ordered.append(QString::fromUtf8(field));
        if (nl < 0)
            break;
        cursor = cursor.mid(nl + 1);
    }
    return ordered;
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

            // The Rust kernel's own answer, via the C API, for the same
            // catalogue and query.  Measured here, never wired into the
            // product; `reads` is the counter delta for this one call.
            int kernelReads = 0;
            int kernelCount = 0;
            const QStringList kernelNames =
                kernelOrder(query, names, &kernelReads, &kernelCount);
            QJsonObject kernel;
            kernel.insert(QStringLiteral("order"),
                          QJsonArray::fromStringList(kernelNames));
            kernel.insert(QStringLiteral("count"), kernelCount);
            kernel.insert(QStringLiteral("enter"),
                          kernelNames.isEmpty() ? QString() : kernelNames.first());
            kernel.insert(QStringLiteral("reads"), kernelReads);

            QJsonObject row;
            row.insert(QStringLiteral("query"), query);
            row.insert(QStringLiteral("qml"), qml);
            row.insert(QStringLiteral("model"), model);
            row.insert(QStringLiteral("kernel"), kernel);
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


def _decode(raw) -> str:
    """Decode a bounded child's bytes: UTF-8, with a cp1252 Qt/host fallback."""
    if isinstance(raw, str):
        return raw
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def _cargo():
    """(cargo executable, its bin dir or None), or (None, None) when absent.

    On this host rustup shims live in $HOME/.cargo/bin and are not on the bash
    PATH, so look there first before falling back to PATH.
    """
    shim_dir = Path.home() / ".cargo" / "bin"
    shim = shim_dir / ("cargo.exe" if os.name == "nt" else "cargo")
    if shim.is_file() or shim.is_symlink():
        return str(shim), shim_dir
    found = next((Path(p) / ("cargo.exe" if os.name == "nt" else "cargo")
                  for p in os.environ.get("PATH", "").split(os.pathsep) if p), None)
    if found is not None and found.is_file():
        return str(found), found.parent
    return None, None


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

        # Build the capi release staticlib the same way the proven FFI driver
        # does.  A missing Rust toolchain is a SKIP with an explicit reason;
        # a present toolchain that fails to produce the artifact is a FAIL.
        cargo, cargo_dir = _cargo()
        if cargo is None:
            raise unittest.SkipTest(
                "Rust cargo toolchain not available: no cargo in $HOME/.cargo/bin "
                "or on PATH; the canopy_launch_rank kernel leg cannot be measured")
        cargo_env = os.environ.copy()
        if cargo_dir is not None:
            cargo_env["PATH"] = str(cargo_dir) + os.pathsep + cargo_env.get("PATH", "")
        cargo_cmd = [cargo, "build", "--release", "--manifest-path",
                     str(CAPI_ROOT / "Cargo.toml")]
        cargo_run = run_bounded(cargo_cmd, 900,
                                label="cargo build canopy-launch-capi staticlib",
                                env=cargo_env, cwd=str(ROOT), text=False)
        if cargo_run.returncode != 0:
            raise AssertionError(
                "cargo build of the capi staticlib exited %d:\n%s"
                % (cargo_run.returncode, _decode(cargo_run.stderr)[-4000:]))
        if not CAPI_STATICLIB.is_file():
            raise AssertionError("capi staticlib missing after cargo build: "
                                 + str(CAPI_STATICLIB))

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
                           "-I" + str(MODEL.parent), "-I" + str(CAPI_INCLUDE),
                           str(source), str(CAPI_STATICLIB),
                           "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Gui",
                           "-lQt6Core", *NATIVE_LIBS, "-o", str(binary)]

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
                    compile_cmd, _decode(built.stdout),
                    compiler=gpp, libs=libs, returncode=built.returncode,
                    context="the compiled launcher ranking parity probe did not build"))

            env = toolchain_env(gpp)
            env["QT_QPA_PLATFORM"] = "offscreen"
            env["QT_FORCE_STDERR_LOGGING"] = "1"
            env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
            env.pop("DISPLAY", None)
            # bounds: every child goes through run_bounded, which kills the
            # whole tree on expiry.  The compiled probe's C++ source is a
            # constant in this module; it loads one QML file offscreen.
            run = run_bounded([str(binary), str(QML), str(cases_path)], 120,
                              env=env, cwd=str(workspace), text=False,
                              label="compiled launcher ranking parity probe")
            output = _decode(run.stdout).strip().splitlines()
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
                # The Rust kernel leg, measured not wired.  The catalogue table
                # has no D1-D4/cap/fold divergence, so all three orders and
                # Enter targets agree exactly here -- not on an average.  The
                # accepted divergences are named in the module docstring and
                # recorded by test_result_cap_is_a_prefix_not_parity (D3) and
                # test_final_sigma_match_divergence_is_named (D4).
                self.assertEqual(row["qml"]["order"], row["kernel"]["order"],
                                 "kernel order differs from QML for %r" % query)
                self.assertEqual(row["model"]["order"], row["kernel"]["order"],
                                 "kernel order differs from model for %r" % query)
                self.assertEqual(row["kernel"]["reads"], 1,
                                 "kernel call counter did not advance exactly "
                                 "once for %r" % query)
                self.assertEqual(row["kernel"]["enter"], row["qml"]["enter"],
                                 "kernel Enter differs from QML for %r" % query)

    def test_the_typed_title_is_what_enter_launches(self):
        rows = _rows(self.payload, "catalogue")
        for query, expected in EXACT_QUERIES:
            row = rows[query]
            with self.subTest(query=query):
                self.assertEqual(row["qml"]["enter"], expected,
                                 "typing %r launched %r" % (query, row["qml"]["enter"]))
                self.assertEqual(row["qml"]["order"][0], expected)
                self.assertEqual(row["kernel"]["enter"], expected,
                                 "kernel Enter for %r launched %r"
                                 % (query, row["kernel"]["enter"]))

    def test_exact_beats_prefix_beats_substring(self):
        row = _rows(self.payload, "catalogue")["term"]
        self.assertEqual(row["qml"]["order"],
                         ["Term", "Terminal Emulator", "Terminal"])
        self.assertEqual(row["kernel"]["order"],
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
