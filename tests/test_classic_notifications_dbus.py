"""Contract and behaviour tests for the Classic D-Bus notification stream.

Scope: prototype/classic/NotificationBackend.{h,cpp},
prototype/classic/NotificationCenter.qml and the two CMake entries that register
them. This module adds tests only; it edits no production file.

Two layers, as in tests/test_safe_uri_open_gate_matrix.py:

* Source contract (always runs, no compiler): the backend links QtCore plus
  QtDBus only, contains no process/shell/filesystem/URL/network resolution, does
  not take over the org.freedesktop.Notifications name, never consumes a
  message, checks DBUS_SESSION_BUS_ADDRESS before touching the session bus (so
  Qt cannot autolaunch dbus-launch), and the QML panel keeps its three states
  and the 50-row cap.

* Behaviour (compiled harness over the real, unmodified header): every field is
  bounded and stripped, a NUL byte, a non-UTF-8 payload, an unpaired surrogate
  and an oversized payload are refused whole, urgency is clamped, the timestamp
  is the caller's clock, and the row list drops the oldest entry past 50.
  Without a Qt6 Core toolchain this layer is skipped (NOT RUN).

Honest reach: a session-bus client cannot subscribe to another connection's
method calls. The bus delivers Notify to the unique name that owns
org.freedesktop.Notifications, and Qt 6 QtDBus exposes no message filter at all
(QDBusConnection::installEventFilter is gone). The backend therefore installs
the filter when the platform has one, returns false so a real recipient is never
starved, and otherwise reports notify-filter-unavailable. Canopy never requests
the notification name: canopy_features.notifications.daemon_owner pins
plasmashell as the single upstream owner.
"""
import atexit
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
BACKEND_H = CLASSIC / "NotificationBackend.h"
BACKEND_CPP = CLASSIC / "NotificationBackend.cpp"
QML_PATH = CLASSIC / "NotificationCenter.qml"
CMAKE_PATH = CLASSIC / "CMakeLists.txt"

QT_PREFIX_ENV = "CANOPY_NOTIFICATION_QT6_PREFIX"
MSYS_UCRT64 = Path("C:/msys64/ucrt64")
COMPILE_TIMEOUT_SECONDS = 180
RUN_TIMEOUT_SECONDS = 120

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

HEADER = BACKEND_H.read_text(encoding="utf-8")
BACKEND = BACKEND_CPP.read_text(encoding="utf-8")
QML = QML_PATH.read_text(encoding="utf-8")
CMAKE = CMAKE_PATH.read_text(encoding="utf-8")


def _strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    kept = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("*"):
            continue
        kept.append(re.sub(r"(^|\s)//.*$", "", line))
    return "\n".join(kept)


# ---------------------------------------------------------------------------
# Harness: one case per stdin line
#   F\t<app hex>\t<summary hex>\t<body hex>\t<replaces|none>\t<urgency|none>\t<ms>
#   B\t<raw utf-8 bytes hex>            -> strict UTF-8 decode
#   L\t<count>                          -> append that many rows, report the list
#   R\t<replacesId>\t<summary hex>      -> replace an existing row
# stdout: accepted, refusal, truncated, appLen, summaryLen, bodyLen, urgency,
#         receivedAt, summary hex
# ---------------------------------------------------------------------------
HARNESS_CPP = r"""
#include "NotificationBackend.h"

#include <QString>

#include <iostream>
#include <string>

using namespace canopy::notifications;

namespace {

int hexVal(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool decodeHex(const std::string &hex, QString *out)
{
    if (hex.size() % 4 != 0)
        return false;
    std::u16string units;
    for (size_t i = 0; i < hex.size(); i += 4) {
        int v = 0;
        for (size_t j = 0; j < 4; ++j) {
            const int h = hexVal(hex[i + j]);
            if (h < 0) return false;
            v = (v << 4) | h;
        }
        units.push_back(static_cast<char16_t>(v));
    }
    *out = QString::fromUtf16(units.data(), static_cast<qsizetype>(units.size()));
    return true;
}

std::string encodeHex(const QString &s)
{
    static const char digits[] = "0123456789abcdef";
    std::string out;
    for (qsizetype i = 0; i < s.size(); ++i) {
        const unsigned u = s.at(i).unicode();
        for (int shift = 12; shift >= 0; shift -= 4)
            out.push_back(digits[(u >> shift) & 0xF]);
    }
    return out;
}

std::string fromHexBytes(const std::string &hex)
{
    std::string out;
    for (size_t i = 0; i + 1 < hex.size(); i += 2)
        out.push_back(static_cast<char>((hexVal(hex[i]) << 4) | hexVal(hex[i + 1])));
    return out;
}

void splitTabs(const std::string &line, std::string *parts, int *count, int maxParts)
{
    *count = 0;
    size_t start = 0;
    for (size_t i = 0; i <= line.size(); ++i) {
        if (i == line.size() || line[i] == '\t') {
            if (*count < maxParts)
                parts[(*count)++] = line.substr(start, i - start);
            start = i + 1;
        }
    }
}

}   // namespace

int main()
{
    std::string line;
    while (std::getline(std::cin, line)) {
        if (!line.empty() && line.back() == '\r')
            line.pop_back();
        std::string parts[8];
        int count = 0;
        splitTabs(line, parts, &count, 8);
        if (count < 2) {
            std::cout << "ERR\n";
            continue;
        }
        const std::string op = parts[0];

        if (op == "B") {
            QString decoded;
            const bool ok = decodeUtf8Strict(
                QByteArray(fromHexBytes(parts[1]).data()),
                &decoded);
            std::cout << (ok ? "1" : "0") << "\t" << encodeHex(decoded) << "\n";
            continue;
        }

        if (op == "L") {
            BoundedNotificationList list;
            const int n = std::stoi(parts[1]);
            for (int i = 0; i < n; ++i) {
                NotificationEntry e;
                e.id = quint64(i) + 1;
                e.summary = QStringLiteral("row");
                e.receivedAtMs = i;
                list.append(e);
            }
            std::cout << list.size() << '\t'
                      << (list.isEmpty() ? 0 : list.entries().first().id) << '\t'
                      << (list.isEmpty() ? 0 : list.entries().last().id) << '\n';
            continue;
        }

        if (op == "R") {
            BoundedNotificationList list;
            NotificationEntry first;
            first.id = 1;
            first.replacesId = quint32(std::stoul(parts[1]));
            first.summary = QStringLiteral("old");
            list.append(first);
            QString replacement;
            decodeHex(parts[2], &replacement);
            NotificationEntry second = first;
            second.id = 2;
            second.summary = replacement;
            list.append(second);
            std::cout << list.size() << '\t'
                      << list.entries().first().summary.toUtf8().constData() << '\n';
            continue;
        }

        if (op != "F" || count < 7) {
            std::cout << "ERR\n";
            continue;
        }

        RawNotification raw;
        decodeHex(parts[1], &raw.appName);
        decodeHex(parts[2], &raw.summary);
        decodeHex(parts[3], &raw.body);
        if (parts[4] != "none")
            raw.replacesId = quint32(std::stoul(parts[4]));
        if (parts[5] != "none")
            raw.hints.insert(QStringLiteral("urgency"), std::stoi(parts[5]));
        const qint64 receivedAt = std::stoll(parts[6]);

        const NotificationParse parsed = parseNotification(raw, receivedAt, 9);
        std::cout << (parsed.accepted ? 1 : 0) << '\t'
                  << refusalToken(parsed.refusal).toUtf8().constData() << '\t'
                  << (parsed.truncated ? 1 : 0) << '\t'
                  << parsed.entry.appName.size() << '\t'
                  << parsed.entry.summary.size() << '\t'
                  << parsed.entry.body.size() << '\t'
                  << parsed.entry.urgency << '\t'
                  << parsed.entry.receivedAtMs << '\t'
                  << encodeHex(parsed.entry.summary) << '\n';
    }
    return 0;
}
"""


def _qt_toolchain():
    prefixes = []
    if os.environ.get(QT_PREFIX_ENV):
        prefixes.append(Path(os.environ[QT_PREFIX_ENV]))
    prefixes.append(MSYS_UCRT64)
    for prefix in prefixes:
        qt_include = prefix / "include" / "qt6"
        if (qt_include / "QtCore").is_dir() and (prefix / "lib" / "libQt6Core.dll.a").is_file():
            for name in ("g++.exe", "g++"):
                compiler = prefix / "bin" / name
                if compiler.is_file():
                    return (str(compiler),
                            ["-I" + qt_include.as_posix(),
                             "-I" + (qt_include / "QtCore").as_posix()],
                            ["-L" + (prefix / "lib").as_posix(), "-lQt6Core"],
                            [str(prefix / "bin")])
    if shutil.which("pkg-config"):
        probe = run_bounded(["pkg-config", "--exists", "Qt6Core"], RUN_TIMEOUT_SECONDS,
                            label="pkg-config --exists Qt6Core")
        compiler = os.environ.get("CXX") or shutil.which("g++") or shutil.which("clang++")
        if probe.returncode == 0 and compiler:
            cflags = run_bounded(["pkg-config", "--cflags", "Qt6Core"],
                                 RUN_TIMEOUT_SECONDS,
                                 label="pkg-config --cflags Qt6Core").stdout.split()
            libs = run_bounded(["pkg-config", "--libs", "Qt6Core"],
                               RUN_TIMEOUT_SECONDS,
                               label="pkg-config --libs Qt6Core").stdout.split()
            return (compiler, cflags, libs, [])
    return None


_HARNESS = {}


def _harness():
    if "exe" not in _HARNESS:
        toolchain = _qt_toolchain()
        if toolchain is None:
            raise unittest.SkipTest(
                "NOT RUN: no Qt6 Core toolchain found (set %s)" % QT_PREFIX_ENV)
        compiler, compile_args, link_args, runtime = toolchain
        env = dict(os.environ)
        if runtime:
            env["PATH"] = os.pathsep.join(runtime + [env.get("PATH", "")])
        work = Path(tempfile.mkdtemp(prefix="notify-parse-harness-"))
        atexit.register(shutil.rmtree, str(work), True)
        source = work / "notify_parse_harness.cpp"
        source.write_text(HARNESS_CPP, encoding="utf-8")
        exe = work / ("harness.exe" if os.name == "nt" else "harness")
        command = ([compiler, "-std=c++17", "-O0", "-Wall", "-I" + CLASSIC.as_posix()]
                   + compile_args
                   + [source.as_posix(), "-o", exe.as_posix()]
                   + link_args)
        built = run_bounded(command, COMPILE_TIMEOUT_SECONDS,
                            label="notification parse harness compile",
                            cwd=str(work), env=env)
        if built.returncode != 0 or not exe.is_file():
            raise AssertionError("notification parse harness failed to compile (rc=%s): %s"
                                 % (built.returncode, built.stderr[-2000:]))
        _HARNESS["exe"] = exe
        _HARNESS["env"] = env
    return _HARNESS["exe"], _HARNESS["env"]


def _utf16(text):
    return text.encode("utf-16-be", "surrogatepass").hex()


def _run(lines):
    exe, env = _harness()
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    run = run_bounded([str(exe)], RUN_TIMEOUT_SECONDS,
                      label="notification parse harness",
                      input=payload, text=False, env=env)
    rows = run.stdout.decode("utf-8", "replace").splitlines()
    if run.returncode != 0 or len(rows) != len(lines):
        raise AssertionError("harness protocol failure: rc=%s rows=%d expected=%d stderr=%r"
                             % (run.returncode, len(rows), len(lines), run.stderr[-400:]))
    return rows


def _fields(app, summary, body, replaces="none", urgency="none", received=0):
    return "F\t%s\t%s\t%s\t%s\t%s\t%d" % (
        _utf16(app), _utf16(summary), _utf16(body), replaces, urgency, received)


class SourceContractTests(unittest.TestCase):
    """Always runs: no compiler needed."""

    def test_sources_and_wiring_exist(self):
        for path in (BACKEND_H, BACKEND_CPP, QML_PATH):
            self.assertTrue(path.is_file(), "missing " + path.relative_to(ROOT).as_posix())
        self.assertIn("NotificationBackend.cpp NotificationBackend.h", CMAKE)
        self.assertIn("CANOPY_HAVE_QTDBUS", CMAKE)
        self.assertIn("target_link_libraries(canopy-classic-spike PRIVATE Qt6::DBus)", CMAKE)

    def test_bounds_are_the_documented_limits(self):
        self.assertIn("kMaxFieldChars = 512", HEADER)
        self.assertIn("kMaxRawFieldBytes = 64 * 1024", HEADER)
        self.assertIn("kMaxTotalRawBytes = 128 * 1024", HEADER)
        self.assertIn("kMaxItems = 50", HEADER)
        self.assertIn("while (m_entries.size() > kMaxItems)", HEADER)
        self.assertIn("m_entries.removeFirst()", HEADER)

    def test_control_characters_are_stripped_before_bounding(self):
        self.assertIn("bool isStrippedControl(char16_t unit)", HEADER)
        self.assertIn("if (isStrippedControl(unit.unicode()))", HEADER)
        self.assertIn("out.truncate(kMaxFieldChars)", HEADER)
        # A truncated surrogate pair must not survive as an unpaired half.
        self.assertIn("isHighSurrogate()", HEADER)

    def test_backend_never_executes_resolves_or_spawns(self):
        forbidden = re.compile(
            r"\bQProcess\b|\bQDesktopServices\b|\bstartDetached\s*\("
            r"|\bQUrl\b|\bQFile\b|\bQDir\b|\bQFileInfo\b|\bQSettings\b"
            r"|\bQNetworkAccessManager\b|\bQHostInfo\b|\bg_spawn_\w+\s*\("
            r"|\b(?:system|popen|fork|exec[lv]p?e?)\s*\(")
        for path in (BACKEND_H, BACKEND_CPP):
            code = _strip_comments(path.read_text(encoding="utf-8"))
            hits = forbidden.findall(code)
            self.assertEqual(hits, [], path.name + " resolves or runs message content: "
                             + repr(hits))

    def test_backend_links_qt_core_and_dbus_only(self):
        for path in (BACKEND_H, BACKEND_CPP):
            code = path.read_text(encoding="utf-8")
            self.assertNotIn("QtWidgets", code)
            self.assertNotIn("<QWidget", code)
            self.assertNotIn("QApplication", code)
        self.assertIn("#if defined(CANOPY_HAVE_QTDBUS)", BACKEND)
        self.assertIn("#include <QDBusConnection>", BACKEND)
        self.assertIn("#include <QDBusMessage>", BACKEND)

    def test_session_bus_is_never_autolaunched(self):
        # Qt on Unix falls back to X11 autolaunch (dbus-launch) when the address
        # variable is unset; that would spawn a process. The address is checked
        # first and an empty value is a hard, honest "unavailable".
        code = _strip_comments(BACKEND)
        address = code.index('qgetenv("DBUS_SESSION_BUS_ADDRESS")')
        session_bus = code.index("QDBusConnection::sessionBus()")
        refusal = code.index('QStringLiteral("dbus-session-missing")')
        self.assertLess(address, session_bus)
        self.assertLess(address, refusal)
        self.assertLess(refusal, session_bus)

    def test_filter_never_consumes_a_message(self):
        body = _strip_comments(BACKEND)
        handler = body[body.index("Q_INVOKABLE bool message(const QDBusMessage &message)")
                       :]
        handler = handler[:handler.index("return false;") + len("return false;")]
        self.assertIn("observeMessage(message)", handler)
        self.assertTrue(handler.rstrip().endswith("return false;"),
                        "the filter must return false so the real recipient still gets the call")
        self.assertNotIn("return true", handler)

    def test_platform_filter_absence_is_reported_not_guessed(self):
        # Qt 6 has no installEventFilter on QDBusConnection. Detection is by
        # SFINAE, and the missing entry point becomes its own reason token.
        self.assertIn("supports_message_filter", BACKEND)
        self.assertIn("std::void_t", BACKEND)
        self.assertIn("if constexpr", BACKEND)
        self.assertIn('QStringLiteral("notify-filter-unavailable")', BACKEND)

    def test_backend_never_requests_the_notification_name(self):
        code = _strip_comments(BACKEND)
        for forbidden in ("registerService", "unregisterService", "QDBusInterface(",
                          "registerObject", "registerVirtualObject"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code,
                                 "Canopy must not take over org.freedesktop.Notifications")

    def test_missing_service_name_is_not_guessed_at(self):
        # Canopy never asks who owns org.freedesktop.Notifications. With no
        # owner at all (the measured case: a bare session bus) the backend
        # reports the same honest notify-filter-unavailable reason, because the
        # limitation is the bus client's, not the service's.
        code = _strip_comments(BACKEND)
        for forbidden in ("isServiceRegistered", "serviceOwner", "QDBusReply",
                          "interface()->isValid"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code)
        self.assertIn('QStringLiteral("notify-filter-unavailable")', code)

    def test_missing_singleton_degrades_instead_of_failing_to_load(self):
        # Qt 6.4 has no QQmlModuleRegistration, so a QML_ELEMENT type in an
        # executable module can be missing at runtime (CI saw
        # "ReferenceError: NotificationBackend is not defined"). The panel must
        # keep loading and fall back to its host disclosure, never fail closed
        # with a broken component.
        self.assertIn('typeof NotificationBackend !== "undefined" ? NotificationBackend : null',
                      QML)
        self.assertIn('if (!service || typeof service.notifications === "undefined")', QML)
        self.assertIn("static NotificationBackend *create(QQmlEngine *engine, QJSEngine *scriptEngine);",
                      HEADER)
        self.assertIn("NotificationBackend *NotificationBackend::create(QQmlEngine *, QJSEngine *)",
                      BACKEND)

    def test_timestamp_comes_from_the_caller(self):
        self.assertIn("qint64 receivedAtMs", HEADER)
        self.assertIn("entry.receivedAtMs = receivedAtMs", HEADER)
        self.assertIn("QDateTime::currentMSecsSinceEpoch()", BACKEND)
        # expire_timeout (argument 7) is never read.
        self.assertNotIn("arguments.at(7)", _strip_comments(BACKEND))

    def test_qml_keeps_three_states_and_the_service_cap(self):
        for token in ("no-host-notification-source", "invalid-host-notification-source",
                      "invalid-notification-service", "dbus-session-missing",
                      "notify-filter-unavailable"):
            with self.subTest(token=token):
                self.assertIn(token, QML)
        self.assertIn("readonly property int maxServiceItems: 50", QML)
        self.assertIn("supplied.length > maxServiceItems", QML)
        self.assertIn("function validServiceRecord(record)", QML)
        self.assertIn("service.connected === true ? \"ok\" : String(service.reason)", QML)

    def test_panel_surfaces_the_reason_when_the_bus_is_absent(self):
        self.assertIn('"Unavailable — no D-Bus session bus for notifications"', QML)
        self.assertIn("\"Unavailable — this Qt build cannot observe another "
                      "application's notifications\"", QML)
        self.assertIn("objectName: \"canopyNotificationDisclosure\"", QML)

    def test_qml_never_talks_to_a_bus_or_starts_a_timer(self):
        # Comment-free source: prose may name the Qt entry point the live-update
        # wiring has to explain is gone on Qt 6, while the code still may not
        # call it.
        for forbidden in ("DBus", "QProcess", "setTimeout", "Timer {", "WebSocket",
                          "Math.random"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, _strip_comments(QML))

    def test_existing_trusted_host_contract_is_unchanged(self):
        self.assertIn("readonly property int maxItems: 12", QML)
        self.assertIn("Unavailable — no host notification source", QML)
        self.assertIn("record.title.length > 120", QML)


class ParseBehaviourTests(unittest.TestCase):
    """Compiled harness over the real parser in NotificationBackend.h."""

    def test_ordinary_notification_is_accepted_and_kept(self):
        row = _run([_fields("Plasma", "Build finished", "3 targets", received=1000)])[0]
        accepted, refusal, truncated, app, summary, body, urgency, received, summary_hex = row.split("\t")
        self.assertEqual((accepted, refusal, truncated), ("1", "", "0"))
        self.assertEqual((app, summary, body), ("6", "14", "9"))
        self.assertEqual((urgency, received), ("1", "1000"))
        self.assertEqual(bytes.fromhex(summary_hex).decode("utf-16-be"), "Build finished")

    def test_hostile_summary_control_characters_are_stripped(self):
        hostile = "\x1b[31mALERT\x07\r\n\x00del\x7f\x9b"
        row = _run([_fields("app", hostile, "", received=5)])[0]
        fields = row.split("\t")
        # NUL is refused before stripping; remove it to test stripping alone.
        self.assertEqual(fields[0], "0")
        self.assertEqual(fields[1], "nul-byte")
        stripped = hostile.replace("\x00", "")
        row = _run([_fields("app", stripped, "", received=5)])[0]
        fields = row.split("\t")
        self.assertEqual(fields[0], "1")
        text = bytes.fromhex(fields[8]).decode("utf-16-be")
        self.assertEqual(text, "[31mALERTdel")
        for control in ("\x1b", "\x07", "\r", "\n", "\x7f", "\x9b"):
            self.assertNotIn(control, text)

    def test_ten_kilobyte_body_is_truncated_to_512(self):
        body = "z" * 10240
        row = _run([_fields("app", "summary", body)])[0]
        accepted, _, truncated, _, _, body_len, _, _, _ = row.split("\t")
        self.assertEqual((accepted, truncated, body_len), ("1", "1", "512"))

    def test_512_characters_is_the_boundary(self):
        row = _run([_fields("a" * 512, "b" * 512, "c" * 512)])[0]
        fields = row.split("\t")
        self.assertEqual(fields[0], "1")
        self.assertEqual(fields[2], "0")   # not truncated at exactly 512
        self.assertEqual((fields[3], fields[4], fields[5]), ("512", "512", "512"))
        row = _run([_fields("a" * 513, "s", "b")])[0]
        self.assertEqual(row.split("\t")[2], "1")

    def test_nul_byte_is_refused_not_trimmed(self):
        for app, summary, body in (("a\x00b", "s", "b"), ("a", "s\x00", "b"),
                                   ("a", "s", "b\x00")):
            with self.subTest(app=app, summary=summary, body=body):
                row = _run([_fields(app, summary, body)])[0]
                self.assertEqual(row.split("\t")[0], "0")
                self.assertEqual(row.split("\t")[1], "nul-byte")

    def test_non_utf8_payload_is_refused(self):
        rows = _run(["B\t%s" % "fffe41", "B\t%s" % "c328", "B\t%s" % "e282ac"])
        self.assertEqual([r.split("\t")[0] for r in rows], ["0", "0", "1"])
        self.assertEqual(bytes.fromhex(rows[2].split("\t")[1]).decode("utf-16-be"), "\u20ac")

    def test_unpaired_surrogate_is_refused(self):
        for hex_summary in ("d800", "dc00", "d8000061"):
            with self.subTest(summary=hex_summary):
                line = "F\t%s\t%s\t%s\tnone\tnone\t0" % (_utf16("app"), hex_summary, _utf16("b"))
                row = _run([line])[0]
                self.assertEqual(row.split("\t")[0], "0")
                self.assertEqual(row.split("\t")[1], "invalid-utf8")

    def test_oversized_field_is_refused_whole(self):
        row = _run([_fields("app", "summary", "x" * 70000)])[0]
        self.assertEqual(row.split("\t")[0], "0")
        self.assertEqual(row.split("\t")[1], "oversized-field")

    def test_oversized_total_payload_is_refused_whole(self):
        row = _run([_fields("a" * 50000, "b" * 50000, "c" * 50000)])[0]
        self.assertEqual(row.split("\t")[0], "0")
        self.assertEqual(row.split("\t")[1], "oversized-payload")

    def test_urgency_is_clamped_and_defaults(self):
        rows = _run([_fields("a", "s", "b", urgency="7"),
                     _fields("a", "s", "b", urgency="-4"),
                     _fields("a", "s", "b", urgency="none"),
                     _fields("a", "s", "b", urgency="1")])
        self.assertEqual([r.split("\t")[6] for r in rows], ["2", "0", "1", "1"])

    def test_timestamp_is_the_caller_clock_not_the_message(self):
        row = _run([_fields("a", "s", "b", received=987654321)])[0]
        self.assertEqual(row.split("\t")[7], "987654321")

    def test_empty_content_is_refused(self):
        row = _run([_fields("", "", "")])[0]
        self.assertEqual(row.split("\t")[0], "0")
        self.assertEqual(row.split("\t")[1], "empty-content")

    def test_list_caps_at_fifty_and_drops_the_oldest(self):
        row = _run(["L\t60"])[0]
        size, first, last = row.split("\t")
        self.assertEqual((size, first, last), ("50", "11", "60"))

    def test_replaces_id_replaces_in_place(self):
        row = _run(["R\t77\t%s" % _utf16("new")])[0]
        size, summary = row.split("\t")
        self.assertEqual((size, summary), ("1", "new"))


if __name__ == "__main__":
    unittest.main()
