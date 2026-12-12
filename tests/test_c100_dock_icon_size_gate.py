"""Contain one bad production-pack PNG to the icon it belongs to (#1037).

Until this change, ``RoundedDockIconProvider.cpp`` treated an over-limit
(>3,000,000 bytes), undeclared, missing or digest-mismatched pack file as a
defect of the *whole* SHA-locked five-icon production pack: it set one
``valid`` flag false, so every one of the five icons silently fell back to
upscaling the 192px cache at 2x and 3x, with no error anywhere.

The contract these tests pin:

* a rejected file is invalid for that icon only; the pack keeps its identity
  and the other icons keep their real 2x/3x raster, byte for byte;
* the provider reports which icon/density fell back and why, instead of the
  degradation being inferable only from blurriness;
* the cached 192px size, the rounding geometry and the rendering of a good
  icon are unchanged.

The behavioural half builds a small offline harness against the real
``RoundedDockIconProvider.cpp`` with the local Qt toolchain (qmake's pkg-config
+ rcc), exports a genuine pack through ``exportFiveProductionPack()`` and
mutates one file at a time. It skips with an explicit reason when no Qt C++
toolchain is present, because the alternative — asserting a hand-written model
of the C++ — would not prove anything about the shipped code.

Nothing here renders, screenshots or approves an icon; the pixel comparisons
are byte comparisons of QImage buffers produced by the same binary in the same
run.
"""
from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
from tests.compiled_probe_cache import cached_build

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest tool child took 7.10 s and the C++ compile 109.0 s
# (median 34.1 s, so 6x the median is 205 s and 2x the slowest is 218 s).
# Rounded up to a 30 s multiple.  Both go through the tree-killing harness:
# rcc and the compiler spawn cc1plus and ld, which outlive
# `subprocess.run(timeout=)` on Windows, so the stdlib bound is not a bound.
TOOL_TIMEOUT_SECONDS = 30
COMPILE_TIMEOUT_SECONDS = 240

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
PROVIDER, HEADER, APPROVED = (
    CLASSIC / "RoundedDockIconProvider.cpp",
    CLASSIC / "RoundedDockIconProvider.h",
    CLASSIC / "assets" / "approved",
)
APPROVED_MANIFEST, FIVE, MAX_PACK_FILE_BYTES, MIN_PACK_FILE_BYTES = (
    APPROVED / "manifest.json",
    ("browser", "mail", "files", "terminal", "settings"),
    3_000_000,
    100,
)

REASONS = ("undeclared", "missing", "symlink", "oversize", "undersize",
           "unreadable", "digest", "undecodable")


def source() -> str:
    return PROVIDER.read_bytes().decode("utf-8")


def block(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


HARNESS = r'''// Offline harness for the dock production-pack size gate (#1037).
// Built by tests/test_c100_dock_icon_size_gate.py against the real
// RoundedDockIconProvider.cpp; prints one JSON object on stdout.
#include "RoundedDockIconProvider.h"

#include <QCoreApplication>
#include <QCryptographicHash>
#include <QDir>
#include <QFileInfo>
#include <QImage>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QString>

#include <cstdio>

#ifdef HAS_FALLBACK_REPORT
namespace canopy_dock_icons {
struct DockIconPackFallback {
    QString id;
    QString relativePath;
    int density = 0;
    QString reason;
};
QVector<DockIconPackFallback> productionPackFallbacks();
}
#endif

static QString imageDigest(const QImage &image)
{
    if (image.isNull())
        return QStringLiteral("null");
    QCryptographicHash hash(QCryptographicHash::Sha256);
    for (int y = 0; y < image.height(); ++y)
        hash.addData(QByteArrayView(
            reinterpret_cast<const char *>(image.constScanLine(y)),
            image.bytesPerLine()));
    return QString::fromLatin1(hash.result().toHex());
}

static QJsonObject describe(const QImage &image)
{
    QJsonObject row;
    row.insert(QStringLiteral("sha256"), imageDigest(image));
    row.insert(QStringLiteral("width"), image.width());
    row.insert(QStringLiteral("height"), image.height());
    return row;
}

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    const QStringList args = app.arguments();
    if (args.size() < 4) {
        std::fprintf(stderr, "usage: export|probe <approvedRoot> <packRoot>\n");
        return 2;
    }
    const QString mode = args.at(1);
    const QString approvedRoot = args.at(2);
    QString error;

    if (mode == QLatin1String("export")) {
        RoundedDockIconProvider provider(approvedRoot, QString(), false, &error,
                                         false, false, true, true, QString());
        if (!provider.isValid()) {
            std::fprintf(stderr, "export provider invalid: %s\n", qPrintable(error));
            return 3;
        }
        if (!provider.exportFiveProductionPack(args.at(3), approvedRoot, &error)) {
            std::fprintf(stderr, "export failed: %s\n", qPrintable(error));
            return 3;
        }
        std::printf("{\"exported\":true}\n");
        return 0;
    }
    if (mode != QLatin1String("probe")) {
        std::fprintf(stderr, "unknown mode\n");
        return 2;
    }

    // The shell's production wiring: clean-matte renderer + five-center mode,
    // exactly what main.cpp selects for the approved default path.
    RoundedDockIconProvider provider(approvedRoot, QString(), false, &error,
                                     false, false, true, true, args.at(3));

    QJsonObject out;
    out.insert(QStringLiteral("valid"), provider.isValid());
    out.insert(QStringLiteral("pack_verified"), provider.productionPackVerified());
    out.insert(QStringLiteral("error"), error);

    QJsonObject images;
    if (provider.isValid()) {
        for (const QString &id : {QStringLiteral("browser"), QStringLiteral("mail"),
                                  QStringLiteral("files"), QStringLiteral("terminal"),
                                  QStringLiteral("settings")}) {
            QJsonObject perIcon;
            QSize size;
            perIcon.insert(QStringLiteral("1x"),
                           describe(provider.requestImage(id, &size, QSize())));
            perIcon.insert(QStringLiteral("54"),
                           describe(provider.requestImage(id, &size, QSize(54, 54))));
            perIcon.insert(QStringLiteral("2x"),
                           describe(provider.requestImage(id, &size, QSize(384, 384))));
            perIcon.insert(QStringLiteral("3x"),
                           describe(provider.requestImage(id, &size, QSize(576, 576))));
            images.insert(id, perIcon);
        }
    }
    out.insert(QStringLiteral("images"), images);

#ifdef HAS_FALLBACK_REPORT
    QJsonArray rows;
    for (const auto &row : canopy_dock_icons::productionPackFallbacks()) {
        QJsonObject entry;
        entry.insert(QStringLiteral("id"), row.id);
        entry.insert(QStringLiteral("density"), row.density);
        entry.insert(QStringLiteral("relative"), row.relativePath);
        entry.insert(QStringLiteral("reason"), row.reason);
        rows.append(entry);
    }
    out.insert(QStringLiteral("fallbacks"), rows);
#endif

    const QByteArray json = QJsonDocument(out).toJson(QJsonDocument::Compact);
    std::fwrite(json.constData(), 1, size_t(json.size()), stdout);
    std::fputc('\n', stdout);
    return 0;
}
'''

QRC = """<RCC>
  <qresource prefix="/Canopy/Classic">
    <file alias="assets/approved/manifest.json">manifest.json</file>
  </qresource>
</RCC>
"""


def _candidate_bin_dirs() -> list[Path]:
    return [Path(r"C:/msys64/ucrt64/bin"), Path(r"C:/msys64/ucrt64/share/qt6/bin"),
            Path(r"C:/msys64/mingw64/bin")]


def _which(name: str, extra: list[Path]) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for directory in extra:
        for suffix in ("", ".exe"):
            candidate = directory / (name + suffix)
            if candidate.is_file():
                return str(candidate)
    return None


def _which_beside(name: str, directories: list[Path]) -> str | None:
    """*name* from *directories* first, ``PATH`` only after.

    The compiler has to be the one installed with the Qt that provides these
    libraries.  ``_which`` searches ``PATH`` first, and on a host with a second
    mingw-w64 in front of the Qt prefix that picks a driver whose CRT support
    archive does not match this Qt -- ld then resolves ``-lmingw32`` to the Qt
    prefix's ``libmingw32.a`` and reports ``_gnu_exception_handler`` as
    undefined.  The Qt prefix wins here for that reason.
    """
    for directory in directories:
        for suffix in ("", ".exe"):
            candidate = directory / (name + suffix)
            if candidate.is_file():
                return str(candidate)
    return shutil.which(name)


class Toolchain:
    """Local Qt C++ toolchain used to build the behavioural harness."""

    def __init__(self) -> None:
        extra = _candidate_bin_dirs()
        qmake = _which("qmake6", extra) or _which("qmake", extra)
        if qmake is None:
            raise unittest.SkipTest(
                "NOT_RUN: no qmake/qmake6 on this host, so the compiled "
                "RoundedDockIconProvider harness cannot be built")
        self.qmake, self.env = qmake, dict(os.environ)
        self.qt_bins, self.qt_libexecs = (
            Path(self._query("QT_INSTALL_BINS")),
            Path(self._query("QT_INSTALL_LIBEXECS")),
        )
        dirs = [self.qt_bins, self.qt_libexecs] + extra
        self.path = os.pathsep.join(str(d) for d in dirs)
        self.env["PATH"] = self.path + os.pathsep + self.env.get("PATH", "")
        rcc, pkgconfig = _which("rcc", dirs), _which("pkg-config", dirs)
        cxx = (_which_beside("g++", dirs) or _which_beside("c++", dirs)
               or _which_beside("clang++", dirs))
        missing = [name for name, value in
                   (("rcc", rcc), ("pkg-config", pkgconfig),
                    ("C++ compiler", cxx)) if value is None]
        if missing:
            raise unittest.SkipTest(
                "NOT_RUN: Qt toolchain incomplete (missing "
                + ", ".join(missing) + ")")
        assert rcc and pkgconfig and cxx  # narrowed for the type checker
        self.rcc, self.pkgconfig, self.cxx = rcc, pkgconfig, cxx
        if self._pc("--exists", "Qt6Quick", "Qt6Gui", "Qt6Core").returncode != 0:
            raise unittest.SkipTest(
                "NOT_RUN: pkg-config has no Qt6Quick/Qt6Gui/Qt6Core")
        self.cflags = shlex.split(
            self._pc("--cflags", "Qt6Quick", "Qt6Gui", "Qt6Core").stdout)
        self.libs = shlex.split(
            self._pc("--libs", "Qt6Quick", "Qt6Gui", "Qt6Core").stdout)

    def _query(self, key: str) -> str:
        result = run_required([self.qmake, "-query", key], TOOL_TIMEOUT_SECONDS,
                              label="qmake -query " + key, env=self.env)
        if result.returncode != 0:
            raise AssertionError("qmake -query %s failed rc=%d:\n%s"
                                 % (key, result.returncode, result.stderr))
        return result.stdout.strip()

    def _pc(self, *args: str) -> subprocess.CompletedProcess:
        return run_required([self.pkgconfig, *args], TOOL_TIMEOUT_SECONDS,
                            label="pkg-config " + " ".join(args), env=self.env)


class DockIconSizeGateSourceContracts(unittest.TestCase):
    """Always-on contracts; no compiler required."""

    @classmethod
    def setUpClass(cls):
        cls.text = source()

    def test_a_file_level_failure_no_longer_invalidates_the_pack(self):
        body = block(self.text, "// Per-file gate.", "if (valid) {")
        self.assertNotIn("valid = false", body)
        self.assertNotIn("valid=false", body)
        # The size comparisons live in the per-file helper, never in the
        # pack-wide identity block.
        identity = block(self.text, "bool valid =", "// Per-file gate.")
        self.assertNotIn("3'000'000", identity)
        self.assertNotIn("info.size()", identity)

    def test_pack_identity_checks_are_still_pack_wide(self):
        identity = block(self.text, "bool valid =", "// Per-file gate.")
        for marker in ("renderer", "schema_version", "source_manifest_sha256",
                       "toArray().size() == 15", "entriesByPath.contains(path)",
                       "expected.size() != 64", "valid = false"):
            with self.subTest(marker=marker):
                self.assertIn(marker, identity)

    def test_metadata_gate_precedes_open_read_and_hash(self):
        helper = block(self.text, "QString packFileRejection(",
                       "\n}  // namespace")
        order = ["info.isSymLink()", "!info.exists()", "info.size() > kMaxPackFileBytes",
                 "info.size() < kMinPackFileBytes", "png.open(", "png.readAll()",
                 "sha256(bytes) != expectedSha256"]
        positions = [helper.index(token) for token in order]
        self.assertEqual(positions, sorted(positions))
        # The declared bound must be the same 3 MB refusal and 100 B floor.
        self.assertRegex(self.text, r"kMaxPackFileBytes = 3'000'000;")
        self.assertRegex(self.text, r"kMinPackFileBytes = 100;")

    def test_every_rejection_reason_has_a_stable_token(self):
        for reason in REASONS:
            with self.subTest(reason=reason):
                self.assertIn('kPackReason%s = "%s";' % (
                    reason.capitalize(), reason), self.text)
                self.assertIn('kPackReason%s' % reason.capitalize(), self.text)

    def test_provider_reports_which_icon_fell_back_and_why(self):
        self.assertIn("struct DockIconPackFallback {", self.text)
        for field in ("QString id;", "QString relativePath;", "int density = 0;",
                      "QString reason;"):
            with self.subTest(field=field):
                self.assertIn(field, self.text)
        self.assertIn("QVector<DockIconPackFallback> productionPackFallbacks();",
                      self.text)
        # One greppable log line per excluded file, plus a pack summary.
        self.assertIn(
            '"canopy.dock.iconpack.fallback id=%s density=%d reason=%s relative=%s"',
            self.text)
        self.assertIn('"canopy.dock.iconpack.degraded files=%d of %d pack=%s"',
                      self.text)

    def test_the_report_is_bounded_and_deduplicated(self):
        helper = block(self.text, "void recordPackFallback(", "// Returns the stable")
        self.assertIn("rows.size() >= kPackFileCount", helper)
        self.assertIn("row.id == id && row.density == density", helper)
        self.assertIn("kPackFileCount = 15;", self.text)

    def test_one_x_falls_back_per_icon_not_per_pack(self):
        body = block(self.text, "// Five ONLY. Frozen Calendar", "m_images.insert(id, rendered);")
        self.assertIn("productionPackFileRejected(m_productionPackRoot, id, 1)",
                      body)
        self.assertIn("renderFiveAtDensity(original, id, 1, error)", body)
        # A rejected or undecodable 1x file must not clear the sibling icons.
        self.assertNotIn("m_images.clear()", body.split("renderFiveAtDensity")[0])

    def test_request_image_consults_the_report_for_that_icon_only(self):
        body = block(self.text, "QImage RoundedDockIconProvider::requestImage(",
                     "\n}")
        self.assertIn("productionPackFileRejected(m_productionPackRoot, key, density)",
                      body)
        self.assertIn('"%1x/%2.png"', body)
        # The pre-existing 2x/3x fallback (scaling the 192px cache) is kept.
        self.assertIn("original.scaled(requestedSize", body)

    def test_cached_size_rounding_geometry_and_renderer_are_unchanged(self):
        for marker in ("constexpr int kCanvasPixels = 192;",
                       "constexpr int kInsetPixels = 12;",
                       "constexpr int kRoundedRadius = 36;",
                       "constexpr int kMaxRequestPixels = 256;"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.text)
        render = block(self.text, "QImage renderFiveAtDensity(",
                       "const QHash<QString, QPointF> kOpticalBalanceOffset")
        # The one function that turns an approved master into a dock icon keeps
        # its exact paint sequence: canvas, face, radius, 14px edge fill, and
        # the density scale. The whole-file byte pin in
        # tests/test_classic_five_icon_runtime_mode.py holds the rest.
        sequence = [
            "QImage rendered(kCanvasPixels * density, kCanvasPixels * density,",
            "painter.scale(density, density);",
            "const QRectF face(kInsetPixels, kInsetPixels,",
            "outline.addRoundedRect(face, kRoundedRadius, kRoundedRadius);",
            "const QImage edgeFill = source.scaled(",
            "14, 14, Qt::IgnoreAspectRatio, Qt::SmoothTransformation)",
            "painter.drawImage(face, edgeFill);",
            "artwork.translate(kFiveDockCenterOffsets.value(id));",
            "painter.drawImage(artwork, source);",
        ]
        positions = [render.index(token) for token in sequence]
        self.assertEqual(positions, sorted(positions))
        # Containment never leaks into the renderer.
        for forbidden in ("Pack", "m_productionPack", "Fallback", "recordPack"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, render)

    def test_frozen_qml_and_header_are_untouched(self):
        header = HEADER.read_text(encoding="utf-8")
        # The report is a translation-unit API in the .cpp; the class layout is
        # not widened for it.
        for marker in ("productionPackFallback", "DockIconPackFallback",
                       "canopy_dock_icons"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, header)


class DockIconSizeGateBehavior(unittest.TestCase):
    """Builds the real provider and mutates one pack file at a time."""

    @classmethod
    def setUpClass(cls):
        cls.tc, cls.work = Toolchain(), Path(tempfile.mkdtemp(prefix="canopy-dock-gate-"))
        (cls.work / "harness.cpp").write_text(HARNESS, encoding="utf-8")
        shutil.copyfile(APPROVED_MANIFEST, cls.work / "manifest.json")
        (cls.work / "manifest.qrc").write_text(QRC, encoding="utf-8")
        rcc_run = run_required(
            [cls.tc.rcc, str(cls.work / "manifest.qrc"), "-o",
             str(cls.work / "qrc_manifest.cpp")],
            TOOL_TIMEOUT_SECONDS, label="rcc manifest.qrc", env=cls.tc.env)
        if rcc_run.returncode != 0:
            raise AssertionError("rcc failed rc=%d:\n%s"
                                 % (rcc_run.returncode, rcc_run.stderr))
        cls.binary = cls.work / "dock_gate_harness"
        command = ([cls.tc.cxx, "-std=c++17", "-O1", "-DHAS_FALLBACK_REPORT",
                    "-I", str(CLASSIC), *cls.tc.cflags, str(cls.work / "harness.cpp"),
                    str(cls.work / "qrc_manifest.cpp"), str(PROVIDER),
                    "-o", str(cls.binary), *cls.tc.libs])
        # The compiler spawns cc1plus and ld; run_required is run_bounded plus
        # a named timeout, so a killed tree fails here by command and bound.
        built = cached_build(
            command, env=cls.tc.env, label="dock gate harness compile",
            run=lambda argv: run_required(argv, COMPILE_TIMEOUT_SECONDS,
                                          label="dock gate harness compile",
                                          env=cls.tc.env))
        if built.returncode != 0:
            raise AssertionError("harness build failed:\n" + built.stderr[-4000:])
        cls.pack_good = cls.work / "pack_good"
        exported = run_required(
            [str(cls.binary), "export", str(APPROVED).replace("\\", "/"),
             str(cls.pack_good).replace("\\", "/")],
            TOOL_TIMEOUT_SECONDS, label="dock gate pack export", env=cls.tc.env)
        if exported.returncode != 0:
            raise AssertionError("pack export failed:\n" + exported.stderr)
        cls.good = cls._probe(cls.pack_good)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, "work", ""), ignore_errors=True)

    @classmethod
    def _probe(cls, pack: Path) -> dict:
        result = run_required(
            [str(cls.binary), "probe", str(APPROVED).replace("\\", "/"),
             str(pack).replace("\\", "/")],
            TOOL_TIMEOUT_SECONDS, label="dock gate pack probe", env=cls.tc.env)
        if result.returncode != 0:
            raise AssertionError("probe failed rc=%d:\n%s"
                                 % (result.returncode, result.stderr[-2000:]))
        return json.loads(result.stdout)

    def pack(self, name: str) -> Path:
        target = self.work / name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(self.pack_good, target)
        return target

    def probe(self, pack: Path) -> dict:
        return self._probe(pack)

    @staticmethod
    def rows(probed: dict) -> list[tuple[str, int, str]]:
        return [(row["id"], row["density"], row["reason"])
                for row in probed.get("fallbacks", [])]

    def assert_siblings_identical(self, probed: dict, skip=()):
        for ident in FIVE:
            if ident in skip:
                continue
            for density in ("1x", "54", "2x", "3x"):
                with self.subTest(icon=ident, density=density):
                    self.assertEqual(
                        probed["images"][ident][density]["sha256"],
                        self.good["images"][ident][density]["sha256"])

    def test_clean_pack_reports_nothing(self):
        self.assertTrue(self.good["valid"])
        self.assertTrue(self.good["pack_verified"])
        self.assertEqual(self.rows(self.good), [])
        for ident in FIVE:
            self.assertEqual(self.good["images"][ident]["2x"]["width"], 384)
            self.assertEqual(self.good["images"][ident]["3x"]["width"], 576)

    def test_one_oversize_file_invalidates_only_that_icon(self):
        pack = self.pack("one_bad")
        (pack / "2x" / "mail.png").write_bytes(b"\x00" * (MAX_PACK_FILE_BYTES + 1))
        probed = self.probe(pack)
        self.assertTrue(probed["valid"])
        self.assertTrue(probed["pack_verified"], "the pack identity must survive")
        self.assertEqual(self.rows(probed),
                         [("mail", 2, "oversize")])
        self.assert_siblings_identical(probed, skip=("mail",))
        # 24 and 36 px per-side peers of the affected icon stay on the pack.
        self.assertEqual(probed["images"]["mail"]["3x"]["sha256"],
                         self.good["images"]["mail"]["3x"]["sha256"])

    def test_the_affected_icon_is_the_only_degraded_image(self):
        pack = self.pack("one_bad_control")
        (pack / "2x" / "mail.png").write_bytes(b"\x00" * (MAX_PACK_FILE_BYTES + 1))
        probed = self.probe(pack)
        # Negative control: the assertion above is sensitive, not vacuous.
        self.assertNotEqual(probed["images"]["mail"]["2x"]["sha256"],
                            self.good["images"]["mail"]["2x"]["sha256"])
        # The pre-existing fallback is kept verbatim: the 192px canvas is
        # returned and the requester scales it, so no 384px raster arrives for
        # this icon while its siblings get their real one.
        self.assertEqual(probed["images"]["mail"]["2x"]["width"], 192)

    def test_oversize_is_detected_before_any_decode(self):
        # 4 MB of non-PNG bytes: a decode-first gate would report "unreadable"
        # or "undecodable"; a metadata-first gate reports the size.
        pack = self.pack("oversize_junk")
        (pack / "1x" / "browser.png").write_bytes(b"X" * 4_000_000)
        probed = self.probe(pack)
        self.assertEqual(self.rows(probed), [("browser", 1, "oversize")])
        self.assert_siblings_identical(probed, skip=("browser",))
        # The in-memory source painter reproduces the exported 1x raster
        # exactly, so the contained source is not a different icon.
        self.assertEqual(probed["images"]["browser"]["1x"]["sha256"],
                         self.good["images"]["browser"]["1x"]["sha256"])

    def test_unreadable_file_is_reported_and_contained(self):
        pack = self.pack("locked")
        target = pack / "1x" / "files.png"
        with self.exclusive_read_lock(target) as locked:
            if not locked:
                self.skipTest("NOT_RUN: this host cannot make a file "
                              "unreadable to the provider process")
            probed = self.probe(pack)
        self.assertTrue(probed["pack_verified"])
        self.assertEqual(self.rows(probed), [("files", 1, "unreadable")])
        self.assert_siblings_identical(probed, skip=("files",))

    @staticmethod
    @contextlib.contextmanager
    def exclusive_read_lock(path: Path):
        if os.name == "nt":
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
            held = handle not in (0, -1, 0xFFFFFFFFFFFFFFFF)
            try:
                yield held
            finally:
                if held:
                    kernel32.CloseHandle(ctypes.c_void_p(handle))
        else:
            mode = path.stat().st_mode
            path.chmod(0)
            try:
                yield not os.access(path, os.R_OK)
            finally:
                path.chmod(mode)

    def test_corrupt_file_with_a_plausible_size_is_a_digest_rejection(self):
        pack = self.pack("digest")
        (pack / "3x" / "files.png").write_bytes(b"not a png" * 100)
        probed = self.probe(pack)
        self.assertEqual(self.rows(probed), [("files", 3, "digest")])
        self.assert_siblings_identical(probed, skip=("files",))

    def test_undersized_file_is_reported_as_undersize(self):
        pack = self.pack("tiny")
        (pack / "1x" / "settings.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        probed = self.probe(pack)
        self.assertEqual(self.rows(probed), [("settings", 1, "undersize")])
        self.assert_siblings_identical(probed, skip=("settings",))

    def test_missing_file_is_reported_as_missing(self):
        pack = self.pack("absent")
        (pack / "2x" / "terminal.png").unlink()
        probed = self.probe(pack)
        self.assertEqual(self.rows(probed), [("terminal", 2, "missing")])
        self.assert_siblings_identical(probed, skip=("terminal",))

    def test_all_files_bad_at_one_density_keep_the_pack_and_the_other_densities(self):
        pack = self.pack("all_2x_bad")
        for name in FIVE:
            (pack / "2x" / (name + ".png")).write_bytes(
                b"\x00" * (MAX_PACK_FILE_BYTES + 1))
        probed = self.probe(pack)
        self.assertTrue(probed["pack_verified"])
        self.assertEqual(sorted(self.rows(probed)),
                         sorted((ident, 2, "oversize") for ident in FIVE))
        for ident in FIVE:
            for density in ("1x", "54", "3x"):
                with self.subTest(icon=ident, density=density):
                    self.assertEqual(probed["images"][ident][density]["sha256"],
                                     self.good["images"][ident][density]["sha256"])

    def test_every_file_bad_reports_all_fifteen_and_keeps_the_identity(self):
        pack = self.pack("all_bad")
        for density in ("1x", "2x", "3x"):
            for name in FIVE:
                (pack / density / (name + ".png")).write_bytes(
                    b"\x00" * (MAX_PACK_FILE_BYTES + 1))
        probed = self.probe(pack)
        self.assertTrue(probed["valid"])
        self.assertTrue(probed["pack_verified"])
        self.assertEqual(len(self.rows(probed)), 15)
        self.assertEqual({row[2] for row in self.rows(probed)}, {"oversize"})
        # Nothing decodes from the pack, so the in-memory painter is used for
        # 1x; it reproduces the exported raster byte for byte.
        for ident in FIVE:
            with self.subTest(icon=ident):
                self.assertEqual(probed["images"][ident]["1x"]["sha256"],
                                 self.good["images"][ident]["1x"]["sha256"])
                self.assertNotEqual(probed["images"][ident]["3x"]["sha256"],
                                    self.good["images"][ident]["3x"]["sha256"])

    def test_report_names_icon_density_file_and_reason(self):
        pack = self.pack("report_shape")
        (pack / "3x" / "settings.png").write_bytes(b"\x00" * (MAX_PACK_FILE_BYTES + 1))
        probed = self.probe(pack)
        self.assertEqual(probed["fallbacks"], [{
            "id": "settings", "density": 3,
            "relative": "3x/settings.png", "reason": "oversize"}])
        self.assertEqual(probed["images"]["settings"]["3x"]["width"], 192)
        self.assertEqual(probed["images"]["mail"]["3x"]["width"], 576)


if __name__ == "__main__":
    unittest.main()
