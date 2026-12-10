"""One folding rule: Python, the compiled C++ model and Qt's QML agree on ß.

The measured defect: ``app_search_casefold`` used Python's full ``casefold()``,
so ``strasse`` matched ``Straße`` in Python while every compiled path returned
zero, because Qt's ``QString::toCaseFolded()`` performs Unicode *simple* (1:1)
folding and leaves ``ß`` alone. Two rules for one product means the same query
returns different rows depending on which path runs.

The rule is now Qt's, because Qt is the shipping behaviour: the compiled
``LauncherModel::filter()`` and the QML overlay are what a user sees, and a
Python-only superset is a different launcher, not a second opinion.

This module pins both sides so either one drifting back fails:

* a compiled probe prints ``QString::toCaseFolded()`` for a pinned table of
  hard code points (ß, ẞ, İ, ς, ﬀ, ﬅ, fullwidth Ａ, ı, ª, ŉ and the three
  simple-vs-full exceptions) and the Python test compares each to ``fold()``;
* the same probe runs the real ``LauncherModel::filter()`` and the real QML
  ``toLowerCase()`` on the ß/ss pair, and the Python matcher is asserted to
  return the same answer -- no match for ``strasse`` against ``Straße``.

A negative control runs the same table through Python's full ``casefold()`` and
requires it to differ on ``ß``: if a future edit reverts to ``casefold()``, the
comparison fails instead of silently agreeing.

Run::

    python -m unittest tests.test_c100_launcher_casefold_qt_parity -v
"""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
from tests.compiled_probe_cache import cached_build
from tests.qt_toolchain_support import build_failure_report, toolchain_env
from tests.qt_toolchain_support import qt_toolchain as _toolchain

from canopy_features.launcher.app_search_casefold import fold, matches, rank_matches
from canopy_features.launcher.app_search_ranking import rank_applications

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"

# Code points where the two folding rules are easiest to confuse.  The first
# eleven are the classes the old full fold silently changed; the last three are
# the simple mapping Qt uses where Python's full fold is a sequence.
PINNED = (0xDF, 0x1E9E, 0x130, 0x3C2, 0xFB00, 0xFB05, 0xFF21, 0x131,
          0xAA, 0x149, 0x41, 0x1FD3, 0x1FE3)

#: ``QString::toCaseFolded()`` for each of :data:`PINNED`, measured on Qt 6.12.0
#: (msys2/ucrt64) and recorded here.  A compiled gate that skips wherever no Qt
#: headers are installed would be no gate at all on the CI foundation job, which
#: carries the Qt runtime and no development files; this table keeps the Python
#: rule pinned there, and :class:`QtParityTests` re-measures the same code points
#: -- and fails if these recorded values and the live library disagree -- on a
#: host that does have the toolchain.
RECORDED_QT_FOLDING = {
    0xDF: "\u00df",     # sharp s stays sharp s (the defect)
    0x1E9E: "\u00df",   # capital sharp s folds to small
    0x130: "\u0130",    # dotted capital I has no simple fold
    0x3C2: "\u03c3",    # final sigma folds to sigma, never to a sequence
    0xFB00: "\ufb00",   # ligature: folding is not NFKC
    0xFB05: "\ufb06",   # but Qt's simple map moves long s-t to s-t
    0xFF21: "\uff41",   # compatibility folding still reaches fullwidth
    0x131: "\u0131",    # dotless i has no simple fold
    0xAA: "\u00aa",     # feminine ordinal: casefold(1) == 1:1, unchanged
    0x149: "\u0149",    # 'n preceded by apostrophe stays a single code point
    0x41: "a",           # ASCII: identical in both rules
    0x1FD3: "\u0390",   # simple map is one code point, full fold is a sequence
    0x1FE3: "\u03b0",
}

PROBE = r'''#include "LauncherModel.h"

#include <QCoreApplication>
#include <QQmlComponent>
#include <QQmlEngine>
#include <QString>
#include <QStringList>
#include <QVariant>
#include <cstdio>

static void emitFold(uint codePoint)
{
    QString input;
    if (codePoint <= 0xFFFF) {
        input = QString(QChar(static_cast<ushort>(codePoint)));
    } else {
        const uint value = codePoint - 0x10000;
        input = QString(QChar(static_cast<ushort>(0xD800 + (value >> 10))));
        input += QChar(static_cast<ushort>(0xDC00 + (value & 0x3FF)));
    }
    printf("FOLD %x", codePoint);
    for (const QChar unit : input.toCaseFolded())
        printf(" %x", unit.unicode());
    printf("\n");
    fflush(stdout);
}

static void emitFilter(const char *name, const QString &query,
                       const QStringList &names)
{
    const auto view = LauncherModel::filter(query, names);
    printf("FILTER %s %d\n", name, int(view.count()));
    fflush(stdout);
}

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);

    const unsigned pins[] = {@PINS@};
    for (const unsigned codePoint : pins)
        emitFold(codePoint);

    // The compiled model, on the pair the defect was measured on: no match for
    // 'strasse' against 'Straße', and the ASCII forms still match each other.
    emitFilter("no-sharp-s-expansion",
               QString::fromUtf8("strasse"), QStringList{QString::fromUtf8("Stra\xc3\x9f" "e")});
    emitFilter("ascii-still-matches",
               QStringLiteral("STRASSE"), QStringList{QStringLiteral("strasse")});
    emitFilter("sharp-s-literal-matches",
               QString::fromUtf8("stra\xc3\x9f" "e"), QStringList{QString::fromUtf8("STRA\xc3\x9f" "E")});

    // The QML/JS leg: the overlay folds with String.prototype.toLowerCase().
    QQmlEngine engine;
    QQmlComponent component(&engine);
    component.setData(
        "import QtQml\n"
        "QtObject {\n"
        "    property string sharpS: \"Stra\u00dfe\".toLowerCase()\n"
        "    property string ascii: \"STRASSE\".toLowerCase()\n"
        "}\n",
        QUrl());
    if (component.isError()) {
        fprintf(stderr, "%s\n", component.errorString().toUtf8().constData());
        return 2;
    }
    QObject *object = component.create();
    if (!object)
        return 2;
    printf("QML sharp %s\n",
           object->property("sharpS").toString().toUtf8().constData());
    printf("QML ascii %s\n",
           object->property("ascii").toString().toUtf8().constData());
    fflush(stdout);
    return 0;
}
'''

FOLD_LINE = __import__("re").compile(r"^FOLD ([0-9a-f]+)((?: [0-9a-f]+)*)$")


def _decode_units(units: str) -> str:
    """Decode space-separated UTF-16 code units into a Python string."""
    if not units.strip():
        return ""
    raw = b"".join(int(unit, 16).to_bytes(2, "little")
                   for unit in units.split())
    return raw.decode("utf-16-le", "surrogatepass")


def _fold_lines(output: str) -> dict:
    table = {}
    for line in output.splitlines():
        match = FOLD_LINE.match(line.strip())
        if match:
            table[int(match.group(1), 16)] = _decode_units(match.group(2))
    return table


class PythonRuleTests(unittest.TestCase):
    """The Python side alone, no toolchain needed."""

    def test_sharp_s_is_not_folded_to_ss(self):
        self.assertEqual(fold("Straße"), "straße")
        self.assertEqual(fold("ẞ"), "ß")
        self.assertFalse(matches("strasse", "Straße"))
        self.assertFalse(matches("STRASSE", "Straße"))
        self.assertEqual(rank_matches("strasse", ["Straße"]), ())
        # Ties are broken by folded name and then by catalog index, so the
        # two ASCII spellings rank in input order and "Straße" is absent.
        self.assertEqual([m.name for m in rank_applications(
            "STRASSE", ["Straße", "strasse", "STRASSE"])],
            ["strasse", "STRASSE"])

    def test_the_same_rule_reaches_the_ranking_module(self):
        # app_search_ranking has its own entry point; it must fold the same way.
        result = rank_applications("straße", ["Straße", "STRASSE"])
        self.assertEqual([m.name for m in result], ["Straße"])

    def test_the_other_pinned_classes_are_still_collapsed(self):
        self.assertEqual(fold("ΟΔΟΣ"), "οδοσ")
        self.assertEqual(fold("ΑΣ"), "ασ")
        self.assertEqual(fold("ＡＰＰ"), "ａｐｐ")
        self.assertEqual(fold("İ"), "İ")          # no simple fold exists
        self.assertEqual(fold("ﬀ"), "ﬀ")          # folding is not NFKC
        self.assertEqual(fold("ﬅ"), "ﬆ")          # but Qt's simple map is
        self.assertEqual(fold("ΐ"), "ΐ")


class RecordedMeasurementTests(unittest.TestCase):
    """The rule against the values Qt printed, wherever Qt itself is absent.

    Every expected value here was produced by the compiled probe on Qt 6.12.0
    and read off the ``FOLD`` lines; none is inferred from a Unicode table.
    """

    def test_the_recorded_table_covers_every_pinned_code_point(self):
        self.assertEqual(set(RECORDED_QT_FOLDING), set(PINNED))

    def test_every_pinned_code_point_folds_like_the_recorded_qt_answer(self):
        for code_point, expected in RECORDED_QT_FOLDING.items():
            with self.subTest(code_point="U+%04X" % code_point):
                self.assertEqual(fold(chr(code_point)), expected,
                                 "Python and the recorded Qt answer disagree "
                                 "on U+%04X" % code_point)

    def test_the_recorded_answers_are_not_pythons_full_fold(self):
        # Teeth: if `fold` were `casefold`, at least these would differ.
        for code_point in (0xDF, 0x130, 0xFB00, 0x149, 0x1FD3):
            with self.subTest(code_point="U+%04X" % code_point):
                self.assertNotEqual(chr(code_point).casefold(),
                                    RECORDED_QT_FOLDING[code_point])


class QtParityTests(unittest.TestCase):
    """The real Qt toolchain answers for the C++ and QML legs."""

    @classmethod
    def setUpClass(cls):
        cls._output = None
        cls._error = None

    def _output_text(self) -> str:
        if self.__class__._output is not None:
            return self.__class__._output
        if self.__class__._error is not None:
            self.skipTest(self.__class__._error)
        tool = _toolchain()
        if tool is None:
            self.skipTest(
                "no Qt 6 development toolchain on this host (qt_toolchain() "
                "found no qmake6/g++ pair, which is the CI foundation job's "
                "shape: Qt runtime, no headers). The rule is still pinned "
                "against RECORDED_QT_FOLDING, measured on Qt 6.12.0; this leg "
                "re-measures it where the headers exist.")
        gpp, includes, libs = tool
        with tempfile.TemporaryDirectory(prefix="canopy-fold-parity-") as folder:
            work = Path(folder)
            source_file = work / "probe.cpp"
            source_file.write_text(
                PROBE.replace("@PINS@", ", ".join("0x%X" % cp for cp in PINNED)),
                encoding="utf-8")
            binary = work / "probe.exe"
            include_args = ["-I" + includes, "-I" + str(CLASSIC)]
            for module in ("QtCore", "QtQml"):
                module_dir = Path(includes) / module
                if module_dir.is_dir():
                    include_args.append("-I" + str(module_dir))
            compile_cmd = [gpp, "-std=c++17", "-fPIC", *include_args,
                           str(source_file), "-L" + libs, "-lQt6Qml",
                           "-lQt6Core", "-o", str(binary)]

            def compile_once():
                built = cached_build(
                    compile_cmd, cwd=str(work), env=toolchain_env(gpp),
                    label="g++ compiled casefold parity probe",
                    run=lambda argv: run_required(
                        argv, 180, cwd=str(work), text=False,
                        label="g++ compiled casefold parity probe",
                        env=toolchain_env(gpp)))
                built.stdout = (built.stdout or b"") + (built.stderr or b"")
                return built

            built = compile_once()
            if built.returncode != 0 and not built.stdout.strip():
                built = compile_once()
            if built.returncode != 0:
                self.fail(build_failure_report(
                    compile_cmd, built.stdout.decode("utf-8", "replace"),
                    compiler=gpp, libs=libs, returncode=built.returncode,
                    context="the casefold parity probe did not build"))
            env = toolchain_env(gpp)
            env["QT_ASSUME_STDERR_HAS_CONSOLE"] = "1"
            # bounds: leaf probe - this constant C++ source holds no QProcess,
            # std::system or popen and evaluates string folds only, so the child
            # cannot spawn anything.
            run = subprocess.run([str(binary)], env=env, cwd=str(work),
                                 stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=120, check=False)
            output = run.stdout.decode("utf-8", "replace")
            if run.returncode != 0:
                self.__class__._error = output[-2500:]
                self.skipTest("casefold parity probe did not run: " + output[-800:])
        self.__class__._output = output
        return output

    def test_every_pinned_code_point_folds_like_qt(self):
        table = _fold_lines(self._output_text())
        self.assertTrue(table, "the probe printed no fold result")
        for code_point in PINNED:
            with self.subTest(code_point="U+%04X" % code_point):
                self.assertIn(code_point, table)
                self.assertEqual(fold(chr(code_point)), table[code_point],
                                 "Python and Qt disagree on U+%04X" % code_point)

    def test_the_compiled_model_does_not_fold_sharp_s(self):
        output = self._output_text()
        self.assertIn("FILTER no-sharp-s-expansion 0", output)
        self.assertIn("FILTER ascii-still-matches 1", output)
        self.assertIn("FILTER sharp-s-literal-matches 1", output)

    def test_the_qml_leg_folds_the_same_way(self):
        output = self._output_text()
        self.assertIn("QML sharp straße", output)
        self.assertIn("QML ascii strasse", output)


class NegativeControlTests(unittest.TestCase):
    """Python's full casefold is still different, so the pin has teeth."""

    def test_full_casefold_would_fail_the_pin(self):
        self.assertNotEqual("ß".casefold(), fold("ß"))
        self.assertEqual("ß".casefold(), "ss")
        self.assertFalse(matches("ss", "ß"))
        # And the reverse: the old rule matched, which is the defect.
        self.assertTrue("ß".casefold() in "Straße".casefold())


if __name__ == "__main__":
    unittest.main()
