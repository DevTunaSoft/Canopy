// GIO/GLib headers must be parsed BEFORE Qt defines its "signals" macro:
// GLib's GDBus structs legitimately contain a member called "signals". Without
// gio-unix-2.0 the launcher compiles as a disabled fallback.
#ifdef CANOPY_HAVE_GIO
#include <gio/gio.h>
#include <glib.h>
#endif

#include "RoundedDockIconProvider.h"
#include "FileManagerBackend.h"
#include "TerminalBackend.h"
#include "SystemAppLauncher.h"
#include "WindowActivationState.h"
#include "LauncherModel.h"
#include "ReducedMotionPolicy.h"
#include "cli_argument_validation.h"
#include "NativeHostEventSource.h"
#include "SingleInstanceGuard.h"
#include "DockRefusalText.h"
#include "DockActivation.h"
#include "EnterActivation.h"
#ifdef CANOPY_RUST_LAUNCH
#include "canopy_launch.h"
#endif

#include <iostream>
#include <string>
#include <vector>
#include <functional>
#include <utility>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cctype>

// BEGIN POWER_STATUS_MAPPING_BLOCK
// Qt-free total mapping for a Linux power_supply battery. Kept as a
// self-contained block so the compiled self-test and the Python regression
// harness execute exactly this code instead of a reimplementation.
//
// A Linux battery can report Charging, Discharging, Full, "Not charging",
// Unknown or a firmware-specific spelling. Every one of those, plus a missing
// battery and an unreadable status file, must produce a defined row. The
// published QML token vocabulary stays charging/discharging/unknown; the
// explicit state word, raw kernel spelling, percentage and mains/battery
// decision are carried alongside it so no case collapses into an empty row.
namespace canopy_power {

struct Row {
    bool present = false;
    bool readable = false;
    const char *state = "absent";
    const char *token = "unknown";
    const char *label = "No battery";
    std::string raw;
    bool percentKnown = false;
    int percent = -1;
    bool onBattery = false;
    bool onMains = false;
    std::string row;
};

inline bool printableAscii(const std::string &value)
{
    for (const unsigned char c : value) {
        if (c < 0x20 || c > 0x7e)
            return false;
    }
    return true;
}

inline std::string trimmedAndCollapsed(const std::string &value)
{
    std::string out;
    bool pendingSpace = false;
    for (const unsigned char c : value) {
        if (std::isspace(c)) {
            if (!out.empty())
                pendingSpace = true;
            continue;
        }
        if (pendingSpace) {
            out.push_back(' ');
            pendingSpace = false;
        }
        out.push_back(static_cast<char>(c));
    }
    return out;
}

inline std::string lowerAscii(std::string value)
{
    for (char &c : value) {
        const unsigned char code = static_cast<unsigned char>(c);
        if (code >= 'A' && code <= 'Z')
            c = static_cast<char>(code - 'A' + 'a');
    }
    return value;
}

inline std::string percentSuffix(bool known, int percent)
{
    if (!known)
        return std::string();
    return std::string(" · ") + std::to_string(percent) + "%";
}

inline Row mapBatteryStatus(bool present, bool statusReadable,
                            const std::string &rawStatus,
                            bool percentKnown, int percent)
{
    Row row;
    row.present = present;
    row.percentKnown = percentKnown && percent >= 0 && percent <= 100;
    row.percent = row.percentKnown ? percent : -1;

    if (!present) {
        // Empty by design: a missing battery is neither unknown text nor a
        // silent zero. It is its own explicit row.
        row.readable = false;
        row.state = "absent";
        row.token = "unknown";
        row.label = "No battery";
        row.raw.clear();
        row.onBattery = false;
        row.onMains = false;
        row.row = "No battery present";
        return row;
    }

    const std::string clean = statusReadable
        ? trimmedAndCollapsed(rawStatus) : std::string();
    row.readable = statusReadable && (clean.empty() || printableAscii(clean));
    const std::string suffix = percentSuffix(row.percentKnown, row.percent);

    if (!row.readable) {
        // The status file exists but could not be read or contained bytes
        // that cannot be shown truthfully. Presence and capacity survive.
        row.state = "unknown";
        row.token = "unknown";
        row.label = "Unknown";
        row.raw.clear();
        row.onBattery = false;
        row.onMains = false;
        row.row = "Battery present" + suffix + " · status unreadable";
        return row;
    }

    row.raw = clean;
    const std::string normalized = lowerAscii(clean);

    if (normalized.empty()) {
        // A readable but empty status file says nothing; it is not Charging.
        row.state = "unknown";
        row.token = "unknown";
        row.label = "Unknown";
        row.onBattery = false;
        row.onMains = false;
        row.row = "Battery present" + suffix + " · status empty";
        return row;
    }

    if (normalized == "charging") {
        row.state = "charging";
        row.token = "charging";
        row.label = "Charging";
        row.onBattery = false;
        row.onMains = true;
        row.row = "Charging" + suffix;
        return row;
    }
    if (normalized == "discharging") {
        row.state = "discharging";
        row.token = "discharging";
        row.label = "On battery";
        row.onBattery = true;
        row.onMains = false;
        row.row = "On battery" + suffix;
        return row;
    }
    if (normalized == "full") {
        // Plugged in and topped off: full on mains, not on battery.
        row.state = "full";
        row.token = "unknown";
        row.label = "Full";
        row.onBattery = false;
        row.onMains = true;
        row.row = "Full" + suffix;
        return row;
    }
    if (normalized == "not charging") {
        // Present on mains but held idle (for example a charge threshold).
        row.state = "not-charging";
        row.token = "unknown";
        row.label = "Not charging";
        row.onBattery = false;
        row.onMains = true;
        row.row = "Not charging" + suffix;
        return row;
    }
    if (normalized == "unknown") {
        // The kernel itself declined to say.
        row.state = "unknown";
        row.token = "unknown";
        row.label = "Unknown";
        row.onBattery = false;
        row.onMains = false;
        row.row = "Unknown" + suffix;
        return row;
    }

    // Any other firmware spelling: its own explicit state, carrying the raw
    // bounded string, never an empty row and never mistaken for absence.
    row.state = "unrecognised";
    row.token = "unknown";
    row.label = "Unknown";
    row.onBattery = false;
    row.onMains = false;
    row.row = "Unknown battery status \"" + clean + "\"" + suffix;
    return row;
}

struct SelfTestCase {
    const char *name;
    bool present;
    bool readable;
    const char *raw;
    bool percentKnown;
    int percent;
    const char *state;
    const char *token;
    const char *label;
    bool onBattery;
    bool onMains;
    int outPercent;
    const char *row;
};

inline const std::vector<SelfTestCase> &selfTestCases()
{
    static const std::vector<SelfTestCase> cases = {
        {"charging_58", true, true, "Charging\n", true, 58,
         "charging", "charging", "Charging", false, true, 58,
         "Charging · 58%"},
        {"discharging_87", true, true, "Discharging\n", true, 87,
         "discharging", "discharging", "On battery", true, false, 87,
         "On battery · 87%"},
        {"full_100", true, true, "Full\n", true, 100,
         "full", "unknown", "Full", false, true, 100, "Full · 100%"},
        {"full_0", true, true, "Full", true, 0,
         "full", "unknown", "Full", false, true, 0, "Full · 0%"},
        {"full_1", true, true, "Full", true, 1,
         "full", "unknown", "Full", false, true, 1, "Full · 1%"},
        {"full_99", true, true, "Full", true, 99,
         "full", "unknown", "Full", false, true, 99, "Full · 99%"},
        {"not_charging_60", true, true, "Not charging\n", true, 60,
         "not-charging", "unknown", "Not charging", false, true, 60,
         "Not charging · 60%"},
        {"not_charging_collapsed", true, true, " Not  charging \n", true, 60,
         "not-charging", "unknown", "Not charging", false, true, 60,
         "Not charging · 60%"},
        {"kernel_unknown_50", true, true, "Unknown\n", true, 50,
         "unknown", "unknown", "Unknown", false, false, 50,
         "Unknown · 50%"},
        {"vendor_73", true, true, "Vendor trickle\n", true, 73,
         "unrecognised", "unknown", "Unknown", false, false, 73,
         "Unknown battery status \"Vendor trickle\" · 73%"},
        {"absent", false, false, "", false, -1,
         "absent", "unknown", "No battery", false, false, -1,
         "No battery present"},
        {"unreadable", true, false, "", true, 41,
         "unknown", "unknown", "Unknown", false, false, 41,
         "Battery present · 41% · status unreadable"},
        {"empty_status", true, true, "\n", true, 20,
         "unknown", "unknown", "Unknown", false, false, 20,
         "Battery present · 20% · status empty"},
        {"nonprintable", true, false, "\x01Full", true, 20,
         "unknown", "unknown", "Unknown", false, false, 20,
         "Battery present · 20% · status unreadable"},
        {"no_percent_full", true, true, "Full", false, -1,
         "full", "unknown", "Full", false, true, -1, "Full"},
        {"out_of_range_percent", true, true, "Full", true, 150,
         "full", "unknown", "Full", false, true, -1, "Full"},
    };
    return cases;
}

inline int selfTest()
{
    int failures = 0;
    for (const SelfTestCase &c : selfTestCases()) {
        const Row row = mapBatteryStatus(c.present, c.readable, c.raw,
                                         c.percentKnown, c.percent);
        const bool ok = row.present == c.present
            && row.state == std::string(c.state)
            && row.token == std::string(c.token)
            && row.label == std::string(c.label)
            && row.onBattery == c.onBattery
            && row.onMains == c.onMains
            && row.percent == c.outPercent
            && row.row == std::string(c.row);
        if (!ok) {
            ++failures;
            std::printf("POWER_STATUS_MATRIX_CASE_FAIL: %s state=%s token=%s "
                        "label=%s battery=%d mains=%d percent=%d row=%s\n",
                        c.name, row.state, row.token, row.label,
                        row.onBattery ? 1 : 0, row.onMains ? 1 : 0,
                        row.percent, row.row.c_str());
        }
    }
    if (failures != 0) {
        std::printf("POWER_STATUS_MATRIX_SELF_TEST_FAIL: failures=%d\n",
                    failures);
        return 1;
    }
    std::printf("POWER_STATUS_MATRIX_SELF_TEST_PASS: cases=%d\n",
                static_cast<int>(selfTestCases().size()));
    return 0;
}

}  // namespace canopy_power
// END POWER_STATUS_MAPPING_BLOCK

#include <QGuiApplication>
#include <QScreen>
#include <cmath>
#include <QQmlApplicationEngine>
#include <QQuickWindow>
#include <QWindow>
#include <QQuickItem>
#include <QtMath>
#include <QDebug>
#include <QTimer>
#include <QEventLoop>
#include <QDateTime>
#include <QKeyEvent>
#include <QCursor>
#include <QCoreApplication>
#include <QImage>
#include <QColor>
#include <QImageReader>
#include <QStringList>
#include <QRegularExpression>
#include <QSet>
#include <QVector>
#include <QLibrary>
#include <QQmlContext>
#include <QQmlComponent>
#include <QPointer>
#include <QShortcut>
#include <QKeySequence>
#include <QKeyEvent>
#include <QCryptographicHash>
#include <QFile>
#include <QProcess>
#include <QElapsedTimer>
#include <QFileInfo>
#include <QBuffer>
#include <QFileSystemWatcher>
#include <QDir>
#include <QJsonDocument>
#include <QJsonArray>
#include <QJsonObject>
#include <QJsonParseError>
#include <QQmlComponent>
#include <QQmlProperty>
#include <QUrl>
#include <QAction>
#include <QSettings>
#include <QSaveFile>
#include <QAccessible>
#include <QStandardPaths>
#include <QThread>
#include <QEvent>
#include <QKeyEvent>
#include <QElapsedTimer>
#include <QLoggingCategory>

#if defined(Q_OS_LINUX)
// QNativeInterface::QX11Application: the xcb connection Qt's own platform
// plugin already owns. Public API since Qt 6.2; no direct xcb headers needed
// for the connection type itself.
#include <QElapsedTimer>
#include <QLibrary>
#include <QtGui/qguiapplication_platform.h>
#endif

static QString activationRefusal(const WindowActivationState &state,
                                 const SystemAppLauncher &launcher,
                                 const QString &name,
                                 const QString &intent);
// The one sentence a tile shows when the launcher could not start it. Defined
// below with the other refusal composers; declared here because every app
// bridge answers through it.
static QString launchRefusalSentence(const SystemAppLauncher &launcher,
                                     const QString &name);

// ---- Dock activation log -------------------------------------------------
// Exactly one line per tile activation, in the vocabulary the dock contract
// names: launched, focused, preview, panel, refused:<reason>. The line is
// composed explicitly so the tile is always the quoted field and the outcome
// is always one bare token — a grep for a tile cannot silently miss a silent
// click.
//
// It is a log call and nothing else: it starts no process, reads no file and
// holds no state, so it can be used from every bridge without changing what
// any of them is allowed to do.
static void logDockActivated(const QString &tile, const QString &outcome,
                             const QString &detail = QString())
{
    // The outcome token stays bare so every existing grep still finds it. A
    // detail rides after it on the same line: what was requested, what was
    // observed, or which window a launch resolved. It is never a second line,
    // so one click is still one CANOPY_DOCK_ACTIVATED record.
    QString line = QStringLiteral("CANOPY_DOCK_ACTIVATED \"%1\" %2")
            .arg(tile, outcome);
    if (!detail.isEmpty()) {
        line += QLatin1Char(' ');
        line += detail;
    }
    qInfo().noquote() << line;
}

// The one sentence an observed non-start earns.
//
// It is used only where this process watched the outcome happen: a pid it was
// handed existed and was then gone inside the observation window
// (LaunchOutcome::Ended). It states what was measured -- the process was
// started and did not survive -- instead of claiming a window either way.
// `launched` would be the old lie (a token for a spawn nobody watched);
// "could not be launched" would be a new one whenever the application did
// open and the wrapper that matched was simply a short-lived launcher.
static QString launchUnverifiedText(const QString &tile)
{
    return tile + QStringLiteral(" — the launch could not be verified");
}

// The third answer, and the reason it has no card.
//
// A click can leave this process and still be unknowable in two ways:
//
//   * the desktop entry named no program at all (no Exec, no desktop id), so
//     there is nothing to scan for (LaunchOutcome::Requested);
//   * the entry named a program, the scan ran, and no live process carried
//     that name with a start time inside the window
//     (LaunchOutcome::Accepted).
//
// Neither may raise a card. The application may well be on screen in both
// cases: GIO's hand-off runs outside this process, a single-instance app hands
// the request to an instance that started before it, and a launcher can fork
// the real application and exit. Showing "the launch could not be verified"
// on every accepted GIO click -- which is what this tree did -- was a failure
// claim about a launch nobody had actually seen fail.
//
// So the click logs `requested`, shows nothing, and says only that the request
// left this process. Every bridge writes this branch before any card branch, so
// an unconfirmed launch can never fall through into one.

// Non-visual status announcement bridge. QML keeps the exact rendered status
// text; this class only forwards a new non-empty status to the platform
// accessibility API. Qt 6.8+ exposes Accessible.announce to QML directly and
// QML selects that path through nativeAnnounceAvailable. This repo pins Qt 6.4,
// where the supported fallback is a QAccessible::Alert event (a C++ Event
// enum, distinct from the QML Role enum). Empty text is always ignored.
class StatusAnnounceBridge final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool nativeAnnounceAvailable READ nativeAnnounceAvailable CONSTANT)
public:
    explicit StatusAnnounceBridge(QObject *parent = nullptr) : QObject(parent) {}

    bool nativeAnnounceAvailable() const {
#if QT_VERSION >= QT_VERSION_CHECK(6, 8, 0)
        return true;
#else
        return false;
#endif
    }

    Q_INVOKABLE void announce(QObject *item, const QString &text) {
        const QString trimmed = text.trimmed();
        if (trimmed.isEmpty() || item == nullptr)
            return;
        // Alert is a C++ Event enum, not the QML Role enum. Raising it on the
        // status label makes the platform read that label's Accessible.name,
        // which QML binds to the exact rendered status text.
        QAccessibleEvent event(item, QAccessible::Alert);
        QAccessible::updateAccessibility(&event);
    }
};

// Classic settings bridge. In-process QSettings only: no daemon, no privileged
// path, no host probing. The value domain mirrors
// canopy_features/accessibility/reduced_motion_contract.py; every other key is
// disclosed as unavailable rather than pretending to work. Corrupt stored
// values are discarded to the safe default without rewriting the store.
class SettingsPreferencesBridge final : public QObject {
    Q_OBJECT
public:
    explicit SettingsPreferencesBridge(QObject *parent = nullptr)
        : QObject(parent), m_settings(QStringLiteral("DevTunaSoft"),
                                      QStringLiteral("Canopy Classic")) {
        const QString stored = m_settings.value(
            QStringLiteral("accessibility/reduced_motion")).toString();
        m_reducedMotion = allowedValues().contains(stored)
                ? stored : QStringLiteral("unset");
        if (!stored.isEmpty() && stored != m_reducedMotion)
            qWarning() << "CANOPY_SETTINGS_INVALID_STORED_VALUE_DISCARDED";
    }

    Q_INVOKABLE QVariantMap view(const QString &key) const {
        QVariantMap result;
        result.insert(QStringLiteral("key"), key);
        result.insert(QStringLiteral("title"), titleFor(key));
        result.insert(QStringLiteral("value"), QString());
        result.insert(QStringLiteral("available"), false);
        result.insert(QStringLiteral("source"), QStringLiteral("none"));
        result.insert(QStringLiteral("disclosure"),
                      QStringLiteral("Unavailable — unknown preference key"));
        if (key == QStringLiteral("reduced_motion")) {
            result.insert(QStringLiteral("value"), m_reducedMotion);
            result.insert(QStringLiteral("available"), true);
            result.insert(QStringLiteral("source"),
                          QStringLiteral("reduced_motion_contract"));
            result.insert(QStringLiteral("disclosure"), QStringLiteral(
                "Saved for the host; approved preview visuals do not change"));
        } else if (key == QStringLiteral("network") || key == QStringLiteral("audio")
                   || key == QStringLiteral("shell_pack")
                   || key == QStringLiteral("notifications")) {
            result.insert(QStringLiteral("disclosure"), QStringLiteral(
                "Unavailable — no host control interface"));
        } else if (key == QStringLiteral("power") || key == QStringLiteral("session")) {
            result.insert(QStringLiteral("disclosure"), QStringLiteral(
                "Unavailable — privileged host changes are not performed"));
        } else if (key == QStringLiteral("theme")) {
            result.insert(QStringLiteral("disclosure"), QStringLiteral(
                "Unavailable — approved visual identity is unchanged"));
        }
        return result;
    }

    Q_INVOKABLE bool setPreference(const QString &key, const QString &value) {
        // Only the one contract-backed preference may ever reach durable state.
        if (key != QStringLiteral("reduced_motion")
            || !allowedValues().contains(value))
            return false;
        if (m_reducedMotion == value)
            return true;
        m_reducedMotion = value;
        m_settings.setValue(QStringLiteral("accessibility/reduced_motion"), value);
        m_settings.sync();
        emit preferenceChanged(key, value);
        return true;
    }

    QString reducedMotion() const { return m_reducedMotion; }

signals:
    void preferenceChanged(const QString &key, const QString &value);

private:
    static QString titleFor(const QString &key) {
        if (key == QStringLiteral("reduced_motion"))
            return QStringLiteral("Reduced motion");
        if (key == QStringLiteral("network"))
            return QStringLiteral("Network");
        if (key == QStringLiteral("audio"))
            return QStringLiteral("Sound");
        if (key == QStringLiteral("power"))
            return QStringLiteral("Power");
        if (key == QStringLiteral("session"))
            return QStringLiteral("Session");
        if (key == QStringLiteral("shell_pack"))
            return QStringLiteral("Shell pack");
        if (key == QStringLiteral("notifications"))
            return QStringLiteral("Notifications");
        if (key == QStringLiteral("theme"))
            return QStringLiteral("Appearance");
        return QStringLiteral("Unknown");
    }

    static QStringList allowedValues() {
        return { QStringLiteral("unset"), QStringLiteral("full"),
                 QStringLiteral("reduce") };
    }

    QSettings m_settings;
    QString m_reducedMotion;
};

// Classic preferences store adapter. It is the compiled host half of
// canopy_features/settings/preferences_store.py: one bounded, schema-checked
// JSON document at $XDG_CONFIG_HOME/canopy/preferences.json, falling back to
// ~/.config/canopy/preferences.json. SettingsPanel.qml reaches it through the
// `canopyPreferencesStore` context property; the panel never opens a file.
//
// The adapter surface is exactly the one SettingsPanel.qml already calls:
//   view(key)                 -> {key, title, value, available, disclosure, source}
//   setPreference(key, value) -> bool, never a thrown exception
//   lastError()               -> bounded printable-ASCII reason ("" when clean)
//   reload()                  -> re-read the document, used when the panel opens
//
// The document is read once at construction and again only on an explicit
// reload(): no property access touches the disk and no timer, thread, process,
// socket or privileged path exists. A missing document is the normal first
// run. A hostile or unusable location (a relative or NUL-bearing
// XDG_CONFIG_HOME, a regular file where the config directory belongs, an
// unwritable directory, an oversized or unparsable document) is refused: the
// adapter returns no path, stays read-only, exposes one fixed reason and
// refuses every write instead of repairing or replacing bytes it could not
// read. Qt's JSON reader keeps the last of duplicate keys; the Python store
// rejects the document instead. Neither ever crashes the panel.
class PreferencesStoreAdapter final : public QObject {
    Q_OBJECT
public:
    explicit PreferencesStoreAdapter(QObject *parent = nullptr)
        : QObject(parent) {
        m_path = resolveStorePath(&m_refusal);
        reload();
    }

    Q_INVOKABLE QVariantMap view(const QString &key) const {
        QVariantMap row;
        row.insert(QStringLiteral("key"), key);
        row.insert(QStringLiteral("title"), titleFor(key));
        row.insert(QStringLiteral("source"), QStringLiteral("preferences_store"));
        row.insert(QStringLiteral("value"), QString());
        row.insert(QStringLiteral("available"), false);
        row.insert(QStringLiteral("disclosure"), noContractDisclosure());
        if (!schemaKeys().contains(key))
            return row;
        // Only a readable, writable document offers a value to the panel: an
        // unusable location must never present a default as if it were saved.
        row.insert(QStringLiteral("value"),
                   m_available ? m_values.value(key) : QString());
        row.insert(QStringLiteral("available"), m_available);
        row.insert(QStringLiteral("disclosure"),
                   m_available ? savedDisclosure()
                               : (m_lastError.isEmpty() ? readOnlyDisclosure()
                                                        : m_lastError));
        return row;
    }

    Q_INVOKABLE bool setPreference(const QString &key, const QString &value) {
        if (!schemaKeys().contains(key)) {
            m_lastError = QStringLiteral(
                "Unavailable — unknown preference key");
            return false;
        }
        if (!allowedValues(key).contains(value)) {
            m_lastError = QStringLiteral(
                "Unavailable — unsupported preference value");
            return false;
        }
        if (m_values.value(key).toString() == value)
            return true;
        if (!m_available || !m_writable) {
            if (m_lastError.isEmpty())
                m_lastError = readOnlyDisclosure();
            return false;
        }
        const QVariant previousValue = m_values.value(key);
        const bool wasPresent = m_present.contains(key);
        const QMap<QString, QJsonValue> previousExtras = m_extras;
        m_values.insert(key, value);
        m_present.insert(key);
        if (!writeDocument(key)) {
            // A refused or failed write leaves the durable value in place.
            m_values.insert(key, previousValue);
            if (!wasPresent)
                m_present.remove(key);
            m_extras = previousExtras;
            return false;
        }
        m_lastError.clear();
        emit preferenceChanged(key, value);
        return true;
    }

    // Bounded, printable-ASCII reason for the last refused save; the panel
    // rejects anything longer than 96 characters or outside ASCII.
    Q_INVOKABLE QString lastError() const {
        QString reason = m_lastError;
        reason.replace(QChar(0x2014), QLatin1Char('-'));
        if (reason.isEmpty() || reason.size() > 96)
            return QStringLiteral("Unavailable - could not save preference");
        for (const QChar character : reason) {
            if (character.unicode() < 0x20 || character.unicode() > 0x7e)
                return QStringLiteral(
                    "Unavailable - could not save preference");
        }
        return reason;
    }

    // One read at startup and one per explicit panel open; nothing polls.
    Q_INVOKABLE void reload() {
        m_values = defaultValues();
        m_present.clear();
        m_extras.clear();
        m_writable = false;
        m_available = false;
        m_lastError = m_refusal;
        if (m_path.isEmpty())
            return;
        const QFileInfo target(m_path);
        const QString directory = target.absolutePath();
        if (!target.exists()) {
            m_writable = true;
            m_available = directoryWritable(directory);
            if (!m_available)
                m_lastError = readOnlyDisclosure();
            return;
        }
        if (!target.isFile()) {
            m_lastError = readOnlyDisclosure();
            return;
        }
        QFile file(m_path);
        if (!file.open(QIODevice::ReadOnly)) {
            m_lastError = unreadableDisclosure();
            return;
        }
        const QByteArray raw = file.read(kMaxDocumentBytes + 1);
        file.close();
        if (raw.size() > kMaxDocumentBytes) {
            m_lastError = oversizedDisclosure();
            return;
        }
        QJsonParseError parseError{};
        const QJsonDocument parsed = QJsonDocument::fromJson(raw, &parseError);
        if (parseError.error != QJsonParseError::NoError || !parsed.isObject()) {
            m_lastError = invalidDocumentDisclosure();
            return;
        }
        const QJsonObject root = parsed.object();
        if (root.size() != 2 || !root.contains(QStringLiteral("version"))
                || !root.contains(QStringLiteral("values"))) {
            m_lastError = invalidDocumentDisclosure();
            return;
        }
        const QJsonValue version = root.value(QStringLiteral("version"));
        if (!version.isDouble()) {
            m_lastError = invalidDocumentDisclosure();
            return;
        }
        if (version.toDouble() != double(kSchemaVersion)) {
            m_lastError = unsupportedDisclosure();
            return;
        }
        const QJsonValue stored = root.value(QStringLiteral("values"));
        if (!stored.isObject()) {
            m_lastError = invalidDocumentDisclosure();
            return;
        }
        const QJsonObject values = stored.toObject();
        for (auto entry = values.begin(); entry != values.end(); ++entry) {
            const QString key = entry.key();
            if (!schemaKeys().contains(key)) {
                if (m_extras.size() >= kMaxExtraKeys) {
                    // A document whose unknown keys cannot be preserved is
                    // never rewritten.
                    m_values = defaultValues();
                    m_present.clear();
                    m_extras.clear();
                    m_lastError = invalidDocumentDisclosure();
                    return;
                }
                m_extras.insert(key, entry.value());
                continue;
            }
            const QJsonValue value = entry.value();
            if (value.isString()
                    && allowedValues(key).contains(value.toString())) {
                m_values.insert(key, value.toString());
                m_present.insert(key);
            }
            // A wrong-typed declared value stays at its declared default and
            // is not marked present, so the next save rewrites it cleanly.
        }
        m_writable = true;
        m_available = directoryWritable(directory);
        if (!m_available)
            m_lastError = readOnlyDisclosure();
    }

    // Seeded from the same document the panel writes, so the motion policy and
    // the settings row can never disagree after a restart.
    QString reducedMotion() const {
        return m_values.value(QStringLiteral("reduced_motion")).toString();
    }

signals:
    void preferenceChanged(const QString &key, const QString &value);

private:
    static constexpr int kSchemaVersion = 1;
    static constexpr int kMaxDocumentBytes = 8192;
    static constexpr int kMaxExtraKeys = 32;

    static QStringList schemaKeys() {
        return { QStringLiteral("reduced_motion"), QStringLiteral("theme") };
    }

    static QStringList allowedValues(const QString &key) {
        if (key == QStringLiteral("reduced_motion"))
            return { QStringLiteral("unset"), QStringLiteral("full"),
                     QStringLiteral("reduce") };
        if (key == QStringLiteral("theme"))
            return { QStringLiteral("system"), QStringLiteral("light"),
                     QStringLiteral("dark") };
        return {};
    }

    static QVariantMap defaultValues() {
        QVariantMap values;
        values.insert(QStringLiteral("reduced_motion"),
                      QStringLiteral("unset"));
        values.insert(QStringLiteral("theme"), QStringLiteral("system"));
        return values;
    }

    static QString titleFor(const QString &key) {
        if (key == QStringLiteral("reduced_motion"))
            return QStringLiteral("Reduced motion");
        if (key == QStringLiteral("theme"))
            return QStringLiteral("Appearance");
        if (key == QStringLiteral("network"))
            return QStringLiteral("Network");
        if (key == QStringLiteral("audio"))
            return QStringLiteral("Sound");
        if (key == QStringLiteral("power"))
            return QStringLiteral("Power");
        if (key == QStringLiteral("session"))
            return QStringLiteral("Session");
        if (key == QStringLiteral("shell_pack"))
            return QStringLiteral("Shell pack");
        if (key == QStringLiteral("notifications"))
            return QStringLiteral("Notifications");
        return QStringLiteral("Unknown");
    }

    // Fixed, bounded disclosures shared with preferences_store.py.
    static QString savedDisclosure() {
        return QStringLiteral("Saved in the XDG config directory; "
                              "approved preview visuals do not change");
    }
    static QString noContractDisclosure() {
        return QStringLiteral("Unavailable — no persisted preference contract");
    }
    static QString readOnlyDisclosure() {
        return QStringLiteral("Unavailable — preferences file is read-only");
    }
    static QString unsupportedDisclosure() {
        return QStringLiteral(
            "Unavailable — preferences file has an unsupported schema version");
    }
    static QString unreadableDisclosure() {
        return QStringLiteral(
            "Unavailable — preferences file could not be read");
    }
    static QString writeFailedDisclosure() {
        return QStringLiteral("Unavailable — could not save preference");
    }
    static QString oversizedDisclosure() {
        return QStringLiteral(
            "Unavailable — preferences file exceeds the size limit");
    }
    static QString invalidDocumentDisclosure() {
        // The compiled adapter never rewrites a document it could not parse.
        return QStringLiteral(
            "Unavailable — preferences file is not a valid document");
    }

    // XDG_CONFIG_HOME is honoured only when it is absolute and free of NUL, as
    // the base-directory spec requires. A location that exists but is not a
    // directory is refused outright: no path is returned, so nothing below can
    // open, create or replace anything under it.
    static QString resolveStorePath(QString *refusal) {
        QString configHome;
        const QByteArray raw = qgetenv("XDG_CONFIG_HOME");
        if (!raw.isEmpty()) {
            const QString candidate = QFile::decodeName(raw);
            if (!candidate.isEmpty() && !candidate.contains(QChar(0))
                    && QDir::isAbsolutePath(candidate))
                configHome = QDir::cleanPath(candidate);
        }
        if (configHome.isEmpty())
            configHome = QDir::cleanPath(
                QDir::homePath() + QStringLiteral("/.config"));
        const QFileInfo home(configHome);
        const QFileInfo appDir(configHome + QStringLiteral("/canopy"));
        if ((home.exists() && !home.isDir())
                || (appDir.exists() && !appDir.isDir())) {
            *refusal = unreadableDisclosure();
            return QString();
        }
        return configHome + QStringLiteral("/canopy/preferences.json");
    }

    // The nearest existing ancestor must be a writable directory; the write
    // itself stays the authority, this only avoids advertising a doomed save.
    static bool directoryWritable(const QString &directory) {
        QFileInfo info(directory);
        while (!info.exists()) {
            const QString parent = info.absolutePath();
            if (parent.isEmpty() || parent == info.absoluteFilePath())
                return false;
            info.setFile(parent);
        }
        return info.isDir() && info.isWritable();
    }

    // Atomic replace through QSaveFile (temp file beside the document, then
    // rename), so a crash cannot leave a half-written document.
    bool writeDocument(const QString &changedKey) {
        const QString directory = QFileInfo(m_path).absolutePath();
        if (!QDir().mkpath(directory)) {
            m_lastError = writeFailedDisclosure();
            return false;
        }
        QJsonObject values;
        for (auto entry = m_extras.begin(); entry != m_extras.end(); ++entry)
            values.insert(entry.key(), entry.value());
        QSet<QString> keys = m_present;
        keys.insert(changedKey);
        for (const QString &key : schemaKeys()) {
            if (keys.contains(key))
                values.insert(key, m_values.value(key).toString());
        }
        QJsonObject root;
        root.insert(QStringLiteral("version"), kSchemaVersion);
        root.insert(QStringLiteral("values"), values);
        QByteArray payload = QJsonDocument(root).toJson(QJsonDocument::Compact);
        payload.append('\n');
        if (payload.size() > kMaxDocumentBytes) {
            m_lastError = writeFailedDisclosure();
            return false;
        }
        QSaveFile file(m_path);
        if (!file.open(QIODevice::WriteOnly)) {
            m_lastError = writeFailedDisclosure();
            return false;
        }
        if (file.write(payload) != payload.size()) {
            file.cancelWriting();
            m_lastError = writeFailedDisclosure();
            return false;
        }
        if (!file.commit()) {
            m_lastError = writeFailedDisclosure();
            return false;
        }
        return true;
    }

    QString m_path;
    QString m_refusal;
    QString m_lastError;
    QVariantMap m_values;
    QSet<QString> m_present;
    QMap<QString, QJsonValue> m_extras;
    bool m_writable = false;
    bool m_available = false;
};

// Read-only policy bridge for QML animation durations. Native accessibility
// state is authoritative when it asks for reduced motion; the one persisted
// Canopy preference is the only app-level input. No animation is created
// here, no visual constant is touched, and QML keeps a single duration entry
// point: duration: canopyReducedMotion.duration(nominalMs).
class ReducedMotionBridge final : public QObject {
    Q_OBJECT
public:
    explicit ReducedMotionBridge(const QString &user, QObject *parent = nullptr)
        : QObject(parent),
          m_native(canopyReducedMotion::nativePreference()),
          m_user(canopyReducedMotion::normalize(user)) {}

    Q_PROPERTY(bool reduced READ reduced NOTIFY reducedChanged)
    Q_PROPERTY(QString nativePreference READ nativePreference NOTIFY reducedChanged)
    Q_PROPERTY(QString userPreference READ userPreference NOTIFY reducedChanged)

    bool reduced() const {
        return canopyReducedMotion::reduced(m_native, m_user);
    }
    QString nativePreference() const { return m_native; }
    QString userPreference() const { return m_user; }

    // Bound by any QML animation that may be introduced later; zero duration
    // means an instant state change, never a redesigned visual state.
    Q_INVOKABLE int duration(int nominalMs) const {
        return canopyReducedMotion::duration(nominalMs, reduced());
    }

public slots:
    void setUserPreference(const QString &value) {
        const QString normalized = canopyReducedMotion::normalize(value);
        if (normalized == m_user)
            return;
        m_user = normalized;
        emit reducedChanged();
    }

    void refreshNativePreference() {
        const QString native = canopyReducedMotion::nativePreference();
        if (native == m_native)
            return;
        m_native = native;
        emit reducedChanged();
    }

signals:
    void reducedChanged();

private:
    QString m_native;
    QString m_user;
};

// Window raising for a dock app that is already running.
//
// Ownership, as the tree actually decides it: the shell creates exactly one
// QQuickWindow -- the QQmlApplicationEngine root object -- and no other. Every
// dock app is started by SystemAppLauncher through GIO
// (SystemAppLauncher::launch, SystemAppLauncher.cpp:104), so the app's
// top-level window belongs to ANOTHER process: it is a foreign X11 window, not
// a QQuickWindow this shell owns and not something this process can call
// raise() on directly. The only stable address the shell has for it is the
// window id published in the trusted host snapshot (WindowActivationState's
// windowRefs registry), and the only operation it can request is the EWMH
// `_NET_ACTIVE_WINDOW` client message -- exactly the activation the reviewed,
// pure planner in canopy_features/windows/native_window_management.py
// (plan_activation) describes and verifies by reading `_NET_ACTIVE_WINDOW`
// back. No new daemon, socket, helper binary or process is introduced here.
//
// Qt already speaks that protocol. QWindow::fromWinId() creates a local
// wrapper for a window created by another process; raise() restacks it and
// requestActivate() sends the pager-sourced `_NET_ACTIVE_WINDOW` message. Qt
// does not take ownership of the foreign window
// (QPlatformWindow::isForeignWindow), so destroying the wrapper never
// destroys the app's window.
//
// The send is a REQUEST. This file cannot read `_NET_ACTIVE_WINDOW` back
// without a display, so success is logged as "requested", never claimed as
// observed focus, and every unactuated click still discloses on the card.
//
// Asks the window manager to activate a foreign window the way a user action
// may: `_NET_ACTIVE_WINDOW` with EWMH source indication 2 (pager). Qt's own
// requestActivate() sends source 1 (application), which KWin's focus-stealing
// prevention may decline for a window the requestor does not own. Defined
// beside the observer, which already resolves libxcb on Qt's connection.
static bool canopyActivateWindowPaged(quint32 windowId);

#if !defined(Q_OS_LINUX)
static bool canopyActivateWindowPaged(quint32 windowId)
{
    Q_UNUSED(windowId);
    return false;  // EWMH activation is an X11 concept
}
#endif

class ForeignWindowRaiser : public QObject {
public:
    explicit ForeignWindowRaiser(QObject *parent = nullptr) : QObject(parent) {}
    // False when this backend cannot address another client's surface at all.
    // The caller uses it to name the refusal instead of guessing a cause.
    virtual bool supported() const { return true; }
    // True only when an activation request was actually handed to the window
    // system for this window id. False means nothing was sent.
    virtual bool requestRaise(int windowId) = 0;
};

class X11ForeignWindowRaiser final : public ForeignWindowRaiser {
public:
    explicit X11ForeignWindowRaiser(QObject *parent = nullptr)
        : ForeignWindowRaiser(parent) {}
    // EWMH activation is an X11 concept. Under Wayland no client may address
    // another client's surface: that path needs the
    // org.freedesktop.portal.Activation portal, which this tree does not have,
    // so it refuses instead of pretending.
    bool supported() const override
    {
        return QGuiApplication::platformName().toLower()
                .contains(QStringLiteral("xcb"));
    }
    bool requestRaise(int windowId) override
    {
        if (windowId < 1 || !supported())
            return false;
        QWindow *foreign = QWindow::fromWinId(static_cast<WId>(windowId));
        if (!foreign)
            return false;  // no display / wrapper refused: nothing was sent
        // Stack first, so a window manager that honours the pager activation
        // but keeps its own stacking order still has the target on top.
        foreign->raise();
        // Then the activation request itself. Qt's requestActivate() carries
        // source indication 1, and KWin declines an application-sourced
        // request for a window the requestor does not own; the click is a user
        // action, so it is sent as a pager request (source 2) instead. Qt's
        // own request stays as the fallback when libxcb cannot be addressed.
        if (!canopyActivateWindowPaged(quint32(windowId)))
            foreign->requestActivate();
        delete foreign;  // wrapper only; the app's window is foreign-owned
        return true;
    }
};

// Host-owned disclosure for a dock intent that has no backend at all.
//
// Measured defect: clicking Terminal opened the application launcher with
// "Terminal could not be launched" in its footer, so an app browser appeared
// for an action the user never asked for. A failed intent now reports itself
// on its own short line above the dock. The card is created on first use,
// never covers the dock, takes no input, carries no icon or asset, and shows
// only host-composed text from a fixed vocabulary. It hides itself again, so
// the resting composition always comes back.
//
// This is the ONE refusal surface for every dock tile. Refusals of the same
// class used to answer in two places: Mail, Music and Browser reported in the
// launcher footer, while Files, Trash, Settings, Calendar, Photos and Terminal
// reported on this card, so the person could not know which surface would
// answer. The card wins: it sits beside the control that was clicked, it is
// already the approved disclosure (approved palette values, radius 12, an
// AlertMessage role, no new asset and no new palette entry), and it never
// moves the person to another screen. The launcher is a place to browse
// applications, and #1063 already ruled it out as an error surface.
//
// The card owns a QUEUE, not one message. Every message is owed its full dwell
// on screen: a second refusal inside that window is appended and painted after
// the first, never over it. Each presented message carries a token, and the
// dismissal timer advances the queue only while its token is still current, so
// a timer left over from an earlier message can never hide a later one. Before
// this, a 9-second singleShot from a previous refusal hid the message that had
// just replaced it: a fixture read "refusal not visible for Terminal" and the
// immediate rerun was green - a race that would have been filed as flaky.

static const char *const kDockDisclosureQml = R"QML(
import QtQuick
import QtQuick.Controls

Rectangle {
    id: card
    property string message: ""
    property bool opened: false
    visible: opened
    width: parent ? Math.min(parent.width - 48, 620) : 620
    height: Math.max(32, label.implicitHeight + 18)
    radius: 12
    color: "#f3f8fc"
    border.width: 1
    border.color: "#b7d0dce8"
    // The card is created before it is parented, so both anchors tolerate a
    // null parent instead of warning at construction time.
    anchors.horizontalCenter: parent ? parent.horizontalCenter : undefined
    anchors.bottom: parent ? parent.bottom : undefined
    anchors.bottomMargin: 126
    Label {
        id: label
        anchors.fill: parent
        anchors.margins: 9
        text: card.message
        color: "#31475e"
        font.pixelSize: 11
        wrapMode: Text.WordWrap
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        Accessible.name: card.message
        Accessible.role: Accessible.AlertMessage
        Accessible.ignored: !card.opened
    }
}
)QML";

class DockDisclosure final : public QObject {
    Q_OBJECT
public:
    // How long one message is owed the card. Fixtures shorten it; the shipped
    // value is the approved nine seconds.
    static constexpr int kDefaultDwellMs = 9000;

    DockDisclosure(QQmlEngine &engine, QQuickItem *content,
                   QObject *parent = nullptr)
        : QObject(parent), m_engine(engine), m_content(content) {}

    // Fixture seam: the card is never looked up by object name.
    bool isOpen() const {
        return m_card && m_card->property("opened").toBool();
    }
    QString message() const {
        return m_card ? m_card->property("message").toString() : QString();
    }
    // Messages still owed display time after the one currently on screen.
    int pending() const { return static_cast<int>(m_queue.size()); }
    void setDwellMs(int milliseconds) {
        if (milliseconds > 0)
            m_dwellMs = milliseconds;
    }

public slots:
    // Fixture seam: close the card without waiting for its bounded timer and
    // drop everything still queued, so a sequence of activations cannot read a
    // previous tile's refusal. Every outstanding timer becomes stale.
    void dismiss() {
        m_queue.clear();
        ++m_token;
        if (m_card)
            m_card->setProperty("opened", false);
    }

    void show(const QString &text) {
        const QString trimmed = text.trimmed();
        if (trimmed.isEmpty())
            return;
        m_queue.append(trimmed);
        if (m_card && m_card->property("opened").toBool()) {
            // A message is on screen and still owes its dwell: this one waits
            // its turn instead of shortening the message already promised.
            qInfo() << "CANOPY_DOCK_DISCLOSURE_QUEUED" << m_queue.size();
            return;
        }
        presentNext();
    }

private:
    void presentNext() {
        if (m_queue.isEmpty()) {
            if (m_card)
                m_card->setProperty("opened", false);
            return;
        }
        QQuickItem *card = ensureCard();
        if (!card) {
            m_queue.clear();
            return;
        }
        const QString text = m_queue.takeFirst();
        card->setProperty("message", text);
        card->setProperty("opened", true);
        // Bounded: the disclosure never becomes permanent chrome, and the timer
        // is owned by the card so it cannot outlive the scene. The token makes
        // a stale timer inert instead of letting it hide a newer message.
        const int token = ++m_token;
        qInfo().noquote() << "CANOPY_DOCK_DISCLOSURE_SHOWN" << text;
        QPointer<DockDisclosure> guard(this);
        QTimer::singleShot(m_dwellMs, card, [guard, token]() {
            if (!guard || guard->m_token != token)
                return;
            guard->presentNext();
        });
    }

    QQuickItem *ensureCard() {
        if (m_card)
            return m_card;
        if (!m_content)
            return nullptr;
        QQmlComponent component(&m_engine);
        component.setData(QByteArray(kDockDisclosureQml),
                          QUrl(QStringLiteral("qrc:/Canopy/Classic/HostDockStatus.qml")));
        if (component.isError()) {
            qWarning().noquote() << "CANOPY_DOCK_DISCLOSURE_UNAVAILABLE:"
                                 << component.errorString();
            return nullptr;
        }
        QObject *object = component.create();
        if (!object) {
            qWarning().noquote() << "CANOPY_DOCK_DISCLOSURE_UNAVAILABLE:"
                                 << component.errorString();
            for (const QQmlError &error : component.errors())
                qWarning().noquote() << "CANOPY_DOCK_DISCLOSURE_ERROR:"
                                     << error.toString();
            return nullptr;
        }
        m_card = qobject_cast<QQuickItem *>(object);
        if (!m_card) {
            qWarning() << "CANOPY_DOCK_DISCLOSURE_UNAVAILABLE: not an item";
            delete object;
            return nullptr;
        }
        m_card->setParentItem(m_content);
        m_card->setZ(102);
        return m_card;
    }

    QQmlEngine &m_engine;
    QQuickItem *m_content;
    QQuickItem *m_card = nullptr;
    QStringList m_queue;
    int m_token = 0;
    int m_dwellMs = kDefaultDwellMs;
};

// The dock's one decision, from rust/canopy-launch (DockActivation.cpp).
//
// `reportDockFocus()` and `reportRunningDockRefusal()` below are the only two
// places the shell decides a FOCUS-family click or a running tile's refusal.
// Both now ask this fold instead of composing a token, a sentence or a
// companion line themselves: the token, the rendered CANOPY_DOCK_ACTIVATED
// line, the refusal sentence the card shows and the CANOPY_DOCK_FOCUS_* line
// all arrive from the one owner. What stays here is what the fold cannot do --
// read the trusted snapshot, send the activation request, and show the card.
//
// `logDockDecision()` appends an observation the fold does not model (a launch
// window, say) after the token, which is the same one-line shape
// `logDockActivated()` writes; the fold's own line is written unchanged when
// there is nothing to add.
static void logDockDecision(const canopy::dock::Decision &decision,
                            const QString &detail = QString())
{
    QString line = QString::fromStdString(decision.line);
    if (!detail.isEmpty()) {
        line += QLatin1Char(' ');
        line += detail;
    }
    qInfo().noquote() << line;
}

// The companion CANOPY_DOCK_FOCUS_* line, at the severity its own prefix has
// always carried: a request that was sent is informational, a raise that could
// not be explained any other way is a warning.
static void logDockCompanion(const canopy::dock::Decision &decision)
{
    if (decision.focusLog.empty())
        return;
    const QString line = QString::fromStdString(decision.focusLog);
    if (line.startsWith(QStringLiteral("CANOPY_DOCK_FOCUS_RAISE_REQUESTED")))
        qInfo().noquote() << line;
    else
        qWarning().noquote() << line;
}

// What the fold answered is not something this side may invent: a click whose
// facts it could not fold is reported, not guessed. The arm is unreachable for
// an approved dock label with a decided intent - the sheet is written from the
// same facts the gate just used - and it fails closed rather than printing a
// line it did not earn.
static bool reportUndecidedClick(const QString &name,
                                 const SystemAppLauncher &launcher,
                                 WindowActivationState &state,
                                 DockDisclosure *disclosure,
                                 const QString &intent)
{
    qWarning().noquote() << QStringLiteral("CANOPY_DOCK_ACTIVATION_REJECTED")
                         << name
                         << QString::fromUtf8(canopy::dock::lastError()
                                                      ? canopy::dock::lastError()
                                                      : "no decision");
    logDockActivated(name, QStringLiteral("refused:no_window"));
    if (disclosure)
        disclosure->show(activationRefusal(state, launcher, name, intent));
    return true;
}

// ---------------------------------------------------------------------------
// Active-window observation: the EWMH read-back
// ---------------------------------------------------------------------------
//
// `focused` in the dock log means "the raise request was accepted by the
// window system". ForeignWindowRaiser cannot know more: requestActivate()
// hands libxcb a client message and returns. It cannot tell a raise the window
// manager honoured from one it swallowed. The only stable answer is the same
// property the request targets: `_NET_ACTIVE_WINDOW` on the root window.
//
// This observer reads that property through Qt's own xcb connection (the one
// the qxcb platform plugin already owns, obtained through the public
// QNativeInterface::QX11Application). Qt exposes no public API to read an
// arbitrary X property, so the protocol requests are resolved from the libxcb
// already mapped into this process. No second connection, no link flag, no
// CMake change, no helper process, no external window-control tool.
//
// It is OBSERVATIONAL, never authoritative:
//   * nothing here feeds WindowActivationState or the FOCUS/LAUNCH decision;
//   * no observation can turn an accepted raise into a refusal -- `focused`
//     is emitted first, with the observed value beside it on the same line;
//   * a platform with no observer reports `unsupported`, an unreadable
//     property reports `not_observed`, and neither is an error.
//
// Attribution mirrors the approved dock set: `_NET_WM_PID` first (with
// /proc/<pid>/exe), `WM_CLASS` second, disagreement left unattributed. An
// owner row requires a pid, so a window whose client has already vanished is
// still observed (the id) but publishes no owner.

static constexpr int kMaxObservedPid = 2147483647;
// A click may wait this long for the WM to settle one focus change. Bounded
// and polling: the loop re-reads until the requested id is active or the
// deadline passes; it never sleeps a fixed time and then claims.
static constexpr int kActiveWindowPollBudgetMs = 500;

struct ObservedAppToken {
    const char *token;
    const char *app;
};

// Mirrors canopy_features/windows/active_window_observation.py.
static const ObservedAppToken kObservedExecutableTokens[] = {
    {"firefox", "Browser"}, {"firefox-esr", "Browser"},
    {"firefox-bin", "Browser"}, {"chromium", "Browser"},
    {"chromium-browser", "Browser"}, {"google-chrome", "Browser"},
    {"google-chrome-stable", "Browser"}, {"epiphany", "Browser"},
    {"epiphany-browser", "Browser"},
    {"thunderbird", "Mail"}, {"thunderbird-bin", "Mail"},
    {"evolution", "Mail"},
    {"nemo", "Files"}, {"nautilus", "Files"}, {"thunar", "Files"},
    {"gnome-calendar", "Calendar"}, {"evolution", "Calendar"},
    {"pix", "Photos"}, {"loupe", "Photos"}, {"gthumb", "Photos"},
    {"rhythmbox", "Music"}, {"lollypop", "Music"},
    {"gnome-terminal", "Terminal"}, {"mate-terminal", "Terminal"},
    {"xfce4-terminal", "Terminal"}, {"konsole", "Terminal"},
    {"cinnamon-settings", "Settings"},
    {"gnome-control-center", "Settings"},
    {"xfce4-settings-manager", "Settings"},
};

static const ObservedAppToken kObservedClassTokens[] = {
    {"firefox", "Browser"}, {"navigator", "Browser"},
    {"chromium", "Browser"}, {"google-chrome", "Browser"},
    {"epiphany", "Browser"}, {"epiphany-browser", "Browser"},
    {"thunderbird", "Mail"}, {"evolution", "Mail"},
    {"nemo", "Files"}, {"nautilus", "Files"}, {"thunar", "Files"},
    {"org.gnome.nautilus", "Files"},
    {"gnome-calendar", "Calendar"}, {"org.gnome.calendar", "Calendar"},
    {"evolution", "Calendar"},
    {"pix", "Photos"}, {"loupe", "Photos"}, {"gthumb", "Photos"},
    {"org.gnome.loupe", "Photos"},
    {"rhythmbox", "Music"}, {"lollypop", "Music"},
    {"org.gnome.rhythmbox3", "Music"},
    {"gnome-terminal", "Terminal"}, {"mate-terminal", "Terminal"},
    {"xfce4-terminal", "Terminal"}, {"konsole", "Terminal"},
    {"cinnamon-settings", "Settings"},
    {"gnome-control-center", "Settings"},
    {"xfce4-settings-manager", "Settings"}, {"org.gnome.settings", "Settings"},
};

static QString observedAppForToken(const QString &token,
                                   const ObservedAppToken *table, int count)
{
    QString match;
    for (int index = 0; index < count; ++index) {
        if (token != QLatin1String(table[index].token))
            continue;
        const QString app = QString::fromLatin1(table[index].app);
        if (match.isEmpty())
            match = app;
        else if (match != app)
            return QString();  // two approved apps claim the token: ambiguous
    }
    return match;
}

static QString observedAppForExecutable(const QString &path)
{
    QString base = path.trimmed();
    if (base.endsWith(QStringLiteral(" (deleted)")))
        base.chop(int(qstrlen(" (deleted)")));
    base = base.section(QLatin1Char('/'), -1).toLower().trimmed();
    if (base.isEmpty())
        return QString();
    return observedAppForToken(base, kObservedExecutableTokens,
                               int(sizeof(kObservedExecutableTokens)
                                   / sizeof(ObservedAppToken)));
}

static QString observedAppForWindowClass(const QString &raw)
{
    QString classPart = raw;
    const QStringList parts = raw.split(QChar::Null);
    if (parts.size() > 1 && !parts.at(1).isEmpty())
        classPart = parts.at(1);
    else if (!parts.isEmpty())
        classPart = parts.at(0);
    classPart = classPart.toLower().trimmed();
    if (classPart.size() > 128)
        classPart.truncate(128);
    if (classPart.isEmpty())
        return QString();
    return observedAppForToken(classPart, kObservedClassTokens,
                               int(sizeof(kObservedClassTokens)
                                   / sizeof(ObservedAppToken)));
}

enum class ActiveWindowState {
    Active,        // the observed window is exactly the requested window
    OtherActive,   // a different window is active
    NotObserved,   // no readable property or no active window
    Unsupported    // this platform has no observer
};

static QString activeWindowStateToken(ActiveWindowState state)
{
    switch (state) {
    case ActiveWindowState::Active:
        return QStringLiteral("active");
    case ActiveWindowState::OtherActive:
        return QStringLiteral("other_active");
    case ActiveWindowState::Unsupported:
        return QStringLiteral("unsupported");
    case ActiveWindowState::NotObserved:
        break;
    }
    return QStringLiteral("not_observed");
}

struct ActiveWindowObservation {
    ActiveWindowState state = ActiveWindowState::NotObserved;
    bool supported = false;
    bool observed = false;
    quint32 windowId = 0;  // unsigned: 0xFFFFFFFF is a legal X id
    int pid = 0;
    QString appId;
    QString reason;

    // The `owners` rows hostActivationSnapshot may publish. A row is a pid
    // and an app id; a window missing either publishes nothing.
    QVariantList owners() const
    {
        QVariantList rows;
        if (observed && pid > 0 && !appId.isEmpty()) {
            QVariantMap row;
            row.insert(QStringLiteral("pid"), pid);
            row.insert(QStringLiteral("app_id"), appId);
            rows.append(row);
        }
        return rows;
    }
};

static ActiveWindowObservation classifyActiveWindow(
        const ActiveWindowObservation &raw, quint32 requested)
{
    ActiveWindowObservation result = raw;
    if (!raw.supported) {
        result.state = ActiveWindowState::Unsupported;
        return result;
    }
    if (!raw.observed || raw.windowId == 0) {
        result.state = ActiveWindowState::NotObserved;
        return result;
    }
    if (requested == 0)
        result.state = ActiveWindowState::OtherActive;
    else
        result.state = raw.windowId == requested ? ActiveWindowState::Active
                                                 : ActiveWindowState::OtherActive;
    return result;
}

class ActiveWindowObserver : public QObject {
public:
    explicit ActiveWindowObserver(QObject *parent = nullptr) : QObject(parent) {}
    // False when this backend cannot read an active window at all. The caller
    // reports `unsupported` rather than inventing an observation.
    virtual bool supported() const { return false; }
    virtual ActiveWindowObservation observe()
    {
        ActiveWindowObservation result;
        result.supported = false;
        result.state = ActiveWindowState::Unsupported;
        result.reason = QStringLiteral("no observer");
        return result;
    }
};

#if defined(Q_OS_LINUX)
namespace canopy_active_x11 {

// Opaque protocol types. The connection comes from Qt; every pointer below is
// only passed back to libxcb, never dereferenced here.
struct Connection;
struct Cookie {
    quint32 sequence;
};
struct InternAtomReply {
    quint8 responseType;
    quint8 pad0;
    quint16 sequence;
    quint32 length;
    quint32 atom;
};
struct GetPropertyReply {
    quint8 responseType;
    quint8 format;
    quint16 sequence;
    quint32 length;
    quint32 type;
    quint32 bytesAfter;
    quint32 valueLength;
    quint8 pad[12];
};
struct QueryTreeReply {
    quint8 responseType;
    quint8 pad0;
    quint16 sequence;
    quint32 length;
    quint32 root;
    quint32 parent;
    quint16 childrenLength;
    quint8 pad1[14];
};

using InternAtomFn = Cookie (*)(Connection *, quint8, quint16, const char *);
using InternAtomReplyFn = InternAtomReply *(*)(Connection *, Cookie, void *);
using GetPropertyFn = Cookie (*)(Connection *, quint8, quint32, quint32,
                                 quint32, quint32, quint32);
using GetPropertyReplyFn = GetPropertyReply *(*)(Connection *, Cookie, void *);
using QueryTreeFn = Cookie (*)(Connection *, quint32);
using QueryTreeReplyFn = QueryTreeReply *(*)(Connection *, Cookie, void *);

// xcb_get_property_value[_length] are static inline in the xcb headers, so
// they are not exported symbols. The reply layout above makes both exact: the
// value starts immediately after the 32-byte reply header.
inline int propertyLength(const GetPropertyReply *reply)
{
    return reply->format ? int(reply->valueLength) * (reply->format / 8) : 0;
}
inline const char *propertyValue(const GetPropertyReply *reply)
{
    return reinterpret_cast<const char *>(reply + 1);
}

}  // namespace canopy_active_x11
#endif  // Q_OS_LINUX

class X11ActiveWindowObserver final : public ActiveWindowObserver {
public:
    explicit X11ActiveWindowObserver(QObject *parent = nullptr)
        : ActiveWindowObserver(parent) {}

    bool supported() const override
    {
#if defined(Q_OS_LINUX)
        return QGuiApplication::platformName().toLower()
                .contains(QStringLiteral("xcb"));
#else
        return false;
#endif
    }

    bool attach(QWindow *shellWindow)
    {
#if defined(Q_OS_LINUX)
        if (!supported()) {
            m_reason = QStringLiteral("not an xcb backend");
            return false;
        }
        auto *gui = qobject_cast<QGuiApplication *>(QCoreApplication::instance());
        auto *native = gui
                ? gui->nativeInterface<QNativeInterface::QX11Application>()
                : nullptr;
        // connection() is the xcb_connection_t; display() is the Xlib
        // Display*. Passing the latter to xcb would block forever on the
        // first reply, so the two are never interchanged.
        if (!native || !native->connection()) {
            m_reason = QStringLiteral("no xcb connection");
            return false;
        }
        m_connection = reinterpret_cast<canopy_active_x11::Connection *>(
                    native->connection());
        if (!loadSymbols())
            return false;
        // The WM owns _NET_ACTIVE_WINDOW. onlyIfExists=true means a session
        // without EWMH is "not observed", never a property this shell creates.
        m_activeAtom = intern("_NET_ACTIVE_WINDOW", true);
        m_pidAtom = intern("_NET_WM_PID", false);
        m_classAtom = intern("WM_CLASS", false);
        if (m_activeAtom == 0) {
            m_reason = QStringLiteral("_NET_ACTIVE_WINDOW absent");
            return false;
        }
        if (!resolveRoot(shellWindow))
            return false;
        m_ready = true;
        return true;
#else
        Q_UNUSED(shellWindow);
        m_reason = QStringLiteral("not a Linux xcb session");
        return false;
#endif
    }

    ActiveWindowObservation observe() override
    {
        ActiveWindowObservation result;
        result.supported = supported();
        result.state = ActiveWindowState::Unsupported;
        if (!result.supported) {
            result.reason = QStringLiteral("not an xcb backend");
            return result;
        }
        result.state = ActiveWindowState::NotObserved;
#if defined(Q_OS_LINUX)
        if (!m_ready || !m_connection) {
            result.reason = m_reason.isEmpty()
                    ? QStringLiteral("observer not attached") : m_reason;
            return result;
        }
        const canopy_active_x11::Cookie cookie = m_getProperty(
            m_connection, 0, m_root, m_activeAtom, 0, 0, 1);
        auto *reply = m_getPropertyReply(m_connection, cookie, nullptr);
        if (!reply) {
            result.reason = QStringLiteral("_NET_ACTIVE_WINDOW read failed");
            return result;
        }
        if (reply->type == 0 || reply->format != 32
                || canopy_active_x11::propertyLength(reply) < 4) {
            std::free(reply);
            result.reason = QStringLiteral("_NET_ACTIVE_WINDOW unavailable");
            return result;
        }
        quint32 windowId = 0;
        std::memcpy(&windowId, canopy_active_x11::propertyValue(reply), 4);
        std::free(reply);
        result.observed = true;
        result.windowId = windowId;
        if (windowId == 0) {
            result.reason = QStringLiteral("no active window");
            return result;
        }
        resolveOwner(windowId, result);
        return result;
#else
        result.reason = QStringLiteral("not a Linux xcb session");
        return result;
#endif
    }

private:
#if defined(Q_OS_LINUX)
    bool loadSymbols()
    {
        m_library.setFileName(QStringLiteral("xcb"));
        if (!m_library.load()) {
            m_reason = QStringLiteral("libxcb unavailable");
            return false;
        }
        m_internAtom = reinterpret_cast<canopy_active_x11::InternAtomFn>(
                    m_library.resolve("xcb_intern_atom"));
        m_internAtomReply = reinterpret_cast<canopy_active_x11::InternAtomReplyFn>(
                    m_library.resolve("xcb_intern_atom_reply"));
        m_getProperty = reinterpret_cast<canopy_active_x11::GetPropertyFn>(
                    m_library.resolve("xcb_get_property"));
        m_getPropertyReply = reinterpret_cast<canopy_active_x11::GetPropertyReplyFn>(
                    m_library.resolve("xcb_get_property_reply"));
        m_queryTree = reinterpret_cast<canopy_active_x11::QueryTreeFn>(
                    m_library.resolve("xcb_query_tree"));
        m_queryTreeReply = reinterpret_cast<canopy_active_x11::QueryTreeReplyFn>(
                    m_library.resolve("xcb_query_tree_reply"));
        if (!m_internAtom || !m_internAtomReply || !m_getProperty
                || !m_getPropertyReply || !m_queryTree || !m_queryTreeReply) {
            m_reason = QStringLiteral("libxcb symbols unavailable");
            return false;
        }
        return true;
    }

    quint32 intern(const char *name, bool onlyIfExists)
    {
        const canopy_active_x11::Cookie cookie = m_internAtom(
            m_connection, onlyIfExists ? 1 : 0,
            quint16(qstrlen(name)), name);
        auto *reply = m_internAtomReply(m_connection, cookie, nullptr);
        if (!reply)
            return 0;
        const quint32 atom = reply->atom;
        std::free(reply);
        return atom;
    }

    bool resolveRoot(QWindow *shellWindow)
    {
        quint32 window = 0;
        if (shellWindow && shellWindow->winId() != 0) {
            window = quint32(shellWindow->winId());
        } else if (QWindow *focused = QGuiApplication::focusWindow()) {
            window = quint32(focused->winId());
        } else if (!QGuiApplication::allWindows().isEmpty()) {
            window = quint32(QGuiApplication::allWindows().constFirst()->winId());
        }
        if (window == 0) {
            m_reason = QStringLiteral("no shell window");
            return false;
        }
        const canopy_active_x11::Cookie cookie = m_queryTree(m_connection, window);
        auto *reply = m_queryTreeReply(m_connection, cookie, nullptr);
        if (!reply) {
            m_reason = QStringLiteral("root window query failed");
            return false;
        }
        m_root = reply->root;
        std::free(reply);
        if (m_root == 0) {
            m_reason = QStringLiteral("root window absent");
            return false;
        }
        return true;
    }

    void resolveOwner(quint32 windowId, ActiveWindowObservation &out)
    {
        int pid = 0;
        QString wmClass;

        const canopy_active_x11::Cookie pidCookie = m_getProperty(
            m_connection, 0, windowId, m_pidAtom, 0, 0, 1);
        auto *pidReply = m_getPropertyReply(m_connection, pidCookie, nullptr);
        if (pidReply) {
            if (pidReply->format == 32
                    && canopy_active_x11::propertyLength(pidReply) >= 4) {
                quint32 raw = 0;
                std::memcpy(&raw, canopy_active_x11::propertyValue(pidReply), 4);
                if (raw >= 1 && raw <= quint32(kMaxObservedPid))
                    pid = int(raw);
            }
            std::free(pidReply);
        }

        const canopy_active_x11::Cookie classCookie = m_getProperty(
            m_connection, 0, windowId, m_classAtom, 0, 0, 32);
        auto *classReply = m_getPropertyReply(m_connection, classCookie, nullptr);
        if (classReply) {
            if (classReply->format == 8) {
                const int length = canopy_active_x11::propertyLength(classReply);
                if (length > 0) {
                    wmClass = QString::fromUtf8(
                        canopy_active_x11::propertyValue(classReply), length);
                }
            }
            std::free(classReply);
        }

        out.pid = pid;
        QString executable;
        if (pid > 0) {
            executable = QFileInfo(
                QStringLiteral("/proc/%1/exe").arg(pid)).symLinkTarget();
        }
        const QString pidApp = observedAppForExecutable(executable);
        const QString classApp = observedAppForWindowClass(wmClass);
        if (!pidApp.isEmpty() && !classApp.isEmpty()) {
            if (pidApp == classApp)
                out.appId = pidApp;
            // Else: the two evidence channels disagree. Neither wins.
        } else {
            out.appId = pidApp.isEmpty() ? classApp : pidApp;
        }
        if (out.appId.isEmpty())
            out.reason = QStringLiteral("active window has no readable owner");
    }

    QLibrary m_library;
    canopy_active_x11::Connection *m_connection = nullptr;
    canopy_active_x11::InternAtomFn m_internAtom = nullptr;
    canopy_active_x11::InternAtomReplyFn m_internAtomReply = nullptr;
    canopy_active_x11::GetPropertyFn m_getProperty = nullptr;
    canopy_active_x11::GetPropertyReplyFn m_getPropertyReply = nullptr;
    canopy_active_x11::QueryTreeFn m_queryTree = nullptr;
    canopy_active_x11::QueryTreeReplyFn m_queryTreeReply = nullptr;
    quint32 m_root = 0;
    quint32 m_activeAtom = 0;
    quint32 m_pidAtom = 0;
    quint32 m_classAtom = 0;
#endif  // Q_OS_LINUX
    bool m_ready = false;
    QString m_reason;
};

// Read the root property after a raise, within a bounded window. Polling,
// never sleep-then-claim: each pass re-reads and stops the moment the
// requested id is active or the deadline passes. The return value is only
// evidence; the caller has already decided the raise was accepted.
static ActiveWindowObservation observeAfterRaise(ActiveWindowObserver *observer,
                                                 quint32 requested)
{
    ActiveWindowObservation last;
    const bool supported = observer && observer->supported();
    last.supported = supported;
    last.state = supported ? ActiveWindowState::NotObserved
                           : ActiveWindowState::Unsupported;
    last.reason = supported ? QStringLiteral("no observation")
                            : QStringLiteral("no observer");
    if (!supported)
        return last;

    QElapsedTimer timer;
    timer.start();
    for (;;) {
        last = observer->observe();
        if (!last.observed)
            break;  // unreadable property: polling cannot improve it
        if (requested != 0 && last.windowId == requested)
            break;
        if (timer.elapsed() >= kActiveWindowPollBudgetMs)
            break;
        QCoreApplication::processEvents(QEventLoop::AllEvents, 10);
        QThread::msleep(10);
    }
    return classifyActiveWindow(last, requested);
}

// FOCUS: raise the tile's own live window instead of starting it again.
//
// The intent has already been decided by WindowActivationState, and liveness is
// what decided it: a running tile resolves inside the FOCUS family, so this is
// the only path that can actuate it. Returns true when the click was handled
// (either `focused` or a named refusal on the dock card), false when the intent
// is not FOCUS and the caller must take its own refusal branch.
//
// The address is the lowest live window id the trusted snapshot attributes to
// this tile -- never a caller-supplied id, never another app's window. The
// window system's answer is the one fact this side adds to the sheet; every
// gate the answer depends on is the fold's, checked in the order it names:
// backend, then address, then the request result. Nothing here is guessed: a
// request that cannot be sent is a refusal on the same card every other tile
// uses, because silence is never an outcome.
//
// `focused` claims the request reached the window system -- the same evidence
// level as `launched`, which claims GIO accepted a launch request. It does not
// claim the window is now active. The observed `_NET_ACTIVE_WINDOW` is read
// AFTER that decision and rides beside it on the same activation line:
// `active`, `other_active`, `not_observed` or `unsupported`. The observation
// is evidence, never a gate: a missing observer cannot turn an accepted raise
// into a refusal, and a disagreeing observation is reported, not acted on.
static bool reportDockFocus(WindowActivationState &state,
                            const SystemAppLauncher &launcher,
                            ForeignWindowRaiser *raiser,
                            ActiveWindowObserver *activeObserver,
                            DockDisclosure *disclosure,
                            const QString &name, const QString &intent)
{
    if (intent != QStringLiteral("FOCUS"))
        return false;

    namespace dock = canopy::dock;
    dock::Sheet sheet;
    // The gate answered FOCUS, so this tile is running, holds the grant and is
    // allowed to be raised; the launcher's opt-in is the snapshot's own value,
    // which is the flag the gate read.
    sheet.running(true)
         .authorised(true)
         .launcher(state.launcherEnabled())
         .backend(raiser && raiser->supported() ? dock::Facts::Backend::Xcb
                                               : dock::Facts::Backend::Wayland);
    const int windowId = state.liveWindowFor(name);
    if (windowId > 0)
        sheet.window(static_cast<std::uint32_t>(windowId), name.toStdString());

    // The raise is the platform call this side owns. It is attempted only when
    // there is an address and a backend that can carry a request: the fold
    // reads `raise=` only after it has accepted both, so an answer that never
    // sends anything still states the fact honestly (unattempted).
    if (windowId > 0 && sheet.facts().backend == dock::Facts::Backend::Xcb) {
        const bool accepted = raiser->requestRaise(windowId);
        sheet.raise(accepted ? dock::Facts::Raise::Accepted
                             : dock::Facts::Raise::Refused);
        // Files owns a Preview surface in the fold: an accepted raise opens
        // that view, so state the fact its branch requires before deciding.
        if (accepted && name == QStringLiteral("Files")) sheet.preview(dock::Facts::Preview::Opened);
    }

    const dock::Decision decision = dock::decide(name.toStdString(), sheet);
    if (!decision.produced)
        return reportUndecidedClick(name, launcher, state, disclosure, intent);

    if (decision.refused) {
        logDockDecision(decision);
        logDockCompanion(decision);
        if (disclosure)
            disclosure->show(QString::fromStdString(decision.sentence));
        return true;
    }
    // The request reached the window system; the window coming forward is the
    // feedback, so no card is opened for a request that was sent.
    logDockCompanion(decision);
    // Read the same property the request targets, bounded and by polling. The
    // result rides beside the focused token, never rewriting it.
    const ActiveWindowObservation observed =
        observeAfterRaise(activeObserver, quint32(windowId));
    const QString observedDetail =
        QStringLiteral("requested=%1 observed=%2 active=%3")
            .arg(windowId)
            .arg(observed.windowId)
            .arg(activeWindowStateToken(observed.state));
    logDockDecision(decision, observedDetail);
    if (observed.state == ActiveWindowState::OtherActive && observed.observed) {
        // The most valuable signal this feature can produce: the raise was
        // accepted and the window manager chose a different window anyway.
        qWarning().noquote() << QStringLiteral(
            "CANOPY_DOCK_FOCUS_DISAGREEMENT \"%1\" requested=%2 observed=%3 active=%4")
            .arg(name)
            .arg(windowId)
            .arg(observed.windowId)
            .arg(activeWindowStateToken(observed.state));
    }
    return true;
}

// A running tile the gate will not actuate: REJECT without the ("Canopy",
// tile) grant, or IGNORE because the launcher is disabled. It must never fall
// through to a launch -- that would start a second instance -- so the cause is
// named on the same card and one activation line is written. Used by the tiles
// whose adapter has no other refusal branch of its own.
static void reportRunningDockRefusal(WindowActivationState &state,
                                     const SystemAppLauncher &launcher,
                                     DockDisclosure *disclosure,
                                     const QString &name, const QString &intent)
{
    qWarning() << "CANOPY_DOCK_RUNNING_REFUSED" << name << intent;
    namespace dock = canopy::dock;
    // The gate's answer is the sheet: a running tile that was refused is either
    // a session with launching switched off (IGNORE) or one whose click holds
    // no ("Canopy", tile) grant (REJECT), and the fold names both from the two
    // facts that produced them. Presence is deliberately not stated: neither
    // arm reads it, and a tile that is running has already been seen.
    dock::Sheet sheet;
    sheet.running(true).authorised(false).launcher(state.launcherEnabled());
    const dock::Decision decision = dock::decide(name.toStdString(), sheet);
    if (!decision.produced) {
        reportUndecidedClick(name, launcher, state, disclosure, intent);
        return;
    }
    logDockDecision(decision);
    if (disclosure)
        disclosure->show(QString::fromStdString(decision.sentence));
}

// Host-side adapter for the single frozen Files dock interaction. It owns
// no launcher logic: it forwards only the exact dock label to the existing
// SystemAppLauncher and reports a refusal on the dock's own status card - the
// one refusal surface every dock tile uses.
// The dock's launch path needs three answers from the observer: which windows
// exist before a launch, which window belonged to the app that just started,
// and whether the observation can keep watching once the click bound expires.
// A source that cannot answer (non-xcb, explicit host snapshot, self-test) is
// null, and the click says launch_window=unsupported rather than pretending.
// There is deliberately no fourth question here -- "could this app ever be
// attributed at all". Every caller is a dock tile, every tile label carries a
// token in both compiled tables
// (tests/test_c100_window_token_table_parity.py), so the answer is always yes
// and a predicate that is always true reads to a reviewer like a live branch.
class DockWindowSource {
public:
    virtual ~DockWindowSource() = default;
    virtual QSet<quint32> windowIds() const = 0;
    virtual quint32 windowForTile(const QString &appId) const = 0;
    virtual quint32 awaitWindowForTile(const QString &appId,
                                       const QSet<quint32> &before,
                                       int budgetMs) = 0;
    // Keep watching a launch the click bound did not resolve. The source owns
    // the observation from here and calls `resolved` exactly once, with window
    // 0 when the resolve bound elapsed with nothing attributed. Returns false
    // when no observation can follow (the source has no timer), so the caller
    // writes the terminal line instead of waiting for one that cannot come.
    virtual bool watchLaunch(const QString &appId, const QSet<quint32> &before,
                             qint64 alreadyWaitedMs,
                             const std::function<void(quint32, qint64)> &resolved) = 0;
};

// Two bounds, because they answer two different questions.
//
// kLaunchWindowObservationMs is how long one click may hold the GUI thread
// while it watches for the window. It is the warm case: on the Mint guest the
// medians were kcalc 1.28 s, Music 3.80 s and Mail 12.53 s, and warm opens were
// measured at 250-350 ms. Holding the thread through a cold start is the stall
// class this shell already refuses.
static constexpr int kLaunchWindowObservationMs = 2000;

// kLaunchWindowResolveMs is how long the launch stays worth watching after the
// click has returned. It is derived from the one cold-start round on the real
// Plasma 6 guest (2026-12-07, all five apps that open a window): the first
// window took 6.9 s to 55.9 s, and every one stayed `pending` because the click
// stopped looking at 2 s. The observer can only attribute a window on its own
// 2000 ms tick, so the slowest measured start is observable at
// 55_900 + 2_000 = 57_900 ms; the bound is that sum rounded up to the next
// whole ten seconds. Nothing longer is invented, and nothing shorter claims an
// absence this round did not measure.
static constexpr int kLaunchWindowResolveMs = 60000;

// How one launch observation ends. A window that lands inside the click bound
// is `found`; the same window seen afterwards is `late`; the resolve bound
// elapsing with no window is `not_found` -- the only token that asserts an
// absence, and now one that is earned by watching the whole derived bound.
// There is no third "cannot attribute this app" outcome to sit beside these:
// every dock label has a token, so that arm was unreachable and is gone. A
// shell that exits mid-watch writes no line, which is also just true.
enum class LaunchWindowEnd { Watching, Found, Late, NotFound };

static LaunchWindowEnd launchWindowEnd(quint32 window, qint64 latencyMs)
{
    // A window the observer can see is never reported absent, even when the
    // tick that saw it ran past the bound: the bound limits how long we watch,
    // not what we are willing to see.
    if (window != 0)
        return latencyMs > kLaunchWindowObservationMs
                ? LaunchWindowEnd::Late : LaunchWindowEnd::Found;
    return latencyMs >= kLaunchWindowResolveMs
            ? LaunchWindowEnd::NotFound : LaunchWindowEnd::Watching;
}

static QString launchWindowDetail(LaunchWindowEnd end, quint32 window,
                                  bool raised, qint64 latencyMs)
{
    switch (end) {
    case LaunchWindowEnd::Found:
    case LaunchWindowEnd::Late:
        return QStringLiteral(
                    "launch_window=%1 window=%2 raise=%3 latency_ms=%4")
                .arg(end == LaunchWindowEnd::Late ? QStringLiteral("late")
                                                  : QStringLiteral("found"))
                .arg(window)
                .arg(raised ? QStringLiteral("accepted")
                            : QStringLiteral("failed"))
                .arg(latencyMs);
    case LaunchWindowEnd::NotFound:
        return QStringLiteral("launch_window=not_found waited_ms=%1")
                .arg(latencyMs);
    case LaunchWindowEnd::Watching:
        break;
    }
    return QString();
}

// The one place a launch line is written once the window question is answered.
// The click's own poll and the watcher after it both end here, so the
// vocabulary cannot drift between the fast path and the slow one.
static void finishDockLaunchObservation(const QString &name,
                                        LaunchWindowEnd end, quint32 window,
                                        qint64 latencyMs,
                                        ForeignWindowRaiser *raiser,
                                        DockDisclosure *disclosure)
{
    const bool raised = window != 0 && raiser && raiser->supported()
            && raiser->requestRaise(int(window));
    logDockActivated(name, QStringLiteral("launched"),
                     launchWindowDetail(end, window, raised, latencyMs));
    if (window != 0 && !raised && disclosure)
        disclosure->show(name + QStringLiteral(
            " opened behind Canopy — focus it from the dock"));
}

// A launch is still one activation line, and it is written when the question
// is actually answered. A pid is not a window, and -- measured on the guest --
// a slow window is not a missing one: a cold start takes 6.9-55.9 s, so the
// click watches for the warm case, then hands the launch to the observer's own
// 2 s cadence. That costs no new timer and no extra client-list read, and it
// never holds the GUI thread for a cold start. The line then says `found`
// (inside the click bound), `late` (seen afterwards, with the observed
// latency) or `not_found` (the derived 60 s bound elapsed with no window) --
// three different facts, never one word for two of them.
static void finishDockLaunch(const QString &name, ForeignWindowRaiser *raiser,
                             DockWindowSource *windows,
                             DockDisclosure *disclosure,
                             const QSet<quint32> &before)
{
    if (!windows) {
        logDockActivated(name, QStringLiteral("launched"),
                         QStringLiteral("launch_window=unsupported"));
        return;
    }
    // Every caller here is a dock tile, so there is no "this app has no token"
    // arm left to write: the approved label set and the compiled token tables
    // are held equal by tests/test_c100_window_token_table_parity.py. A launch
    // no tile performed never reaches this function at all -- there is no
    // click, so there is no subject and no event -- and writes no activation
    // line. That silence is the contract, not a missing branch
    // (docs/decisions/ADR-0009-unmanaged-launch-silence.md).
    QElapsedTimer clock;
    clock.start();
    const quint32 launched = windows->awaitWindowForTile(
        name, before, kLaunchWindowObservationMs);
    const qint64 waitedMs = clock.elapsed();
    const LaunchWindowEnd end = launchWindowEnd(launched, waitedMs);
    if (end != LaunchWindowEnd::Watching) {
        finishDockLaunchObservation(name, end, launched, waitedMs, raiser,
                                    disclosure);
        return;
    }
    if (!windows->watchLaunch(
                name, before, waitedMs,
                [name, raiser, disclosure](quint32 window, qint64 latencyMs) {
                    finishDockLaunchObservation(
                        name, launchWindowEnd(window, latencyMs), window,
                        latencyMs, raiser, disclosure);
                })) {
        // The source cannot watch (no timer). Say what was observed instead of
        // promising a resolution that has nowhere to come from.
        finishDockLaunchObservation(name, LaunchWindowEnd::NotFound, 0,
                                    waitedMs, raiser, disclosure);
    }
}

class FilesDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    FilesDockLaunchBridge(SystemAppLauncher &launcher, WindowActivationState &state,
                          ForeignWindowRaiser *raiser, DockWindowSource *windows,
                          ActiveWindowObserver *activeObserver,
                          DockDisclosure *disclosure,
                          QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state),
          m_raiser(raiser), m_windows(windows), m_activeObserver(activeObserver),
          m_disclosure(disclosure) {}

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Files")) {
            qWarning() << "CANOPY_FILES_DOCK_REJECTED: unknown action";
            return;
        }
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent != QStringLiteral("LAUNCH")) {
            if (reportDockFocus(m_state, m_launcher, m_raiser, m_activeObserver, m_disclosure, name, intent))
                return;
            qWarning() << "CANOPY_FILES_DOCK_INTENT_REFUSED" << intent;
            // An entry whose desktop file exists but that this session does
            // not show is presence, not absence: the launcher's own answer
            // says so, and it earns the hidden token on its own line.
            if (m_launcher.refusalFor(name)
                    == SystemAppLauncher::Refusal::HiddenEntry) {
                qWarning() << "CANOPY_FILES_DOCK_UNAVAILABLE:"
                           << "the files entry is hidden in this session";
                logDockActivated(name, QStringLiteral("refused:hidden"));
                if (m_disclosure)
                    m_disclosure->show(launchRefusalSentence(m_launcher, name));
                return;
            }
            // A running tile the gate refused never launched anywhere: the
            // missing ("Canopy", tile) grant is the cause, not a disabled
            // launcher, and no raise was attempted.
            if (m_state.isRunning(name)) {
                logDockActivated(name, QStringLiteral("refused:no_grant"));
            } else {
                logDockActivated(name, QStringLiteral("refused:intent_")
                                           + intent.toLower());
            }
            if (m_disclosure)
                m_disclosure->show(activationRefusal(m_state, m_launcher, name, intent));
            return;
        }
        // Intent is authoritative: only LAUNCH may reach the GIO service.
        // Snapshot the windows before the launcher runs so the poll can
        // recognise the one that appeared.
        const QSet<quint32> before = m_windows ? m_windows->windowIds()
                                               : QSet<quint32>();
        const LaunchOutcome launch = m_launcher.launchOutcome(name);
        if (launch.started()) {
            qInfo() << "CANOPY_FILES_DOCK_LAUNCH_REQUESTED";
            finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before);
            return;
        }
        if (launch.unconfirmed()) {
            // Requested or Accepted: the request left this process and nothing
            // was observed either way, so the click claims `requested` and shows
            // no card. The policy note at the top of this file says why.
            if (launch.unmatched())
                qWarning() << "CANOPY_FILES_DOCK_LAUNCH_UNVERIFIED";
            qInfo() << "CANOPY_FILES_DOCK_LAUNCH_REQUESTED";
            logDockActivated(name, QStringLiteral("requested"));
            return;
        }
        qWarning() << "CANOPY_FILES_DOCK_LAUNCH_REFUSED";
        // A hidden entry is present and excluded, not unavailable.
        logDockActivated(name,
                         m_launcher.refusalFor(name)
                                 == SystemAppLauncher::Refusal::HiddenEntry
                             ? QStringLiteral("refused:hidden")
                             : QStringLiteral("refused:unavailable"));
        if (!m_disclosure) {
            qWarning() << "CANOPY_FILES_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        // Files is not special: a refused launch answers with the same
        // launcher-derived sentence every other tile uses. The old constant
        // said "could not be launched" even when nothing was ever handed to
        // GIO (launcher off) or no entry existed at all - the Mail-class lie.
        m_disclosure->show(launchRefusalSentence(m_launcher, name));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    ForeignWindowRaiser *m_raiser;
    ActiveWindowObserver *m_activeObserver;
    DockWindowSource *m_windows;
    DockDisclosure *m_disclosure;
};

// Workstream A: the Browser dock tile uses the SAME validated SystemAppLauncher
// service through an adapter identical in shape to the Files one above. It owns
// no launcher logic, accepts only the exact frozen dock label, and reports a
// refusal on the dock's own status card. No QML, artwork, geometry or colour
// changes; this bridge mirrors the reviewed Files adapter rather than adding
// any second GIO/shell code path.
//
// Measured on the guest: with no allowlisted desktop browser installed the
// intent gate answered REJECT and the tile did nothing. A browser is not
// always installed, but the in-window application catalogue always is, so the
// tile briefly fell back to that catalogue. That substitute is gone: a refusal
// has a surface now, and the tile says Browser and must mean Browser.
//
// The gate's REJECT is two different answers, and they are not interchangeable.
// When no allowlisted browser program exists the machine simply has no browser:
// that is `refused:unavailable`, and the same "is not installed on this system"
// sentence Photos answers with. When a browser does exist and the gate still
// refused, the host declined to launch it and the card says that instead.
// Calling the first case an intent rejection is a policy opinion about a
// machine fact, and it is the answer the guest click test reported.
class BrowserDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    BrowserDockLaunchBridge(SystemAppLauncher &launcher, WindowActivationState &state,
                            ForeignWindowRaiser *raiser, DockWindowSource *windows,
                            ActiveWindowObserver *activeObserver,
                            DockDisclosure *disclosure,
                            QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state),
          m_raiser(raiser), m_windows(windows), m_activeObserver(activeObserver),
          m_disclosure(disclosure) {}

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Browser")) {
            qWarning() << "CANOPY_BROWSER_DOCK_REJECTED: unknown action";
            return;
        }
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent != QStringLiteral("LAUNCH")) {
            if (reportDockFocus(m_state, m_launcher, m_raiser, m_activeObserver, m_disclosure, name, intent))
                return;
            // The gate did refuse, so its own token stays in the audit trail.
            // What it refused is still to be established: name the cause next
            // to the decision rather than folding them into one line.
            qWarning() << "CANOPY_BROWSER_DOCK_INTENT_REFUSED" << intent;
            // A missing program is a fact about this machine, not a policy
            // opinion and not a gate decision. The launcher's own answer says
            // which fact it is, so only "no allowlisted entry at all" can be
            // reported as absence.
            if (m_launcher.refusalFor(name)
                    == SystemAppLauncher::Refusal::NotInstalled) {
                qWarning() << "CANOPY_BROWSER_DOCK_UNAVAILABLE:"
                           << "no allowlisted browser program is installed";
                logDockActivated(name, QStringLiteral("refused:unavailable"));
                if (!m_disclosure) {
                    qWarning() << "CANOPY_BROWSER_DOCK_STATUS_UNAVAILABLE";
                    return;
                }
                m_disclosure->show(launchRefusalSentence(m_launcher, name));
                return;
            }
            // An entry that exists but is hidden from this session is a machine
            // fact too, and it is not absence: the card must not say the
            // browser is missing. It keeps its own token and its own line.
            if (m_launcher.refusalFor(name)
                    == SystemAppLauncher::Refusal::HiddenEntry) {
                qWarning() << "CANOPY_BROWSER_DOCK_UNAVAILABLE:"
                           << "the browser entry is hidden in this session";
                logDockActivated(name, QStringLiteral("refused:hidden"));
                if (!m_disclosure) {
                    qWarning() << "CANOPY_BROWSER_DOCK_STATUS_UNAVAILABLE";
                    return;
                }
                m_disclosure->show(launchRefusalSentence(m_launcher, name));
                return;
            }
            // A browser exists, so the grant or the launcher state is the
            // cause: a running tile the gate refused never launched anywhere.
            if (m_state.isRunning(name)) {
                logDockActivated(name, QStringLiteral("refused:no_grant"));
            } else {
                logDockActivated(name, QStringLiteral("refused:intent_")
                                           + intent.toLower());
            }
            if (m_disclosure)
                m_disclosure->show(activationRefusal(m_state, m_launcher, name, intent));
            return;
        }
        // Intent is authoritative: only LAUNCH may reach the GIO service.
        // Snapshot the windows before the launcher runs so the poll can
        // recognise the one that appeared.
        const QSet<quint32> before = m_windows ? m_windows->windowIds()
                                               : QSet<quint32>();
        const LaunchOutcome launch = m_launcher.launchOutcome(name);
        if (launch.started()) {
            qInfo() << "CANOPY_BROWSER_DOCK_LAUNCH_REQUESTED";
            finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before);
            return;
        }
        if (launch.unconfirmed()) {
            // Requested or Accepted: the request left this process and nothing
            // was observed either way, so the click claims `requested` and shows
            // no card. The policy note at the top of this file says why.
            if (launch.unmatched())
                qWarning() << "CANOPY_BROWSER_DOCK_LAUNCH_UNVERIFIED";
            qInfo() << "CANOPY_BROWSER_DOCK_LAUNCH_REQUESTED";
            logDockActivated(name, QStringLiteral("requested"));
            return;
        }
        qWarning() << "CANOPY_BROWSER_DOCK_LAUNCH_REFUSED";
        logDockActivated(name, QStringLiteral("refused:unavailable"));
        if (!m_disclosure) {
            qWarning() << "CANOPY_BROWSER_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        // The same facts again at the point of use: an entry that failed to
        // start is not the same answer as a machine with no browser at all,
        // and a launcher that never tried is a third answer.
        m_disclosure->show(launchRefusalSentence(m_launcher, name));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    ForeignWindowRaiser *m_raiser;
    ActiveWindowObserver *m_activeObserver;
    DockWindowSource *m_windows;
    DockDisclosure *m_disclosure;
};

// Workstream A third app: the Mail dock tile uses the SAME validated
// SystemAppLauncher service through an adapter identical in shape to the
// reviewed Files/Browser ones. It owns no launcher logic, accepts only the
// exact frozen dock label, and reports a refusal on the dock's own status
// card - the same surface Calendar, Photos and Terminal answer on. The
// launcher footer is never a dock error surface. No QML, artwork, geometry or
// colour changes; no second GIO/shell code path is introduced.
class MailDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    MailDockLaunchBridge(SystemAppLauncher &launcher, WindowActivationState &state,
                         ForeignWindowRaiser *raiser, DockWindowSource *windows,
                         ActiveWindowObserver *activeObserver,
                         DockDisclosure *disclosure,
                         QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state),
          m_raiser(raiser), m_windows(windows), m_activeObserver(activeObserver),
          m_disclosure(disclosure) {}

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Mail")) {
            qWarning() << "CANOPY_MAIL_DOCK_REJECTED: unknown action";
            return;
        }
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent != QStringLiteral("LAUNCH")) {
            if (reportDockFocus(m_state, m_launcher, m_raiser, m_activeObserver, m_disclosure, name, intent))
                return;
            qWarning() << "CANOPY_MAIL_DOCK_INTENT_REFUSED" << intent;
            // No allowlisted mail entry exists at all: that is a machine
            // fact the person can act on, and it is answered as one instead of
            // as a policy refusal. Any other refusal keeps the gate's own
            // sentence, because the program is on the machine.
            if (m_launcher.refusalFor(name)
                    == SystemAppLauncher::Refusal::NotInstalled) {
                qWarning() << "CANOPY_MAIL_DOCK_UNAVAILABLE:"
                           << "no allowlisted mail program is installed";
                logDockActivated(name, QStringLiteral("refused:unavailable"));
                if (!m_disclosure) {
                    qWarning() << "CANOPY_MAIL_DOCK_STATUS_UNAVAILABLE";
                    return;
                }
                m_disclosure->show(launchRefusalSentence(m_launcher, name));
                return;
            }
            // An entry that exists but is hidden from this session is not
            // absence: the same machine fact, answered with its own token.
            if (m_launcher.refusalFor(name)
                    == SystemAppLauncher::Refusal::HiddenEntry) {
                qWarning() << "CANOPY_MAIL_DOCK_UNAVAILABLE:"
                           << "the mail entry is hidden in this session";
                logDockActivated(name, QStringLiteral("refused:hidden"));
                if (!m_disclosure) {
                    qWarning() << "CANOPY_MAIL_DOCK_STATUS_UNAVAILABLE";
                    return;
                }
                m_disclosure->show(launchRefusalSentence(m_launcher, name));
                return;
            }
            // A running tile the gate refused never launched anywhere: the
            // missing ("Canopy", tile) grant is the cause, not a disabled
            // launcher, and no raise was attempted.
            if (m_state.isRunning(name)) {
                logDockActivated(name, QStringLiteral("refused:no_grant"));
            } else {
                logDockActivated(name, QStringLiteral("refused:intent_")
                                           + intent.toLower());
            }
            if (m_disclosure)
                m_disclosure->show(activationRefusal(m_state, m_launcher, name, intent));
            return;
        }
        // Intent is authoritative: only LAUNCH may reach the GIO service.
        // Snapshot the windows before the launcher runs so the poll can
        // recognise the one that appeared.
        const QSet<quint32> before = m_windows ? m_windows->windowIds()
                                               : QSet<quint32>();
        const LaunchOutcome launch = m_launcher.launchOutcome(name);
        if (launch.started()) {
            qInfo() << "CANOPY_MAIL_DOCK_LAUNCH_REQUESTED";
            finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before);
            return;
        }
        if (launch.unconfirmed()) {
            // Requested or Accepted: the request left this process and nothing
            // was observed either way, so the click claims `requested` and shows
            // no card. The policy note at the top of this file says why.
            if (launch.unmatched())
                qWarning() << "CANOPY_MAIL_DOCK_LAUNCH_UNVERIFIED";
            qInfo() << "CANOPY_MAIL_DOCK_LAUNCH_REQUESTED";
            logDockActivated(name, QStringLiteral("requested"));
            return;
        }
        qWarning() << "CANOPY_MAIL_DOCK_LAUNCH_REFUSED";
        logDockActivated(name, QStringLiteral("refused:unavailable"));
        if (!m_disclosure) {
            qWarning() << "CANOPY_MAIL_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        // The launcher's own capability probe decides the reason; it is never
        // guessed from an exit code, and it never says "not installed" for a
        // program whose entry exists but did not start.
        m_disclosure->show(launchRefusalSentence(m_launcher, name));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    ForeignWindowRaiser *m_raiser;
    ActiveWindowObserver *m_activeObserver;
    DockWindowSource *m_windows;
    DockDisclosure *m_disclosure;
};

// ---------------------------------------------------------------------------
// Settings argv launch entry
// ---------------------------------------------------------------------------
//
// The dock-label path above stays exactly as it is: one exact label, a fixed
// desktop-id list, and one GIO launch call with a null file list. That call
// cannot carry an argument, while the resolver in
// canopy_features/system/settings_targets.py emits
// `systemsettings kcm_pulseaudio`. The resolved page therefore had no executor
// at all: the request was argv-shaped and the executor was single-label-shaped.
// This section adds the one executor that can take that argv, and nothing else.
//
// Why the dock-label GIO call is not reused
// -----------------------------------------
// A desktop file cannot express this argv. The only payload GAppInfo accepts is
// a GFile list, and GIO renders every element of that list as a path or URI
// before the launch (gio/gdesktopappinfo.c, expand_application_parameters:
// the list is appended to Exec, defaulting to %f when Exec carries no field
// code). So that call can deliver a path such as
// /home/user/kcm_pulseaudio; it cannot deliver the bare token kcm_pulseaudio.
// systemsettings.desktop ships `Exec=systemsettings` with no field code, so a
// GFile handed to it would be appended as a path the control centre cannot use.
// Synthesising a keyfile (`Exec=systemsettings kcm_...`) was rejected as well:
// that fabricates a desktop entry and hands an already validated token to a
// second parser, GIO's shell-quoting rules.
//
// What is used instead, and why: g_spawn_async with an explicit NULL-terminated
// argv vector and G_SPAWN_SEARCH_PATH. The child receives exactly the tokens
// validated below. There is no command string for a shell to interpret and no
// fork/exec of a shell; every API that takes one command string was rejected
// for that reason, because it would reintroduce the quoting problem this entry
// exists to remove.
//
// The allowlist is source, not configuration. One program, `systemsettings`.
// Nothing here reads an environment variable, a config file, a QML value or a
// command-line option to extend it, so a second program is a source change and
// a review, not a config entry.

// BEGIN CANOPY_SETTINGS_LAUNCH_ARGV_GUARD
namespace canopy_settings_argv {

// The allowlist. Exactly one program, by source, for every caller.
static const char *const kAllowedPrograms[] = {"systemsettings"};
static const int kAllowedProgramCount = 1;

// At most one argument: the control centre home (zero) or one module (one).
static const int kMaxArguments = 1;
// A KCM id is `kcm_` plus 1..60 lowercase/underscore/digit characters, the
// same shape MODULE_ID_PATTERN enforces in settings_targets.py.
static const char kModulePrefix[] = "kcm_";
static const char kModuleAlphabet[] = "abcdefghijklmnopqrstuvwxyz0123456789_";
static const int kMinModuleChars = 1;
static const int kMaxModuleChars = 60;
static const int kMaxArgumentChars =
        static_cast<int>(sizeof(kModulePrefix) - 1) + kMaxModuleChars;

// Stable refusal codes. Logs and tests name these, never the rejected text.
static const int kAccepted = 0;
static const int kProgramNotAllowed = 1;
static const int kTooManyArguments = 2;
static const int kArgumentEmpty = 3;
static const int kArgumentTooLong = 4;
static const int kSpaceOrPathSeparator = 5;
static const int kShellMetacharacter = 6;
static const int kNotAModuleId = 7;

static inline const char *refusalReason(int code) {
    switch (code) {
    case kAccepted: return "accepted";
    case kProgramNotAllowed: return "program-not-allowlisted";
    case kTooManyArguments: return "too-many-arguments";
    case kArgumentEmpty: return "argument-empty";
    case kArgumentTooLong: return "argument-too-long";
    case kSpaceOrPathSeparator: return "space-or-path-separator";
    case kShellMetacharacter: return "shell-metacharacter";
    case kNotAModuleId: return "not-a-module-id";
    }
    return "unknown-refusal";
}

static inline bool isAllowedProgram(const std::string &program) {
    for (int i = 0; i < kAllowedProgramCount; ++i) {
        if (program == kAllowedPrograms[i])
            return true;
    }
    return false;
}

// Any byte a shell could act on, and any control byte. Rejected, never quoted:
// a token this file cannot hand over verbatim is not launched at all.
static inline bool hasShellMetacharacter(const std::string &token) {
    static const char metacharacters[] = ";&|<>()$`\\\"'*?[]{}!~#";
    for (std::string::size_type i = 0; i < token.size(); ++i) {
        const unsigned char byte = static_cast<unsigned char>(token[i]);
        if (byte < 0x20 || byte == 0x7f)
            return true;
        if (std::strchr(metacharacters, token[i]) != nullptr)
            return true;
    }
    return false;
}

// A space would split one token into two arguments; a separator would make it
// a path. Both are refused rather than folded or escaped.
static inline bool hasSpaceOrPathSeparator(const std::string &token) {
    for (std::string::size_type i = 0; i < token.size(); ++i) {
        if (token[i] == ' ' || token[i] == '\t'
                || token[i] == '/' || token[i] == '\\')
            return true;
    }
    return false;
}

static inline bool isModuleId(const std::string &token) {
    const std::string prefix(kModulePrefix);
    if (token.size() <= prefix.size())
        return false;
    if (token.compare(0, prefix.size(), prefix) != 0)
        return false;
    const int rest = static_cast<int>(token.size() - prefix.size());
    if (rest < kMinModuleChars || rest > kMaxModuleChars)
        return false;
    for (std::string::size_type i = prefix.size(); i < token.size(); ++i) {
        if (std::strchr(kModuleAlphabet, token[i]) == nullptr)
            return false;
    }
    return true;
}

// The whole decision, in one place. kAccepted or one stable refusal code.
static inline int decide(const std::string &program,
                         const std::vector<std::string> &arguments) {
    if (!isAllowedProgram(program))
        return kProgramNotAllowed;
    if (static_cast<int>(arguments.size()) > kMaxArguments)
        return kTooManyArguments;
    for (std::string::size_type i = 0; i < arguments.size(); ++i) {
        const std::string &argument = arguments[i];
        if (argument.empty())
            return kArgumentEmpty;
        if (static_cast<int>(argument.size()) > kMaxArgumentChars)
            return kArgumentTooLong;
        if (hasSpaceOrPathSeparator(argument))
            return kSpaceOrPathSeparator;
        if (hasShellMetacharacter(argument))
            return kShellMetacharacter;
        if (!isModuleId(argument))
            return kNotAModuleId;
    }
    return kAccepted;
}

}  // namespace canopy_settings_argv
// END CANOPY_SETTINGS_LAUNCH_ARGV_GUARD

// ---------------------------------------------------------------------------
// Settings target resolution (the producer the panel was missing)
// ---------------------------------------------------------------------------
//
// #1098 connected the Settings tile to the panel and proved the route, but
// nothing published `canopySettingsTarget`, so QML received no value and the
// panel could only ever mean the control-centre home. The resolver that
// decides the page already exists as pure data:
// `canopy_features/system/settings_targets.py`. C++ cannot execute it (the
// tree has no Python runtime in the shell) and the module itself reads no file
// at all -- its Bounds section says "Fixed table, set membership, no filesystem
// access, no shell, no subprocess" -- so the only value it holds is the
// DOMAIN_TARGETS table plus the resolution rules below. This block is that
// table and those rules as source, and
// tests/test_c100_settings_target_publish.py parses DOMAIN_TARGETS out of the
// Python module and compares every row field for field, so the two cannot
// drift silently. Nothing here imports, embeds or shells out to Python.
//
// The supervisor that computes the decision hands the two inputs the Python
// function takes to the shell at launch: the requested row token and the
// module ids the desktop reported. Both are read once, before the QML engine
// loads, and never from QML, a config file or a command-line option.
//
// Failure shape: an unknown or unreadable token is a `refused` decision with
// an empty argv and a null module. SettingsPanel.qml reads that as `invalid`
// and launches nothing (#1098 measured that). It is never an empty string and
// never retargeted to the home slot, which would open a different page than
// the row resolved.
// BEGIN CANOPY_SETTINGS_TARGET_PUBLISH
namespace canopy_settings_target {

struct Row {
    const char *domain;
    const char *title;
    const char *module;
    const char *listedAs;
    const char *package;
};

// Copied field for field from DOMAIN_TARGETS in settings_targets.py. Row order
// is the Python mapping's insertion order; tests compare both.
static const Row kRows[] = {
    {"network", "Network", "kcm_networkmanagement",
     "Edit network connections", "plasma-nm"},
    {"audio", "Sound", "kcm_pulseaudio",
     "Configure audio devices and volume", "plasma-pa"},
    {"power", "Power", "kcm_powerdevilprofilesconfig",
     "Power Management", "powerdevil"},
    {"session", "Session", "kcm_smserver",
     "Desktop Session Login and Logout", "plasma-desktop"},
};
static const int kRowCount = static_cast<int>(sizeof(kRows) / sizeof(kRows[0]));

// Same constants the module exports.
static const char kProgram[] = "systemsettings";
static const char kDesktopId[] = "systemsettings.desktop";
static const char kModuleListSource[] = "systemsettings --list";

static const char kStatusModule[] = "module";
static const char kStatusControlCentre[] = "control-centre";
static const char kStatusRefused[] = "refused";

static const char kReasonModuleTargeted[] = "module-targeted";
static const char kReasonModuleNotInstalled[] = "module-not-installed";
static const char kReasonModuleListUnavailable[] = "module-list-unavailable";
static const char kReasonUnknownDomain[] = "unknown-domain";
static const char kReasonInvalidModuleId[] = "invalid-module-id";
// Not a Python reason: no row was requested at all, so the panel's one action
// keeps its long-standing meaning (the control centre home).
static const char kReasonNoRowRequested[] = "no-row-requested";

// One resolved decision, in the exact shape resolve_settings_target() returns.
// hasX flags distinguish "field is null" from "field is the empty string".
struct Decision {
    bool hasRequested = false;
    bool hasDomain = false;
    bool hasTitle = false;
    bool hasModule = false;
    bool hasProvenance = false;
    bool hasArgument = false;  // argv is {program, module}; otherwise {program}
    std::string requested;
    std::string domain;
    std::string title;
    std::string module;
    std::string status;
    std::string desktopId;
    std::string reason;
    std::string disclosure;
    std::string provenance;
};

static inline bool isSpace(char c) {
    return c == 0x20 || c == 0x09 || c == 0x0a || c == 0x0d
        || c == 0x0c || c == 0x0b;
}

static inline bool moduleIdLooksValid(const std::string &token) {
    // One rule for a KCM id in this file: the argv guard's isModuleId(), which
    // mirrors the module's MODULE_ID_PATTERN (^kcm_[a-z0-9_]{1,60}$).
    return canopy_settings_argv::isModuleId(token);
}

static inline std::string provenanceFor(const Row &row) {
    return std::string(kModuleListSource) + ": " + row.module + " - "
        + row.listedAs + " (" + row.package + ")";
}

// _canonical(): exact token first, then the one accepted synonym. A padded,
// empty or non-matching token is not repaired; it is refused by the caller.
static inline const Row *findRow(const std::string &requested) {
    for (int i = 0; i < kRowCount; ++i) {
        if (requested == kRows[i].domain)
            return &kRows[i];
    }
    if (requested == "sound") {
        for (int i = 0; i < kRowCount; ++i) {
            if (std::string(kRows[i].domain) == "audio")
                return &kRows[i];
        }
    }
    return nullptr;
}

static inline Decision refused(const std::string &requested) {
    Decision decision;
    decision.hasRequested = true;
    decision.requested = requested;
    decision.status = kStatusRefused;
    decision.reason = kReasonUnknownDomain;
    decision.disclosure = "This row has no settings page; nothing was opened.";
    // argv stays empty and module/desktop/provenance stay null on purpose:
    // the panel refuses on this value and launches nothing.
    return decision;
}

static inline Decision home(const std::string &requested, const std::string &key,
                            bool hasTitle, const std::string &title,
                            const char *reason, const std::string &disclosure,
                            bool hasProvenance,
                            const std::string &provenance) {
    Decision decision;
    decision.hasRequested = true;
    decision.requested = requested;
    decision.hasDomain = !key.empty();
    decision.domain = key;
    decision.hasTitle = hasTitle;
    decision.title = title;
    decision.status = kStatusControlCentre;
    decision.desktopId = kDesktopId;
    decision.reason = reason;
    decision.disclosure = disclosure;
    decision.hasProvenance = hasProvenance;
    decision.provenance = provenance;
    return decision;
}

// resolve_settings_target(), minus the Python object model. `requestPresent`
// stands in for a non-None domain; `listSupplied` for a caller-supplied
// available_modules. An empty or wholly malformed report is "no list", never
// evidence that a module is absent.
static inline Decision resolve(bool requestPresent, const std::string &requested,
                               bool listSupplied,
                               const std::vector<std::string> &reported) {
    if (!requestPresent) {
        return home(std::string(), std::string(), false, std::string(),
                    kReasonNoRowRequested,
                    "No settings row was requested; System Settings opens at "
                    "its home page.",
                    false, std::string());
    }

    const bool padded = !requested.empty()
        && (isSpace(requested.front()) || isSpace(requested.back()));
    const Row *row = requested.empty() || padded ? nullptr : findRow(requested);
    if (row == nullptr)
        return refused(requested);

    const std::string key(row->domain);
    const std::string title(row->title);
    const std::string provenance = provenanceFor(*row);

    if (!moduleIdLooksValid(row->module)) {
        return home(requested, key, true, title, kReasonInvalidModuleId,
                    title + " settings could not be resolved; System Settings "
                    "opened at its home page.",
                    true, provenance);
    }

    std::vector<std::string> usable;
    if (listSupplied) {
        for (std::vector<std::string>::size_type i = 0; i < reported.size();
             ++i) {
            if (moduleIdLooksValid(reported[i]))
                usable.push_back(reported[i]);
        }
    }
    if (!listSupplied || usable.empty()) {
        return home(requested, key, true, title,
                    kReasonModuleListUnavailable,
                    "This desktop did not report its settings pages; System "
                    "Settings opened at its home page.",
                    true, provenance);
    }

    bool installed = false;
    for (std::vector<std::string>::size_type i = 0; i < usable.size(); ++i) {
        if (usable[i] == row->module) {
            installed = true;
            break;
        }
    }
    if (!installed) {
        return home(requested, key, true, title, kReasonModuleNotInstalled,
                    "This desktop does not provide the " + title
                        + " settings page; System Settings opened at its home "
                          "page.",
                    true, provenance);
    }

    Decision decision;
    decision.hasRequested = true;
    decision.requested = requested;
    decision.hasDomain = true;
    decision.domain = key;
    decision.hasTitle = true;
    decision.title = title;
    decision.status = kStatusModule;
    decision.hasModule = true;
    decision.module = row->module;
    decision.desktopId = kDesktopId;
    decision.hasArgument = true;
    decision.reason = kReasonModuleTargeted;
    decision.disclosure = "System Settings opened on the " + title + " page.";
    decision.hasProvenance = true;
    decision.provenance = provenance;
    return decision;
}

}  // namespace canopy_settings_target
// END CANOPY_SETTINGS_TARGET_PUBLISH

// Defined with the rest of the adapter below, beside publishedTarget(): the
// same resolution the published map uses, with the row token supplied by the
// caller instead of read from the environment. Declared here because the one
// entry that exposes it is declared before that block.
namespace canopy_settings_target {
static QVariantMap targetFor(bool requestPresent,
                            const std::string &requested);
}

// The one argv-shaped launch entry in the shell.
//
// launchProgram() is the boundary: a program from the allowlist above and at
// most one module argument. launchControlCentre() is the same program with no
// argument, kept as its own slot so an argument cannot be attached to the home
// request by accident. Neither takes a dock label, and no dock label is routed
// here, so the existing labels keep their exact behaviour.
class SettingsTargetLaunch final : public QObject {
    Q_OBJECT
public:
    explicit SettingsTargetLaunch(bool enabled, QObject *parent = nullptr)
        : QObject(parent), m_enabled(enabled) {}

    bool isEnabled() const { return m_enabled; }

    // One row's resolved target, in the same map shape the panel reads
    // (`canopySettingsTarget`). Data only: it cannot start a process, and every
    // launch still goes through launchProgram() below, which re-validates
    // program and argument against the allowlist. A surface with more than one
    // Open Settings row (the quick controls) needs the resolver's answer per
    // row; without this it can only call the dock-label launcher, which knows
    // no page at all -- the defect this slot exists to remove.
    Q_INVOKABLE QVariantMap resolveTarget(const QString &domain) const;

    // Control centre home: the allowlisted program and no argument at all.
    Q_INVOKABLE bool launchControlCentre() const {
        return launchProgram(QStringLiteral("systemsettings"), QStringList());
    }

    // The entry. Everything refused here was refused before any spawn.
    Q_INVOKABLE bool launchProgram(const QString &program,
                                   const QStringList &arguments) const {
        std::string programText = program.toStdString();
        std::vector<std::string> tokens;
        tokens.reserve(static_cast<std::vector<std::string>::size_type>(
            arguments.size()));
        for (const QString &argument : arguments)
            tokens.push_back(argument.toStdString());

        const int decision = canopy_settings_argv::decide(programText, tokens);
        if (decision != canopy_settings_argv::kAccepted) {
            qWarning() << "CANOPY_SETTINGS_LAUNCH_REJECTED:"
                       << canopy_settings_argv::refusalReason(decision);
            return false;
        }
#ifdef CANOPY_HAVE_GIO
        if (!m_enabled) {
            qWarning() << "CANOPY_SETTINGS_LAUNCH_REJECTED: launcher-disabled";
            return false;
        }
        return spawn(programText, tokens);
#else
        qWarning() << "CANOPY_SETTINGS_LAUNCH_REJECTED: gio-unavailable";
        return false;
#endif
    }

private:
#ifdef CANOPY_HAVE_GIO
    bool spawn(const std::string &program,
               const std::vector<std::string> &arguments) const {
        // A NULL-terminated vector of pointers into the validated tokens.
        // g_spawn_async executes exactly this vector: no command string exists,
        // so no shell or quoting layer sits between decide() and the child.
        std::vector<char *> argv;
        argv.reserve(arguments.size() + 2);
        argv.push_back(const_cast<char *>(program.c_str()));
        for (std::vector<std::string>::size_type i = 0; i < arguments.size(); ++i)
            argv.push_back(const_cast<char *>(arguments[i].c_str()));
        argv.push_back(nullptr);

        GError *error = nullptr;
        const gboolean started = g_spawn_async(
            nullptr, argv.data(), nullptr,
            static_cast<GSpawnFlags>(G_SPAWN_SEARCH_PATH
                                     | G_SPAWN_STDOUT_TO_DEV_NULL
                                     | G_SPAWN_STDERR_TO_DEV_NULL),
            nullptr, nullptr, nullptr, &error);
        if (error)
            g_error_free(error);  // never expose paths or command lines
        if (!started) {
            qWarning() << "CANOPY_SETTINGS_LAUNCH_FAILED";
            return false;
        }
        qInfo() << "CANOPY_SETTINGS_LAUNCH_REQUESTED" << program.c_str();
        return true;
    }
#endif
    bool m_enabled;
};

// One row's resolved target, in the map shape the panel reads. The class above
// only names the slot; the resolver it calls lives below.
QVariantMap SettingsTargetLaunch::resolveTarget(const QString &domain) const {
    return canopy_settings_target::targetFor(true, domain.toStdString());
}

// Host-side publication of the decision above.
//
// The supervisor that runs canopy_features.system.settings_targets hands the
// two inputs resolve_settings_target() takes over the process environment, the
// same ambient host boundary XDG_CURRENT_DESKTOP is read from at startup:
//
//   CANOPY_SETTINGS_TARGET    the requested row token ("audio", "network", ...)
//   CANOPY_SETTINGS_MODULES   the module ids the desktop reported, separated by
//                             commas, semicolons or whitespace (the output of
//                             `systemsettings --list`)
//
// Both are read exactly once, here, before the QML engine loads. No QML value,
// config file or command-line option extends them: the CLI validator owns the
// option table and this file does not add a second input surface.
namespace canopy_settings_target {

static std::vector<std::string> reportedModules() {
    std::vector<std::string> modules;
    const std::string text = qEnvironmentVariable(
        "CANOPY_SETTINGS_MODULES").toStdString();
    std::string token;
    for (std::string::size_type i = 0; i < text.size(); ++i) {
        const char c = text[i];
        const bool separator = c == ',' || c == ';' || isSpace(c);
        if (separator) {
            if (!token.empty()) {
                modules.push_back(token);
                token.clear();
            }
        } else {
            token += c;
        }
    }
    if (!token.empty())
        modules.push_back(token);
    return modules;
}

// The exact shape SettingsPanel.qml's settingsTarget reads. A null field is
// QVariant(), never an empty string, so "no value" and "" stay distinct.
static QVariantMap toVariantMap(const Decision &decision) {
    QVariantMap map;
    map.insert(QStringLiteral("requested"),
               decision.hasRequested
                   ? QVariant(QString::fromStdString(decision.requested))
                   : QVariant());
    map.insert(QStringLiteral("domain"),
               decision.hasDomain
                   ? QVariant(QString::fromStdString(decision.domain))
                   : QVariant());
    map.insert(QStringLiteral("title"),
               decision.hasTitle
                   ? QVariant(QString::fromStdString(decision.title))
                   : QVariant());
    map.insert(QStringLiteral("status"),
               QString::fromStdString(decision.status));
    map.insert(QStringLiteral("module"),
               decision.hasModule
                   ? QVariant(QString::fromStdString(decision.module))
                   : QVariant());
    map.insert(QStringLiteral("desktop_id"),
               decision.desktopId.empty()
                   ? QVariant()
                   : QVariant(QString::fromStdString(decision.desktopId)));
    // A refused decision carries no argv at all. The panel reads a one-element
    // argv as the control-centre home, so publishing the program alone for a
    // refusal would retarget an unknown row to the home page -- the exact
    // "Open Settings opens somewhere other than the row resolved" defect this
    // producer exists to remove. Python's refused target has `argv=()`, and
    // SettingsPanel.qml reads that empty list as `invalid` and launches
    // nothing.
    QVariantList argv;
    if (decision.status != kStatusRefused) {
        argv << QString::fromUtf8(kProgram);
        if (decision.hasArgument)
            argv << QString::fromStdString(decision.module);
    }
    map.insert(QStringLiteral("argv"), argv);
    map.insert(QStringLiteral("reason"),
               QString::fromStdString(decision.reason));
    map.insert(QStringLiteral("disclosure"),
               QString::fromStdString(decision.disclosure));
    map.insert(QStringLiteral("provenance"),
               decision.hasProvenance
                   ? QVariant(QString::fromStdString(decision.provenance))
                   : QVariant());
    return map;
}

// One decision for a caller-supplied row token, with the module list read from
// the process environment at call time. `publishedTarget()` is this for the
// environment's single requested token; a surface that offers Open Settings on
// more than one row (the quick controls) asks it once per row instead of
// restating the table or guessing a module.
static QVariantMap targetFor(bool requestPresent,
                            const std::string &requested) {
    const bool listSupplied =
        qEnvironmentVariableIsSet("CANOPY_SETTINGS_MODULES");
    return toVariantMap(
        resolve(requestPresent, requested, listSupplied, reportedModules()));
}

static QVariantMap publishedTarget() {
    const bool requestPresent =
        qEnvironmentVariableIsSet("CANOPY_SETTINGS_TARGET");
    const std::string requested = requestPresent
        ? qEnvironmentVariable("CANOPY_SETTINGS_TARGET").toStdString()
        : std::string();
    return targetFor(requestPresent, requested);
}

}  // namespace canopy_settings_target

// Host-side adapter for the Settings dock tile.
//
// Settings is not a system application: it is the in-process SettingsPanel.qml
// registered at startup. The tile used to go through the GIO intent gate, which
// answered REJECT (no desktop "Settings" entry the host may launch), opened the
// application launcher as an error surface and left the panel unreachable by
// every route. The dock intent now opens that panel directly and
// deterministically; openPanel() rather than togglePanel() so a click always
// ends with the panel visible.
// #1063's rule: a dock tile has exactly one target, and when that target does
// not exist on this system the same click asks the desktop for the matching
// application instead of doing nothing. For Settings the primary target is the
// in-process panel; this adapter is the fallback used only when that panel is
// absent or cannot open. It reuses the single SystemAppLauncher service (fixed
// desktop ids only), so there is no second launch path and no process spawn.
class SettingsAppLaunchFallback final : public QObject {
    Q_OBJECT
public:
    explicit SettingsAppLaunchFallback(SystemAppLauncher &launcher,
                                       QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher) {}

    LaunchOutcome activate() { return m_launcher.launchOutcome(QStringLiteral("Settings")); }

private:
    SystemAppLauncher &m_launcher;
};

class SettingsDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    using PanelProvider = std::function<QObject *()>;

    // The panel arrives as #1164's lazy provider (built on first open, never
    // before app.exec()). It already carries #1110's published target: the
    // target is an initial property of the panel document, so every opener
    // gets the same value without an open-time write.
    explicit SettingsDockLaunchBridge(PanelProvider panel,
                                      SettingsAppLaunchFallback *fallback = nullptr,
                                      DockDisclosure *disclosure = nullptr,
                                      QObject *parent = nullptr)
        : QObject(parent), m_panelProvider(std::move(panel)),
          m_fallback(fallback), m_disclosure(disclosure) {}

    // Resolves the panel through the one lazy provider.
    //
    // The build is #1164's: the provider runs on the first ask, not before
    // app.exec(). The target is #1110's and is not this bridge's to write: the
    // document is constructed with the map the host published before
    // engine.load(), so the page the panel's one action routes and the page the
    // host published are one value for every entry point. A dock-only
    // assignment is what made Ctrl+Alt+S target-blind; this class opens the
    // panel and logs the activation, nothing else.
    QObject *ensurePanel() {
        if (!m_panel && m_panelProvider)
            m_panel = m_panelProvider();
        return m_panel;
    }

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Settings")) {
            qWarning() << "CANOPY_SETTINGS_DOCK_REJECTED: unknown action";
            return;
        }
        // One panel first: the in-process panel, through its openPanel slot
        // (never toggle) so a click always ends with the panel visible. The
        // panel is built on first open, so the provider runs here; a build
        // failure has already reported the reason and asked the process to
        // stop. The panel was constructed with the published target, so the
        // action it shows is the page the host decided; opening the panel does
        // not display that page — the action starts system Settings, which
        // draws it in its own window.
        if (ensurePanel() && QMetaObject::invokeMethod(m_panel, "openPanel",
                                                       Qt::DirectConnection)) {
            qInfo() << "CANOPY_SETTINGS_DOCK_PANEL_OPENED";
            logDockActivated(name, QStringLiteral("panel"));
            return;
        }
        qWarning() << "CANOPY_SETTINGS_DOCK_STATUS_UNAVAILABLE";
        // No usable in-process target: the same click becomes the application
        // launch #1063 allows, and only an outcome that proves nothing is a
        // refusal.
        if (m_fallback) {
            const LaunchOutcome fallback = m_fallback->activate();
            if (fallback.started()) {
                logDockActivated(name, QStringLiteral("launched"));
                return;
            }
            if (fallback.unconfirmed()) {
                // The request left this process and nothing was observed
                // either way. `requested` and no card: an accepted launch
                // that matched no process is not evidence that Settings
                // failed to open.
                if (fallback.unmatched())
                    qWarning() << "CANOPY_SETTINGS_DOCK_LAUNCH_UNVERIFIED";
                logDockActivated(name, QStringLiteral("requested"));
                return;
            }
        }
        logDockActivated(name, QStringLiteral("refused:no_target"));
        if (m_disclosure)
            // Both targets were tried: the in-process panel did not open and
            // the system Settings fallback did not start. "Settings
            // unavailable" named neither, and could have been read as a
            // missing page or a crashed panel.
            m_disclosure->show(QStringLiteral(
                "Settings could not be opened: the panel and the system "
                "Settings app both failed"));
    }

private:
    PanelProvider m_panelProvider;
    QPointer<QObject> m_panel;
    SettingsAppLaunchFallback *m_fallback;
    DockDisclosure *m_disclosure;
};

// Host-side adapter for the Files dock tile.
//
// The frozen dock delegate owns the Files interaction: its one action is the
// in-window preview toggle, and that QML branch is byte-pinned by the approved
// dock fingerprint. This relay adds the one log line the dock contract requires
// for every tile and checks that the view the delegate toggles actually exists,
// so a click on a tile whose view is missing is still a named refusal instead
// of silence. It opens no second window and launches no system application.
//
// The tile is a toggle, so "preview" alone reports no direction: the click
// round's line said `preview` while the panel closed, which is the opposite of
// what a reader takes from it. The delegate's handler was connected first, so
// by the time this slot runs the toggle has happened; the relay therefore
// READS the view's visible state and reports that, never the fact that it
// could toggle. `preview opened` / `preview closed` is the state the person is
// looking at.
class FilesPreviewDockRelay final : public QObject {
    Q_OBJECT
public:
    FilesPreviewDockRelay(QObject *preview, DockDisclosure *disclosure,
                          QObject *parent = nullptr)
        : QObject(parent), m_preview(preview), m_disclosure(disclosure) {}

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Files")) {
            qWarning() << "CANOPY_FILES_DOCK_RELAY_REJECTED: unknown action";
            return;
        }
        if (m_preview) {
            const bool shown = m_preview->property("visible").toBool();
            logDockActivated(name, QStringLiteral("preview"),
                             shown ? QStringLiteral("opened")
                                   : QStringLiteral("closed"));
            return;
        }
        logDockActivated(name, QStringLiteral("refused:no_preview"));
        if (m_disclosure)
            // The checked fact is that no preview surface was created for
            // this window, not that some unnamed thing is unavailable.
            m_disclosure->show(
                QStringLiteral("Files preview was not created in this session"));
    }

private:
    QObject *m_preview;
    DockDisclosure *m_disclosure;
};

// Host-side adapter for the Trash dock tile.
//
// Trash is a location, not an application: the tile leads to the in-window
// files view at the session's Trash folder, the same view the Files tile
// toggles. Launching through GIO was the old wiring and always refused
// (CANOPY_APP_LAUNCH_REJECTED: unknown dock action), because no desktop entry
// is called "Trash". The location is computed here from the standard data
// directory - no path, URL or search text ever arrives from QML - and when it
// does not exist the tile says so on its own status line instead of doing
// nothing.
class TrashDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    TrashDockLaunchBridge(QObject *filesView, DockDisclosure *disclosure,
                          QObject *parent = nullptr)
        : QObject(parent), m_view(filesView), m_disclosure(disclosure) {}

    // The one location this tile may open. Empty when the host cannot name a
    // standard data directory.
    static QString trashLocation() {
        const QString dataDirectory = QStandardPaths::writableLocation(
            QStandardPaths::GenericDataLocation);
        if (dataDirectory.isEmpty())
            return QString();
        return dataDirectory + QStringLiteral("/Trash/files");
    }

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Trash")) {
            qWarning() << "CANOPY_TRASH_DOCK_REJECTED: unknown action";
            return;
        }
        const QString location = trashLocation();
        const QFileInfo trash(location);
        if (location.isEmpty() || !trash.isDir()) {
            qWarning() << "CANOPY_TRASH_DOCK_UNAVAILABLE: no Trash location";
            logDockActivated(name, QStringLiteral("refused:no_trash_location"));
            if (m_disclosure)
                m_disclosure->show(
                    QStringLiteral("Trash — no Trash folder on this system"));
            return;
        }
        if (!m_view) {
            qWarning() << "CANOPY_TRASH_DOCK_STATUS_UNAVAILABLE";
            logDockActivated(name, QStringLiteral("refused:no_files_view"));
            if (m_disclosure)
                m_disclosure->show(QStringLiteral(
                    "Trash — the files view was not created in this session"));
            return;
        }
        // navigate() is the files view's own entry point: it validates the
        // target through the model's home jail. The dock never writes it.
        QMetaObject::invokeMethod(m_view, "navigate", Qt::DirectConnection,
                                  Q_ARG(QVariant, location));
        m_view->setProperty("visible", true);
        const QString landed = m_view->property("currentPath").toString();
        if (landed.isEmpty() || !landed.startsWith(location, Qt::CaseSensitive)) {
            qWarning() << "CANOPY_TRASH_DOCK_NAVIGATION_REFUSED";
            logDockActivated(name, QStringLiteral("refused:files_view_rejected"));
            if (m_disclosure)
                m_disclosure->show(
                    QStringLiteral("Trash — the files view did not open it"));
            return;
        }
        logDockActivated(name, QStringLiteral("preview"),
                         QStringLiteral("opened"));
    }

private:
    QObject *m_view;
    DockDisclosure *m_disclosure;
};

// Host-side adapter for the Terminal dock tile.
//
// launch() already prefers the GIO desktop entry and falls back to the ordered
// terminal probe in SystemAppLauncher. This adapter only decides what the user
// sees: a started terminal reports nothing, and a terminal that cannot start is
// disclosed on the dock's own status line with the probe's own reason. The
// launcher overlay is never opened as an error surface and success is never
// claimed for a refused spawn.
class TerminalDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    TerminalDockLaunchBridge(SystemAppLauncher &launcher,
                             TerminalBackend &backend,
                             WindowActivationState &state,
                             ForeignWindowRaiser *raiser, DockWindowSource *windows,
                             ActiveWindowObserver *activeObserver,
                             DockDisclosure *disclosure,
                             QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_backend(backend),
          m_state(state), m_raiser(raiser), m_windows(windows),
          m_activeObserver(activeObserver), m_disclosure(disclosure) {}

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Terminal")) {
            qWarning() << "CANOPY_TERMINAL_DOCK_REJECTED: unknown action";
            return;
        }
        // 0. Liveness first and absolutely: a terminal that is already running
        //    is raised, never started a second time. A tile with live evidence
        //    may only resolve inside the FOCUS family.
        if (m_state.isRunning(name)) {
            const QString intent = m_state.resolveActivation(
                name, QStringLiteral("Canopy"));
            if (!reportDockFocus(m_state, m_launcher, m_raiser, m_activeObserver, m_disclosure, name, intent))
                reportRunningDockRefusal(m_state, m_launcher, m_disclosure, name, intent);
            return;
        }
        // 1. Ordering AFTER liveness, and what each route can and cannot prove.
        //
        //  * TerminalBackend resolves a real binary and spawns it itself, so
        //    the OS reports a pid and the child can be watched for one short
        //    bounded window. It is the cheapest observed route: one pid, no
        //    process-table scan. It passes no argument and no caller text.
        //  * The GIO desktop entry carries the session's own terminal
        //    configuration, but the GIO launcher returns TRUE when the request
        //    was ACCEPTED and reports no pid. On the guest at 4eaf1fba that
        //    accepted request reached nothing while this bridge logged
        //    `launched`. GIO is now observed by name instead (the entry's own
        //    executable, one bounded scan), so it can earn `launched` -- but
        //    only when a matching live process is actually there.
        //
        // The probe therefore still goes first: it is not a preference between
        // two terminals, it is the order in which the cheapest observation
        // answers first. The GIO entry stays as the fallback for a session
        // whose terminal is installed through a desktop entry but absent from
        // PATH. Either route's start still reaches the window layer below.
        // Snapshot the windows before either route runs so the poll can
        // recognise the one that appeared.
        const QSet<quint32> before = m_windows ? m_windows->windowIds()
                                               : QSet<quint32>();
        const LaunchOutcome probed = m_backend.open();
        if (probed.started()) {
            qInfo() << "CANOPY_TERMINAL_DOCK_LAUNCH_REQUESTED";
            finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before);
            return;
        }
        if (probed.ended()) {
            // A pid this process was handed existed and was then gone inside
            // the window. That IS an observation, so of every route here it
            // is the only one that owes the unverified card: the terminal was
            // started and did not survive. Do not chain a second route:
            // another spawn we cannot observe would earn the same token and
            // add a second unexplained window.
            qWarning() << "CANOPY_TERMINAL_DOCK_LAUNCH_UNVERIFIED";
            logDockActivated(name, QStringLiteral("refused:launch_unverified"));
            if (m_disclosure)
                m_disclosure->show(launchUnverifiedText(name));
            return;
        }
        if (probed.accepted()) {
            // The spawn was accepted and no pid came back, so nothing was
            // observed at all. `requested`, no card: this tree cannot say the
            // terminal failed.
            qWarning() << "CANOPY_TERMINAL_DOCK_LAUNCH_UNVERIFIED";
            logDockActivated(name, QStringLiteral("requested"));
            return;
        }
        // No terminal binary on PATH: the desktop entry is the only route
        // left, and its launch is observed by process name, not by pid.
        if (m_launcher.canLaunch(name)) {
            const LaunchOutcome gio = m_launcher.launchOutcome(name);
            if (gio.started()) {
                qInfo() << "CANOPY_TERMINAL_DOCK_LAUNCH_REQUESTED";
                finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before);
                return;
            }
            if (gio.unconfirmed()) {
                // The desktop entry took the request and no live process
                // matched it: nothing here may be called a failure, so it is
                // `requested` with no card. The GIO hand-off happens outside
                // this process; a miss is not a refusal.
                if (gio.unmatched())
                    qWarning() << "CANOPY_TERMINAL_DOCK_LAUNCH_UNVERIFIED";
                qInfo() << "CANOPY_TERMINAL_DOCK_LAUNCH_REQUESTED";
                logDockActivated(name, QStringLiteral("requested"));
                return;
            }
        }
        // No route worked: say so here, never in the launcher.
        const QString reason = m_backend.reason();
        qWarning() << "CANOPY_TERMINAL_DOCK_UNAVAILABLE:" << reason;
        // A terminal entry that exists but is hidden is not "no terminal on
        // this machine": the program is here and the session excludes it. It
        // keeps the hidden token; every other dead end keeps the terminal's.
        logDockActivated(name,
                         m_launcher.refusalFor(name)
                                 == SystemAppLauncher::Refusal::HiddenEntry
                             ? QStringLiteral("refused:hidden")
                             : QStringLiteral("refused:no_terminal"));
        if (!m_disclosure) {
            qWarning() << "CANOPY_TERMINAL_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        m_disclosure->show(QStringLiteral("Terminal unavailable — ") + reason);
    }

private:
    SystemAppLauncher &m_launcher;
    TerminalBackend &m_backend;
    WindowActivationState &m_state;
    ForeignWindowRaiser *m_raiser;
    ActiveWindowObserver *m_activeObserver;
    DockWindowSource *m_windows;
    DockDisclosure *m_disclosure;
};

// The three remaining named dock apps (Calendar, Photos, Terminal) use the
// SAME host-owned SystemAppLauncher service as Files, Browser and Mail. The
// bridge is constructed with one frozen dock label from a closed set and
// refuses every other activation before the launcher is touched. No shell,
// argv, path, URL, second GIO code path or QML/asset edit is introduced.
class RemainingDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    RemainingDockLaunchBridge(SystemAppLauncher &launcher,
                              WindowActivationState &state,
                              ForeignWindowRaiser *raiser, DockWindowSource *windows,
                              ActiveWindowObserver *activeObserver,
                              DockDisclosure *disclosure, const QString &name,
                              QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state),
          m_raiser(raiser), m_windows(windows), m_activeObserver(activeObserver),
          m_disclosure(disclosure), m_name(name) {}

    static bool isRemainingDockName(const QString &name) {
        return name == QStringLiteral("Calendar")
            || name == QStringLiteral("Photos")
            || name == QStringLiteral("Terminal");
    }

public slots:
    void activate(const QString &name) {
        if (!isRemainingDockName(name) || name != m_name) {
            qWarning() << "CANOPY_REMAINING_DOCK_REJECTED: unknown action";
            return;
        }
        // Liveness first and absolutely: an app that is already running is
        // raised, never started a second time. Only a tile with no live evidence
        // may reach the launcher at all.
        if (m_state.isRunning(name)) {
            const QString intent = m_state.resolveActivation(
                name, QStringLiteral("Canopy"));
            if (!reportDockFocus(m_state, m_launcher, m_raiser, m_activeObserver, m_disclosure, name, intent))
                reportRunningDockRefusal(m_state, m_launcher, m_disclosure, name, intent);
            return;
        }
        // Only the host-owned launcher may actuate. It accepts fixed desktop
        // IDs only; an accepted-but-unobserved launch is never reported as a
        // start, and every refusal is disclosed on the dock card.
        const QSet<quint32> before = m_windows ? m_windows->windowIds()
                                               : QSet<quint32>();
        // A file that exists but that this session does not show is presence,
        // not absence. The launcher's own answer decides it, so the tile never
        // says "not installed" and never logs the absence token for it.
        if (m_launcher.refusalFor(name)
                == SystemAppLauncher::Refusal::HiddenEntry) {
            qWarning() << "CANOPY_REMAINING_DOCK_UNAVAILABLE:" << name
                       << "the entry is hidden in this session";
            logDockActivated(name, QStringLiteral("refused:hidden"));
            if (m_disclosure)
                m_disclosure->show(launchRefusalSentence(m_launcher, name));
            return;
        }
        const LaunchOutcome launch = m_launcher.launchOutcome(name);
        if (launch.started()) {
            qInfo() << "CANOPY_REMAINING_DOCK_LAUNCH_REQUESTED" << name;
            finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before);
            return;
        }
        if (launch.unconfirmed()) {
            // The request left this process and nothing was observed either
            // way: no program to watch (Requested), or a program that matched
            // no live process inside the window (Accepted). Both mean "cannot
            // say", so the click logs `requested` and raises no card. The
            // unverified card used to fire here on every GIO click, including
            // the ones that did open the application.
            if (launch.unmatched())
                qWarning() << "CANOPY_REMAINING_DOCK_LAUNCH_UNVERIFIED" << name;
            qInfo() << "CANOPY_REMAINING_DOCK_LAUNCH_REQUESTED" << name;
            logDockActivated(name, QStringLiteral("requested"));
            return;
        }
        qWarning() << "CANOPY_REMAINING_DOCK_LAUNCH_REFUSED" << name;
        logDockActivated(name, QStringLiteral("refused:unavailable"));
        if (!m_disclosure) {
            qWarning() << "CANOPY_REMAINING_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        // Measured on the guest: Photos only produced log lines, so the click
        // looked like nothing happened. The same card Terminal uses names the
        // tile on screen, and the launcher's own answer distinguishes "not
        // installed" from "failed" from "launching is off" - never a guess.
        m_disclosure->show(launchRefusalSentence(m_launcher, name));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    ForeignWindowRaiser *m_raiser;
    ActiveWindowObserver *m_activeObserver;
    DockWindowSource *m_windows;
    DockDisclosure *m_disclosure;
    QString m_name;
};

// Host-owned window-activation snapshot source. The adapter itself never
// observes or actuates; the shell supplies only facts it already owns:
// the Qt platform backend and the GIO launcher allowlist. No process or
// window telemetry is invented: owners/grants/focus stay empty unless a
// trusted host snapshot is explicitly supplied. The one trusted supplier is
// the client-list observer below, which publishes only windows it read.
static QString activationBackendId()
{
    const QString platform = QGuiApplication::platformName().toLower();
    if (platform.contains(QStringLiteral("wayland")))
        return QStringLiteral("wayland");
    if (platform.contains(QStringLiteral("xcb"))
            || platform.contains(QStringLiteral("x11")))
        return QStringLiteral("x11");
    if (platform.contains(QStringLiteral("offscreen"))
            || platform.contains(QStringLiteral("minimal")))
        return QStringLiteral("headless");
    return QString();  // unknown backend: adapter fails closed
}

static QVariantMap hostActivationSnapshot(SystemAppLauncher &launcher,
                                          const QString &backend,
                                          int sequence,
                                          const ActiveWindowObservation *observed = nullptr)
{
    QVariantMap snapshot;
    snapshot.insert(QStringLiteral("schema"), WindowActivationState::kSchema);
    snapshot.insert(QStringLiteral("sequence"), sequence);
    snapshot.insert(QStringLiteral("backend"), backend);
    snapshot.insert(QStringLiteral("negotiation"),
                    backend.isEmpty()
                        ? QStringLiteral("UNSUPPORTED")
                        : (backend == QStringLiteral("headless")
                               ? QStringLiteral("PARTIAL")
                               : QStringLiteral("SUPPORTED")));
    snapshot.insert(QStringLiteral("launcherEnabled"), launcher.isEnabled());

    QVariantList installed;
    static const QStringList approved = {
        QStringLiteral("Browser"), QStringLiteral("Mail"),
        QStringLiteral("Files"), QStringLiteral("Calendar"),
        QStringLiteral("Photos"), QStringLiteral("Music"),
        QStringLiteral("Terminal"), QStringLiteral("Settings")
    };
    for (const QString &name : approved) {
        // This list is "launchable in this session", not "present on the
        // machine": `canLaunch()` is false when launching is off or when the
        // build cannot see the desktop database. It is an internal snapshot
        // field, so the user-facing sentences never read it - each refusal is
        // derived from the launcher's own Refusal instead (see
        // activationRefusal), because a sentence that says "not installed" for
        // a disabled launcher is exactly the Mail-class lie.
        if (launcher.canLaunch(name))
            installed.append(name);
    }
    snapshot.insert(QStringLiteral("installed"), installed);
    // `owners` is the one observed field. It is filled only from a window the
    // observer actually read; otherwise it stays empty rather than inventing
    // telemetry. It never feeds an activation decision.
    snapshot.insert(QStringLiteral("owners"),
                    observed ? observed->owners() : QVariantList());
    snapshot.insert(QStringLiteral("grants"), QVariantList());
    return snapshot;
}

// ---------------------------------------------------------------------------
// Window observer: the EWMH client list
// ---------------------------------------------------------------------------
//
// The dock must answer two questions it cannot invent: is this app running,
// and which live window belongs to it? The shell creates exactly one
// QQuickWindow; every dock app is started by SystemAppLauncher through GIO,
// so each app window belongs to another process. The window manager already
// knows them: `_NET_CLIENT_LIST` on the root window, with `_NET_WM_PID` and
// `WM_CLASS` on each client. This reader publishes only what those properties
// say, and publishes nothing when they are missing.
//
// Why this is not a new dependency and not a helper process:
//   * the xcb connection is Qt's own, obtained through the public
//     QNativeInterface::QX11Application; no second X connection is opened;
//   * Qt has no public API to enumerate foreign windows or read arbitrary
//     properties (QWindow::fromWinId needs an id we do not have yet, and
//     QGuiApplication::allWindows() contains only this process's windows), so
//     the three protocol requests are resolved from libxcb, which the qxcb
//     platform plugin has already mapped into this process. No link flag, no
//     CMake change, no package, no external window-control tool, no shell, no child
//     process;
//   * nothing is read unless the platform is xcb. Wayland is refused with the
//     sentence below and never silently no-ops. On a Wayland session that runs
//     this shell through XWayland the platform is xcb and only XWayland
//     clients appear in the list: native Wayland windows are simply not
//     observable, so those apps are never reported running. Partial truth,
//     never a false one.
//
// Cost, stated so it can be bounded: one `_NET_CLIENT_LIST` read per refresh;
// per-window pid/class reads only for windows whose entry is new or still
// incomplete, pipelined as 2N cookies before the first reply. The window list
// is capped at 64. Refresh is every 2000 ms with a coarse timer. It is
// explicitly NOT per-frame: at 60 Hz a 20-window desktop would issue about
// 2,400 X requests and 20 replies per frame for a list that changes on human
// timescales, turning an idle dock into a load generator for no gain.
//
// Attribution, in order, because a wrong raise is worse than no raise:
//   1. PID is primary: /proc/<pid>/exe basename in exactly one approved app.
//   2. WM_CLASS is the fallback, but only for a window that has a pid. An
//      owner row is a pid, so a window with no _NET_WM_PID cannot make its
//      app "running" and is dropped rather than given a borrowed pid. Class
//      decides when the pid's executable is unrecognized (wrapper, sandbox)
//      or when class is the only recognized evidence.
//   3. Both resolve and disagree: the window is unattributed. Neither wins,
//      and it earns no reference -- but its pid still proves the
//      executable's app is running, so FOCUS refuses instead of
//      launching a second instance.
//   4. A token claimed by two approved apps (evolution: Mail and Calendar) is
//      ambiguous and never attributed.

struct ObservedWindow {
    int windowId = 0;
    int pid = 0;
    QString executable;  // /proc/<pid>/exe target, empty when unreadable
    QString wmClass;     // normalized WM_CLASS class half, empty when absent
};

struct AppToken {
    const char *token;
    const char *app;
};

// Mirrors canopy_features/windows/x11_client_list.py APP_EXECUTABLES. Only the
// families SystemAppLauncher.cpp already resolves for the approved dock names
// are listed: an app outside that set can never become a focus target.
static const AppToken kExecutableTokens[] = {
    {"firefox", "Browser"}, {"firefox-esr", "Browser"},
    {"firefox-bin", "Browser"}, {"firefox_firefox", "Browser"},
    {"chromium", "Browser"}, {"chromium-browser", "Browser"},
    {"chromium_chromium", "Browser"}, {"google-chrome", "Browser"},
    {"google-chrome-stable", "Browser"}, {"epiphany", "Browser"},
    {"epiphany-browser", "Browser"},
    {"thunderbird", "Mail"}, {"thunderbird-bin", "Mail"},
    {"thunderbird_thunderbird", "Mail"}, {"evolution", "Mail"},
    {"nemo", "Files"}, {"nautilus", "Files"}, {"thunar", "Files"},
    // The capability backends start a program when no desktop entry resolves,
    // so those windows have no desktop id to derive a token from. Every program
    // FileManagerBackend.cpp / TerminalBackend.cpp may start must be readable
    // here or the tile cannot see the window it just opened: it shows nothing
    // running, refuses to raise, and a second click starts a second copy.
    // `dolphin` is the first Files candidate and the Plasma 6 default.
    {"dolphin", "Files"}, {"caja", "Files"},
    {"pcmanfm-qt", "Files"}, {"pcmanfm", "Files"}, {"spacefm", "Files"},
    {"gnome-calendar", "Calendar"}, {"evolution", "Calendar"},
    {"pix", "Photos"}, {"loupe", "Photos"}, {"gthumb", "Photos"},
    {"gwenview", "Photos"},
    {"rhythmbox", "Music"}, {"rhythmbox3", "Music"}, {"lollypop", "Music"},
    {"elisa", "Music"},
    {"gnome-terminal", "Terminal"}, {"mate-terminal", "Terminal"},
    {"xfce4-terminal", "Terminal"}, {"konsole", "Terminal"},
    // Capability-backend terminals (TerminalBackend.cpp). `konsole` and
    // `gnome-terminal` are already above; the rest can only be recognised by
    // these tokens, because a capability launch carries no desktop id.
    {"kgx", "Terminal"}, {"lxterminal", "Terminal"}, {"tilix", "Terminal"},
    {"kitty", "Terminal"}, {"alacritty", "Terminal"},
    {"terminology", "Terminal"}, {"xterm", "Terminal"},
    {"cinnamon-settings", "Settings"},
    {"gnome-control-center", "Settings"},
    {"xfce4-settings-manager", "Settings"},
};

// Mirrors APP_CLASSES in the same module.
static const AppToken kClassTokens[] = {
    {"firefox", "Browser"}, {"navigator", "Browser"},
    {"org.mozilla.firefox", "Browser"}, {"firefox_firefox", "Browser"},
    {"chromium", "Browser"}, {"chromium_chromium", "Browser"},
    {"google-chrome", "Browser"},
    {"epiphany", "Browser"}, {"epiphany-browser", "Browser"},
    {"org.gnome.epiphany", "Browser"},
    {"thunderbird", "Mail"}, {"thunderbird_thunderbird", "Mail"},
    {"org.mozilla.thunderbird", "Mail"},
    {"evolution", "Mail"}, {"org.gnome.evolution", "Mail"},
    {"nemo", "Files"}, {"nautilus", "Files"}, {"thunar", "Files"},
    {"org.gnome.nautilus", "Files"},
    // Capability-backend programs, same rule as kExecutableTokens: the class
    // half of WM_CLASS is the program name for these (Dolphin, Caja,
    // PCManFM-Qt, SpaceFM, and the xterm-family terminal names below).
    {"dolphin", "Files"}, {"caja", "Files"},
    {"pcmanfm-qt", "Files"}, {"pcmanfm", "Files"}, {"spacefm", "Files"},
    {"gnome-calendar", "Calendar"}, {"org.gnome.calendar", "Calendar"},
    {"evolution", "Calendar"}, {"org.gnome.evolution", "Calendar"},
    {"pix", "Photos"}, {"loupe", "Photos"}, {"gthumb", "Photos"},
    {"org.gnome.loupe", "Photos"},
    {"org.kde.gwenview", "Photos"}, {"gwenview", "Photos"},
    {"rhythmbox", "Music"}, {"rhythmbox3", "Music"},
    {"org.gnome.rhythmbox3", "Music"}, {"lollypop", "Music"},
    {"org.gnome.lollypop", "Music"},
    {"org.kde.elisa", "Music"}, {"elisa", "Music"},
    {"gnome-terminal", "Terminal"}, {"org.gnome.terminal", "Terminal"},
    {"mate-terminal", "Terminal"}, {"xfce4-terminal", "Terminal"},
    {"konsole", "Terminal"}, {"org.kde.konsole", "Terminal"},
    {"kgx", "Terminal"}, {"lxterminal", "Terminal"}, {"tilix", "Terminal"},
    {"kitty", "Terminal"}, {"alacritty", "Terminal"},
    {"terminology", "Terminal"}, {"xterm", "Terminal"},
    {"cinnamon-settings", "Settings"},
    {"gnome-control-center", "Settings"},
    {"xfce4-settings-manager", "Settings"}, {"org.gnome.settings", "Settings"},
};

static constexpr int kObservedMaxWindows = 64;
static constexpr int kObservedMaxOwners = 64;
static constexpr int kObservedMaxPidsPerApp = 8;
static constexpr int kObservedMaxPid = 2147483647;
static constexpr int kObservedMaxSerial = 2147483647;
static constexpr int kWindowObserverIntervalMs = 2000;
static constexpr quint32 kX11AtomCardinal = 6;
static constexpr quint32 kX11AtomString = 31;
static constexpr quint32 kX11AtomWindow = 33;

// The one refusal sentence, kept in one place so the Wayland path, the log and
// the self-test cannot drift apart.
static QString windowObserverRefusalReason()
{
    return QStringLiteral("activation unsupported on this platform");
}

static QString appForToken(const QString &token, const AppToken *table, int count)
{
    QString match;
    for (int index = 0; index < count; ++index) {
        if (token != QLatin1String(table[index].token))
            continue;
        const QString app = QString::fromLatin1(table[index].app);
        if (match.isEmpty()) {
            match = app;
        } else if (match != app) {
            return QString();  // two approved apps claim the token: ambiguous
        }
    }
    if (match.isEmpty()) {
        // A capability-resolved entry (SystemAppLauncher::capabilityCandidates)
        // has no row in these compiled tables -- its id was named by this
        // image, not by the allowlist. Ask the launcher's bounded map so the
        // window it opens can still be raised and focused instead of becoming
        // a window the dock cannot see.
        match = SystemAppLauncher::capabilityAppForToken(token);
    }
    return match;
}

static QString appForExecutable(const QString &path)
{
    QString base = path.trimmed();
    if (base.endsWith(QStringLiteral(" (deleted)")))
        base.chop(int(qstrlen(" (deleted)")));
    base = base.section(QLatin1Char('/'), -1).toLower().trimmed();
    if (base.isEmpty())
        return QString();
    return appForToken(base, kExecutableTokens,
                       int(sizeof(kExecutableTokens) / sizeof(AppToken)));
}

static QString appForWindowClass(const QString &raw)
{
    // WM_CLASS is instance\0class\0. The class half is the stable identity;
    // fall back to instance only when class is empty.
    QString classPart = raw;
    const QStringList parts = raw.split(QChar::Null);
    if (parts.size() > 1 && !parts.at(1).isEmpty())
        classPart = parts.at(1);
    else if (!parts.isEmpty())
        classPart = parts.at(0);
    classPart = classPart.toLower().trimmed();
    if (classPart.size() > 128)
        classPart.truncate(128);
    if (classPart.isEmpty())
        return QString();
    return appForToken(classPart, kClassTokens,
                       int(sizeof(kClassTokens) / sizeof(AppToken)));
}

struct WindowAttribution {
    QString appId;
    QString via;       // "pid" or "class"
    bool conflict = false;
};

static WindowAttribution attributeObservedWindow(const ObservedWindow &window)
{
    const QString pidApp = appForExecutable(window.executable);
    const QString classApp = appForWindowClass(window.wmClass);
    if (!pidApp.isEmpty() && !classApp.isEmpty()) {
        if (pidApp != classApp)
            return WindowAttribution{QString(), QString(), true};
        return WindowAttribution{pidApp, QStringLiteral("pid"), false};
    }
    if (!pidApp.isEmpty())
        return WindowAttribution{pidApp, QStringLiteral("pid"), false};
    if (!classApp.isEmpty())
        return WindowAttribution{classApp, QStringLiteral("class"), false};
    return WindowAttribution{};
}

struct WindowObservation {
    QVariantList owners;
    QVariantList windowRefs;
    QVariantList grants;
    QHash<int, int> serials;
    int nextSerial = 1;
    int observed = 0;
    int attributed = 0;
    int missingPid = 0;
    int conflicts = 0;
    int unknown = 0;
    int duplicates = 0;
    int overLimit = 0;
};

// Fold one read into the exact three lists WindowActivationState accepts.
// Pure: no I/O, no clock, no state outside the returned value; the serial map
// is threaded explicitly so a caller can carry it between reads.
static WindowObservation foldObservedWindows(QVector<ObservedWindow> windows,
                                             QHash<int, int> serials,
                                             int nextSerial)
{
    WindowObservation result;
    result.nextSerial = nextSerial;
    result.observed = windows.size();

    std::sort(windows.begin(), windows.end(),
              [](const ObservedWindow &left, const ObservedWindow &right) {
                  return left.windowId < right.windowId;
              });

    QVector<ObservedWindow> unique;
    QSet<int> seenIds;
    for (const ObservedWindow &window : windows) {
        if (window.windowId < 1 || window.windowId > kObservedMaxPid) {
            ++result.overLimit;  // not addressable by the 32-bit signed state
            continue;
        }
        if (seenIds.contains(window.windowId)) {
            ++result.duplicates;
            continue;
        }
        if (unique.size() >= kObservedMaxWindows) {
            ++result.overLimit;
            continue;
        }
        seenIds.insert(window.windowId);
        unique.append(window);
    }

    struct Candidate {
        ObservedWindow window;
        QString appId;
    };
    QVector<Candidate> candidates;
    QHash<int, QSet<QString>> pidApps;
    // Liveness without a reference: a conflicted window still has a pid
    // whose executable names a running app. Declared before the fold
    // because that branch writes to it.
    QHash<int, QString> liveOnly;
    QHash<int, QString> ownerApp;
    for (const ObservedWindow &window : unique) {
        if (window.pid < 1) {
            ++result.missingPid;  // an owner is a pid; class alone cannot be one
            continue;
        }
        const WindowAttribution attribution = attributeObservedWindow(window);
        if (attribution.conflict) {
            ++result.conflicts;
            // The window is never attributed: no ref, no serial, nothing
            // the shell may raise. The pid still proves the executable's
            // app is running, so FOCUS refuses (no_window) instead of
            // launching a second instance. Merged after the fold so a
            // window this pid does own decides the app.
            liveOnly.insert(window.pid, appForExecutable(window.executable));
            continue;
        }
        if (attribution.appId.isEmpty()) {
            ++result.unknown;
            continue;
        }
        candidates.append(Candidate{window, attribution.appId});
        pidApps[window.pid].insert(attribution.appId);
    }

    // A pid that produced two different app verdicts is contradictory
    // evidence. Drop every window of that pid rather than pick one.
    QSet<int> contradicted;
    for (auto it = pidApps.constBegin(); it != pidApps.constEnd(); ++it) {
        if (it.value().size() > 1)
            contradicted.insert(it.key());
    }

    QHash<QString, QSet<int>> appPids;
    QHash<int, int> refPid;
    QVector<QPair<int, QString>> ownerRows;
    QVector<QVariantMap> refMaps;
    for (const Candidate &candidate : candidates) {
        const int pid = candidate.window.pid;
        if (contradicted.contains(pid)) {
            ++result.conflicts;
            continue;
        }
        QSet<int> &pids = appPids[candidate.appId];
        if (!pids.contains(pid) && pids.size() >= kObservedMaxPidsPerApp) {
            ++result.overLimit;
            continue;
        }
        int serial = serials.value(candidate.window.windowId, 0);
        if (serial < 1) {
            if (nextSerial >= kObservedMaxSerial) {
                ++result.overLimit;
                continue;
            }
            serial = nextSerial;
            ++nextSerial;
        }
        pids.insert(pid);
        refPid.insert(candidate.window.windowId, pid);
        if (!ownerApp.contains(pid))
            ownerApp.insert(pid, candidate.appId);
        QVariantMap ref;
        ref.insert(QStringLiteral("window_id"), candidate.window.windowId);
        ref.insert(QStringLiteral("serial"), serial);
        ref.insert(QStringLiteral("owner"), candidate.appId);
        refMaps.append(ref);
    }

    // A conflicted pid adds liveness, never a window. It obeys the same
    // bounds as a referenced pid: the compiled parser refuses a snapshot
    // with a ninth pid for one app or more than kObservedMaxOwners rows.
    for (auto it = liveOnly.constBegin(); it != liveOnly.constEnd(); ++it) {
        if (ownerApp.contains(it.key()))
            continue;
        QSet<int> &livePids = appPids[it.value()];
        if (ownerApp.size() >= kObservedMaxOwners
                || (!livePids.contains(it.key())
                    && livePids.size() >= kObservedMaxPidsPerApp)) {
            ++result.overLimit;
            continue;
        }
        livePids.insert(it.key());
        ownerApp.insert(it.key(), it.value());
    }

    ownerRows.reserve(ownerApp.size());
    for (auto it = ownerApp.constBegin(); it != ownerApp.constEnd(); ++it)
        ownerRows.append(qMakePair(it.key(), it.value()));
    std::sort(ownerRows.begin(), ownerRows.end(),
              [](const QPair<int, QString> &left, const QPair<int, QString> &right) {
                  if (left.second != right.second)
                      return left.second < right.second;
                  return left.first < right.first;
              });
    if (ownerRows.size() > kObservedMaxOwners) {
        ownerRows.resize(kObservedMaxOwners);
        ++result.overLimit;
    }
    QSet<int> keptPids;
    for (const QPair<int, QString> &row : ownerRows) {
        keptPids.insert(row.first);
        QVariantMap owner;
        owner.insert(QStringLiteral("pid"), row.first);
        owner.insert(QStringLiteral("app_id"), row.second);
        result.owners.append(owner);
    }

    QSet<QString> apps;
    for (const QPair<int, QString> &row : ownerRows)
        apps.insert(row.second);
    QStringList sortedApps;
    for (const QString &app : apps)
        sortedApps.append(app);
    sortedApps.sort();
    for (const QString &app : sortedApps) {
        QVariantList grant;
        grant.append(QStringLiteral("Canopy"));
        grant.append(app);
        // Wrapped explicitly: QList<QVariant>::append also has an overload that
        // takes a QList<QVariant>, and a bare `append(grant)` picks it and
        // FLATTENS the pair into two elements. A flat grants list is refused by
        // WindowActivationState::parseGrants, so every observed snapshot would
        // be rejected and FOCUS could never be reached.
        result.grants.append(QVariant(grant));
    }

    for (const QVariantMap &ref : refMaps) {
        const int windowId = ref.value(QStringLiteral("window_id")).toInt();
        if (!keptPids.contains(refPid.value(windowId)))
            continue;  // owner cap dropped this pid; never publish a bare ref
        result.windowRefs.append(ref);
    }
    // Serializable order for deterministic snapshots and comparisons.
    std::sort(result.windowRefs.begin(), result.windowRefs.end(),
              [](const QVariant &left, const QVariant &right) {
                  return left.toMap().value(QStringLiteral("window_id")).toInt()
                          < right.toMap().value(QStringLiteral("window_id")).toInt();
              });
    result.attributed = result.windowRefs.size();
    // Only the published windows keep a serial. A window dropped by the owner
    // cap must not come back later under its old generation.
    QHash<int, int> publishedSerials;
    for (const QVariant &ref : result.windowRefs) {
        const QVariantMap map = ref.toMap();
        publishedSerials.insert(map.value(QStringLiteral("window_id")).toInt(),
                                map.value(QStringLiteral("serial")).toInt());
    }
    result.serials = publishedSerials;
    for (auto it = result.serials.constBegin(); it != result.serials.constEnd(); ++it)
        nextSerial = qMax(nextSerial, it.value() + 1);
    result.nextSerial = nextSerial;
    return result;
}

// Replace the observer's three lists in the otherwise unchanged host snapshot.
static QVariantMap observedActivationSnapshot(SystemAppLauncher &launcher,
                                              const QString &backend,
                                              int sequence,
                                              const WindowObservation &observation)
{
    QVariantMap snapshot = hostActivationSnapshot(launcher, backend, sequence);
    snapshot.insert(QStringLiteral("owners"), observation.owners);
    snapshot.insert(QStringLiteral("grants"), observation.grants);
    snapshot.insert(QStringLiteral("windowRefs"), observation.windowRefs);
    return snapshot;
}

#if defined(Q_OS_LINUX)
namespace canopy_x11 {

// Opaque protocol types. The connection comes from Qt; these pointers are only
// ever passed back to libxcb, never dereferenced here.
struct Connection;
struct Cookie {
    quint32 sequence;
};
struct InternAtomReply {
    quint8 responseType;
    quint8 pad0;
    quint16 sequence;
    quint32 length;
    quint32 atom;
};
struct GetPropertyReply {
    quint8 responseType;
    quint8 format;
    quint16 sequence;
    quint32 length;
    quint32 type;
    quint32 bytesAfter;
    quint32 valueLength;
    quint8 pad[12];
};
struct QueryTreeReply {
    quint8 responseType;
    quint8 pad0;
    quint16 sequence;
    quint32 length;
    quint32 root;
    quint32 parent;
    quint16 childrenLength;
    quint8 pad1[14];
};

using InternAtomFn = Cookie (*)(Connection *, quint8, quint16, const char *);
using InternAtomReplyFn = InternAtomReply *(*)(Connection *, Cookie, void *);
using GetPropertyFn = Cookie (*)(Connection *, quint8, quint32, quint32,
                                 quint32, quint32, quint32);
using GetPropertyReplyFn = GetPropertyReply *(*)(Connection *, Cookie, void *);
using QueryTreeFn = Cookie (*)(Connection *, quint32);
using QueryTreeReplyFn = QueryTreeReply *(*)(Connection *, Cookie, void *);
using FlushFn = int (*)(Connection *);
// xcb_void_cookie_t is one sequence number, so it has the Cookie layout above.
using SendEventFn = Cookie (*)(Connection *, quint8, quint32, quint32,
                               const char *);

// xcb_client_message_event_t, mirrored exactly: a 32-byte event whose 20-byte
// payload starts at offset 12. Built in place and handed to libxcb as bytes;
// no field of it is ever read back.
struct ClientMessageEvent {
    quint8 responseType;
    quint8 format;
    quint16 sequence;
    quint32 window;
    quint32 type;
    quint32 data32[5];
};
inline constexpr quint8 kClientMessage = 33;
inline constexpr quint32 kSubstructureRedirectMask = 1u << 20;
inline constexpr quint32 kSubstructureNotifyMask = 1u << 19;

// xcb_get_property_value[_length] are static inline in the xcb headers, so
// they are not exported symbols. The reply layout above makes both exact:
// the value starts immediately after the 32-byte reply header.
inline int propertyLength(const GetPropertyReply *reply)
{
    return reply->format ? int(reply->valueLength) * (reply->format / 8) : 0;
}
inline const char *propertyValue(const GetPropertyReply *reply)
{
    return reinterpret_cast<const char *>(reply + 1);
}

}  // namespace canopy_x11

// Hand the target window an EWMH activation request with source indication 2,
// on the connection Qt's own xcb plugin already owns. Returns false only when
// nothing could be sent (no xcb connection, libxcb unresolved, no root
// window); true means the request was written to the socket. That is the same
// evidence level the caller already reports: requested, never observed.
static bool canopyActivateWindowPaged(quint32 windowId)
{
    if (windowId == 0)
        return false;
    QGuiApplication *gui = qobject_cast<QGuiApplication *>(
        QCoreApplication::instance());
    auto *native = gui
            ? gui->nativeInterface<QNativeInterface::QX11Application>()
            : nullptr;
    if (!native || !native->connection())
        return false;
    auto *connection = reinterpret_cast<canopy_x11::Connection *>(
        native->connection());

    QLibrary library(QStringLiteral("xcb"));
    if (!library.load())
        return false;
    auto internAtom = reinterpret_cast<canopy_x11::InternAtomFn>(
        library.resolve("xcb_intern_atom"));
    auto internAtomReply = reinterpret_cast<canopy_x11::InternAtomReplyFn>(
        library.resolve("xcb_intern_atom_reply"));
    auto queryTree = reinterpret_cast<canopy_x11::QueryTreeFn>(
        library.resolve("xcb_query_tree"));
    auto queryTreeReply = reinterpret_cast<canopy_x11::QueryTreeReplyFn>(
        library.resolve("xcb_query_tree_reply"));
    auto sendEvent = reinterpret_cast<canopy_x11::SendEventFn>(
        library.resolve("xcb_send_event"));
    auto flush = reinterpret_cast<canopy_x11::FlushFn>(
        library.resolve("xcb_flush"));
    if (!internAtom || !internAtomReply || !queryTree || !queryTreeReply
            || !sendEvent || !flush)
        return false;

    // _NET_ACTIVE_WINDOW is the WM's atom; intern it as a client would when it
    // is absent rather than guessing an id.
    const char *name = "_NET_ACTIVE_WINDOW";
    const canopy_x11::Cookie atomCookie = internAtom(
        connection, 0, quint16(qstrlen(name)), name);
    auto *atomReply = internAtomReply(connection, atomCookie, nullptr);
    if (!atomReply)
        return false;
    const quint32 atom = atomReply->atom;
    std::free(atomReply);
    if (atom == 0)
        return false;

    // The root window, from the target's own tree: the depth of the tree is
    // not walked, because query_tree returns the root for any window.
    const canopy_x11::Cookie treeCookie = queryTree(connection, windowId);
    auto *treeReply = queryTreeReply(connection, treeCookie, nullptr);
    if (!treeReply)
        return false;
    const quint32 root = treeReply->root;
    std::free(treeReply);
    if (root == 0)
        return false;

    canopy_x11::ClientMessageEvent event{};
    event.responseType = canopy_x11::kClientMessage;
    event.format = 32;
    event.window = windowId;
    event.type = atom;
    // data32[0] = 2: pager. data32[1] = 0: CurrentTime, because this process
    // has no event timestamp for another client's window. data32[2] = 0: no
    // requestor window. KWin obeys a pager-sourced request unconditionally.
    event.data32[0] = 2;
    event.data32[1] = 0;
    event.data32[2] = 0;
    sendEvent(connection, 0, root,
              canopy_x11::kSubstructureRedirectMask
                  | canopy_x11::kSubstructureNotifyMask,
              reinterpret_cast<const char *>(&event));
    flush(connection);
    return true;
}

class X11ClientListReader final {
public:
    bool attach(QWindow *shellWindow);
    bool read(QVector<ObservedWindow> &out);
    QString reason() const { return m_reason; }

private:
    bool loadSymbols();
    bool internAtoms();
    bool resolveRoot(QWindow *shellWindow);
    quint32 intern(const char *name, bool onlyIfExists);
    void remember(const QVector<int> &ids);

    QLibrary m_library;
    canopy_x11::Connection *m_connection = nullptr;
    canopy_x11::InternAtomFn m_internAtom = nullptr;
    canopy_x11::InternAtomReplyFn m_internAtomReply = nullptr;
    canopy_x11::GetPropertyFn m_getProperty = nullptr;
    canopy_x11::GetPropertyReplyFn m_getPropertyReply = nullptr;
    canopy_x11::QueryTreeFn m_queryTree = nullptr;
    canopy_x11::QueryTreeReplyFn m_queryTreeReply = nullptr;
    canopy_x11::FlushFn m_flush = nullptr;
    quint32 m_root = 0;
    quint32 m_clientListAtom = 0;
    quint32 m_pidAtom = 0;
    quint32 m_classAtom = 0;
    QVector<int> m_lastIds;
    QHash<int, ObservedWindow> m_cache;
    QString m_reason;
};

bool X11ClientListReader::loadSymbols()
{
    m_library.setFileName(QStringLiteral("xcb"));
    if (!m_library.load()) {
        // The qxcb plugin already loaded libxcb; if it cannot be resolved this
        // is not an X11 shell at all, so refusing is the honest result.
        m_reason = QStringLiteral("libxcb unavailable");
        return false;
    }
    m_internAtom = reinterpret_cast<canopy_x11::InternAtomFn>(
                m_library.resolve("xcb_intern_atom"));
    m_internAtomReply = reinterpret_cast<canopy_x11::InternAtomReplyFn>(
                m_library.resolve("xcb_intern_atom_reply"));
    m_getProperty = reinterpret_cast<canopy_x11::GetPropertyFn>(
                m_library.resolve("xcb_get_property"));
    m_getPropertyReply = reinterpret_cast<canopy_x11::GetPropertyReplyFn>(
                m_library.resolve("xcb_get_property_reply"));
    m_queryTree = reinterpret_cast<canopy_x11::QueryTreeFn>(
                m_library.resolve("xcb_query_tree"));
    m_queryTreeReply = reinterpret_cast<canopy_x11::QueryTreeReplyFn>(
                m_library.resolve("xcb_query_tree_reply"));
    m_flush = reinterpret_cast<canopy_x11::FlushFn>(
                m_library.resolve("xcb_flush"));
    if (!m_internAtom || !m_internAtomReply || !m_getProperty
            || !m_getPropertyReply || !m_queryTree || !m_queryTreeReply
            || !m_flush) {
        m_reason = QStringLiteral("libxcb symbols unavailable");
        return false;
    }
    return true;
}

quint32 X11ClientListReader::intern(const char *name, bool onlyIfExists)
{
    const canopy_x11::Cookie cookie = m_internAtom(
        m_connection, onlyIfExists ? 1 : 0,
        quint16(qstrlen(name)), name);
    auto *reply = m_internAtomReply(m_connection, cookie, nullptr);
    if (!reply)
        return 0;
    const quint32 atom = reply->atom;
    std::free(reply);
    return atom;
}

bool X11ClientListReader::internAtoms()
{
    // The client list is never invented: if the WM has not interned
    // _NET_CLIENT_LIST, this session has no EWMH list and the observer stops.
    m_clientListAtom = intern("_NET_CLIENT_LIST", true);
    // _NET_WM_PID and WM_CLASS are client-set properties. Their atoms may not
    // exist yet in a fresh session, so they are interned (the standard, benign
    // client action) rather than assumed to be present.
    m_pidAtom = intern("_NET_WM_PID", false);
    m_classAtom = intern("WM_CLASS", false);
    if (m_clientListAtom == 0) {
        m_reason = QStringLiteral("_NET_CLIENT_LIST absent");
        return false;
    }
    if (m_pidAtom == 0) {
        m_reason = QStringLiteral("_NET_WM_PID absent");
        return false;
    }
    if (m_classAtom == 0) {
        m_reason = QStringLiteral("WM_CLASS absent");
        return false;
    }
    return true;
}

bool X11ClientListReader::resolveRoot(QWindow *shellWindow)
{
    if (!shellWindow || shellWindow->winId() == 0) {
        m_reason = QStringLiteral("no shell window");
        return false;
    }
    const canopy_x11::Cookie cookie = m_queryTree(
        m_connection, quint32(shellWindow->winId()));
    auto *reply = m_queryTreeReply(m_connection, cookie, nullptr);
    if (!reply) {
        m_reason = QStringLiteral("root window query failed");
        return false;
    }
    m_root = reply->root;
    std::free(reply);
    if (m_root == 0) {
        m_reason = QStringLiteral("root window absent");
        return false;
    }
    return true;
}

bool X11ClientListReader::attach(QWindow *shellWindow)
{
    QGuiApplication *gui = qobject_cast<QGuiApplication *>(
        QCoreApplication::instance());
    auto *native = gui
            ? gui->nativeInterface<QNativeInterface::QX11Application>()
            : nullptr;
    // connection() is the xcb_connection_t; display() is the Xlib Display*.
    // Passing the latter to xcb would hand libxcb a foreign object and block
    // forever on the first reply, so the two are never interchanged here.
    if (!native || !native->connection()) {
        m_reason = QStringLiteral("no xcb connection");
        return false;
    }
    m_connection = reinterpret_cast<canopy_x11::Connection *>(
        native->connection());
    qInfo() << "CANOPY_WINDOW_OBSERVER_STAGE: connection";
    if (!loadSymbols())
        return false;
    qInfo() << "CANOPY_WINDOW_OBSERVER_STAGE: symbols" << m_library.fileName();
    if (!internAtoms())
        return false;
    qInfo() << "CANOPY_WINDOW_OBSERVER_STAGE: atoms" << m_clientListAtom
            << m_pidAtom << m_classAtom;
    if (!resolveRoot(shellWindow))
        return false;
    qInfo() << "CANOPY_WINDOW_OBSERVER_STAGE: root" << m_root;
    return true;
}

void X11ClientListReader::remember(const QVector<int> &ids)
{
    m_lastIds = ids;
    QHash<int, ObservedWindow> kept;
    for (int id : ids) {
        const auto it = m_cache.constFind(id);
        if (it != m_cache.constEnd())
            kept.insert(id, it.value());
    }
    m_cache = kept;
}

bool X11ClientListReader::read(QVector<ObservedWindow> &out)
{
    out.clear();
    m_reason.clear();
    if (!m_connection)
        return false;

    const canopy_x11::Cookie listCookie = m_getProperty(
        m_connection, 0, m_root, m_clientListAtom, kX11AtomWindow, 0,
        kObservedMaxWindows);
    auto *listReply = m_getPropertyReply(m_connection, listCookie, nullptr);
    if (!listReply) {
        m_reason = QStringLiteral("client list read failed");
        return false;
    }
    if (listReply->type == 0 || listReply->format != 32) {
        std::free(listReply);
        m_reason = QStringLiteral("_NET_CLIENT_LIST unavailable");
        return false;
    }
    const int count = canopy_x11::propertyLength(listReply) / 4;
    const bool truncated = listReply->bytesAfter > 0 || count > kObservedMaxWindows;
    QVector<int> ids;
    const char *listBytes = canopy_x11::propertyValue(listReply);
    for (int index = 0; index < count && ids.size() < kObservedMaxWindows;
         ++index) {
        quint32 id = 0;
        std::memcpy(&id, listBytes + index * 4, 4);
        if (id >= 1 && id <= quint32(kObservedMaxPid))
            ids.append(int(id));
    }
    std::free(listReply);

    const bool listChanged = ids != m_lastIds;
    QVector<int> need;
    for (int id : ids) {
        const auto it = m_cache.constFind(id);
        if (listChanged || it == m_cache.constEnd() || it->pid < 1
                || it->wmClass.isEmpty()) {
            need.append(id);
        }
    }

    if (!need.isEmpty()) {
        QVector<canopy_x11::Cookie> pidCookies;
        QVector<canopy_x11::Cookie> classCookies;
        pidCookies.reserve(need.size());
        classCookies.reserve(need.size());
        for (int id : need) {
            pidCookies.append(m_getProperty(m_connection, 0, quint32(id),
                                            m_pidAtom, kX11AtomCardinal, 0, 1));
            classCookies.append(m_getProperty(m_connection, 0, quint32(id),
                                              m_classAtom, kX11AtomString, 0, 32));
        }
        m_flush(m_connection);  // one flush: the 2N requests travel together

        for (int index = 0; index < need.size(); ++index) {
            ObservedWindow window;
            window.windowId = need.at(index);

            auto *pidReply = m_getPropertyReply(m_connection, pidCookies.at(index),
                                               nullptr);
            if (pidReply) {
                if (pidReply->format == 32
                        && canopy_x11::propertyLength(pidReply) >= 4) {
                    quint32 pid = 0;
                    std::memcpy(&pid, canopy_x11::propertyValue(pidReply), 4);
                    if (pid >= 1 && pid <= quint32(kObservedMaxPid))
                        window.pid = int(pid);
                }
                std::free(pidReply);
            }

            auto *classReply = m_getPropertyReply(m_connection,
                                                 classCookies.at(index), nullptr);
            if (classReply) {
                if (classReply->format == 8) {
                    const int length = canopy_x11::propertyLength(classReply);
                    if (length > 0) {
                        window.wmClass = QString::fromUtf8(
                            canopy_x11::propertyValue(classReply), length);
                    }
                }
                std::free(classReply);
            }
            if (window.wmClass.size() > 128)
                window.wmClass.truncate(128);
            if (window.pid > 0) {
                window.executable = QFileInfo(
                    QStringLiteral("/proc/%1/exe").arg(window.pid))
                        .symLinkTarget();
            }
            m_cache.insert(window.windowId, window);
        }
    }

    remember(ids);
    if (truncated)
        m_reason = QStringLiteral("_NET_CLIENT_LIST truncated at 64");
    out.reserve(ids.size());
    for (int id : ids) {
        const auto it = m_cache.constFind(id);
        if (it != m_cache.constEnd())
            out.append(it.value());
        else
            out.append(ObservedWindow{id, 0, QString(), QString()});
    }
    return true;
}
#endif  // Q_OS_LINUX

// Refreshes the trusted host snapshot from the client list. Exactly one timer,
// coarse, 2 s; no per-frame read and no read at all when the platform is not
// xcb. An unchanged observation is not re-applied, so an idle desktop produces
// no stateChanged signals and no dock repaints.
class WindowObservationFeed final : public QObject, public DockWindowSource {
    Q_OBJECT
public:
    WindowObservationFeed(WindowActivationState &state,
                          SystemAppLauncher &launcher, const QString &backend,
                          QObject *parent = nullptr)
        : QObject(parent), m_state(state), m_launcher(launcher),
          m_backend(backend)
    {
        m_timer.setInterval(kWindowObserverIntervalMs);
        m_timer.setTimerType(Qt::CoarseTimer);
        connect(&m_timer, &QTimer::timeout, this, &WindowObservationFeed::refresh);
    }

    void start(QWindow *shellWindow)
    {
        if (m_backend != QStringLiteral("x11")) {
            // Wayland has no client-addressable window list; activation needs
            // the xdg-activation/Activation portal, which this tree does not
            // have. Refuse in the user's words instead of no-opping.
            qInfo() << "CANOPY_WINDOW_OBSERVER_REFUSED:"
                    << windowObserverRefusalReason()
                    << m_backend;
            return;
        }
#if defined(Q_OS_LINUX)
        if (!m_reader.attach(shellWindow)) {
            qWarning() << "CANOPY_WINDOW_OBSERVER_UNAVAILABLE:"
                       << m_reader.reason();
            return;
        }
        m_sequence = 2;  // 1 is the startup snapshot published by the host
        refresh();
        m_timer.start();
        qInfo() << "CANOPY_WINDOW_OBSERVER_READY: _NET_CLIENT_LIST"
                << kWindowObserverIntervalMs << "ms";
#else
        Q_UNUSED(shellWindow);
        qWarning() << "CANOPY_WINDOW_OBSERVER_UNAVAILABLE:"
                   << QStringLiteral("no X11 client list on this build");
#endif
    }

private slots:
    // One tick: read what exists, then answer any launch the click bound left
    // open. Launch records ride this cadence, so a cold start costs no second
    // timer and no extra client-list read.
    void refresh()
    {
        readObservation();
        resolvePendingLaunches();
    }

private:
    void readObservation()
    {
#if defined(Q_OS_LINUX)
        QVector<ObservedWindow> windows;
        if (!m_reader.read(windows)) {
            // Hold the last observation: a window does not disappear because
            // one property read failed, and publishing "nothing is running"
            // would turn the next click into a second launch. Nothing is
            // re-applied, and the 2 s cadence bounds how long a closed id can
            // survive; the raiser's fromWinId fails harmlessly on a dead id.
            qWarning() << "CANOPY_WINDOW_OBSERVER_READ_FAILED:"
                       << m_reader.reason();
            return;
        }
        const WindowObservation observation =
                foldObservedWindows(windows, m_serials, m_nextSerial);
        if (m_applied && observation.owners == m_lastOwners
                && observation.windowRefs == m_lastRefs
                && observation.grants == m_lastGrants) {
            return;
        }
        if (m_sequence >= kObservedMaxSerial) {
            qWarning() << "CANOPY_WINDOW_OBSERVER_SEQUENCE_EXHAUSTED";
            return;
        }
        const QVariantMap snapshot = observedActivationSnapshot(
            m_launcher, m_backend, m_sequence, observation);
        if (!m_state.applySnapshot(snapshot)) {
            qWarning() << "CANOPY_WINDOW_OBSERVER_SNAPSHOT_REJECTED";
            return;
        }
        ++m_sequence;
        m_serials = observation.serials;
        m_nextSerial = observation.nextSerial;
        m_lastOwners = observation.owners;
        m_lastRefs = observation.windowRefs;
        m_lastGrants = observation.grants;
        m_applied = true;
        qInfo() << "CANOPY_WINDOW_OBSERVER_APPLIED"
                << "observed" << observation.observed
                << "attributed" << observation.attributed
                << "owners" << observation.owners.size()
                << "refs" << observation.windowRefs.size();
#else
        qWarning() << "CANOPY_WINDOW_OBSERVER_UNAVAILABLE:"
                   << QStringLiteral("no X11 client list on this build");
#endif
    }

    // The launches the click bound did not resolve. One record per accepted
    // launch, so every click still writes exactly one line even if two clicks
    // on the same tile arrive before its first window maps.
    struct PendingLaunch {
        QString tile;
        QSet<quint32> before;
        qint64 spentMs = 0;
        QElapsedTimer clock;
        std::function<void(quint32, qint64)> resolve;
    };

    void resolvePendingLaunches()
    {
        for (int index = m_launches.size() - 1; index >= 0; --index) {
            const PendingLaunch watch = m_launches.at(index);
            const qint64 latencyMs = watch.spentMs + watch.clock.elapsed();
            quint32 window = 0;
            for (const QVariant &value : m_lastRefs) {
                const QVariantMap ref = value.toMap();
                const int id = ref.value(QStringLiteral("window_id")).toInt();
                if (id > 0
                        && ref.value(QStringLiteral("owner")).toString()
                               == watch.tile
                        && !watch.before.contains(quint32(id))) {
                    window = quint32(id);
                }
            }
            if (launchWindowEnd(window, latencyMs) == LaunchWindowEnd::Watching)
                continue;
            // Remove before calling out: the callback logs and may show a
            // card, and neither may re-enter a record that is already ended.
            m_launches.removeAt(index);
            watch.resolve(window, latencyMs);
        }
    }

public:
    // DockWindowSource: the launch path's questions, plus the liveness query
    // the host asks once at startup to decide whether a source exists at all.
    // Every one is a read of the last applied observation and none mutates
    // state, so they are public rather than reached through a slot.
    bool isActive() const { return m_timer.isActive(); }

    QSet<quint32> windowIds() const override
    {
        QSet<quint32> ids;
        for (const QVariant &value : m_lastRefs) {
            const int id = value.toMap().value(
                QStringLiteral("window_id")).toInt();
            if (id > 0)
                ids.insert(quint32(id));
        }
        return ids;
    }

    quint32 windowForTile(const QString &appId) const override
    {
        quint32 found = 0;
        for (const QVariant &value : m_lastRefs) {
            const QVariantMap ref = value.toMap();
            const int id = ref.value(QStringLiteral("window_id")).toInt();
            if (id > 0 && ref.value(QStringLiteral("owner")).toString() == appId)
                found = quint32(id);
        }
        return found;
    }

    // The source can keep watching after the click bound: that is the only
    // question the launch path asks beyond the observation itself.
    bool watchLaunch(const QString &appId, const QSet<quint32> &before,
                     qint64 alreadyWaitedMs,
                     const std::function<void(quint32, qint64)> &resolved) override
    {
        // No timer means no further observation: the caller must write the
        // terminal line rather than wait for a tick that will never run.
        if (!m_timer.isActive())
            return false;
        PendingLaunch watch;
        watch.tile = appId;
        watch.before = before;
        watch.spentMs = alreadyWaitedMs;
        watch.resolve = resolved;
        watch.clock.start();
        m_launches.append(watch);
        return true;
    }

    quint32 awaitWindowForTile(const QString &appId,
                               const QSet<quint32> &before,
                               int budgetMs) override
    {
        QElapsedTimer timer;
        timer.start();
        for (;;) {
            refresh();
            quint32 found = 0;
            for (const QVariant &value : m_lastRefs) {
                const QVariantMap ref = value.toMap();
                const int id = ref.value(QStringLiteral("window_id")).toInt();
                if (id > 0
                        && ref.value(QStringLiteral("owner")).toString() == appId
                        && !before.contains(quint32(id))) {
                    found = quint32(id);
                }
            }
            if (found != 0)
                return found;
            if (timer.elapsed() >= budgetMs)
                return 0;
            QThread::msleep(50);
            QCoreApplication::processEvents(QEventLoop::AllEvents, 10);
        }
    }

private:
    WindowActivationState &m_state;
    SystemAppLauncher &m_launcher;
    QString m_backend;
    QTimer m_timer;
#if defined(Q_OS_LINUX)
    X11ClientListReader m_reader;
#endif
    QHash<int, int> m_serials;
    int m_nextSerial = 1;
    int m_sequence = 1;
    bool m_applied = false;
    QVariantList m_lastOwners;
    QVariantList m_lastRefs;
    QVariantList m_lastGrants;
    QVector<PendingLaunch> m_launches;
};

// The launch-observation self-test: the two functions the shell uses, driven
// with a synthetic clock and a synthetic window at the latencies the guest
// round produced. It is the real decision code, not a copy of it, and it needs
// no X server, no timer and no window.
//
// Three outcomes a reader must be able to tell apart: `found` inside the click
// bound, `late` after it (with the observed latency), and `not_found` only when
// the derived bound elapsed with nothing attributed. The deadline rows are the
// boundary control: nothing one millisecond before the bound is still watching,
// nothing at the bound is `not_found`, and a window seen at the bound is
// `late`, never absent.
static int launchWindowSelfTest()
{
    struct Case {
        const char *name;
        quint32 window;
        qint64 latencyMs;
        LaunchWindowEnd expectEnd;
        const char *expectDetail;
    };
    static const Case cases[] = {
        {"warm window inside the click bound", 7, 1500,
         LaunchWindowEnd::Found,
         "launch_window=found window=7 raise=accepted latency_ms=1500"},
        {"last millisecond of the click bound", 5, 2000,
         LaunchWindowEnd::Found,
         "launch_window=found window=5 raise=accepted latency_ms=2000"},
        {"first millisecond after the click bound", 5, 2001,
         LaunchWindowEnd::Late,
         "launch_window=late window=5 raise=accepted latency_ms=2001"},
        {"cold window after the click bound", 7, 12000,
         LaunchWindowEnd::Late,
         "launch_window=late window=7 raise=accepted latency_ms=12000"},
        {"slowest measured cold start, observed", 9, 57900,
         LaunchWindowEnd::Late,
         "launch_window=late window=9 raise=accepted latency_ms=57900"},
        {"nothing one millisecond before the bound", 0, 59999,
         LaunchWindowEnd::Watching, ""},
        {"nothing at the resolve bound", 0, 60000,
         LaunchWindowEnd::NotFound,
         "launch_window=not_found waited_ms=60000"},
        {"a window seen at the deadline is not absent", 11, 60000,
         LaunchWindowEnd::Late,
         "launch_window=late window=11 raise=accepted latency_ms=60000"},
        {"a window seen on a late tick is still reported", 13, 61234,
         LaunchWindowEnd::Late,
         "launch_window=late window=13 raise=accepted latency_ms=61234"},
    };
    for (const Case &one : cases) {
        const LaunchWindowEnd end = launchWindowEnd(one.window, one.latencyMs);
        const QString detail = launchWindowDetail(end, one.window, true,
                                                  one.latencyMs);
        if (end != one.expectEnd
                || detail != QString::fromLatin1(one.expectDetail)) {
            qCritical().noquote()
                << "LAUNCH_WINDOW_FIXTURE_FAIL:" << one.name
                << "end=" << int(end) << "detail=" << detail;
            return 1;
        }
        qInfo().noquote() << "LAUNCH_WINDOW_FIXTURE_ROW" << one.name
                          << "detail=" << detail;
    }
    // The three outcomes are three different strings, not one word in three
    // spellings.
    const QString found = launchWindowDetail(
        launchWindowEnd(7, 1500), 7, true, 1500);
    const QString late = launchWindowDetail(
        launchWindowEnd(7, 12000), 7, true, 12000);
    const QString absent = launchWindowDetail(
        launchWindowEnd(0, kLaunchWindowResolveMs), 0, false,
        kLaunchWindowResolveMs);
    if (found == late || late == absent || found == absent) {
        qCritical() << "LAUNCH_WINDOW_FIXTURE_FAIL: outcomes are not distinct";
        return 1;
    }
    // The bound is derived from the guest round, not chosen: the slowest
    // measured first window plus one observer tick must fit inside it.
    static constexpr int kWorstMeasuredColdStartMs = 55900;  // 2026-12-07
    if (kLaunchWindowResolveMs
            < kWorstMeasuredColdStartMs + kWindowObserverIntervalMs) {
        qCritical() << "LAUNCH_WINDOW_FIXTURE_FAIL: bound below the measurement";
        return 1;
    }
    qInfo().noquote()
        << "LAUNCH_WINDOW_SELF_TEST_PASS"
        << "found=ok late=ok not_found=ok"
        << "click_ms=" << kLaunchWindowObservationMs
        << "resolve_ms=" << kLaunchWindowResolveMs;
    return 0;
}

static bool applyActivationJson(WindowActivationState &state,
                                const QByteArray &json)
{
    QJsonParseError parseError{};
    const QJsonDocument document = QJsonDocument::fromJson(json, &parseError);
    if (parseError.error != QJsonParseError::NoError || !document.isObject()) {
        state.applySnapshot(QVariantMap());  // clear every indicator
        return false;
    }
    return state.applySnapshot(document.toVariant().toMap());
}

static bool loadActivationSnapshotFile(WindowActivationState &state,
                                       const QString &path)
{
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly) || file.size() > 65536) {
        state.applySnapshot(QVariantMap());
        return false;
    }
    return applyActivationJson(state, file.readAll());
}

// One refusal, one sentence. The composition lives in DockRefusalText, a pure
// function of facts the shell already holds, so the compiled shell and the
// offline truth-table test (tests/DockRefusalTextTest.cpp) exercise the very
// same arms. See that header for why a sentence may not be chosen from an
// intent name or a boolean.
static QString activationRefusal(const WindowActivationState &state,
                                 const SystemAppLauncher &launcher,
                                 const QString &name,
                                 const QString &intent)
{
    return DockRefusalText::activationRefusal(
        name, launcher.refusalFor(name), state.isRunning(name),
        state.status() == QStringLiteral("READY"), intent);
}

// One refusal, one sentence. A tile that cannot start says the condition that
// stopped it; "not installed" is a fact about the machine and may only be said
// when the launcher's own allowlist found no entry at all. Before this, a
// launcher that was merely not opted in - or had no snap id for an installed
// program - answered "is not installed", which was false in both cases.
// The words are the launcher's own now: its answer is the plan's, including the
// sentence, so this surface cannot compose a second description of the same
// refusal.
static QString launchRefusalSentence(const SystemAppLauncher &launcher,
                                     const QString &name)
{
    return launcher.refusalSentence(name);
}

// The remaining approved dock tiles use the same fail-closed intent gate.
// FOCUS is actuated through reportDockFocus(): the tile raises its own live
// window when the trusted snapshot names one, and every request it cannot send
// is a refusal on the dock's own status card, the same surface every other dock
// tile uses.
class IntentDockBridge final : public QObject {
    Q_OBJECT
public:
    IntentDockBridge(SystemAppLauncher &launcher, WindowActivationState &state,
                     ForeignWindowRaiser *raiser, DockWindowSource *windows,
                     ActiveWindowObserver *activeObserver,
                     DockDisclosure *disclosure,
                     QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state),
          m_raiser(raiser), m_windows(windows), m_activeObserver(activeObserver),
          m_disclosure(disclosure) {}

public slots:
    void activate(const QString &name) {
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent == QStringLiteral("LAUNCH")) {
            // Snapshot the windows before the launcher runs so the poll can
            // recognise the one that appeared.
            const QSet<quint32> before = m_windows ? m_windows->windowIds()
                                                   : QSet<quint32>();
            const LaunchOutcome launch = m_launcher.launchOutcome(name);
            if (launch.started()) {
                qInfo() << "CANOPY_INTENT_DOCK_LAUNCH_REQUESTED" << name;
                finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before);
            } else if (launch.unconfirmed()) {
                // The request left this process and nothing was observed
                // either way: never `launched`, and no card either. The card
                // used to fire on every accepted GIO click, including the
                // ones that did open the application.
                if (launch.unmatched())
                    qWarning() << "CANOPY_INTENT_DOCK_LAUNCH_UNVERIFIED" << name;
                qInfo() << "CANOPY_INTENT_DOCK_LAUNCH_REQUESTED" << name;
                logDockActivated(name, QStringLiteral("requested"));
            } else {
                // The attempt failed for a reason the launcher already knows.
                // A hidden entry is not "unavailable": it is present and the
                // session excludes it, so it keeps its own token even here.
                if (m_launcher.refusalFor(name)
                        == SystemAppLauncher::Refusal::HiddenEntry) {
                    logDockActivated(name, QStringLiteral("refused:hidden"));
                } else {
                    logDockActivated(name, QStringLiteral("refused:unavailable"));
                }
                // The intent was LAUNCH and the launcher itself said no: its
                // own answer names the cause, never a generic "rejected".
                if (m_disclosure)
                    m_disclosure->show(launchRefusalSentence(m_launcher, name));
            }
            return;
        }
        if (reportDockFocus(m_state, m_launcher, m_raiser, m_activeObserver, m_disclosure, name, intent))
            return;
        // An allowlisted entry whose desktop file exists but that this session
        // does not show is a fact about the machine, not a policy opinion and
        // not a gate decision. It is also not absence: the launcher's own
        // answer says which fact it is, so only HiddenEntry earns the hidden
        // token and this tile can never say the program is missing.
        if (m_launcher.refusalFor(name)
                == SystemAppLauncher::Refusal::HiddenEntry) {
            qWarning() << "CANOPY_INTENT_DOCK_UNAVAILABLE:"
                       << "the entry is hidden in this session";
            logDockActivated(name, QStringLiteral("refused:hidden"));
            if (m_disclosure)
                m_disclosure->show(launchRefusalSentence(m_launcher, name));
            return;
        }
        qWarning() << "CANOPY_INTENT_DOCK_REFUSED" << name << intent;
        // A running tile the gate refused never launched anywhere: the missing
        // ("Canopy", tile) grant is the cause, not a disabled launcher, and no
        // raise was attempted.
        if (m_state.isRunning(name)) {
            logDockActivated(name, QStringLiteral("refused:no_grant"));
        } else {
            logDockActivated(name, QStringLiteral("refused:intent_")
                                       + intent.toLower());
        }
        if (m_disclosure)
            m_disclosure->show(activationRefusal(m_state, m_launcher, name, intent));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    ForeignWindowRaiser *m_raiser;
    ActiveWindowObserver *m_activeObserver;
    DockWindowSource *m_windows;
    DockDisclosure *m_disclosure;
};

// Trusted host boundary for the notification centre. The preview has NO
// notification service: connected() is always false and snapshot() is always
// empty. It exists only to carry the already-defined host event topic contract
// to QML, so the panel can validate a future host adapter without inventing a
// new event topic, daemon or notification. No D-Bus, socket, process or poll.
class NotificationHostSource final : public QObject {
    Q_OBJECT
public:
    Q_INVOKABLE bool connected() const { return false; }
    Q_INVOKABLE QString source() const { return QStringLiteral("none"); }
    Q_INVOKABLE QStringList allowedTopics() const {
        return {
            QStringLiteral("app.catalog.changed"),
            QStringLiteral("window.state.changed"),
            QStringLiteral("session.state.changed"),
            QStringLiteral("capabilities.report")
        };
    }
    Q_INVOKABLE QVariantList snapshot() const { return QVariantList(); }
};

// The dock's badge producer. One QVariantMap document, published under
// `canopyNotificationBadges`, is the whole interface: the dock reads `status`
// and `counts`, never a raw tally.
//
// The document is the pure badge model's own projection
// (canopy_features.notifications.badge_model.build_badge -> BadgeView.as_dict).
// Its `counts` is already joined against the notification centre's rendered
// rows, so a dismissed row cannot inflate it and a stale view cannot count the
// whole inbox. Only the host can build it - it owns the rows, the rendered rows
// and the read state - so this C++ side never holds a row, never counts one and
// never derives a count from `total`. It accepts one whole document, checks
// that the document is internally consistent, and re-registers the property.
//
// A context property holding a QVariantMap is a value: Qt copies it at
// setContextProperty() time and there is no NOTIFY signal, so re-registering is
// the only way a new count reaches the dock. publish() is that one call site -
// the seed, every accepted host document and every refusal pass through it -
// and it registers again only when the document actually changed.
//
// The host hands a document over by writing it atomically to one path in the
// per-user runtime directory (CANOPY_NOTIFICATION_BADGES overrides the path).
// A QFileSystemWatcher wakes this publisher on the change: event driven, never
// a timer and never a poll. A document that cannot be built - missing,
// oversized, non-ASCII, malformed, inconsistent or hostile - publishes
// `absent` with a fixed reason, so the dock cannot keep a stale count.
class NotificationBadgePublisher final {
public:
    static constexpr qint64 kMaxDocumentBytes = 65536;

    explicit NotificationBadgePublisher(QQmlContext *context)
        : m_context(context) {}

    // The document the dock must see before any host document exists: `absent`
    // with no counts, a status the dock already handles, never a guessed count.
    static QVariantMap seedDocument()
    {
        QVariantMap document;
        document.insert(QStringLiteral("status"), QStringLiteral("absent"));
        document.insert(QStringLiteral("counts"), QVariantMap());
        return document;
    }

    // The one writer. True when the property was registered again.
    bool publish(const QVariantMap &document)
    {
        if (m_published && document == m_value)
            return false;  // unchanged snapshot: no re-registration, no log line
        const bool visible =
            !m_published
            || document.value(QStringLiteral("status"))
                   != m_value.value(QStringLiteral("status"))
            || document.value(QStringLiteral("counts"))
                   != m_value.value(QStringLiteral("counts"));
        m_context->setContextProperty(
            QStringLiteral("canopyNotificationBadges"),
            QVariant::fromValue(document));
        m_value = document;
        m_published = true;
        ++m_publications;
        // One marker per visible change only: a producer that logs every tick
        // makes the log useless in a soak, and an unchanged tick is not news.
        if (visible) {
            qInfo().noquote()
                << "CANOPY_NOTIFICATION_BADGES_PUBLISHED"
                << document.value(QStringLiteral("status")).toString()
                << QStringLiteral("apps=%1")
                       .arg(document.value(QStringLiteral("counts")).toMap().size())
                << QStringLiteral("publications=%1").arg(m_publications);
        }
        return true;
    }

    // Read the host document once and publish what it says. False means nothing
    // usable was published; the refusal itself is published as `absent`, so the
    // dock cannot keep the last good count.
    bool refresh(const QString &path)
    {
        QString reason;
        QVariantMap document;
        if (!buildDocument(path, &document, &reason)) {
            // One refusal line per reason, not one per wake-up: the watcher can
            // fire for unrelated files in the same directory all day.
            if (reason != m_refusal) {
                m_refusal = reason;
                qWarning() << "CANOPY_NOTIFICATION_BADGES_REFUSED" << reason;
            }
            m_fromHost = false;
            publish(refusedDocument(reason));
            return false;
        }
        m_refusal.clear();
        m_fromHost = true;
        publish(document);
        return true;
    }

    // True once a host document, not the seed, is what the dock is showing.
    bool followsHost() const { return m_fromHost; }

    // What a producer publishes when it could not build a document: `absent`
    // with the reason, never an empty `ok` and never the previous document.
    static QVariantMap refusedDocument(const QString &reason)
    {
        QVariantMap document;
        document.insert(QStringLiteral("status"), QStringLiteral("absent"));
        document.insert(QStringLiteral("reason"), QStringLiteral("build-failed"));
        document.insert(
            QStringLiteral("status_line"),
            QStringLiteral("Badge unavailable - the badge document could not be built"));
        document.insert(QStringLiteral("total"), qint64(0));
        document.insert(QStringLiteral("counts"), QVariantMap());
        document.insert(QStringLiteral("breakdown"), QVariantList());
        document.insert(QStringLiteral("unrendered"), qint64(0));
        document.insert(QStringLiteral("notices"), QVariantList{reason});
        return document;
    }

private:
    // An exact non-negative integer from a JSON number. Qt rounds a fractional
    // double during conversion, so integrality is checked before it is used.
    static bool exactCount(const QVariant &value, qint64 *out)
    {
        if (value.typeId() == QMetaType::Int) {
            *out = value.toInt();
            return *out >= 0;
        }
        if (value.typeId() == QMetaType::LongLong) {
            *out = value.toLongLong();
            return *out >= 0;
        }
        if (value.typeId() != QMetaType::Double)
            return false;
        const double number = value.toDouble();
        if (!std::isfinite(number) || number != std::floor(number)
            || number < 0.0 || number > 9007199254740992.0)
            return false;
        *out = static_cast<qint64>(number);
        return true;
    }

    static bool isText(const QVariant &value)
    {
        return value.typeId() == QMetaType::QString;
    }

    // One bounded read of one regular file. ASCII only: the model's own JSON is
    // ASCII, so anything else is not a document this producer wrote.
    static QString readDocument(const QString &path, QString *reason)
    {
        const QFileInfo info(path);
        if (!info.exists()) {
            *reason = QStringLiteral("file-absent");
            return QString();
        }
        if (!info.isFile()) {
            *reason = QStringLiteral("not-regular-file");
            return QString();
        }
        if (info.size() > kMaxDocumentBytes) {
            *reason = QStringLiteral("file-too-large");
            return QString();
        }
        QFile file(path);
        if (!file.open(QIODevice::ReadOnly)) {
            *reason = QStringLiteral("file-unreadable");
            return QString();
        }
        const QByteArray data = file.read(kMaxDocumentBytes + 1);
        file.close();
        if (data.size() > kMaxDocumentBytes) {
            *reason = QStringLiteral("file-too-large");
            return QString();
        }
        for (const char byte : data) {
            if (static_cast<unsigned char>(byte) > 0x7e) {
                *reason = QStringLiteral("not-ascii");
                return QString();
            }
        }
        return QString::fromLatin1(data);
    }

    // Read + check one whole document. Every refusal leaves `reason` set to a
    // fixed token (never caller text) and publishes nothing from the document.
    static bool buildDocument(const QString &path, QVariantMap *document,
                              QString *reason)
    {
        const QString text = readDocument(path, reason);
        if (!reason->isEmpty())
            return false;
        QJsonParseError error;
        const QJsonDocument parsed = QJsonDocument::fromJson(text.toUtf8(), &error);
        if (error.error != QJsonParseError::NoError || !parsed.isObject()) {
            *reason = QStringLiteral("not-a-json-object");
            return false;
        }
        const QVariantMap source = parsed.object().toVariantMap();

        // One whole document per change: exactly the eight keys the model's
        // BadgeView.as_dict() emits, never a field at a time.
        static const QSet<QString> kKeys = {
            QStringLiteral("status"), QStringLiteral("reason"),
            QStringLiteral("status_line"), QStringLiteral("total"),
            QStringLiteral("counts"), QStringLiteral("breakdown"),
            QStringLiteral("unrendered"), QStringLiteral("notices"),
        };
        QSet<QString> keys;
        for (auto it = source.cbegin(); it != source.cend(); ++it)
            keys.insert(it.key());
        if (keys != kKeys) {
            *reason = QStringLiteral("key-set");
            return false;
        }

        const QVariant statusValue = source.value(QStringLiteral("status"));
        const QString status = statusValue.toString();
        if (!isText(statusValue)
            || (status != QStringLiteral("ok")
                && status != QStringLiteral("stale")
                && status != QStringLiteral("absent"))) {
            *reason = QStringLiteral("bad-status");
            return false;
        }
        const QVariant reasonValue = source.value(QStringLiteral("reason"));
        const QVariant statusLineValue = source.value(QStringLiteral("status_line"));
        if (!isText(reasonValue) || !isText(statusLineValue)) {
            *reason = QStringLiteral("bad-status-text");
            return false;
        }
        const QString statusLine = statusLineValue.toString();
        if (statusLine.contains(QLatin1Char('\n'))
            || statusLine.contains(QLatin1Char('\r'))) {
            *reason = QStringLiteral("multiline-status-line");
            return false;
        }
        qint64 total = 0;
        qint64 unrendered = 0;
        if (!exactCount(source.value(QStringLiteral("total")), &total)) {
            *reason = QStringLiteral("bad-total");
            return false;
        }
        if (!exactCount(source.value(QStringLiteral("unrendered")), &unrendered)) {
            *reason = QStringLiteral("bad-unrendered");
            return false;
        }

        // `counts` is taken from the document, never recomputed here: the model
        // already joined every row against the panel's rendered list. Only the
        // shape, the dock's app-id rule and the arithmetic are checked, so a
        // count that does not belong to the projection is refused.
        if (source.value(QStringLiteral("counts")).typeId()
            != QMetaType::QVariantMap) {
            *reason = QStringLiteral("bad-counts");
            return false;
        }
        static const QRegularExpression kAppId(
            QStringLiteral("\\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\\z"));
        const QVariantMap countsIn = source.value(QStringLiteral("counts")).toMap();
        QVariantMap counts;
        qint64 counted = 0;
        for (auto it = countsIn.cbegin(); it != countsIn.cend(); ++it) {
            qint64 count = 0;
            if (!kAppId.match(it.key()).hasMatch()) {
                *reason = QStringLiteral("bad-app-id");
                return false;
            }
            if (!exactCount(it.value(), &count) || count < 1) {
                *reason = QStringLiteral("bad-count");
                return false;
            }
            counts.insert(it.key(), count);
            counted += count;
        }
        if (counted != total) {
            *reason = QStringLiteral("counts-do-not-sum");
            return false;
        }

        if (source.value(QStringLiteral("breakdown")).typeId()
            != QMetaType::QVariantList) {
            *reason = QStringLiteral("bad-breakdown");
            return false;
        }
        static const QSet<QString> kBadgeKeys = {
            QStringLiteral("app_id"), QStringLiteral("unread"),
            QStringLiteral("urgent"), QStringLiteral("suppressed"),
        };
        QVariantList breakdown;
        QVariantMap projected;
        qint64 breakdownUnread = 0;
        const QVariantList breakdownIn =
            source.value(QStringLiteral("breakdown")).toList();
        for (const QVariant &entry : breakdownIn) {
            if (entry.typeId() != QMetaType::QVariantMap) {
                *reason = QStringLiteral("bad-breakdown-entry");
                return false;
            }
            const QVariantMap badge = entry.toMap();
            QSet<QString> badgeKeys;
            for (auto it = badge.cbegin(); it != badge.cend(); ++it)
                badgeKeys.insert(it.key());
            if (badgeKeys != kBadgeKeys) {
                *reason = QStringLiteral("bad-breakdown-entry");
                return false;
            }
            const QVariant appValue = badge.value(QStringLiteral("app_id"));
            qint64 unread = 0;
            qint64 urgent = 0;
            qint64 suppressed = 0;
            if (!isText(appValue)) {
                *reason = QStringLiteral("bad-app-id");
                return false;
            }
            const QString app = appValue.toString();
            if (!kAppId.match(app).hasMatch()) {
                *reason = QStringLiteral("bad-app-id");
                return false;
            }
            if (!exactCount(badge.value(QStringLiteral("unread")), &unread)
                || !exactCount(badge.value(QStringLiteral("urgent")), &urgent)
                || !exactCount(badge.value(QStringLiteral("suppressed")),
                               &suppressed)
                || urgent > unread) {
                *reason = QStringLiteral("bad-breakdown-entry");
                return false;
            }
            if (unread > 0) {
                if (projected.contains(app)) {
                    *reason = QStringLiteral("duplicate-app");
                    return false;
                }
                projected.insert(app, unread);
            }
            breakdownUnread += unread;
            QVariantMap normalised;
            normalised.insert(QStringLiteral("app_id"), app);
            normalised.insert(QStringLiteral("unread"), unread);
            normalised.insert(QStringLiteral("urgent"), urgent);
            normalised.insert(QStringLiteral("suppressed"), suppressed);
            breakdown.append(normalised);
        }
        if (breakdownUnread != total) {
            *reason = QStringLiteral("breakdown-does-not-sum");
            return false;
        }
        // The counts are exactly the breakdown's unread counts, per
        // application: a count the projection never reported is refused, and a
        // per-application number that disagrees with the breakdown is refused.
        if (projected != counts) {
            *reason = QStringLiteral("counts-not-the-projection");
            return false;
        }

        if (source.value(QStringLiteral("notices")).typeId()
            != QMetaType::QVariantList) {
            *reason = QStringLiteral("bad-notices");
            return false;
        }
        QVariantList notices;
        const QVariantList noticesIn =
            source.value(QStringLiteral("notices")).toList();
        for (const QVariant &notice : noticesIn) {
            if (!isText(notice)) {
                *reason = QStringLiteral("bad-notices");
                return false;
            }
            const QString line = notice.toString();
            if (line.contains(QLatin1Char('\n'))
                || line.contains(QLatin1Char('\r'))) {
                *reason = QStringLiteral("bad-notices");
                return false;
            }
            notices.append(line);
        }

        if (status == QStringLiteral("ok")) {
            if (reasonValue.toString() != QStringLiteral("none")
                || !statusLine.isEmpty()) {
                *reason = QStringLiteral("ok-with-a-refusal");
                return false;
            }
        } else {
            // A degraded document carries no count at all: zero and the reason,
            // never two answers at once.
            if (!counts.isEmpty() || total != 0 || statusLine.isEmpty()
                || reasonValue.toString() == QStringLiteral("none")) {
                *reason = QStringLiteral("degraded-without-reason");
                return false;
            }
        }

        // One fresh document, assembled here: the host's map is never published
        // as-is, so nothing unvalidated reaches the dock.
        QVariantMap out;
        out.insert(QStringLiteral("status"), status);
        out.insert(QStringLiteral("reason"), reasonValue.toString());
        out.insert(QStringLiteral("status_line"), statusLine);
        out.insert(QStringLiteral("total"), total);
        out.insert(QStringLiteral("counts"), counts);
        out.insert(QStringLiteral("breakdown"), breakdown);
        out.insert(QStringLiteral("unrendered"), unrendered);
        out.insert(QStringLiteral("notices"), notices);
        *document = out;
        return true;
    }

    QQmlContext *m_context;
    QVariantMap m_value;
    QString m_refusal;
    bool m_published = false;
    bool m_fromHost = false;
    int m_publications = 0;
};

// Where the host writes the badge document. The per-user runtime directory is
// the same boundary the single-instance lock already uses; the environment
// override exists for an explicit test or an unusual session, never as the only
// way in. An empty result means no runtime directory exists, so no host seam is
// opened and the seed stays `absent`.
static QString defaultNotificationBadgeDocumentPath()
{
    const QString override = qEnvironmentVariable("CANOPY_NOTIFICATION_BADGES");
    if (!override.isEmpty())
        return override;
    QString directory =
        QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation);
    if (directory.isEmpty())
        directory = QStandardPaths::writableLocation(QStandardPaths::TempLocation);
    if (directory.isEmpty())
        return QString();
    return QDir(directory).filePath(
        QStringLiteral("canopy-classic-notification-badges.json"));
}


// Read-only panel-model boundary for the notification centre. The compiled
// preview carries no host notification rows (its source is disconnected), so
// this object exists to give the panel the render()/dismiss() contract it
// requires, and to map an accepted record into the delegate shape without
// inventing a row. The authoritative join with the persisted dismissal store
// is canopy_features.notifications.panel_model.NotificationPanelModel; a real
// host replaces this context property with that model through the same two
// methods. The application name is read from `app`, never from the producer
// identity in `source`, and no dismissal store is connected here.
class NotificationPanelModelBridge final : public QObject {
    Q_OBJECT
public:
    Q_INVOKABLE QVariantMap render(const QVariantList &records) const
    {
        QVariantList rows;
        for (const QVariant &value : records) {
            const QVariantMap record = value.toMap();
            if (record.isEmpty())
                continue;
            QVariantMap row;
            row.insert(QStringLiteral("identity"), QVariant());
            const QVariant app = record.value(QStringLiteral("app"));
            row.insert(QStringLiteral("app"),
                       app.isValid() ? app
                                     : record.value(QStringLiteral("source")));
            row.insert(QStringLiteral("summary"),
                       record.value(QStringLiteral("title")));
            row.insert(QStringLiteral("body"),
                       record.value(QStringLiteral("body")));
            row.insert(QStringLiteral("topic"),
                       record.value(QStringLiteral("topic")));
            row.insert(QStringLiteral("arrival"),
                       record.value(QStringLiteral("arrival")));
            row.insert(QStringLiteral("dismiss_available"), false);
            row.insert(QStringLiteral("reason"),
                       QStringLiteral("store-degraded"));
            rows.append(row);
        }
        QVariantMap view;
        view.insert(QStringLiteral("rows"), rows);
        view.insert(QStringLiteral("status"), QStringLiteral("unavailable"));
        view.insert(QStringLiteral("status_line"), rows.isEmpty()
                    ? QString()
                    : QStringLiteral("Dismissals unavailable - no dismissal "
                                     "store is connected"));
        view.insert(QStringLiteral("degraded"), true);
        view.insert(QStringLiteral("truncated"), false);
        return view;
    }
    Q_INVOKABLE bool dismiss(const QString &) { return false; }
};

// Read-only QML face of the opt-in desktop-entry catalogue. The model is a
// plain bounded C++ value owned by main(): no Q_OBJECT on it, no signals,
// timers, sockets, process calls or privileged paths. QML sees only the
// already-validated snapshot and its row count.
class LauncherCatalogBridge final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool active READ active CONSTANT)
    Q_PROPERTY(int rowCount READ rowCount CONSTANT)
public:
    explicit LauncherCatalogBridge(const LauncherCatalogModel &model,
                                   QObject *parent = nullptr)
        : QObject(parent), m_model(model) {}

    bool active() const { return m_model.active(); }
    int rowCount() const { return m_model.rowCount(); }
    Q_INVOKABLE QVariantList applications() const
    {
        return m_model.applications();
    }
    // The shipped search order. In an ON build the Rust kernel decides it;
    // an OFF build keeps the QML tier order and compiles no second ranker.
    Q_INVOKABLE QStringList rank(const QString &query) const
    {
#ifdef CANOPY_RUST_LAUNCH
        const QVariantList rows = m_model.applications();
        QByteArray titles;
        for (const QVariant &row : rows) {
            const QString title = row.toMap().value(QStringLiteral("title")).toString();
            if (title.isEmpty() || title.size() > LauncherCatalogModel::MaxTitleChars
                    || title.indexOf(QLatin1Char('\n')) >= 0
                    || title.indexOf(QLatin1Char('\r')) >= 0)
                continue;
            const QByteArray utf8 = title.toUtf8();
            if (titles.size() + utf8.size() + 2 > LauncherCatalogModel::MaxSnapshotBytes)
                break;
            titles.append(utf8);
            titles.append('\n');
        }
        titles.append('\0');
        const QByteArray key = query.toUtf8();
        if (key.isEmpty() || key.size() > 128 || key.indexOf('\n') >= 0)
            return QStringList();
        // One newline per title plus the final NUL; the titles buffer already
        // carries both, so this buffer is bounded by the snapshot ceiling.
        QByteArray out(titles.size() + 1, '\0');
        const int count = canopy_launch_rank(key.constData(), titles.constData(),
                                             out.data(),
                                             static_cast<size_t>(out.size()));
        if (count < 0)
            return QStringList();
        QStringList ordered;
        for (const QByteArray &part : out.split('\n')) {
            if (part.isEmpty())
                continue;
            ordered.append(QString::fromUtf8(part));
        }
        return ordered;
#else
        Q_UNUSED(query);
        return QStringList();
#endif
    }

private:
    const LauncherCatalogModel &m_model;
};

// A Repeater can give its delegates QObject owners different from their
// visual parents. Traverse the actual QQuickItem scene tree for UI assertions.
static QQuickItem *findVisualItem(QQuickItem *parent, const QString &name) {
    if (!parent)
        return nullptr;
    if (parent->objectName() == name)
        return parent;
    for (QQuickItem *child : parent->childItems()) {
        if (auto *match = findVisualItem(child, name))
            return match;
    }
    return nullptr;
}

// Find the named dock control in the *visual* tree, including Repeater items.
static QQuickItem *findDockTile(QQuickItem *parent, const QString &iconName) {
    if (!parent)
        return nullptr;
    if (parent->objectName() == QStringLiteral("canopyDockTile") &&
        parent->property("iconName").toString() == iconName)
        return parent;
    for (QQuickItem *child : parent->childItems()) {
        if (auto *match = findDockTile(child, iconName))
            return match;
    }
    return nullptr;
}

// ---------------------------------------------------------------------------
// Offscreen interaction-contract self-tests.
//
// These run the compiled QML scene under QT_QPA_PLATFORM=offscreen. They do
// not open a desktop session, capture pixels or claim acceptance: they only
// execute the overlay stack and menu classification the source gates describe.
// Every assertion prints one bounded PASS/FAIL line and a DONE summary; the
// process exits non-zero on the first overlay violation or any menu
// violation, so CI cannot read a green log from a failed contract.
// ---------------------------------------------------------------------------

static bool itemIsInside(const QQuickItem *item, const QQuickItem *ancestor) {
    for (const QQuickItem *walk = item; walk; walk = walk->parentItem()) {
        if (walk == ancestor)
            return true;
    }
    return false;
}

static void sendEscapeKey(QQuickWindow *window, QQuickItem *target = nullptr) {
    QKeyEvent press(QEvent::KeyPress, Qt::Key_Escape, Qt::NoModifier);
    QKeyEvent release(QEvent::KeyRelease, Qt::Key_Escape, Qt::NoModifier);
    QObject *receiver = target ? static_cast<QObject *>(target)
                               : static_cast<QObject *>(window);
    QCoreApplication::sendEvent(receiver, &press);
    QCoreApplication::sendEvent(receiver, &release);
    QCoreApplication::processEvents();
}

// One bounded report shape shared by both new self-tests. The prefix decides
// the marker family, so a CI log can grep exactly one contract at a time.
struct InteractionContractReport {
    QString prefix;
    int checks = 0;
    int failures = 0;

    bool check(const QString &assertion, bool condition,
               const QString &detail = QString()) {
        ++checks;
        if (condition) {
            qInfo().noquote() << prefix + QStringLiteral("_PASS:") << assertion;
            return true;
        }
        ++failures;
        QString line = prefix + QStringLiteral("_FAIL:") + QLatin1Char(' ')
                + assertion;
        if (!detail.isEmpty())
            line += QStringLiteral(" - ") + detail;
        qCritical().noquote() << line;
        return false;
    }

    int finish() {
        qInfo().noquote() << prefix + QStringLiteral("_DONE:")
                          << QStringLiteral("checks=%1 failures=%2")
                                 .arg(checks).arg(failures);
        return failures == 0 ? 0 : 1;
    }
};

static bool hasNoArg(QObject *object, const char *method) {
    return object
        && object->metaObject()->indexOfMethod(
               QByteArray(method) + QByteArray("()")) >= 0;
}

static bool invokeNoArg(QObject *object, const char *method) {
    return hasNoArg(object, method)
        && QMetaObject::invokeMethod(object, method, Qt::DirectConnection);
}

static int runOverlayContractSelfTest(
    QQuickWindow *window,
    const std::function<QQuickItem *()> &buildQuickControls,
    const std::function<QQuickItem *()> &buildSettings) {
    InteractionContractReport report{QStringLiteral("SELFTEST_OVERLAYS")};
    if (!window) {
        report.check(QStringLiteral("compiled window exists"), false);
        return report.finish();
    }
    auto *content = window->contentItem();
    auto *quick = findVisualItem(
        content, QString::fromLatin1("canopyQuickControls") + QStringLiteral("Overlay"));
    auto *launcher = findVisualItem(content,
                                    QStringLiteral("canopyApplicationLauncher"));
    auto *settings = findVisualItem(content,
                                    QStringLiteral("canopySettingsPanel"));
    auto *notifications = findVisualItem(
        content, QStringLiteral("canopyNotificationCenterOverlay"));
    // Quick controls and Settings are host panels built on first open, so the
    // shipped scene at startup contains neither. Their absence here is the
    // shipped state, not a missing overlay: build them through the same single
    // build site the host open paths use, and assert on the real items.
    if (!quick && buildQuickControls)
        quick = buildQuickControls();
    if (!settings && buildSettings)
        settings = buildSettings();
    auto *dockTile = findDockTile(content, QStringLiteral("Files"));

    const QVector<QQuickItem *> overlays = {quick, launcher, settings,
                                            notifications};
    if (!report.check(QStringLiteral("all four overlays are present"),
                      quick && launcher && settings && notifications,
                      QStringLiteral("quick=%1 launcher=%2 settings=%3 "
                                     "notifications=%4")
                          .arg(quick != nullptr).arg(launcher != nullptr)
                          .arg(settings != nullptr)
                          .arg(notifications != nullptr))
            || !report.check(QStringLiteral("a dock tile can hold resting focus"),
                             dockTile != nullptr)
            || !report.check(QStringLiteral("overlay open/close functions exist"),
                             hasNoArg(quick, "openControls")
                                 && hasNoArg(quick, "closeControls")
                                 && hasNoArg(launcher, "openLauncher")
                                 && hasNoArg(launcher, "closeLauncher")
                                 && hasNoArg(settings, "openPanel")
                                 && hasNoArg(settings, "closePanel")
                                 && hasNoArg(notifications, "openCenter")
                                 && hasNoArg(notifications, "closeCenter"))) {
        return report.finish();
    }

    const auto opened = [](QQuickItem *overlay) {
        return overlay && overlay->property("opened").toBool();
    };
    const auto openCount = [&]() {
        int count = 0;
        for (QQuickItem *overlay : overlays)
            count += opened(overlay) ? 1 : 0;
        return count;
    };
    const auto openNames = [&]() {
        QStringList names;
        if (opened(quick)) names << QStringLiteral("quick-controls");
        if (opened(launcher)) names << QStringLiteral("launcher");
        if (opened(settings)) names << QStringLiteral("settings");
        if (opened(notifications)) names << QStringLiteral("notifications");
        return names.join(QLatin1Char(','));
    };
    const auto exactlyOne = [&](QQuickItem *expected) {
        return openCount() == 1 && opened(expected);
    };
    const auto focusInside = [&](QQuickItem *overlay) {
        return overlay && itemIsInside(window->activeFocusItem(), overlay);
    };

    if (!report.check(QStringLiteral("exactly zero overlays before the sequence"),
                      openCount() == 0, openNames())) {
        return report.finish();
    }

    // Stack-owned overlays first: launcher, notifications, settings. The
    // host-registered quick-controls panel is exercised separately below
    // because it has no claim/release stack of its own.
    window->requestActivate();
    dockTile->forceActiveFocus(Qt::OtherFocusReason);
    QCoreApplication::processEvents();
    if (!report.check(QStringLiteral("focus rests on the Files dock tile"),
                      window->activeFocusItem() == dockTile)) {
        return report.finish();
    }

    if (!report.check(QStringLiteral("launcher opens"),
                      invokeNoArg(launcher, "openLauncher") && opened(launcher)
                          && launcher->isVisible())
            || !report.check(QStringLiteral("launcher is the only overlay open"),
                             exactlyOne(launcher), openNames())
            || !report.check(QStringLiteral("focus moves into the launcher"),
                             focusInside(launcher))) {
        return report.finish();
    }

    if (!report.check(QStringLiteral("notifications open"),
                      invokeNoArg(notifications, "openCenter")
                          && opened(notifications)
                          && notifications->isVisible())
            || !report.check(QStringLiteral("opening notifications closed the launcher"),
                             !opened(launcher), openNames())
            || !report.check(QStringLiteral("notifications is the only overlay open"),
                             exactlyOne(notifications), openNames())
            || !report.check(QStringLiteral("focus moves into notifications"),
                             focusInside(notifications))) {
        return report.finish();
    }

    // Settings is registered from C++ (it is not a Main.qml child). QML's
    // children traversal does not expose C++-registered siblings, so it is
    // opened last: the stack it can see is launcher + notifications, and this
    // is the order the compiled shell can honour today.
    if (!report.check(QStringLiteral("settings opens"),
                      invokeNoArg(settings, "openPanel") && opened(settings)
                          && settings->isVisible())
            || !report.check(QStringLiteral("opening settings closed notifications"),
                             !opened(notifications), openNames())
            || !report.check(QStringLiteral("settings is the only overlay open"),
                             exactlyOne(settings), openNames())
            || !report.check(QStringLiteral("focus moves into settings"),
                             focusInside(settings))) {
        return report.finish();
    }

    auto *storedPrevious = qvariant_cast<QQuickItem *>(
        settings->property("previousFocusItem"));
    if (!report.check(QStringLiteral("settings recorded the dock tile as previous focus"),
                      storedPrevious == dockTile)) {
        return report.finish();
    }

    // Escape precedence is only observable when a menu sits above an overlay.
    // The menu is topmost; the first Escape must close it and leave Settings
    // open. The second Escape then closes Settings.
    auto *bar = findVisualItem(content, QStringLiteral("canopyShellMenuBar"));
    const auto requestFileMenu = [bar]() {
        QVariant result;
        const bool invoked = bar
            && QMetaObject::invokeMethod(
                bar, "openOwnedMenu", Qt::DirectConnection,
                Q_RETURN_ARG(QVariant, result),
                Q_ARG(QVariant, QStringLiteral("File")),
                Q_ARG(QVariant, QVariant()));
        return invoked && result.toBool();
    };
    requestFileMenu();
    // The popup set is a deferred payload: the first request activates the
    // loader and the bar replays it from onLoaded, so that call returns false
    // with the request queued. Pump a bounded number of event turns, asking
    // again once the set exists, and judge the contract on the menu's own
    // visibility rather than that loader-timing return value.
    QElapsedTimer menuWait;
    menuWait.start();
    QObject *fileMenu = nullptr;
    while (menuWait.elapsed() < 1000) {
        QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
        fileMenu = window->findChild<QObject *>(QStringLiteral("canopyMenuFile"));
        if (fileMenu && fileMenu->property("visible").toBool())
            break;
        if (fileMenu)
            requestFileMenu();
    }
    const bool menuOpen = fileMenu && fileMenu->property("visible").toBool();
    if (!report.check(QStringLiteral("File menu opens above settings"),
                      menuOpen)) {
        return report.finish();
    }

    sendEscapeKey(window);
    const bool menuStillOpen = fileMenu
            && fileMenu->property("visible").toBool();
    if (!report.check(QStringLiteral("escape closed only the topmost menu"),
                      !menuStillOpen && opened(settings),
                      QStringLiteral("menu_visible=%1 open=%2")
                          .arg(menuStillOpen).arg(openNames()))
            || !report.check(QStringLiteral("window survived the menu escape"),
                             window->isVisible())) {
        return report.finish();
    }

    if (!focusInside(settings)) {
        settings->forceActiveFocus(Qt::OtherFocusReason);
        QCoreApplication::processEvents();
    }
    if (focusInside(settings))
        sendEscapeKey(window);
    else
        sendEscapeKey(window, settings);
    if (!report.check(QStringLiteral("escape closed settings"),
                      !opened(settings), openNames())
            || !report.check(QStringLiteral("no overlay remains open"),
                             openCount() == 0, openNames())
            || !report.check(QStringLiteral("window survived the overlay escape"),
                             window->isVisible())
            || !report.check(QStringLiteral("focus returned to the dock tile"),
                             window->activeFocusItem() == dockTile)) {
        return report.finish();
    }

    // The host-registered quick-controls panel does not claim the shared
    // stack. Exercise its own open/Escape/close path with no other overlay
    // open, and do not invent a focus-restoration contract it does not have.
    if (!report.check(QStringLiteral("quick controls open"),
                      invokeNoArg(quick, "openControls") && opened(quick)
                          && quick->isVisible())
            || !report.check(QStringLiteral("quick controls is the only overlay open"),
                             exactlyOne(quick), openNames())
            || !report.check(QStringLiteral("focus moves into quick controls"),
                             focusInside(quick))) {
        return report.finish();
    }
    sendEscapeKey(window);
    if (!report.check(QStringLiteral("escape closed quick controls"),
                      !opened(quick), openNames())
            || !report.check(QStringLiteral("window survived the quick-controls escape"),
                             window->isVisible())) {
        return report.finish();
    }
    return report.finish();
}

// ---------------------------------------------------------------------------
// Launcher lifecycle contract (T-D2).
//
// The overlay contract proves the launcher opens and closes as a stack
// entry; this fixture proves the launcher as a user drives it: the
// window-scoped Ctrl+Space shortcut shipped in Main.qml, real key events
// typed into the search field, the filtered selection they produce, and
// the dock Files tile that shows the preview the launcher choice leads
// to. Every step sends QKeyEvent to the window (or invokes the tile
// clicked signal exactly as a pointer click does) and then judges the
// compiled scene: opened state, search text, selection, result count
// and preview visibility. No expectation is derived from source text.
//
// The run needs neither GIO nor a desktop entry: system launching stays
// off, so choose("Files") takes the in-preview path Main.qml owns.
// That keeps the single-instance lock the harness already holds the
// only process boundary crossed.
// ---------------------------------------------------------------------------

static void sendKeyPress(QQuickWindow *window, int key,
                         Qt::KeyboardModifiers modifiers = Qt::NoModifier,
                         const QString &text = QString())
{
    QKeyEvent press(QEvent::KeyPress, key, modifiers, text);
    QKeyEvent release(QEvent::KeyRelease, key, modifiers, text);
    QCoreApplication::sendEvent(window, &press);
    QCoreApplication::processEvents();
    QCoreApplication::sendEvent(window, &release);
    QCoreApplication::processEvents();
}

static int runLauncherLifecycleSelfTest(QQuickWindow *window)
{
    InteractionContractReport report{QStringLiteral("SELFTEST_LAUNCHER_LIFECYCLE")};
    if (!window) {
        report.check(QStringLiteral("compiled window exists"), false);
        return report.finish();
    }
    QQuickItem *content = window->contentItem();
    QQuickItem *launcher = findVisualItem(
        content, QStringLiteral("canopyApplicationLauncher"));
    QQuickItem *searchField = findVisualItem(
        content, QStringLiteral("canopyLauncherSearch"));
    QQuickItem *grid = findVisualItem(
        content, QStringLiteral("canopyLauncherGrid"));
    QQuickItem *preview = findVisualItem(
        content, QStringLiteral("canopyPreviewWindow"));
    QQuickItem *filesTile = findDockTile(content, QStringLiteral("Files"));
    const auto opened = [&]() {
        return launcher && launcher->property("opened").toBool();
    };
    if (!report.check(QStringLiteral("launcher scene is present"),
                      launcher && searchField && grid && preview && filesTile)) {
        return report.finish();
    }
    if (!report.check(QStringLiteral("launcher starts closed"), !opened())) {
        return report.finish();
    }
    const bool previewWasVisible = preview->isVisible();

    // The shipped window-scoped shortcut is the entry point: send the
    // real Ctrl+Space key chord to the window and judge what opened.
    window->requestActivate();
    QCoreApplication::processEvents();
    sendKeyPress(window, Qt::Key_Space, Qt::ControlModifier, QStringLiteral(" "));
    if (!report.check(QStringLiteral("Ctrl+Space opens the launcher"),
                      opened() && launcher->isVisible())) {
        return report.finish();
    }
    if (!report.check(QStringLiteral("search field takes focus on open"),
                      searchField->property("activeFocus").toBool())) {
        return report.finish();
    }
    const int browseCount = launcher->property("filteredCount").toInt();
    if (!report.check(QStringLiteral("browse lists the catalogue"),
                      browseCount > 0,
                      QStringLiteral("count=%1").arg(browseCount))) {
        return report.finish();
    }

    // Type the query as key events through the window delivery path,
    // which is what a user keystroke does; the text field appends it.
    for (const QChar &ch : QStringLiteral("file")) {
        sendKeyPress(window, ch.toUpper().unicode(), Qt::NoModifier,
                     QString(ch));
    }
    const QString typed = launcher->property("searchQuery").toString();
    if (!report.check(QStringLiteral("typed query lands in the search field"),
                      typed == QStringLiteral("file"),
                      QStringLiteral("query=%1").arg(typed))) {
        return report.finish();
    }
    const int filtered = launcher->property("filteredCount").toInt();
    QVariant selectedVariant;
    const bool nameRead = QMetaObject::invokeMethod(
        launcher, "selectedName", Qt::DirectConnection,
        Q_RETURN_ARG(QVariant, selectedVariant));
    const QString selected = selectedVariant.toString();
    if (!report.check(QStringLiteral("search filters and selects Files"),
                      filtered >= 1 && nameRead
                          && selected == QStringLiteral("Files"),
                      QStringLiteral("count=%1 selected=%2")
                          .arg(filtered).arg(selected))) {
        return report.finish();
    }

    // Down then Up move the grid selection and hand focus back to the
    // search field -- the keyboard contract the hints strip promises.
    sendKeyPress(window, Qt::Key_Down);
    sendKeyPress(window, Qt::Key_Up);
    if (!report.check(QStringLiteral("Up from the first row returns to search"),
                      searchField->property("activeFocus").toBool())) {
        return report.finish();
    }

    // Return in the search field chooses the selection: with launching
    // off, Files opens the in-preview window and the launcher closes.
    sendKeyPress(window, Qt::Key_Return);
    if (!report.check(QStringLiteral("Return opens Files preview and closes launcher"),
                      !opened() && preview->isVisible())) {
        return report.finish();
    }

    // The dock tile toggles the same preview the launcher opened; this
    // is the desktop half of the lifecycle and it must still answer
    // after the launcher has been driven.
    if (!QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)) {
        report.check(QStringLiteral("dock Files tile is clickable"), false);
        return report.finish();
    }
    QCoreApplication::processEvents();
    if (!report.check(QStringLiteral("dock tile hides the preview"),
                      !preview->isVisible())) {
        return report.finish();
    }
    if (!QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)) {
        report.check(QStringLiteral("dock Files tile reopens"), false);
        return report.finish();
    }
    QCoreApplication::processEvents();
    if (!report.check(QStringLiteral("dock tile restores the preview"),
                      preview->isVisible())) {
        return report.finish();
    }

    // Reopen through the shortcut and dismiss with Escape: the query is
    // cleared and focus returns to the dock tile that held it.
    filesTile->forceActiveFocus(Qt::OtherFocusReason);
    QCoreApplication::processEvents();
    sendKeyPress(window, Qt::Key_Space, Qt::ControlModifier, QStringLiteral(" "));
    if (!report.check(QStringLiteral("launcher reopens on second Ctrl+Space"),
                      opened())) {
        return report.finish();
    }
    sendEscapeKey(window);
    if (!report.check(QStringLiteral("Escape closes the launcher"),
                      !opened() && !launcher->isVisible(),
                      QStringLiteral("opened=%1 visible=%2")
                          .arg(opened()).arg(launcher->isVisible()))) {
        return report.finish();
    }
    const QString cleared = launcher->property("searchQuery").toString();
    if (!report.check(QStringLiteral("Escape clears the search query"),
                      cleared.isEmpty(),
                      QStringLiteral("query=%1").arg(cleared))) {
        return report.finish();
    }
    if (!report.check(QStringLiteral("preview survives launcher dismissal"),
                      preview->isVisible() == previewWasVisible
                          || preview->isVisible())) {
        return report.finish();
    }
    if (!report.check(QStringLiteral("focus returns to the dock tile"),
                      window->activeFocusItem() == filesTile)) {
        return report.finish();
    }
    if (!report.check(QStringLiteral("window survived the lifecycle"),
                      window->isVisible())) {
        return report.finish();
    }
    return report.finish();
}

// Minimal files-window surface for a fresh, deterministic menu popup set.
// Classification must not depend on what happens to be in the live Files
// window: every ACTS precondition is true here so a disabled ACTS entry is a
// real contract violation rather than an honest runtime precondition.
class ShellMenuFixtureFiles final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool visible MEMBER visible)
    Q_PROPERTY(QString searchQuery MEMBER searchQuery)
    Q_PROPERTY(bool canGoBack MEMBER canGoBack)
    Q_PROPERTY(bool canGoUp MEMBER canGoUp)
    Q_PROPERTY(QString currentPath MEMBER currentPath)
public:
    bool visible = true;
    QString searchQuery = QStringLiteral("canopy");
    bool canGoBack = true;
    bool canGoUp = true;
    QString currentPath = QStringLiteral("/home/canopy");
};

static int runMenuContractSelfTest(QQmlEngine &engine, QQuickWindow *window) {
    InteractionContractReport report{QStringLiteral("SELFTEST_MENUS")};
    ShellMenuFixtureFiles filesFixture;
    QQmlComponent component(
        &engine, QUrl(QStringLiteral("qrc:/Canopy/Classic/ShellMenuPopupSet.qml")));
    if (!report.check(QStringLiteral("menu popup set instantiates"),
                      component.isReady(), component.errorString())) {
        return report.finish();
    }
    QVariantMap initial;
    initial.insert(QStringLiteral("filesWindow"),
                   QVariant::fromValue(static_cast<QObject *>(&filesFixture)));
    initial.insert(QStringLiteral("homePath"), filesFixture.currentPath);
    QObject *created = component.createWithInitialProperties(
        initial, engine.rootContext());
    auto *popupSet = qobject_cast<QQuickItem *>(created);
    if (!report.check(QStringLiteral("menu popup set created an item"),
                      popupSet != nullptr, component.errorString())) {
        delete created;
        return report.finish();
    }
    if (window && window->contentItem()) {
        popupSet->setParent(window->contentItem());
        popupSet->setParentItem(window->contentItem());
    }
    QCoreApplication::processEvents();

    const QStringList menuNames = {
        QStringLiteral("canopyMenuFile"), QStringLiteral("canopyMenuEdit"),
        QStringLiteral("canopyMenuView"), QStringLiteral("canopyMenuGo"),
        QStringLiteral("canopyMenuWindow"), QStringLiteral("canopyMenuHelp")
    };
    QStringList missingMenus;
    for (const QString &name : menuNames) {
        if (!popupSet->findChild<QObject *>(name))
            missingMenus << name;
    }
    if (!report.check(QStringLiteral("all six menu popups exist"),
                      missingMenus.isEmpty(), missingMenus.join(QLatin1Char(',')))) {
        delete created;
        return report.finish();
    }

    int itemCount = 0;
    int actsCount = 0;
    int disclosesCount = 0;
    int disabledActs = 0;
    int enabledDiscloses = 0;
    int missingReasons = 0;
    const auto children = popupSet->findChildren<QObject *>();
    for (QObject *child : children) {
        const QVariant outcomeValue = child->property("outcome");
        if (!outcomeValue.isValid())
            continue;
        ++itemCount;
        const QString outcome = outcomeValue.toString().trimmed().toLower();
        const QString label = child->objectName().isEmpty()
                ? child->property("text").toString()
                : child->objectName();
        const QString text = child->property("text").toString();
        if (outcome == QStringLiteral("acts")) {
            ++actsCount;
            const bool enabled = child->property("enabled").toBool();
            if (!enabled)
                ++disabledActs;
            report.check(QStringLiteral("item %1 reports ACTS and is enabled")
                             .arg(label),
                         enabled,
                         QStringLiteral("text=%1 enabled=%2")
                             .arg(text).arg(enabled));
        } else if (outcome == QStringLiteral("discloses")) {
            ++disclosesCount;
            const QString reason =
                child->property("disclosure").toString().trimmed();
            const bool enabled = child->property("enabled").toBool();
            if (reason.isEmpty())
                ++missingReasons;
            if (enabled)
                ++enabledDiscloses;
            report.check(QStringLiteral("item %1 reports DISCLOSES with a reason")
                             .arg(label),
                         !reason.isEmpty() && !enabled,
                         QStringLiteral("reason=%1 enabled=%2")
                             .arg(reason.left(60)).arg(enabled));
        } else {
            report.check(QStringLiteral("item %1 reports ACTS or DISCLOSES")
                             .arg(label), false,
                         QStringLiteral("outcome=%1").arg(outcomeValue.toString()));
        }
    }

    report.check(QStringLiteral("menu item census is complete"),
                 itemCount == 15, QStringLiteral("items=%1").arg(itemCount));
    report.check(QStringLiteral("every ACTS item is enabled"),
                 disabledActs == 0,
                 QStringLiteral("disabled_acts=%1").arg(disabledActs));
    report.check(QStringLiteral("every DISCLOSES item has a non-empty reason"),
                 missingReasons == 0,
                 QStringLiteral("missing_reasons=%1").arg(missingReasons));
    report.check(QStringLiteral("no DISCLOSES item is enabled"),
                 enabledDiscloses == 0,
                 QStringLiteral("enabled_discloses=%1").arg(enabledDiscloses));
    qInfo().noquote() << QStringLiteral("SELFTEST_MENUS_SUMMARY:")
                      << QStringLiteral("items=%1 acts=%2 discloses=%3")
                             .arg(itemCount).arg(actsCount).arg(disclosesCount);
    delete created;
    return report.finish();
}

// Compiled fixture for the three remaining named dock apps. It proves that
// the exact frozen label reaches the single GIO bridge and that a refusal is
// visible in the launcher footer. A hostile lookalike label is refused before
// the launcher is touched and never changes the user-visible status.
// ---- Compiled fixture: one action and one log line per dock tile ---------
// Drives the real path: it invokes the tile's own `clicked` handler, so the
// frozen DockTile QML, the QML delegate branch and every host connection run
// exactly as they do for a pointer click. Nothing here calls a bridge slot
// directly, and no expectation is derived from the source text.
static QStringList *g_dockActivationCapture = nullptr;
static QtMessageHandler g_previousMessageHandler = nullptr;

static void captureDockActivation(QtMsgType type,
                                  const QMessageLogContext &context,
                                  const QString &message)
{
    if (g_dockActivationCapture
            && message.startsWith(QStringLiteral("CANOPY_DOCK_ACTIVATED")))
        g_dockActivationCapture->append(message);
    if (g_previousMessageHandler)
        g_previousMessageHandler(type, context, message);
    else
        fprintf(stderr, "%s\n", qPrintable(message));
}

// The Files tile is a toggle, so a line that says only "preview" reports no
// direction and cannot be checked against the screen. This fixture clicks it
// twice and requires each line to name the state the view is in *after* the
// click, with the view actually changing in between. A relay that logged a
// constant word, or read the property before the delegate's toggle ran, fails
// here instead of in a screenshot nobody diffed.
static bool runFilesPreviewStateFixture(QQuickWindow *window,
                                        QStringList &captured)
{
    QQuickItem *tile = findDockTile(window->contentItem(),
                                    QStringLiteral("Files"));
    QObject *view = findVisualItem(window->contentItem(),
                                   QStringLiteral("canopyPreviewWindow"));
    if (!tile || !view) {
        // An absent Files surface is the main loop's refused:no_preview case;
        // this fixture only judges the reporting of a working toggle.
        qInfo().noquote() << "DOCK_FILES_PREVIEW_STATE_SKIPPED: no Files view";
        return true;
    }
    const QRegularExpression lineFormat(QStringLiteral(
        "^CANOPY_DOCK_ACTIVATED \"Files\" preview (opened|closed)$"));
    bool ok = true;
    int checked = 0;
    for (int step = 0; step < 2; ++step) {
        const bool before = view->property("visible").toBool();
        captured.clear();
        if (!QMetaObject::invokeMethod(tile, "clicked", Qt::DirectConnection)) {
            qCritical() << "DOCK_FILES_PREVIEW_STATE_FAIL: tile not clickable";
            return false;
        }
        QCoreApplication::processEvents();
        const bool after = view->property("visible").toBool();
        const QString want = after ? QStringLiteral("opened")
                                   : QStringLiteral("closed");
        if (after == before) {
            qCritical().noquote()
                << "DOCK_FILES_PREVIEW_STATE_FAIL: click did not toggle the view";
            ok = false;
            continue;
        }
        if (captured.size() != 1) {
            qCritical().noquote()
                << "DOCK_FILES_PREVIEW_STATE_FAIL: expected one line, got"
                << captured.size();
            ok = false;
            continue;
        }
        const QRegularExpressionMatch match = lineFormat.match(captured.first());
        if (!match.hasMatch()) {
            qCritical().noquote()
                << "DOCK_FILES_PREVIEW_STATE_FAIL: line does not name a state"
                << captured.first();
            ok = false;
            continue;
        }
        if (match.captured(1) != want) {
            qCritical().noquote()
                << "DOCK_FILES_PREVIEW_STATE_FAIL: reported"
                << match.captured(1) << "but the view is" << want;
            ok = false;
            continue;
        }
        ++checked;
        qInfo().noquote() << "DOCK_FILES_PREVIEW_STATE_OK" << want;
    }
    return ok && checked == 2;
}

static bool runDockActivationFixture(QQuickWindow *window,
                                     SystemAppLauncher &launcher,
                                     DockDisclosure *disclosure)
{
    if (!window)
        return false;
    QStringList captured;
    g_dockActivationCapture = &captured;
    g_previousMessageHandler = qInstallMessageHandler(captureDockActivation);

    // family: launch = launched or a named refusal; browser = launched, the
    // in-window catalogue (preview) or a named refusal; preview/panel = exactly
    // that; location = preview or a named refusal (Trash).
    struct Expectation {
        const char *name;
        const char *family;
    };
    static const Expectation expectations[] = {
        {"Browser", "browser"}, {"Mail", "launch"},    {"Files", "preview"},
        {"Calendar", "launch"}, {"Photos", "launch"},  {"Music", "launch"},
        {"Terminal", "launch"}, {"Settings", "panel"}, {"Trash", "location"},
    };

    const QRegularExpression lineFormat(
        QStringLiteral("^CANOPY_DOCK_ACTIVATED \"([^\"]+)\" (\\S+)(?: (.*))?$"));
    bool ok = true;
    int checked = 0;
    int withheld = 0;
    for (const Expectation &expectation : expectations) {
        const QString name = QString::fromLatin1(expectation.name);
        const QString family = QString::fromLatin1(expectation.family);
        QQuickItem *tile = findDockTile(window->contentItem(), name);
        if (!tile) {
            // Two different absences. Trash is simply not part of the approved
            // composition. A program tile the dock withheld must carry the
            // launcher's reason, or the omission is silent and this fixture
            // would count a missing destination as a pass.
            const SystemAppLauncher::Refusal refusal = launcher.refusalFor(name);
            if (refusal == SystemAppLauncher::Refusal::NotInstalled
                    || refusal == SystemAppLauncher::Refusal::HiddenEntry) {
                ++withheld;
                qInfo().noquote() << "DOCK_ACTIVATION_TILE_WITHHELD" << name
                                  << SystemAppLauncher::refusalToken(refusal);
            } else {
                qInfo().noquote() << "DOCK_ACTIVATION_TILE_SKIPPED" << name;
            }
            continue;
        }
        if (disclosure)
            disclosure->dismiss();
        if (QObject *overlay = findVisualItem(
                window->contentItem(), QStringLiteral("canopyApplicationLauncher")))
            overlay->setProperty("selectionMessage", QString());
        captured.clear();
        if (!QMetaObject::invokeMethod(tile, "clicked", Qt::DirectConnection)) {
            qCritical().noquote()
                << "DOCK_ACTIVATION_FIXTURE_FAIL: tile not clickable" << name;
            ok = false;
            continue;
        }
        QCoreApplication::processEvents();
        if (captured.size() != 1) {
            qCritical().noquote()
                << "DOCK_ACTIVATION_FIXTURE_FAIL: expected one line, got"
                << captured.size() << "for" << name;
            ok = false;
            continue;
        }
        const QRegularExpressionMatch match = lineFormat.match(captured.first());
        if (!match.hasMatch()) {
            qCritical().noquote()
                << "DOCK_ACTIVATION_FIXTURE_FAIL: malformed line" << captured.first();
            ok = false;
            continue;
        }
        const QString loggedTile = match.captured(1);
        const QString outcome = match.captured(2);
        if (loggedTile != name) {
            qCritical().noquote()
                << "DOCK_ACTIVATION_FIXTURE_FAIL: wrong tile" << loggedTile
                << "for" << name;
            ok = false;
            continue;
        }
        bool familyMatches = false;
        if (family == QStringLiteral("launch"))
            // `focused` is an activation, not a refusal: a click on a running
            // application reports the raise attempt in the same one-line
            // vocabulary (#1121). Liveness is tested before launch, so this
            // token can only appear where a window already existed.
            // `requested` is the launch whose entry named no program to watch:
            // a request that may well have opened, so it is allowed wherever a
            // launch is, and it is never a refusal.
            familyMatches = outcome == QStringLiteral("launched")
                    || outcome == QStringLiteral("focused")
                    || outcome == QStringLiteral("requested")
                    || outcome.startsWith(QStringLiteral("refused:"));
        else if (family == QStringLiteral("browser"))
            familyMatches = outcome == QStringLiteral("launched")
                    || outcome == QStringLiteral("preview")
                    || outcome == QStringLiteral("requested")
                    || outcome.startsWith(QStringLiteral("refused:"));
        else if (family == QStringLiteral("location"))
            familyMatches = outcome == QStringLiteral("preview")
                    || outcome.startsWith(QStringLiteral("refused:"));
        else
            familyMatches = outcome == family;
        if (!familyMatches) {
            qCritical().noquote()
                << "DOCK_ACTIVATION_FIXTURE_FAIL: outcome" << outcome
                << "not allowed for" << name;
            ok = false;
            continue;
        }
        // An in-window outcome must actually show that surface: the catalogue
        // overlay for Browser. A log line alone is not "it leads somewhere".
        if (name == QStringLiteral("Browser")
                && outcome == QStringLiteral("preview")) {
            QObject *catalogue = findVisualItem(
                window->contentItem(),
                QStringLiteral("canopyApplicationLauncher"));
            if (!catalogue || !catalogue->property("opened").toBool()) {
                qCritical()
                    << "DOCK_ACTIVATION_FIXTURE_FAIL: catalogue did not open";
                ok = false;
                continue;
            }
        }
        // `requested` is neither a start nor a failure: the request left the
        // process and the entry named no program to watch. A card here would
        // tell the person their launch failed while it may well be on screen,
        // so the fixture rejects any surface for it.
        if (outcome == QStringLiteral("requested")) {
            QObject *overlay = findVisualItem(
                window->contentItem(),
                QStringLiteral("canopyApplicationLauncher"));
            const bool launcherOpened = overlay
                    && overlay->property("opened").toBool();
            if (launcherOpened || (disclosure && disclosure->isOpen())) {
                qCritical().noquote()
                    << "DOCK_ACTIVATION_FIXTURE_FAIL: an unobservable request"
                    << "showed a surface for" << name;
                ok = false;
                continue;
            }
        }
        // A refusal must reach the user on the ONE dock refusal surface: the
        // dock's own status card, naming the tile that refused. The launcher
        // footer is never accepted here - that split was the defect.
        if (outcome.startsWith(QStringLiteral("refused:"))) {
            QObject *overlay = findVisualItem(
                window->contentItem(),
                QStringLiteral("canopyApplicationLauncher"));
            const bool launcherOpened = overlay
                    && overlay->property("opened").toBool();
            const bool cardNamesTile = disclosure && disclosure->isOpen()
                    && disclosure->message().contains(name);
            if (!cardNamesTile || launcherOpened) {
                qCritical().noquote()
                    << "DOCK_ACTIVATION_FIXTURE_FAIL: refusal not visible for"
                    << name << "outcome" << outcome;
                ok = false;
                continue;
            }
        }
        ++checked;
        qInfo().noquote() << "DOCK_ACTIVATION_TILE_OK" << name << outcome;
    }

    if (ok && !runFilesPreviewStateFixture(window, captured))
        ok = false;

    g_dockActivationCapture = nullptr;
    qInstallMessageHandler(g_previousMessageHandler);
    g_previousMessageHandler = nullptr;
    if (!ok)
        return false;
    if (checked == 0) {
        qCritical() << "DOCK_ACTIVATION_FIXTURE_FAIL: no dock tile was reached";
        return false;
    }
    qInfo().noquote() << "DOCK_ACTIVATION_FIXTURE_PASS: one logged outcome for"
                      << checked << "dock tiles"
                      << QStringLiteral("(%1 withheld with a reason)").arg(withheld);
    return true;
}

// Compiled fixture for the Files sidebar's Trash row. It drives the row's own
// `clicked` handler, so the delegate branch, the model gate and the status
// line all run as they do for a pointer click. Before the real click it
// manufactures the outcome this replaced - the row highlighted and the heading
// naming Trash while the listing is still the home folder - and proves this
// fixture's own check rejects it. A check that cannot fail proves nothing.
static bool runFilesTrashRowFixture(QQuickWindow *window)
{
    if (!window)
        return false;
    QQuickItem *preview = findVisualItem(window->contentItem(),
                                         QStringLiteral("canopyPreviewWindow"));
    QQuickItem *row = findVisualItem(window->contentItem(),
                                     QStringLiteral("canopySidebarRow_Trash"));
    QQuickItem *heading = findVisualItem(window->contentItem(),
                                         QStringLiteral("canopyPreviewHeading"));
    QQuickItem *status = findVisualItem(window->contentItem(),
                                        QStringLiteral("canopyPreviewStatus"));
    if (!preview || !row || !heading || !status) {
        qCritical() << "TRASH_ROW_FIXTURE_FAIL: row, heading or status missing";
        return false;
    }
    preview->setProperty("visible", true);
    if (!QMetaObject::invokeMethod(preview, "navigateSection",
                                   Qt::DirectConnection,
                                   Q_ARG(QVariant, QStringLiteral("Home")))) {
        qCritical() << "TRASH_ROW_FIXTURE_FAIL: section entry point missing";
        return false;
    }
    QCoreApplication::processEvents();
    const QString homePath = preview->property("homePath").toString();
    if (preview->property("currentPath").toString() != homePath) {
        qCritical() << "TRASH_ROW_FIXTURE_FAIL: could not start at home";
        return false;
    }
    const QString trashPath = preview->property("trashPath").toString();

    // One predicate for the control and the real click: after a Trash click
    // the user is either inside the trash folder under a heading that says so,
    // or still where they were with a sentence that names Trash. A row that
    // says Trash over a different folder is the defect being closed.
    auto honestOutcome = [&]() {
        const QString path = preview->property("currentPath").toString();
        const QString title = heading->property("text").toString();
        const QString line = status->property("text").toString();
        if (!trashPath.isEmpty() && path.startsWith(trashPath))
            return title == QStringLiteral("Trash");
        return path == homePath
            && title != QStringLiteral("Trash")
            && line.startsWith(QStringLiteral("Trash — "));
    };

    preview->setProperty("currentSection", QStringLiteral("Trash"));
    QCoreApplication::processEvents();
    const bool controlRejected = !honestOutcome();
    preview->setProperty("currentSection", QStringLiteral("Home"));
    preview->setProperty("sectionStatus", QString());
    QCoreApplication::processEvents();
    if (!controlRejected) {
        qCritical() << "TRASH_ROW_FIXTURE_FAIL: check accepts the old lie";
        return false;
    }

    if (!QMetaObject::invokeMethod(row, "clicked", Qt::DirectConnection)) {
        qCritical() << "TRASH_ROW_FIXTURE_FAIL: sidebar row not clickable";
        return false;
    }
    QCoreApplication::processEvents();
    if (!honestOutcome()) {
        qCritical().noquote()
            << "TRASH_ROW_FIXTURE_FAIL: heading"
            << heading->property("text").toString()
            << "over" << preview->property("currentPath").toString()
            << "saying" << status->property("text").toString();
        return false;
    }
    qInfo().noquote()
        << "SELF_TEST_PASS: Trash row leads to"
        << ((!trashPath.isEmpty()
             && preview->property("currentPath").toString().startsWith(trashPath))
                ? QStringLiteral("the trash folder")
                : QStringLiteral("a refusal that names the missing trash folder"));
    qInfo() << "TRASH_ROW_FIXTURE_PASS: one click, one honest outcome";
    return true;
}

// Compiled fixture for the dock card's queue. Two refusals inside one dwell
// window are the case that used to erase a message: before the queue, a second
// show() painted over the first and the leftover 9s timer then hid whatever
// was on screen. Here the dwell is shortened so the fixture can watch the
// hand-over: the first message keeps its full turn, the second is shown after
// it, and both name their own tile.
static bool runDockDisclosureQueueFixture(DockDisclosure *disclosure)
{
    if (!disclosure)
        return false;
    disclosure->dismiss();
    const int dwell = 200;
    disclosure->setDwellMs(dwell);
    const QString first = QStringLiteral("Terminal unavailable — no terminal program found");
    const QString second = QStringLiteral("Mail could not be launched");
    disclosure->show(first);
    disclosure->show(second);
    if (!disclosure->isOpen()
            || !disclosure->message().contains(QStringLiteral("Terminal"))
            || disclosure->pending() != 1) {
        qCritical() << "DOCK_DISCLOSURE_QUEUE_FAIL:"
                    << "the second refusal erased the first";
        return false;
    }
    // Let the first message finish its turn, then read the card again.
    QEventLoop waiting;
    QTimer::singleShot(dwell + dwell / 2, &waiting, &QEventLoop::quit);
    waiting.exec();
    if (!disclosure->isOpen()
            || !disclosure->message().contains(QStringLiteral("Mail"))
            || disclosure->pending() != 0) {
        qCritical() << "DOCK_DISCLOSURE_QUEUE_FAIL:"
                    << "the queued refusal never had its turn";
        return false;
    }
    // And the card still closes itself: the queue never becomes chrome.
    QEventLoop draining;
    QTimer::singleShot(dwell * 2, &draining, &QEventLoop::quit);
    draining.exec();
    if (disclosure->isOpen()) {
        qCritical() << "DOCK_DISCLOSURE_QUEUE_FAIL: the card never closed";
        return false;
    }
    qInfo() << "DOCK_DISCLOSURE_QUEUE_PASS: two refusals in a row, both shown,"
               " each naming its tile";
    return true;
}

static bool runRemainingDockFixture(QQuickWindow *window,
                                    SystemAppLauncher &launcher,
                                    DockDisclosure *disclosure,
                                    const QString &name, bool statusCase)
{
    if (!window || !RemainingDockLaunchBridge::isRemainingDockName(name))
        return false;
    const QString tag = name.toUpper();
    const bool installed = launcher.canLaunch(name);
    if (statusCase && installed) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: status case needs no app";
        return false;
    }
    if (!statusCase && !installed) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: GIO app unavailable";
        return false;
    }
    auto *tile = findDockTile(window->contentItem(), name);
    auto *overlay = findVisualItem(window->contentItem(),
                                   QStringLiteral("canopyApplicationLauncher"));
    auto *status = findVisualItem(window->contentItem(),
                                  QStringLiteral("canopyLauncherStatus"));
    if (!tile || !overlay || !status) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: frozen dock or footer missing";
        return false;
    }
    const QString initialStatus = status->property("text").toString();
    const QString hostile = name + QStringLiteral(";echo bad");
    if (!QMetaObject::invokeMethod(tile, "activated", Qt::DirectConnection,
                                   Q_ARG(QString, hostile))) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: signal not invokable";
        return false;
    }
    QCoreApplication::processEvents();
    if (overlay->property("opened").toBool()
            || status->property("text").toString() != initialStatus) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: unknown action accepted";
        return false;
    }
    if (!QMetaObject::invokeMethod(tile, "activated", Qt::DirectConnection,
                                   Q_ARG(QString, name))) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: dock activation failed";
        return false;
    }
    QCoreApplication::processEvents();
    if (statusCase) {
        // The refusal must be named on the dock card and must not open the
        // launcher: one surface for every dock tile.
        const bool launcherOpened = overlay->property("opened").toBool();
        const bool cardNamesTile = disclosure && disclosure->isOpen()
                && disclosure->message().contains(name);
        if (launcherOpened || !cardNamesTile) {
            qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: refusal not visible";
            return false;
        }
        const QString marker = tag + QStringLiteral("_DOCK_STATUS_FIXTURE_PASS");
        qInfo() << qPrintable(marker) << "refusal named on the dock status card";
    } else {
        if (overlay->property("opened").toBool()
                || status->property("text").toString() != initialStatus) {
            qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: launch reported a refusal";
            return false;
        }
        const QString marker = tag + QStringLiteral("_DOCK_LAUNCH_FIXTURE_PASS");
        qInfo() << qPrintable(marker) << "dock signal reached GIO service";
    }
    QTimer::singleShot(0, QCoreApplication::instance(), &QCoreApplication::quit);
    return true;
}

static QStringList *g_terminalOutcomeMessages = nullptr;

static void captureTerminalOutcome(QtMsgType type,
                                   const QMessageLogContext &context,
                                   const QString &message)
{
    Q_UNUSED(type);
    if (g_terminalOutcomeMessages)
        g_terminalOutcomeMessages->append(message);
    // Host lines are forwarded, not only the warnings: the CI step greps the
    // activation line out of this stream and that line is qInfo. Qt's own QML
    // chatter is dropped, it carries no outcome and is not this fixture's
    // evidence.
    if (message.startsWith(QStringLiteral("CANOPY_")))
        fprintf(stderr, "%s\n", qPrintable(message));
}

// Compiled fixture for the Terminal dock tile. It proves the two things the
// old launcher-footer path could not:
//
//   * with no terminal on PATH, the click reports the honest probe reason on
//     the dock status line and never opens the application launcher;
//   * with a real executable terminal on PATH, the probe resolves it, starts
//     it (argv empty: the marker script receives no argument) and reports
//     success.
//
// PATH is isolated inside the fixture, so the outcome is a property of this
// code rather than of whatever the build host happens to have installed.
#ifdef Q_OS_WIN
// Batch files are parsed line by line and need CR LF; keeping the pair in one
// constant avoids an escape sequence in each write().
static const QByteArray kBatchLineEnd(QByteArrayLiteral("\r\n"));
#endif

static bool runTerminalDockFixture(QQuickWindow *window,
                                   SystemAppLauncher &launcher,
                                   TerminalBackend &backend,
                                   DockDisclosure *disclosure,
                                   bool statusCase)
{
    if (!window || !launcher.isEnabled() || !backend.isEnabled())
        return false;
    const QString name = QStringLiteral("Terminal");
    auto *tile = findDockTile(window->contentItem(), name);
    auto *overlay = findVisualItem(window->contentItem(),
                                   QStringLiteral("canopyApplicationLauncher"));
    auto *status = findVisualItem(window->contentItem(),
                                  QStringLiteral("canopyLauncherStatus"));
    if (!tile || !overlay || !status) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: frozen dock or footer missing";
        return false;
    }
    const QString initialStatus = status->property("text").toString();
    if (!QMetaObject::invokeMethod(tile, "activated", Qt::DirectConnection,
                                   Q_ARG(QString, name + QStringLiteral(";echo bad")))) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: signal not invokable";
        return false;
    }
    QCoreApplication::processEvents();
    if (overlay->property("opened").toBool()
            || status->property("text").toString() != initialStatus) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: unknown action accepted";
        return false;
    }
    if (!statusCase) {
        // GIO fallback case. PATH is isolated first so the probe cannot win by
        // accident on a host that happens to install a terminal: this case is
        // about what the *GIO* route can prove. The CI desktop entry's Exec is
        // a wrapper that touches a marker and exits, so the program it names
        // is gone when the observation window closes: the route may not call
        // that `launched`, and the click must carry the unverified card
        // instead. A GIO launch whose process IS still there earns `launched`
        // and no card -- that is the same window, with a different outcome.
        const QString isolated = QDir::temp().filePath(
            QStringLiteral("canopy-terminal-probe-none"));
        QDir().mkpath(isolated);
        qputenv("PATH", isolated.toLocal8Bit());
        if (!launcher.canLaunch(name)) {
            qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: no GIO terminal entry";
            return false;
        }
        QStringList messages;
        g_terminalOutcomeMessages = &messages;
        QtMessageHandler previous = qInstallMessageHandler(captureTerminalOutcome);
        disclosure->dismiss();
        const bool clicked = QMetaObject::invokeMethod(
            tile, "activated", Qt::DirectConnection, Q_ARG(QString, name));
        QCoreApplication::processEvents();
        g_terminalOutcomeMessages = nullptr;
        qInstallMessageHandler(previous);
        if (!clicked) {
            qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: dock activation failed";
            return false;
        }
        if (overlay->property("opened").toBool()
                || status->property("text").toString() != initialStatus) {
            qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: launcher used as error surface";
            return false;
        }
        // The GIO route reports acceptance and no pid. Whether a live process
        // matched the entry's own name is a property of the host, so this case
        // does not pin `requested` against `launched`: it pins the one thing
        // that must never happen. An accepted launch shows NO failure card,
        // because the application may well be on screen -- the card here was
        // the defect this case exists to keep closed.
        if (disclosure && disclosure->isOpen()) {
            qCritical().noquote()
                << "TERMINAL_DOCK_FIXTURE_FAIL: an accepted GIO launch showed a card:"
                << disclosure->message();
            return false;
        }
        QString activationLine;
        for (const QString &message : messages) {
            if (message.startsWith(QStringLiteral("CANOPY_DOCK_ACTIVATED")))
                activationLine = message;
        }
        if (!activationLine.endsWith(QStringLiteral("requested"))
                && !activationLine.endsWith(QStringLiteral("launched"))) {
            qCritical().noquote()
                << "TERMINAL_DOCK_FIXTURE_FAIL: an accepted GIO launch claimed"
                << activationLine;
            return false;
        }
        qInfo().noquote()
            << "TERMINAL_DOCK_GIO_NO_CARD_FIXTURE_PASS:" << activationLine;
    }

    const QString emptyPath = QDir::temp().filePath(
        QStringLiteral("canopy-terminal-probe-none"));
    QDir().mkpath(emptyPath);
    qputenv("PATH", emptyPath.toLocal8Bit());
    if (backend.available()) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: probe found a terminal in an empty PATH";
        return false;
    }
    const QString reason = backend.reason();
    if (!reason.contains(QStringLiteral("No terminal program found"))
            || !reason.contains(QStringLiteral("konsole"))) {
        qCritical().noquote()
            << "TERMINAL_DOCK_FIXTURE_FAIL: reason does not name the probe:"
            << reason;
        return false;
    }
    QStringList statusMessages;
    g_terminalOutcomeMessages = &statusMessages;
    QtMessageHandler previousStatusHandler = qInstallMessageHandler(captureTerminalOutcome);
    if (!QMetaObject::invokeMethod(tile, "activated", Qt::DirectConnection,
                                   Q_ARG(QString, name))) {
        g_terminalOutcomeMessages = nullptr;
        qInstallMessageHandler(previousStatusHandler);
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: dock activation failed";
        return false;
    }
    QCoreApplication::processEvents();
    g_terminalOutcomeMessages = nullptr;
    qInstallMessageHandler(previousStatusHandler);
    if (overlay->property("opened").toBool()
            || status->property("text").toString() != initialStatus) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: launcher used as error surface";
        return false;
    }
    // The PATH probe can find no terminal while a system desktop entry still
    // exists. The authorized observation semantics report that click only as
    // `requested`, with no failure card: an accepted request may have opened
    // the app. The load-bearing properties remain that the probe reason is
    // honest and that nobody escalates `requested` into `launched`.
    if (disclosure && disclosure->isOpen()) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: accepted request showed a card";
        return false;
    }
    QString statusActivation;
    for (const QString &message : statusMessages) {
        if (message.startsWith(QStringLiteral("CANOPY_DOCK_ACTIVATED")))
            statusActivation = message;
    }
    if (!statusActivation.endsWith(QStringLiteral("requested"))) {
        qCritical().noquote()
            << "TERMINAL_DOCK_FIXTURE_FAIL: unavailable path claimed" << statusActivation;
        return false;
    }
    qInfo() << "TERMINAL_DOCK_STATUS_FIXTURE_PASS: request observed without a card";

    // Present case: one real, executable terminal binary on PATH. The probe
    // must resolve it, and the detached spawn must run it with no argument.
    const QString marker = QDir::temp().filePath(
        QStringLiteral("canopy-terminal-probe-marker"));
    const QString scriptDir = QDir::temp().filePath(
        QStringLiteral("canopy-terminal-probe-bin"));
    QFile::remove(marker);
    QDir().mkpath(scriptDir);
#ifdef Q_OS_WIN
    // The probe is deployed on Linux; the native suffix keeps this fixture
    // runnable on a Windows build host (same rule as fileNamesFor).
    const QString scriptName = QStringLiteral("konsole.bat");
#else
    const QString scriptName = QStringLiteral("konsole");
#endif
    const QString scriptPath = scriptDir + QLatin1Char('/') + scriptName;
    QFile script(scriptPath);
    if (!script.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: cannot write fake terminal";
        return false;
    }
#ifdef Q_OS_WIN
    script.write("@echo off");
    script.write(kBatchLineEnd);
    script.write("type nul > \"");
    script.write(marker.toLocal8Bit());
    script.write("\"");
    script.write(kBatchLineEnd);
    // Outlive the observation window so this case proves `started`.
    script.write("ping -n 3 127.0.0.1 >nul");
    script.write(kBatchLineEnd);
#else
    // No external command: `touch` would itself need PATH, and PATH here is the
    // isolated fixture directory. `: > file` is a shell redirection.
    script.write("#!/bin/sh\n");
    script.write(": > \"");
    script.write(marker.toLocal8Bit());
    script.write("\"\n");
    // Outlive the observation window so this case proves `started`.
    // The isolated PATH has no coreutils; use an absolute interpreter path so
    // the fixture outlives the observation window without relying on PATH.
    script.write("exec /usr/bin/python3 -c 'import time; time.sleep(2)'\n");
#endif
    script.close();
    QFile::setPermissions(scriptPath,
                          QFileDevice::ReadOwner | QFileDevice::WriteOwner
                          | QFileDevice::ExeOwner | QFileDevice::ReadGroup
                          | QFileDevice::ExeGroup | QFileDevice::ReadOther
                          | QFileDevice::ExeOther);
    qputenv("PATH", (scriptDir + QDir::listSeparator() + emptyPath).toLocal8Bit());
    if (!backend.available()
            || !backend.backendLabel().startsWith(QStringLiteral("konsole"))) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: probe missed a present terminal";
        return false;
    }
    const LaunchOutcome observed = backend.open();
    if (!observed.started() || observed.pid <= 0) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: present terminal not observed alive";
        return false;
    }
    for (int attempt = 0; attempt < 40 && !QFile::exists(marker); ++attempt) {
        QThread::msleep(50);
        QCoreApplication::processEvents();
    }
    if (!QFile::exists(marker)) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: probed terminal did not run";
        return false;
    }
    QFile::remove(marker);
    QFile::remove(scriptPath);
    QDir().rmdir(scriptDir);
    qInfo() << "TERMINAL_DOCK_PROBE_FIXTURE_PASS: present terminal resolved and started";
    return true;
}

// Compiled fixture for the one thing the old bool could not tell apart: a
// spawned child that is still there versus one that was gone before the click
// finished. It drives the REAL tile signal and reads the REAL activation line.
//
//   * exit-now child  -> `refused:launch_unverified` AND the dock card naming
//                        Terminal, never `launched`;
//   * surviving child -> `launched` and no card.
//
// The child is a throwaway `konsole` script on an isolated PATH: no real
// terminal, no desktop entry and no display is involved, so the outcome is a
// property of this code rather than of the build host.
// The throwaway terminal's file name, with the suffix this host's probe will
// try: `konsole` on a POSIX host, `konsole.bat` on Windows.
static QString fakeTerminalPath(const QString &directory)
{
#ifdef Q_OS_WIN
    return directory + QStringLiteral("/konsole.bat");
#else
    return directory + QStringLiteral("/konsole");
#endif
}

static bool writeFakeTerminalScript(const QString &directory, bool survive)
{
    QDir().mkpath(directory);
    const QString path = fakeTerminalPath(directory);
#ifdef Q_OS_WIN
    QByteArray body("@echo off");
    body += kBatchLineEnd;
    if (survive) {
        // PATH is the throwaway directory, so the delay must be an absolute
        // system binary; `ping` alone would not resolve and the child would
        // exit at once, which is the other fixture.
        QString systemRoot = qEnvironmentVariable("SystemRoot");
        if (systemRoot.isEmpty())
            systemRoot = QStringLiteral("C:/Windows");
        body += "\"";
        body += QDir::toNativeSeparators(
                    systemRoot + QStringLiteral("/System32/ping.exe"))
                    .toLocal8Bit();
        body += "\" -n 3 127.0.0.1 >nul";
        body += kBatchLineEnd;
    }
#else
    QByteArray body("#!/bin/sh\n");
    if (survive)
        body += "sleep 2\n";
#endif
    // Reuse an identical script rather than rewriting it, so a rerun does not
    // depend on how long this host takes to start a freshly written file. What
    // the case needs is a child that does no work and exits at once; anything
    // that delays its *start* would make it look alive at the check and turn a
    // product bug into a host artefact.
    QFile existing(path);
    if (existing.open(QIODevice::ReadOnly) && existing.readAll() == body) {
        existing.close();
        return true;
    }
    existing.close();
    QFile script(path);
    if (!script.open(QIODevice::WriteOnly | QIODevice::Truncate))
        return false;
    script.write(body);
    script.close();
#ifndef Q_OS_WIN
    QFile::setPermissions(path,
                          QFileDevice::ReadOwner | QFileDevice::WriteOwner
                          | QFileDevice::ExeOwner | QFileDevice::ReadGroup
                          | QFileDevice::ExeGroup | QFileDevice::ReadOther
                          | QFileDevice::ExeOther);
#endif
    return true;
}

static bool runTerminalDockOutcomeFixture(QQuickWindow *window,
                                          DockDisclosure *disclosure,
                                          bool survive)
{
    if (!window || !disclosure)
        return false;
    const QString name = QStringLiteral("Terminal");
    auto *tile = findDockTile(window->contentItem(), name);
    if (!tile) {
        qCritical() << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: no Terminal tile";
        return false;
    }
    const QString directory = QDir::temp().filePath(
        survive ? QStringLiteral("canopy-terminal-survive-bin")
                : QStringLiteral("canopy-terminal-exit-bin"));
    if (!writeFakeTerminalScript(directory, survive)) {
        qCritical() << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: cannot write fake terminal";
        return false;
    }
    // Only the throwaway directory is searched, so the case is a property of
    // this code and not of whatever the build host has installed.
    qputenv("PATH", directory.toLocal8Bit());
    if (!TerminalBackend(true).available()) {
        qCritical() << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: probe missed the fixture";
        return false;
    }

    QStringList messages;
    g_terminalOutcomeMessages = &messages;
    QtMessageHandler previous = qInstallMessageHandler(captureTerminalOutcome);
    disclosure->dismiss();
    const bool clicked = QMetaObject::invokeMethod(
        tile, "activated", Qt::DirectConnection, Q_ARG(QString, name));
    QCoreApplication::processEvents();
    g_terminalOutcomeMessages = nullptr;
    qInstallMessageHandler(previous);
    QDir(directory).removeRecursively();

    if (!clicked) {
        qCritical() << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: dock activation failed";
        return false;
    }
    QStringList dockLines;
    for (const QString &message : messages) {
        if (message.startsWith(QStringLiteral("CANOPY_DOCK_ACTIVATED")))
            dockLines.append(message);
    }
    if (dockLines.size() != 1) {
        qCritical().noquote()
            << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: expected one activation line, got"
            << dockLines.size();
        return false;
    }
    const QString expected = survive ? QStringLiteral("launched")
                                     : QStringLiteral("refused:launch_unverified");
    const QString line = QStringLiteral("CANOPY_DOCK_ACTIVATED \"Terminal\" ") + expected;
    if (dockLines.first() != line) {
        qCritical().noquote() << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: got"
                              << dockLines.first() << "expected" << line;
        return false;
    }
    // The dock token must be backed by the backend's own observation, not by a
    // second, independent guess.
    const QString backendToken = survive
        ? QStringLiteral("CANOPY_TERMINAL_LAUNCH_OBSERVED")
        : QStringLiteral("CANOPY_TERMINAL_LAUNCH_UNVERIFIED");
    bool sawBackendToken = false;
    for (const QString &message : messages) {
        if (message.startsWith(backendToken))
            sawBackendToken = true;
    }
    if (!sawBackendToken) {
        qCritical().noquote()
            << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: backend never logged"
            << backendToken;
        return false;
    }
    if (survive) {
        if (disclosure->isOpen()) {
            qCritical() << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: an observed start showed a card";
            return false;
        }
    } else if (!disclosure->isOpen() || !disclosure->message().contains(name)) {
        qCritical() << "TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL: unverified launch said nothing";
        return false;
    }
    qInfo().noquote() << "TERMINAL_DOCK_OUTCOME_FIXTURE_PASS" << expected;
    return true;
}

static int countReadyFolderTiles(QQuickItem *parent) {
    if (!parent)
        return 0;
    int ready = parent->objectName() == QStringLiteral("canopyFolderTile")
                && parent->property("imageReady").toBool() ? 1 : 0;
    for (QQuickItem *child : parent->childItems())
        ready += countReadyFolderTiles(child);
    return ready;
}

// The dock's population bridge. Main.qml must not touch the launcher - native
// launch code and the launcher's own questions stay in LauncherOverlay - so the
// dock asks this one narrow, read-only object instead. It answers with the
// launcher's own predicate and with DockRefusalText's own sentence, so the dock
// cannot invent a second wording for the same five conditions.
class DockPopulationBridge : public QObject {
    Q_OBJECT
public:
    explicit DockPopulationBridge(SystemAppLauncher *launcher,
                                  QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher) {}

    // False only when this machine has no destination for the label. The
    // in-window surfaces are Classic's own and always offered; a launcher that
    // cannot see the desktop registry answers true.
    Q_INVOKABLE bool offered(const QString &name) const {
        static const QStringList localSurfaces = {
            QStringLiteral("Files"), QStringLiteral("Settings"),
            QStringLiteral("Trash")
        };
        if (localSurfaces.contains(name))
            return true;
        return m_launcher && m_launcher->tileOffered(name);
    }

    Q_INVOKABLE QString withheldSentence(const QString &name) const {
        return m_launcher ? m_launcher->refusalSentence(name)
                          : DockRefusalText::launchRefusal(
                                name, SystemAppLauncher::Refusal::Unsupported);
    }

private:
    SystemAppLauncher *m_launcher = nullptr;
};

// A declared tile the dock withheld is not drawn. Its refusal must still be on
// screen: the dock's capsule carries the launcher's own sentence. A status
// fixture accepts exactly that shape, never a silent absence.
static bool withheldStatusStated(QQuickWindow *window,
                                 const DockPopulationBridge *population,
                                 const QString &name)
{
    if (!window || !population)
        return false;
    auto *capsule = findVisualItem(
        window->contentItem(), QStringLiteral("canopyDockWithheldAffordance"));
    if (!capsule || !capsule->isVisible())
        return false;
    const QString sentence = population->withheldSentence(name);
    return sentence.contains(name);
}

static int countReadyDockTiles(QQuickItem *parent) {
    if (!parent)
        return 0;
    int ready = parent->objectName() == QStringLiteral("canopyDockTile")
                && parent->property("iconReady").toBool() ? 1 : 0;
    for (QQuickItem *child : parent->childItems())
        ready += countReadyDockTiles(child);
    return ready;
}

// The approved composition's declared labels, in dock order. This is the
// contract: every label here has an approved desktop id in SystemAppLauncher's
// closed table. Which of them the dock actually draws is the population
// policy's answer, below.
static QStringList approvedDockLabels()
{
    return {QStringLiteral("Browser"), QStringLiteral("Mail"),
            QStringLiteral("Files"), QStringLiteral("Calendar"),
            QStringLiteral("Photos"), QStringLiteral("Music"),
            QStringLiteral("Terminal"), QStringLiteral("Settings")};
}

static QStringList previewDockLabels()
{
    return {QStringLiteral("Files"), QStringLiteral("Browser"),
            QStringLiteral("Settings"), QStringLiteral("Photos"),
            QStringLiteral("Terminal"), QStringLiteral("Trash")};
}

// The dock's population policy in host terms. Main.qml's dockTileOffered() is
// the renderer's copy; the desktop self-test compares the rendered count
// against this expectation, so the two cannot drift apart silently.
static bool dockTileOfferedByHost(const SystemAppLauncher &launcher,
                                  const QString &name)
{
    // In-window surfaces need no desktop entry: the Files preview, the
    // Settings panel and the Trash location are drawn by Classic itself.
    static const QStringList localSurfaces = {
        QStringLiteral("Files"), QStringLiteral("Settings"),
        QStringLiteral("Trash")
    };
    if (localSurfaces.contains(name))
        return true;
    return launcher.tileOffered(name);
}

static int countOfferedDockTiles(const SystemAppLauncher &launcher,
                                 const QStringList &labels)
{
    int offered = 0;
    for (const QString &name : labels) {
        if (dockTileOfferedByHost(launcher, name))
            ++offered;
    }
    return offered;
}

static QVariant tileProperty(const QObject *object, const QString &name)
{
    return object->property(name.toUtf8().constData());
}

static void setTileProperty(QObject *object, const QString &name,
                            const QVariant &value)
{
    object->setProperty(name.toUtf8().constData(), value);
}

// One short sentence per approved dock label. A screen reader reads this on
// every arrow press, so it names what the tile does, not what the activation
// gate is currently thinking.
static QString dockTileAction(const QString &name)
{
    if (name == QStringLiteral("Browser"))
        return QStringLiteral("opens the web browser");
    if (name == QStringLiteral("Mail"))
        return QStringLiteral("opens the mail application");
    if (name == QStringLiteral("Files"))
        return QStringLiteral("opens the Files preview");
    if (name == QStringLiteral("Calendar"))
        return QStringLiteral("opens the calendar application");
    if (name == QStringLiteral("Photos"))
        return QStringLiteral("opens the photo viewer");
    if (name == QStringLiteral("Music"))
        return QStringLiteral("opens the music player");
    if (name == QStringLiteral("Terminal"))
        return QStringLiteral("opens a terminal");
    if (name == QStringLiteral("Settings"))
        return QStringLiteral("opens the Settings panel in this window");
    return QStringLiteral("opens this application");
}

// Apply trusted state to the frozen DockTile QObjects from the host. No
// visual QML byte is changed: these are dynamic object properties and the
// existing accessibility attached property, updated only on stateChanged.
static void updateDockActivationProperties(QQuickItem *root,
                                           WindowActivationState &state,
                                           QObject *adapter)
{
    if (!root || !adapter)
        return;
    const bool available = adapter->property("indicatorsAvailable").toBool();
    const int sequence = adapter->property("sequence").toInt();
    static const QStringList approved = {
        QStringLiteral("Browser"), QStringLiteral("Mail"),
        QStringLiteral("Files"), QStringLiteral("Calendar"),
        QStringLiteral("Photos"), QStringLiteral("Music"),
        QStringLiteral("Terminal"), QStringLiteral("Settings")
    };
    for (const QString &name : approved) {
        QQuickItem *tile = findDockTile(root, name);
        if (!tile)
            continue;
        const bool running = available && state.isRunning(name);
        const bool active = available && state.isActive(name);
        const QString intent = available
                ? state.resolveActivation(name, QStringLiteral("Canopy"))
                : QStringLiteral("REJECT");
        setTileProperty(tile, QStringLiteral("activationAvailable"), available);
        setTileProperty(tile, QStringLiteral("activationSequence"), sequence);
        setTileProperty(tile, QStringLiteral("windowRunning"), running);
        setTileProperty(tile, QStringLiteral("windowActive"), active);
        setTileProperty(tile, QStringLiteral("activationIntent"), intent);

        // One sentence that says what the tile does. The previous wording
        // described the activation gate ("available to launch", "preview
        // only"), which contradicted eight tiles that really start a program.
        // A stopped tile still names the one fact the gate holds: "no entry on
        // this machine" and "launching is off" are different facts, and the
        // not-installed word is guarded by the launcher opt-in the resolver
        // already reads.
        const QString action = dockTileAction(name);
        QString description = action;
        if (!available)
            description = action + QStringLiteral("; window activation state unavailable");
        else if (active)
            description = action + QStringLiteral("; active window");
        else if (running)
            description = action + QStringLiteral("; window running");
        else if (intent != QStringLiteral("LAUNCH")
                 && intent != QStringLiteral("IGNORE"))
            description = !state.launcherEnabled()
                    ? action + QStringLiteral("; launching is off in this session")
                    : action + QStringLiteral("; no launcher entry in this session");
        QQmlProperty accessibleDescription(
            tile, QStringLiteral("Accessible.description"),
            QQmlEngine::contextForObject(tile));
        if (accessibleDescription.isValid())
            accessibleDescription.write(description);
    }
}

// A rendered launcher must contain actual ready QML Image objects.
// A centered GridView rectangle or successful icon catalog lookup alone
// does not prove that the approved resource decoded.
static int countReadyLauncherImages(QQuickItem *parent) {
    if (!parent)
        return 0;
    int ready = parent->objectName() == QStringLiteral("canopyLauncherIcon")
                && parent->property("imageReady").toBool() ? 1 : 0;
    for (QQuickItem *child : parent->childItems())
        ready += countReadyLauncherImages(child);
    return ready;
}

// The previous tests centered dock tiles but never checked the actual
// launcher's image position relative to its own clickable app button.
// Inspect instantiated Qt Quick geometry at runtime, at each test size.
static bool launcherButtonImagesAreCentered(QQuickItem *item, int *checked) {
    if (!item)
        return false;
    if (item->objectName() == QStringLiteral("canopyLauncherAppButton")) {
        auto *icon = findVisualItem(item, QStringLiteral("canopyLauncherIcon"));
        if (!icon || !icon->isVisible() ||
            !icon->property("imageReady").toBool())
            return false;
        const QPointF imageOrigin = icon->mapToItem(item, QPointF(0, 0));
        const qreal imageMidX = imageOrigin.x() + icon->width() / 2;
        if (qAbs(imageMidX - item->width() / 2) > 0.75 ||
            imageOrigin.y() < -0.75 ||
            imageOrigin.y() + icon->height() > item->height() + 0.75)
            return false;
        ++*checked;
    }
    for (QQuickItem *child : item->childItems())
        if (!launcherButtonImagesAreCentered(child, checked))
            return false;
    return true;
}

static int countVisualItems(QQuickItem *parent, const QString &objectName) {
    if (!parent)
        return 0;
    int count = parent->objectName() == objectName ? 1 : 0;
    for (QQuickItem *child : parent->childItems())
        count += countVisualItems(child, objectName);
    return count;
}

static void collectVisualItems(QQuickItem *parent, const QString &objectName,
                               QVector<QQuickItem *> *found) {
    if (!parent)
        return;
    if (parent->objectName() == objectName)
        found->append(parent);
    for (QQuickItem *child : parent->childItems())
        collectVisualItems(child, objectName, found);
}

// The registered overlay must remain fail closed in the compiled shell:
// four named domains, unknown status, visible unavailable disclosures,
// disabled direct controls, and Settings only when the existing opt-in host
// launcher can actually handle it. This inspects the live QML scene, not
// source strings or a scratch harness.
static bool verifyQuickControlsScene(QQuickItem *content, bool settingsExpected,
                                     QString *reason) {
    auto *overlay = findVisualItem(content, QStringLiteral("canopyQuickControlsOverlay"));
    if (!overlay) {
        *reason = QStringLiteral("registered overlay missing from scene");
        return false;
    }
    if (overlay->property("opened").toBool() || overlay->isVisible()) {
        *reason = QStringLiteral("overlay must start hidden so approved desktop visuals stay unchanged");
        return false;
    }
    if (overlay->property("domainCount").toInt() != 4) {
        *reason = QStringLiteral("expected four quick-control domains");
        return false;
    }
    if (!QMetaObject::invokeMethod(overlay, "openControls", Qt::DirectConnection)) {
        *reason = QStringLiteral("openControls() not invokable");
        return false;
    }
    QCoreApplication::processEvents();
    if (!overlay->property("opened").toBool() || !overlay->isVisible()) {
        *reason = QStringLiteral("overlay did not open");
        return false;
    }
    QVector<QQuickItem *> rows;
    QVector<QQuickItem *> statuses;
    QVector<QQuickItem *> disclosures;
    QVector<QQuickItem *> settingsButtons;
    QVector<QQuickItem *> controlButtons;
    collectVisualItems(content, QStringLiteral("canopyQuickControlRow"), &rows);
    collectVisualItems(content, QStringLiteral("canopyQuickStatus"), &statuses);
    collectVisualItems(content, QStringLiteral("canopyQuickDisclosure"), &disclosures);
    collectVisualItems(content, QStringLiteral("canopyQuickSettingsButton"), &settingsButtons);
    collectVisualItems(content, QStringLiteral("canopyQuickControlButton"), &controlButtons);
    if (rows.size() != 4 || statuses.size() != 4 || disclosures.size() != 4
        || settingsButtons.size() != 4 || controlButtons.size() != 4) {
        *reason = QStringLiteral("incomplete instantiated control rows");
        return false;
    }
    int privilegedDisclosures = 0;
    // The row sentence is derived from the same state as its badge, so a
    // blanket "Unknown" is no longer the expected text: it was the defect.
    // Each row must still disclose something bounded and non-empty.
    for (QQuickItem *label : statuses) {
        const QString text = label->property("text").toString();
        if (text.isEmpty()
            || text == QStringLiteral("Unknown — no host status")) {
            *reason = QStringLiteral("status was guessed instead of disclosed");
            return false;
        }
    }
    for (QQuickItem *label : disclosures) {
        const QString text = label->property("text").toString();
        if (!text.startsWith(QStringLiteral("Unavailable — "))) {
            *reason = QStringLiteral("unavailable control lacks a visible disclosure");
            return false;
        }
        if (text.contains(QStringLiteral("privileged host changes")))
            ++privilegedDisclosures;
    }
    if (privilegedDisclosures != 2) {
        *reason = QStringLiteral("Power and Session must disclose privileged host changes");
        return false;
    }
    for (QQuickItem *button : settingsButtons) {
        if (button->property("enabled").toBool() != settingsExpected) {
            *reason = QStringLiteral("Settings bridge state does not match the host adapter");
            return false;
        }
    }
    for (QQuickItem *button : controlButtons) {
        if (button->property("enabled").toBool()) {
            *reason = QStringLiteral("direct control enabled without a host action bridge");
            return false;
        }
    }
    if (!QMetaObject::invokeMethod(overlay, "closeControls", Qt::DirectConnection)) {
        *reason = QStringLiteral("closeControls() not invokable");
        return false;
    }
    QCoreApplication::processEvents();
    if (overlay->property("opened").toBool() || overlay->isVisible()) {
        *reason = QStringLiteral("overlay did not close");
        return false;
    }
    return true;
}

// The notification centre must stay fail closed in the compiled shell: no
// invented rows, a visible host-source disclosure, a disabled refresh control
// and a working close path. This inspects the live QML scene, not source text.
static bool verifyNotificationCenterScene(QQuickItem *content, QString *reason) {
    auto *center = findVisualItem(content, QStringLiteral("canopyNotificationCenterOverlay"));
    if (!center) {
        *reason = QStringLiteral("notification centre absent from compiled scene");
        return false;
    }
    if (center->property("opened").toBool() || center->isVisible()) {
        *reason = QStringLiteral("notification centre must start hidden");
        return false;
    }
    if (center->property("sourceConnected").toBool()
        || center->property("itemCount").toInt() != 0) {
        *reason = QStringLiteral("preview claimed a host notification source or rows");
        return false;
    }
    if (!QMetaObject::invokeMethod(center, "openCenter", Qt::DirectConnection)) {
        *reason = QStringLiteral("openCenter() not invokable");
        return false;
    }
    QCoreApplication::processEvents();
    if (!center->property("opened").toBool() || !center->isVisible()) {
        *reason = QStringLiteral("notification centre did not open");
        return false;
    }
    if (!findVisualItem(content, QStringLiteral("canopyNotificationCenterPanel"))
        || !findVisualItem(content, QStringLiteral("canopyNotificationEmptyState"))) {
        *reason = QStringLiteral("panel or empty state not instantiated");
        return false;
    }
    auto *disclosure = findVisualItem(content, QStringLiteral("canopyNotificationDisclosure"));
    if (!disclosure || !disclosure->isVisible()
        || !disclosure->property("text").toString().startsWith(
            QStringLiteral("Unavailable — "))) {
        *reason = QStringLiteral("missing visible fail-closed disclosure");
        return false;
    }
    QVector<QQuickItem *> rows;
    collectVisualItems(content, QStringLiteral("canopyNotificationRow"), &rows);
    if (!rows.isEmpty()) {
        *reason = QStringLiteral("notification rows were fabricated without a host source");
        return false;
    }
    auto *refresh = findVisualItem(content, QStringLiteral("canopyNotificationRefreshButton"));
    if (!refresh || refresh->property("enabled").toBool()) {
        *reason = QStringLiteral("refresh control enabled without a connected host source");
        return false;
    }
    auto *closeButton = findVisualItem(content, QStringLiteral("canopyNotificationCloseButton"));
    if (!closeButton || !closeButton->property("enabled").toBool()) {
        *reason = QStringLiteral("working close control missing");
        return false;
    }
    if (!QMetaObject::invokeMethod(center, "closeCenter", Qt::DirectConnection)) {
        *reason = QStringLiteral("closeCenter() not invokable");
        return false;
    }
    QCoreApplication::processEvents();
    if (center->property("opened").toBool() || center->isVisible()) {
        *reason = QStringLiteral("notification centre did not close");
        return false;
    }
    return true;
}

// An approved visual is never loaded from a guessed path or a replacement
// file. The manifest is source-controlled, and all nine external PNGs must
// match the exact source bytes before Qt is allowed to open the scene.
static bool verifyExactArtwork(const QString &dirPath, bool requireWave, QString *error) {
    const QDir root(dirPath);
    const QString canonicalRoot = root.canonicalPath();
    if (canonicalRoot.isEmpty() || QFileInfo(dirPath).isSymLink()) {
        *error = QStringLiteral("approved-art directory is missing or is a symlink");
        return false;
    }
    QFile manifest(QStringLiteral(":/Canopy/Classic/assets/approved/manifest.json"));
    if (!manifest.open(QIODevice::ReadOnly)) {
        *error = QStringLiteral("embedded approved-art manifest missing");
        return false;
    }
    QJsonParseError parseError;
    const QJsonDocument json = QJsonDocument::fromJson(manifest.readAll(), &parseError);
    if (parseError.error != QJsonParseError::NoError || !json.isObject()) {
        *error = QStringLiteral("approved-art manifest failed to parse");
        return false;
    }
    const QJsonObject config = json.object();
    const QJsonArray icons = config.value(QStringLiteral("icons")).toArray();
    const QJsonObject wallpaper = config.value(QStringLiteral("wallpaper")).toObject();
    if (config.value(QStringLiteral("schema_version")).toInt() != 1 ||
        icons.size() != 8 || wallpaper.isEmpty()) {
        *error = QStringLiteral("approved manifest must contain exactly eight icons and one wallpaper");
        return false;
    }
    QSet<QString> checkedPaths;
    auto verify = [&](const QJsonObject &item) -> bool {
        const QString relative = item.value(QStringLiteral("path")).toString();
        const QString sha = item.value(QStringLiteral("sha256")).toString();
        if (relative.isEmpty() || !relative.endsWith(QStringLiteral(".png")) ||
            relative.startsWith(QLatin1Char('/')) ||
            relative.contains(QLatin1Char('\\')) ||
            relative.split(QLatin1Char('/')).contains(QStringLiteral("..")) ||
            checkedPaths.contains(relative) || sha.size() != 64) {
            *error = QStringLiteral("invalid or duplicate approved-art manifest entry");
            return false;
        }
        checkedPaths.insert(relative);
        const QFileInfo asset(root.filePath(relative));
        if (!asset.exists() || !asset.isFile() || asset.isSymLink() ||
            asset.size() > 12'000'000 ||
            !asset.canonicalFilePath().startsWith(canonicalRoot + QLatin1Char('/'))) {
            *error = QStringLiteral("approved image is missing, unsafe or outside approved directory: ") + relative;
            return false;
        }
        QFile file(asset.absoluteFilePath());
        if (!file.open(QIODevice::ReadOnly)) {
            *error = QStringLiteral("cannot read approved art: ") + relative;
            return false;
        }
        const QByteArray digest = QCryptographicHash::hash(
            file.readAll(), QCryptographicHash::Sha256).toHex();
        if (digest != sha.toLatin1()) {
            *error = QStringLiteral("SHA-256 mismatch, refusing substitute: ") + relative;
            return false;
        }
        return true;
    };
    for (const QJsonValue &item : icons) {
        if (!item.isObject() || !verify(item.toObject()))
            return false;
    }
    if ((requireWave && !verify(wallpaper)) ||
        checkedPaths.size() != (requireWave ? 9 : 8)) {
        if (error->isEmpty())
            *error = QStringLiteral("incomplete approved-art set");
        return false;
    }
    return true;
}

// Explicit, non-approval owner-icons preview. The manifest is embedded and
// source-controlled: a caller-supplied directory can never name its own art.
// Every one of the eight PNGs must be byte-exact and a transparent square
// before any provider is registered. Default startup never calls this.
// One refusal gate for every owner-icon manifest entry. The three judgements
// are kept apart and each owns its words: absent is not unsafe, and too large
// is decided from the bytes the bounded read returned, never from st_size.
// st_size is metadata; a regular file whose metadata overstates its content
// still yields readable bytes, and refusing from that metadata reported a
// present, safe file as 'missing or unsafe' -- false about both. Both the
// startup verifier and the provider constructor call this helper, so the
// refusal order cannot drift between them.
static constexpr qint64 kOwnerIconMaxBytes = 4'000'000;

static bool readBoundedOwnerIcon(const QString &canonicalRoot,
                                 const QFileInfo &asset,
                                 const QString &relative,
                                 const QString &noun,
                                 QByteArray *bytes, QString *error) {
    // A symlink is unsafe whether or not its target resolves; only a path
    // with nothing at it is absent, and only a present path can be judged
    // for being a non-regular file or for resolving outside the root.
    const bool unsafe = asset.isSymLink() ||
        (asset.exists() && (!asset.isFile() ||
            !asset.canonicalFilePath().startsWith(
                canonicalRoot + QLatin1Char('/'))));
    if (unsafe) {
        *error = noun + QStringLiteral(
            " is unsafe (symlink, non-regular or outside the directory): ")
            + relative;
        return false;
    }
    if (!asset.exists()) {
        *error = noun + QStringLiteral(" is absent: ") + relative;
        return false;
    }
    QFile file(asset.absoluteFilePath());
    if (!file.open(QIODevice::ReadOnly)) {
        *error = noun + QStringLiteral(" is unreadable: ") + relative;
        return false;
    }
    // Read one byte past the limit so the ceiling is enforced on returned
    // bytes and an over-limit file is never handed on as a truncated prefix.
    const QByteArray data = file.read(kOwnerIconMaxBytes + 1);
    file.close();
    if (data.size() > kOwnerIconMaxBytes) {
        *error = noun + QStringLiteral(" exceeds the 4000000-byte limit: ")
            + relative;
        return false;
    }
    *bytes = data;
    return true;
}

static const char kOwnerIconsZipSha256[] =
    "d84916fbe66f05821167c73b3fa5bde1a039547fb6f5d7969c666b1f2457415d";
static bool verifyOwnerIconsPreview(const QString &dirPath, QString *error) {
    const QDir root(dirPath);
    const QString canonicalRoot = root.canonicalPath();
    if (canonicalRoot.isEmpty() || QFileInfo(dirPath).isSymLink()) {
        *error = QStringLiteral("owner icons directory is missing or is a symlink");
        return false;
    }
    QFile manifest(QStringLiteral(
        ":/Canopy/Classic/assets/owner_icons_20261126/manifest.json"));
    if (!manifest.open(QIODevice::ReadOnly)) {
        *error = QStringLiteral("embedded owner icons manifest missing");
        return false;
    }
    QJsonParseError parseError;
    const QJsonDocument json = QJsonDocument::fromJson(
        manifest.readAll(), &parseError);
    if (parseError.error != QJsonParseError::NoError || !json.isObject()) {
        *error = QStringLiteral("owner icons manifest failed to parse");
        return false;
    }
    const QJsonObject config = json.object();
    const QJsonObject canvas = config.value(QStringLiteral("canvas")).toObject();
    const QJsonArray icons = config.value(QStringLiteral("icons")).toArray();
    const int side = canvas.value(QStringLiteral("width")).toInt();
    const int alphaThreshold = canvas.value(QStringLiteral("alpha_threshold")).toInt();
    const int cornerMax = canvas.value(QStringLiteral("corner_alpha_max")).toInt();
    const int tolerance = canvas.value(QStringLiteral("bbox_tolerance")).toInt();
    if (config.value(QStringLiteral("schema_version")).toInt() != 1 ||
        config.value(QStringLiteral("source_zip_sha256")).toString()
            != QLatin1String(kOwnerIconsZipSha256) ||
        config.value(QStringLiteral("kind")).toString()
            != QStringLiteral("owner-icons-preview-not-approved") ||
        icons.size() != 8 || side < 512 || side > 4096 ||
        canvas.value(QStringLiteral("height")).toInt() != side ||
        alphaThreshold < 0 || alphaThreshold > 32 ||
        cornerMax < 0 || cornerMax > 32 || tolerance < 0 || tolerance > 4) {
        *error = QStringLiteral("owner icons manifest contract is invalid");
        return false;
    }
    static const QSet<QString> expectedNames = {
        QStringLiteral("Browser"), QStringLiteral("Mail"),
        QStringLiteral("Files"), QStringLiteral("Calendar"),
        QStringLiteral("Photos"), QStringLiteral("Music"),
        QStringLiteral("Terminal"), QStringLiteral("Settings")
    };
    QSet<QString> checkedPaths;
    QSet<QString> checkedNames;
    auto verifyIcon = [&](const QJsonObject &item) -> bool {
        const QString name = item.value(QStringLiteral("name")).toString();
        const QString relative = item.value(QStringLiteral("path")).toString();
        const QString sha = item.value(QStringLiteral("sha256")).toString();
        const QJsonArray bbox = item.value(QStringLiteral("alpha_bbox")).toArray();
        const QStringList parts = relative.split(QLatin1Char('/'));
        if (!expectedNames.contains(name) || checkedNames.contains(name) ||
            parts.size() != 2 || parts.first() != QStringLiteral("icons") ||
            !relative.endsWith(QStringLiteral(".png")) ||
            relative.startsWith(QLatin1Char('/')) ||
            relative.contains(QLatin1Char('\\')) ||
            parts.contains(QStringLiteral("..")) ||
            checkedPaths.contains(relative) || sha.size() != 64 ||
            bbox.size() != 4) {
            *error = QStringLiteral("invalid or duplicate owner icon manifest entry");
            return false;
        }
        QVector<int> expectedBbox;
        for (const QJsonValue &coordinate : bbox) {
            if (!coordinate.isDouble() || coordinate.toInt() < 0 ||
                coordinate.toInt() > side) {
                *error = QStringLiteral("owner icon alpha bbox out of bounds");
                return false;
            }
            expectedBbox.append(coordinate.toInt());
        }
        if (expectedBbox.at(0) >= expectedBbox.at(2) ||
            expectedBbox.at(1) >= expectedBbox.at(3)) {
            *error = QStringLiteral("owner icon alpha bbox is empty");
            return false;
        }
        checkedPaths.insert(relative);
        checkedNames.insert(name);
        const QFileInfo asset(root.filePath(relative));
        QByteArray bytes;
        if (!readBoundedOwnerIcon(canonicalRoot, asset, relative,
                                  QStringLiteral("owner icon"), &bytes, error))
            return false;
        const QByteArray digest = QCryptographicHash::hash(
            bytes, QCryptographicHash::Sha256).toHex();
        if (digest != sha.toLatin1()) {
            *error = QStringLiteral("OWNER_ICON_SHA256_MISMATCH refusing substitute: ") + relative;
            return false;
        }
        QImageReader reader(asset.canonicalFilePath());
        const QSize dimensions = reader.size();
        if (reader.format().toLower() != "png" ||
            dimensions.width() != side || dimensions.height() != side) {
            *error = QStringLiteral("owner icon is not the exact square PNG canvas: ") + relative;
            return false;
        }
        const QImage image = reader.read();
        if (image.isNull() || !image.hasAlphaChannel() || image.depth() != 32) {
            *error = QStringLiteral("owner icon lacks a 32-bit alpha channel: ") + relative;
            return false;
        }
        const auto alphaAt = [&](int x, int y) -> int {
            return *(reinterpret_cast<const uchar *>(image.constScanLine(y))
                     + x * 4 + 3);
        };
        if (alphaAt(0, 0) > cornerMax ||
            alphaAt(side - 1, 0) > cornerMax ||
            alphaAt(0, side - 1) > cornerMax ||
            alphaAt(side - 1, side - 1) > cornerMax) {
            *error = QStringLiteral("owner icon corners are not transparent: ") + relative;
            return false;
        }
        int minX = side, minY = side, maxX = -1, maxY = -1;
        for (int y = 0; y < side; ++y) {
            const uchar *row = reinterpret_cast<const uchar *>(
                image.constScanLine(y));
            for (int x = 0; x < side; ++x) {
                if (row[x * 4 + 3] <= alphaThreshold)
                    continue;
                minX = qMin(minX, x);
                minY = qMin(minY, y);
                maxX = qMax(maxX, x);
                maxY = qMax(maxY, y);
            }
        }
        const int observed[4] = { minX, minY, maxX + 1, maxY + 1 };
        for (int i = 0; i < 4; ++i) {
            if (qAbs(observed[i] - expectedBbox.at(i)) > tolerance) {
                *error = QStringLiteral("owner icon transparent square bbox mismatch: ") + relative;
                return false;
            }
        }
        return true;
    };
    for (const QJsonValue &item : icons) {
        if (!item.isObject() || !verifyIcon(item.toObject()))
            return false;
    }
    if (checkedPaths.size() != 8 || checkedNames.size() != 8) {
        *error = QStringLiteral("incomplete owner icon set");
        return false;
    }
    return true;
}

// Owner-icons preview source. This provider deliberately contains NO painter,
// crop, matte, offset, scale or regeneration step: the QImage returned here
// is decoded straight from a file whose exact bytes were SHA-256 locked and
// alpha validated at startup (and re-hashed below). Any failure empties the
// cache so QQuickImage reports a missing image instead of a substitute.
OwnerIconsPreviewProvider::OwnerIconsPreviewProvider(
    const QString &previewRoot, QString *error)
    : QQuickImageProvider(QQuickImageProvider::Image) {
    const QString canonicalRoot = QDir(previewRoot).canonicalPath();
    if (canonicalRoot.isEmpty()) {
        *error = QStringLiteral("owner icons preview directory is missing");
        return;
    }
    QFile manifest(QStringLiteral(
        ":/Canopy/Classic/assets/owner_icons_20261126/manifest.json"));
    if (!manifest.open(QIODevice::ReadOnly)) {
        *error = QStringLiteral("embedded owner icons manifest missing");
        return;
    }
    const QJsonDocument json = QJsonDocument::fromJson(manifest.readAll());
    if (!json.isObject() || json.object().value(
            QStringLiteral("schema_version")).toInt() != 1) {
        *error = QStringLiteral("owner icons manifest is invalid");
        return;
    }
    const QJsonArray entries = json.object().value(
        QStringLiteral("icons")).toArray();
    if (entries.size() != 8) {
        *error = QStringLiteral("owner icons manifest needs exactly eight entries");
        return;
    }
    QSet<QString> names;
    for (const QJsonValue &value : entries) {
        const QJsonObject item = value.toObject();
        const QString name = item.value(QStringLiteral("name")).toString();
        const QString relative = item.value(QStringLiteral("path")).toString();
        const QString digest = item.value(QStringLiteral("sha256")).toString();
        const QStringList parts = relative.split(QLatin1Char('/'));
        if (name.isEmpty() || names.contains(name) ||
            relative.isEmpty() || parts.size() != 2 ||
            parts.first() != QStringLiteral("icons") ||
            !relative.endsWith(QStringLiteral(".png")) ||
            relative.contains(QLatin1Char('\\')) ||
            parts.contains(QStringLiteral("..")) || digest.size() != 64) {
            *error = QStringLiteral("invalid owner icons manifest entry");
            m_images.clear();
            return;
        }
        names.insert(name);
        const QString path = QDir(canonicalRoot).filePath(relative);
        const QFileInfo info(path);
        QByteArray bytes;
        if (!readBoundedOwnerIcon(canonicalRoot, info, relative,
                                  QStringLiteral("owner icon file"), &bytes,
                                  error)) {
            m_images.clear();
            return;
        }
        if (QString::fromLatin1(QCryptographicHash::hash(
                bytes, QCryptographicHash::Sha256).toHex()).toLower() !=
            digest.toLower()) {
            *error = QStringLiteral("owner icon SHA-256 mismatch, refusing substitute");
            m_images.clear();
            return;
        }
        QImageReader reader(path);
        const QSize size = reader.size();
        if (reader.format().toLower() != "png" ||
            !size.isValid() || size.width() != size.height() ||
            size.width() < 512 || size.width() > 4096) {
            *error = QStringLiteral("owner icon is not a bounded square PNG");
            m_images.clear();
            return;
        }
        const QImage image = reader.read();
        if (image.isNull() || !image.hasAlphaChannel()) {
            *error = QStringLiteral("owner icon has no transparency");
            m_images.clear();
            return;
        }
        m_images.insert(name.toLower(), image);
    }
}

QImage OwnerIconsPreviewProvider::requestImage(const QString &id, QSize *size,
                                               const QSize &requestedSize) {
    Q_UNUSED(requestedSize);
    const QImage exact = m_images.value(id.toLower());
    if (exact.isNull()) {
        if (size)
            *size = QSize();
        return QImage(); // No SVG or regenerated fallback is ever consulted.
    }
    if (size)
        *size = exact.size();
    return exact; // Exact decoded PNG bytes; QML owns the frozen 54px slot.
}

// Local photo only; never download artwork, follow symlinks, or decode an
// unbounded image. QImageReader checks headers without allocating a bitmap.
static bool verifyLandscapeWallpaper(const QString &filePath,
                                     QString *canonicalPath, QString *error) {
    const QFileInfo file(filePath);
    if (!file.exists() || !file.isFile() || file.isSymLink() ||
        file.size() <= 0 || file.size() > 24'000'000) {
        *error = QStringLiteral("wallpaper must be a regular local image (up to 24 MB)");
        return false;
    }
    const QString extension = file.suffix().toLower();
    if (extension != QStringLiteral("png") &&
        extension != QStringLiteral("jpg") &&
        extension != QStringLiteral("jpeg")) {
        *error = QStringLiteral("wallpaper must be PNG or JPEG");
        return false;
    }
    const QString canonical = file.canonicalFilePath();
    if (canonical.isEmpty()) {
        *error = QStringLiteral("wallpaper path is invalid");
        return false;
    }
    QImageReader reader(canonical);
    const QByteArray format = reader.format().toLower();
    if (!reader.canRead() ||
        (format != "png" && format != "jpeg" && format != "jpg")) {
        *error = QStringLiteral("wallpaper content is not a readable PNG/JPEG");
        return false;
    }
    const QSize size = reader.size();
    if (!size.isValid() || size.width() < 1920 || size.height() < 1080 ||
        size.width() > 8192 || size.height() > 8192 ||
        qint64(size.width()) * size.height() > 32'000'000 ||
        double(size.width()) / size.height() < 1.45 ||
        double(size.width()) / size.height() > 2.15) {
        *error = QStringLiteral("wallpaper must be landscape, at least 1920x1080, at most 32 megapixels");
        return false;
    }
    *canonicalPath = canonical;
    return true;
}

// In-process host-state controller for Classic quick controls. It reuses the
// already-defined canopy_core.host_events v2 contract: the trusted owner
// delivers an *already-produced*, bounded payload on an allowlisted topic
// directly in this process. This class never creates an event bus, subscribes
// to a transport, opens a socket, starts a service/daemon, spawns a process or
// changes the host. No new topic or field name is introduced; every label is a
// fixed token from canopy_features.system.quick_controls_state. QML receives
// only view(domain), the same contract the Python adapter implements.
class QuickControlsHostStateController final : public QObject {
    Q_OBJECT
public:
    explicit QuickControlsHostStateController(QObject *parent = nullptr)
        : QObject(parent) {}

    // Trusted, in-process delivery. The whole payload is validated before any
    // member changes; a malformed field leaves the previous snapshot intact
    // (fail closed). Unknown fields belong to other consumers: ignored, never
    // echoed. No caller text ever reaches a status label.
    Q_INVOKABLE bool applyHostEvent(const QString &topic, const QVariantMap &payload) {
        static const QSet<QString> allowedTopics = {
            QStringLiteral("capabilities.report"),
            QStringLiteral("app.catalog.changed"),
            QStringLiteral("window.state.changed"),
            QStringLiteral("session.state.changed"),
        };
        if (!allowedTopics.contains(topic))
            return false;

        bool haveNetwork = false, network = false;
        bool haveMuted = false, muted = false;
        bool haveCharging = false, charging = false;
        int volume = -1, brightness = -1;
        bool settingsBridge = m_settingsBridge;
        QString source = m_source;
        for (auto it = payload.cbegin(); it != payload.cend(); ++it) {
            const QString key = it.key();
            const QVariant value = it.value();
            if (key == QStringLiteral("network_connected")) {
                if (value.metaType() != QMetaType(QMetaType::Bool))
                    return false;
                network = value.toBool();
                haveNetwork = true;
            } else if (key == QStringLiteral("audio_muted")) {
                if (value.metaType() != QMetaType(QMetaType::Bool))
                    return false;
                muted = value.toBool();
                haveMuted = true;
            } else if (key == QStringLiteral("battery_charging")) {
                if (value.metaType() != QMetaType(QMetaType::Bool))
                    return false;
                charging = value.toBool();
                haveCharging = true;
            } else if (key == QStringLiteral("volume_percent")
                       || key == QStringLiteral("brightness_percent")) {
                // A bool is an int in Qt's variant system: reject it explicitly
                // so a hostile caller cannot turn "true" into volume 1.
                if (value.metaType() != QMetaType(QMetaType::Int))
                    return false;
                const int percent = value.toInt();
                if (percent < 0 || percent > 100)
                    return false;
                if (key == QStringLiteral("volume_percent"))
                    volume = percent;
                else
                    brightness = percent;
            } else if (key == QStringLiteral("settings_bridge")) {
                if (value.metaType() != QMetaType(QMetaType::Bool))
                    return false;
                settingsBridge = value.toBool();
            } else if (key == QStringLiteral("source")) {
                if (value.metaType() != QMetaType(QMetaType::QString))
                    return false;
                source = value.toString();
                if (source.size() > 64)
                    return false;
                for (const QChar ch : source) {
                    const ushort code = ch.unicode();
                    const bool legal = (code >= 'a' && code <= 'z')
                        || (code >= '0' && code <= '9')
                        || code == '_' || code == '.' || code == ':'
                        || code == '-';
                    if (!legal)
                        return false;
                }
            }
            // Other consumers' fields are ignored; nothing is interpolated.
        }

        // Commit only after every field passed validation.
        m_hasNetwork = haveNetwork;
        m_network = network;
        m_hasMuted = haveMuted;
        m_muted = muted;
        m_hasCharging = haveCharging;
        m_charging = charging;
        m_volume = volume;
        m_brightness = brightness;
        m_settingsBridge = settingsBridge;
        m_source = source;
        emit viewChanged();
        return true;
    }

    // The single read-only view() surface consumed by QuickControlsOverlay.qml.
    Q_INVOKABLE QVariantMap view(const QString &domain) const {
        QVariantMap result;
        if (domain != QStringLiteral("network") && domain != QStringLiteral("audio")
                && domain != QStringLiteral("power")
                && domain != QStringLiteral("session")) {
            result.insert(QStringLiteral("domain"), QStringLiteral("unknown"));
            result.insert(QStringLiteral("status"), QStringLiteral("unknown"));
            result.insert(QStringLiteral("status_label"),
                          QStringLiteral("Unknown — no host status"));
            result.insert(QStringLiteral("source"), QStringLiteral("none"));
            result.insert(QStringLiteral("observed"), false);
            result.insert(QStringLiteral("availability"), QStringLiteral("UNAVAILABLE"));
            insertDecision(result, QStringLiteral("control"), false,
                           QStringLiteral("invalid-domain"));
            insertDecision(result, QStringLiteral("settings"), false,
                           QStringLiteral("invalid-domain"));
            return result;
        }

        QString token;
        bool observed = false;
        if (domain == QStringLiteral("network") && m_hasNetwork) {
            token = m_network ? QStringLiteral("connected")
                              : QStringLiteral("disconnected");
            observed = true;
        } else if (domain == QStringLiteral("audio") && m_hasMuted) {
            token = m_muted ? QStringLiteral("muted") : QStringLiteral("unmuted");
            observed = true;
        } else if (domain == QStringLiteral("power") && m_hasCharging) {
            token = m_charging ? QStringLiteral("charging")
                               : QStringLiteral("discharging");
            observed = true;
        }
        // Session stays unknown: the compiled shell has no reconciled session
        // source and must not invent one.

        result.insert(QStringLiteral("domain"), domain);
        result.insert(QStringLiteral("status"),
                      token.isEmpty() ? QStringLiteral("unknown") : token);
        result.insert(QStringLiteral("status_label"), labelFor(token));
        result.insert(QStringLiteral("source"),
                      observed ? m_source : QStringLiteral("none"));
        result.insert(QStringLiteral("observed"), observed);

        const bool privileged = domain == QStringLiteral("power")
                             || domain == QStringLiteral("session");
        insertDecision(result, QStringLiteral("control"), false,
                       privileged ? QStringLiteral("privileged-host-change")
                                  : QStringLiteral("no-host-interface"));
        insertDecision(result, QStringLiteral("settings"), m_settingsBridge,
                       m_settingsBridge ? QStringLiteral("ok")
                                        : QStringLiteral("bridge-disabled"));
        result.insert(QStringLiteral("availability"),
                      m_settingsBridge ? QStringLiteral("AVAILABLE")
                                       : QStringLiteral("UNAVAILABLE"));

        QString kind;
        int value = -1;
        if (domain == QStringLiteral("audio") && m_volume >= 0) {
            kind = QStringLiteral("volume");
            value = m_volume;
        } else if (domain == QStringLiteral("power") && m_brightness >= 0) {
            kind = QStringLiteral("brightness");
            value = m_brightness;
        }
        result.insert(QStringLiteral("detail_kind"), kind);
        result.insert(QStringLiteral("detail_value"), value);
        return result;
    }

signals:
    // Emitted only after a complete, validated commit. The compiled shell
    // rebinds the existing hostState property so QML bindings that call
    // view() are invalidated without editing any visual QML.
    void viewChanged();

private:
    static QString labelFor(const QString &token) {
        if (token == QStringLiteral("connected")) return QStringLiteral("Connected");
        if (token == QStringLiteral("disconnected")) return QStringLiteral("Not connected");
        if (token == QStringLiteral("muted")) return QStringLiteral("Muted");
        if (token == QStringLiteral("unmuted")) return QStringLiteral("Sound on");
        if (token == QStringLiteral("charging")) return QStringLiteral("Charging");
        if (token == QStringLiteral("discharging")) return QStringLiteral("On battery");
        if (token == QStringLiteral("full")) return QStringLiteral("Fully charged");
        if (token == QStringLiteral("not_charging")) return QStringLiteral("Plugged in, not charging");
        return QStringLiteral("Unknown — no host status");
    }

    static void insertDecision(QVariantMap &view, const QString &key,
                               bool allowed, const QString &reason) {
        QString disclosure;
        if (reason == QStringLiteral("ok"))
            disclosure = QStringLiteral("Available");
        else if (reason == QStringLiteral("bridge-disabled"))
            disclosure = QStringLiteral("Unavailable — host control bridge disabled");
        else if (reason == QStringLiteral("privileged-host-change"))
            disclosure = QStringLiteral("Unavailable — privileged host changes are not performed");
        else if (reason == QStringLiteral("invalid-domain"))
            disclosure = QStringLiteral("Unavailable — unknown control domain");
        else
            disclosure = QStringLiteral("Unavailable — no host control interface");
        QVariantMap decision;
        decision.insert(QStringLiteral("allowed"), allowed);
        decision.insert(QStringLiteral("reason"), reason);
        decision.insert(QStringLiteral("disclosure"), disclosure);
        view.insert(key, decision);
    }

    bool m_hasNetwork = false;
    bool m_network = false;
    bool m_hasMuted = false;
    bool m_muted = false;
    bool m_hasCharging = false;
    bool m_charging = false;
    int m_volume = -1;
    int m_brightness = -1;
    bool m_settingsBridge = false;
    QString m_source = QStringLiteral("host-events");
};

// BEGIN CANOPY_STATUS_PROBE_DOCUMENT
// `canopy-status probe` emits one document: the members of
// `StatusSnapshot.to_dict()` from
// canopy_features/quick_controls/status_contracts.py, preceded by the contract
// version that produced it:
//
//   {"schema":1,
//    "domains":{"audio":{...},"network":{...},"power":{...}},
//    "source":"host-status-file"}
//
// `schema` is the one sanctioned top-level member beside `domains` and
// `source`, and it is a gate, not an opening: only the version this reader
// implements is admitted, and absence, an older version and a newer version
// are refused under three different names, because they are three different
// things an operator can be told to do something about. A document written
// before versioning is not "version 1 by default" -- an unknown row cannot be
// told from an old one.
//
// Six keys per row -- detail_kind, detail_value, domain, observed, status,
// status_label -- and nothing else. A field the contract lacks is refused by
// name, never ignored: it would be a wire field no row reads. That strictness
// is unchanged and is the reason `schema` is enumerated here rather than
// tolerated as an extra: an unexpected member still means a contract this
// reader does not understand.
//
// This block is deliberately Qt-free, I/O-free and allocation-free (fixed
// buffers only), so a hostile document cannot make the shell grow and so the
// regression test can compile these exact bytes and drive every refusal
// (tests/test_c100_probe_consumption.py). Do not add a Qt type, a read, a
// clock or an allocation inside the markers.
static const int CANOPY_STATUS_MAX_BYTES = 4096;  // status_contracts.MAX_JSON_BYTES
static const int CANOPY_STATUS_TEXT_BYTES = 64;   // one bounded wire string
static const int CANOPY_PROBE_TIMEOUT_MS = 250;   // hard deadline for the whole child
static const char *const CANOPY_STATUS_SOURCE = "host-status-file";
// The contract version this reader implements, and the only value it admits.
// The crate source is the authority (`pub const SCHEMA_VERSION: u8` in
// rust/canopy-status/src/snapshot.rs); a test reads both so they cannot drift.
static const int CANOPY_STATUS_SCHEMA_VERSION = 1;

// Every outcome a child run can have. `CANOPY_PROBE_OK` means the bytes were
// the contract document; a row inside it may still be unobserved, which is the
// probe's own refusal and not a process failure.
//
// The three `SCHEMA_*` outcomes are refusals of the document as a whole,
// before any row is applied. They are separate outcomes rather than one
// "mismatch" because each names a different condition with a different
// remedy: a document with no version was written before versioning, an older
// version means the binary is behind this panel, a newer one means the panel
// is behind the binary.
enum CanopyProbeOutcome {
    CANOPY_PROBE_OK = 0,
    CANOPY_PROBE_BINARY_ABSENT,
    CANOPY_PROBE_NONZERO_EXIT,
    CANOPY_PROBE_TIMED_OUT,
    CANOPY_PROBE_OVERSIZED,
    CANOPY_PROBE_UNPARSABLE,
    CANOPY_PROBE_CONTRACT_MISMATCH,
    CANOPY_PROBE_SCHEMA_ABSENT,
    CANOPY_PROBE_SCHEMA_OLDER,
    CANOPY_PROBE_SCHEMA_NEWER
};

static const char *canopy_probe_outcome_token(CanopyProbeOutcome outcome) {
    switch (outcome) {
    case CANOPY_PROBE_OK: return "probe-ok";
    case CANOPY_PROBE_BINARY_ABSENT: return "probe-absent";
    case CANOPY_PROBE_NONZERO_EXIT: return "probe-exit";
    case CANOPY_PROBE_TIMED_OUT: return "probe-timeout";
    case CANOPY_PROBE_OVERSIZED: return "probe-oversized";
    case CANOPY_PROBE_UNPARSABLE: return "probe-unparsable";
    case CANOPY_PROBE_CONTRACT_MISMATCH: return "probe-contract";
    case CANOPY_PROBE_SCHEMA_ABSENT: return "probe-schema-absent";
    case CANOPY_PROBE_SCHEMA_OLDER: return "probe-schema-older";
    case CANOPY_PROBE_SCHEMA_NEWER: return "probe-schema-newer";
    }
    return "probe-contract";
}

// One row as the document carries it. `status` is a validated token, so the
// shell never maps text it did not check.
struct CanopyStatusRow {
    char domain[8];
    char status[16];
    char detail_kind[16];
    int detail_value;  // -1 when the row carries no detail
    bool observed;
};

struct CanopyStatusDocument {
    CanopyStatusRow audio;
    CanopyStatusRow network;
    CanopyStatusRow power;
    char source[32];
};

// Raw facts of one child run, as the Qt caller observed them.
struct CanopyProbeRun {
    bool started;      // the child was created and began executing
    bool timed_out;    // killed at the hard deadline
    bool over_cap;     // stdout crossed the byte cap and was stopped
    bool normal_exit;  // exited, rather than crashed by a signal
    int exit_code;     // meaningful only when normal_exit
};

// Order matters: a run killed for time or size is named by the reason it was
// stopped, not by whatever exit status the kill produced.
static CanopyProbeOutcome canopy_classify_probe_run(const CanopyProbeRun *run) {
    if (run == 0 || !run->started) return CANOPY_PROBE_BINARY_ABSENT;
    if (run->timed_out) return CANOPY_PROBE_TIMED_OUT;
    if (run->over_cap) return CANOPY_PROBE_OVERSIZED;
    if (!run->normal_exit || run->exit_code != 0) return CANOPY_PROBE_NONZERO_EXIT;
    return CANOPY_PROBE_OK;
}

static bool canopy_text_equal(const char *left, const char *right) {
    if (left == 0 || right == 0) return false;
    while (*left != '\0' && *right != '\0') {
        if (*left != *right) return false;
        ++left;
        ++right;
    }
    return *left == '\0' && *right == '\0';
}

// Copy a validated field into its fixed slot. The sources are already bounded
// by the parse buffers, so this can only ever copy whole text.
static void canopy_copy_text(char *out, int cap, const char *text) {
    int used = 0;
    while (text[used] != '\0' && used < cap - 1) {
        out[used] = text[used];
        ++used;
    }
    out[used] = '\0';
}

struct CanopyCursor {
    const char *at;
    const char *end;
};

static void canopy_skip_space(CanopyCursor *cursor) {
    while (cursor->at < cursor->end
           && (*cursor->at == ' ' || *cursor->at == '\t'
               || *cursor->at == '\n' || *cursor->at == '\r'))
        ++cursor->at;
}

static bool canopy_take(CanopyCursor *cursor, char expected) {
    canopy_skip_space(cursor);
    if (cursor->at >= cursor->end || *cursor->at != expected) return false;
    ++cursor->at;
    return true;
}

// A literal token: true, false, null.
static bool canopy_literal(CanopyCursor *cursor, const char *literal) {
    canopy_skip_space(cursor);
    const char *at = cursor->at;
    const char *want = literal;
    while (*want != '\0') {
        if (at >= cursor->end || *at != *want) return false;
        ++at;
        ++want;
    }
    cursor->at = at;
    return true;
}

// One JSON string into a fixed buffer. Over-long input is refused, never cut:
// a truncated field presented as the real one is the defect this exists for.
static bool canopy_read_string(CanopyCursor *cursor, char *out, int cap) {
    canopy_skip_space(cursor);
    if (cursor->at >= cursor->end || *cursor->at != '"') return false;
    ++cursor->at;
    int used = 0;
    while (cursor->at < cursor->end) {
        const unsigned char byte = static_cast<unsigned char>(*cursor->at);
        ++cursor->at;
        if (byte == '"') {
            out[used] = '\0';
            return true;
        }
        if (byte < 0x20) return false;
        if (byte != '\\') {
            if (used + 1 > cap - 1) return false;
            out[used++] = static_cast<char>(byte);
            continue;
        }
        if (cursor->at >= cursor->end) return false;
        const char escape = *cursor->at;
        ++cursor->at;
        char decoded[4];
        int length = 1;
        switch (escape) {
        case '"': decoded[0] = '"'; break;
        case '\\': decoded[0] = '\\'; break;
        case '/': decoded[0] = '/'; break;
        case 'b': decoded[0] = '\b'; break;
        case 'f': decoded[0] = '\f'; break;
        case 'n': decoded[0] = '\n'; break;
        case 'r': decoded[0] = '\r'; break;
        case 't': decoded[0] = '\t'; break;
        case 'u': {
            unsigned code = 0;
            if (cursor->end - cursor->at < 4) return false;
            for (int index = 0; index < 4; ++index) {
                const char digit = cursor->at[index];
                unsigned value = 0;
                if (digit >= '0' && digit <= '9') value = static_cast<unsigned>(digit - '0');
                else if (digit >= 'a' && digit <= 'f') value = static_cast<unsigned>(digit - 'a' + 10);
                else if (digit >= 'A' && digit <= 'F') value = static_cast<unsigned>(digit - 'A' + 10);
                else return false;
                code = code * 16 + value;
            }
            cursor->at += 4;
            // No NUL smuggling and no lone surrogate: both would produce text
            // no panel can render.
            if (code == 0 || (code >= 0xD800 && code <= 0xDFFF)) return false;
            if (code < 0x80) {
                decoded[0] = static_cast<char>(code);
            } else if (code < 0x800) {
                decoded[0] = static_cast<char>(0xC0 | (code >> 6));
                decoded[1] = static_cast<char>(0x80 | (code & 0x3F));
                length = 2;
            } else {
                decoded[0] = static_cast<char>(0xE0 | (code >> 12));
                decoded[1] = static_cast<char>(0x80 | ((code >> 6) & 0x3F));
                decoded[2] = static_cast<char>(0x80 | (code & 0x3F));
                length = 3;
            }
            break;
        }
        default:
            return false;
        }
        if (used + length > cap - 1) return false;
        for (int index = 0; index < length; ++index)
            out[used++] = decoded[index];
    }
    return false;
}

// A decimal integer in 0..100, the only detail bound the contract has today.
static bool canopy_read_bounded_int(CanopyCursor *cursor, int *out) {
    canopy_skip_space(cursor);
    int value = 0;
    int digits = 0;
    while (cursor->at < cursor->end && *cursor->at >= '0' && *cursor->at <= '9') {
        if (digits == 3) return false;
        value = value * 10 + (*cursor->at - '0');
        ++digits;
        ++cursor->at;
    }
    if (digits == 0) return false;
    if (digits > 1 && value < 10) return false;  // no leading zeros
    if (value > 100) return false;
    *out = value;
    return true;
}

// The document's contract version: a small non-negative integer with no sign
// and no leading zeros, which is the only shape `SCHEMA_VERSION: u8` can
// serialize. A member that is not that shape is not a version, so the caller
// names it a contract failure rather than gate on a number it did not read.
static bool canopy_read_schema_version(CanopyCursor *cursor, int *out) {
    canopy_skip_space(cursor);
    int value = 0;
    int digits = 0;
    while (cursor->at < cursor->end && *cursor->at >= '0' && *cursor->at <= '9') {
        if (digits == 3) return false;
        value = value * 10 + (*cursor->at - '0');
        ++digits;
        ++cursor->at;
    }
    if (digits == 0) return false;
    if (digits > 1 && value < 10) return false;  // no leading zeros
    if (value > 255) return false;               // the version is a `u8`
    *out = value;
    return true;
}

static const char *canopy_status_label(const char *status) {
    if (canopy_text_equal(status, "connected")) return "Connected";
    if (canopy_text_equal(status, "disconnected")) return "Not connected";
    if (canopy_text_equal(status, "muted")) return "Muted";
    if (canopy_text_equal(status, "unmuted")) return "Sound on";
    if (canopy_text_equal(status, "charging")) return "Charging";
    if (canopy_text_equal(status, "discharging")) return "On battery";
    // `STATUS_LABELS["unknown"]`, UTF-8 em dash escaped on the wire.
    if (canopy_text_equal(status, "unknown"))
        return "Unknown \xE2\x80\x94 no host status";
    return 0;
}

// `status_contracts.KNOWN_STATUSES` per domain, plus `unknown`.
static bool canopy_domain_allows(const char *domain, const char *status) {
    if (canopy_text_equal(domain, "audio"))
        return canopy_text_equal(status, "muted")
            || canopy_text_equal(status, "unmuted")
            || canopy_text_equal(status, "unknown");
    if (canopy_text_equal(domain, "network"))
        return canopy_text_equal(status, "connected")
            || canopy_text_equal(status, "disconnected")
            || canopy_text_equal(status, "unknown");
    if (canopy_text_equal(domain, "power"))
        return canopy_text_equal(status, "charging")
            || canopy_text_equal(status, "discharging")
            || canopy_text_equal(status, "unknown");
    return false;
}

static const int CANOPY_SCAN_OK = 0;
static const int CANOPY_SCAN_SYNTAX = 1;    // not JSON
static const int CANOPY_SCAN_CONTRACT = 2;  // JSON, but not this document

static int canopy_parse_row(CanopyCursor *cursor, const char *domain,
                            CanopyStatusRow *row) {
    char status[16] = {0};
    char label[CANOPY_STATUS_TEXT_BYTES] = {0};
    char kind[16] = {0};
    int value = -1;
    int observed = -1;
    bool have_domain = false;
    unsigned seen = 0;
    const unsigned required = 0x3Fu;  // six keys

    if (!canopy_take(cursor, '{')) return CANOPY_SCAN_SYNTAX;
    for (;;) {
        char key[24];
        if (!canopy_read_string(cursor, key, static_cast<int>(sizeof(key))))
            return CANOPY_SCAN_SYNTAX;
        if (!canopy_take(cursor, ':')) return CANOPY_SCAN_SYNTAX;
        unsigned bit = 0;
        if (canopy_text_equal(key, "detail_kind")) bit = 1u << 0;
        else if (canopy_text_equal(key, "detail_value")) bit = 1u << 1;
        else if (canopy_text_equal(key, "domain")) bit = 1u << 2;
        else if (canopy_text_equal(key, "observed")) bit = 1u << 3;
        else if (canopy_text_equal(key, "status")) bit = 1u << 4;
        else if (canopy_text_equal(key, "status_label")) bit = 1u << 5;
        else return CANOPY_SCAN_CONTRACT;  // a field the contract lacks
        if ((seen & bit) != 0) return CANOPY_SCAN_CONTRACT;
        seen |= bit;
        switch (bit) {
        case 1u << 0:
            if (!canopy_literal(cursor, "null")
                    && !canopy_read_string(cursor, kind, static_cast<int>(sizeof(kind))))
                return CANOPY_SCAN_SYNTAX;
            break;
        case 1u << 1:
            if (!canopy_literal(cursor, "null") && !canopy_read_bounded_int(cursor, &value))
                return CANOPY_SCAN_SYNTAX;
            break;
        case 1u << 2: {
            char name[8];
            if (!canopy_read_string(cursor, name, static_cast<int>(sizeof(name))))
                return CANOPY_SCAN_SYNTAX;
            if (!canopy_text_equal(name, domain)) return CANOPY_SCAN_CONTRACT;
            have_domain = true;
            break;
        }
        case 1u << 3:
            if (canopy_literal(cursor, "true")) observed = 1;
            else if (canopy_literal(cursor, "false")) observed = 0;
            else return CANOPY_SCAN_SYNTAX;
            break;
        case 1u << 4:
            if (!canopy_read_string(cursor, status, static_cast<int>(sizeof(status))))
                return CANOPY_SCAN_SYNTAX;
            break;
        case 1u << 5:
            if (!canopy_read_string(cursor, label, static_cast<int>(sizeof(label))))
                return CANOPY_SCAN_SYNTAX;
            break;
        default:
            return CANOPY_SCAN_CONTRACT;
        }
        canopy_skip_space(cursor);
        if (cursor->at < cursor->end && *cursor->at == ',') {
            ++cursor->at;
            continue;
        }
        break;
    }
    if (!canopy_take(cursor, '}')) return CANOPY_SCAN_SYNTAX;

    if (seen != required || !have_domain || observed < 0) return CANOPY_SCAN_CONTRACT;
    if (!canopy_domain_allows(domain, status)) return CANOPY_SCAN_CONTRACT;
    const char *expected = canopy_status_label(status);
    if (expected == 0 || !canopy_text_equal(label, expected))
        return CANOPY_SCAN_CONTRACT;
    // `observed` is derived by the contract, never supplied independently.
    if (observed != (canopy_text_equal(status, "unknown") ? 0 : 1))
        return CANOPY_SCAN_CONTRACT;
    if (kind[0] == '\0') {
        if (value != -1) return CANOPY_SCAN_CONTRACT;  // a value without a kind
    } else {
        // `StatusRecord` permits exactly one detail: bounded volume on audio.
        if (!canopy_text_equal(kind, "volume")) return CANOPY_SCAN_CONTRACT;
        if (!canopy_text_equal(domain, "audio")) return CANOPY_SCAN_CONTRACT;
        if (value < 0) return CANOPY_SCAN_CONTRACT;
    }

    canopy_copy_text(row->domain, static_cast<int>(sizeof(row->domain)), domain);
    canopy_copy_text(row->status, static_cast<int>(sizeof(row->status)), status);
    canopy_copy_text(row->detail_kind, static_cast<int>(sizeof(row->detail_kind)), kind);
    row->detail_value = value;
    row->observed = observed == 1;
    return CANOPY_SCAN_OK;
}

// Parse one document. The caller names the run with the returned outcome: a
// refused document is never parsed as a prefix or partially applied.
static CanopyProbeOutcome canopy_parse_status_document(const char *data, std::size_t size,
                                                       CanopyStatusDocument *out) {
    if (data == 0 || out == 0) return CANOPY_PROBE_CONTRACT_MISMATCH;
    if (size > static_cast<std::size_t>(CANOPY_STATUS_MAX_BYTES))
        return CANOPY_PROBE_OVERSIZED;
    if (size == 0) return CANOPY_PROBE_UNPARSABLE;
    for (std::size_t index = 0; index < size; ++index)
        if (data[index] == '\0') return CANOPY_PROBE_UNPARSABLE;

    CanopyStatusDocument parsed;
    CanopyStatusRow *rows[3] = {&parsed.audio, &parsed.network, &parsed.power};
    const char *names[3] = {"audio", "network", "power"};
    bool seen_row[3] = {false, false, false};
    bool have_domains = false;
    bool have_source = false;
    bool have_schema = false;

    CanopyCursor cursor;
    cursor.at = data;
    cursor.end = data + size;
    if (!canopy_take(&cursor, '{')) return CANOPY_PROBE_UNPARSABLE;
    for (;;) {
        char key[16];
        if (!canopy_read_string(&cursor, key, static_cast<int>(sizeof(key))))
            return CANOPY_PROBE_UNPARSABLE;
        if (!canopy_take(&cursor, ':')) return CANOPY_PROBE_UNPARSABLE;
        if (canopy_text_equal(key, "domains")) {
            if (have_domains) return CANOPY_PROBE_CONTRACT_MISMATCH;
            have_domains = true;
            if (!canopy_take(&cursor, '{')) return CANOPY_PROBE_UNPARSABLE;
            for (;;) {
                char domain[16];
                if (!canopy_read_string(&cursor, domain, static_cast<int>(sizeof(domain))))
                    return CANOPY_PROBE_UNPARSABLE;
                if (!canopy_take(&cursor, ':')) return CANOPY_PROBE_UNPARSABLE;
                int slot = -1;
                for (int index = 0; index < 3; ++index)
                    if (canopy_text_equal(domain, names[index])) slot = index;
                if (slot < 0) return CANOPY_PROBE_CONTRACT_MISMATCH;
                if (seen_row[slot]) return CANOPY_PROBE_CONTRACT_MISMATCH;
                seen_row[slot] = true;
                const int scan = canopy_parse_row(&cursor, names[slot], rows[slot]);
                if (scan != CANOPY_SCAN_OK)
                    return scan == CANOPY_SCAN_CONTRACT ? CANOPY_PROBE_CONTRACT_MISMATCH
                                                        : CANOPY_PROBE_UNPARSABLE;
                canopy_skip_space(&cursor);
                if (cursor.at < cursor.end && *cursor.at == ',') {
                    ++cursor.at;
                    continue;
                }
                break;
            }
            if (!canopy_take(&cursor, '}')) return CANOPY_PROBE_UNPARSABLE;
        } else if (canopy_text_equal(key, "source")) {
            if (have_source) return CANOPY_PROBE_CONTRACT_MISMATCH;
            have_source = true;
            if (!canopy_read_string(&cursor, parsed.source,
                                    static_cast<int>(sizeof(parsed.source))))
                return CANOPY_PROBE_UNPARSABLE;
        } else if (canopy_text_equal(key, "schema")) {
            // The one sanctioned member beside `domains`/`source`, and a gate:
            // the version is read before any row is applied below, so a
            // document this reader does not implement is refused whole. The
            // three refusals are named separately because they are three
            // different conditions, not one mismatch.
            if (have_schema) return CANOPY_PROBE_CONTRACT_MISMATCH;
            have_schema = true;
            int version = 0;
            // A `schema` whose value is not a non-negative integer is not a
            // version at all: it is a member whose shape the contract lacks.
            if (!canopy_read_schema_version(&cursor, &version))
                return CANOPY_PROBE_CONTRACT_MISMATCH;
            if (version != CANOPY_STATUS_SCHEMA_VERSION)
                return version < CANOPY_STATUS_SCHEMA_VERSION
                        ? CANOPY_PROBE_SCHEMA_OLDER : CANOPY_PROBE_SCHEMA_NEWER;
        } else {
            return CANOPY_PROBE_CONTRACT_MISMATCH;  // a field the contract lacks
        }
        canopy_skip_space(&cursor);
        if (cursor.at < cursor.end && *cursor.at == ',') {
            ++cursor.at;
            continue;
        }
        break;
    }
    if (!canopy_take(&cursor, '}')) return CANOPY_PROBE_UNPARSABLE;
    canopy_skip_space(&cursor);
    if (cursor.at != cursor.end) return CANOPY_PROBE_UNPARSABLE;  // trailing bytes

    if (!have_domains || !have_source) return CANOPY_PROBE_CONTRACT_MISMATCH;
    // A complete document with no `schema` member was written before
    // versioning. It is not admitted as "version 1 by default": its row
    // vocabulary predates the one this reader applies, and an unknown row
    // cannot be told from an old one. This sits after the member-set check so
    // a document missing `domains` or `source` is still named malformed rather
    // than old -- the two are different conditions.
    if (!have_schema) return CANOPY_PROBE_SCHEMA_ABSENT;
    for (int index = 0; index < 3; ++index)
        if (!seen_row[index]) return CANOPY_PROBE_CONTRACT_MISMATCH;
    // The document must name the producer that wrote it. A token the probe
    // cannot emit is a different producer's claim, not this row's provenance.
    if (!canopy_text_equal(parsed.source, CANOPY_STATUS_SOURCE))
        return CANOPY_PROBE_CONTRACT_MISMATCH;

    *out = parsed;
    return CANOPY_PROBE_OK;
}
// END CANOPY_STATUS_PROBE_DOCUMENT

// The program the shell asks the OS for, and the one place it names a binary.
// Both spellings are `tools/ci/status_probe.py`'s: `binary_name()` is the
// program, `ENV_OVERRIDE` is the variable that names an explicit binary. The
// shell does not search a build tree of its own -- "which binary is evidence"
// is answered once per tree by that resolver, and a GUI resolving a second time
// would be the duplicate policy this change exists to remove. An operator (or a
// test) that points `CANOPY_STATUS_BIN` at the binary the contract measured gets
// exactly that binary in the panel; with no override the installed program is
// the subject, and if it cannot be started the run is named `probe-absent`
// (absent, not executable and loader-refused are one class at this boundary).
static QString canopyStatusProgram() {
    const QByteArray override_path = qgetenv("CANOPY_STATUS_BIN");
    if (override_path.isEmpty())
        return QStringLiteral("canopy-status");
    if (!QFileInfo(QString::fromLocal8Bit(override_path)).isFile())
        // The authority calls an override that names nothing a defect, not a
        // skip. The child still cannot start, so the row keeps its fallback;
        // this one line is the whole difference between "the operator pointed
        // at a missing file" and "this host has no probe".
        qWarning() << "CANOPY_STATUS_PROBE: CANOPY_STATUS_BIN names a file that "
                      "does not exist:" << override_path;
    return QString::fromLocal8Bit(override_path);
}

// Runs `canopy-status probe` once and parses its document. The child is
// addressed by argv, never by a shell string, and is read under one fixed byte
// cap and one hard deadline: a runaway or hostile child is killed and named,
// never drained. Its stderr is discarded -- the probe's own refusal names are
// guest-log diagnostics, and no child text may reach a row.
//
// Cost, measured on the development host (Windows, release build): 32 ms
// median per call, process creation included. The guest target is Linux, where
// exec of the same binary is materially cheaper; refresh() runs once per
// overlay open and on an explicit refresh, never per frame and never on a
// timer, so this is a per-gesture cost and not a steady-state load. If the
// guest measurement ever reaches a visible stall, the answer is one short-lived
// single-flight cache beside this call -- not a faster refresh.
static CanopyProbeOutcome readCanopyStatusDocument(CanopyStatusDocument *document) {
    QProcess probe;
    probe.setProgram(canopyStatusProgram());
    probe.setArguments({QStringLiteral("probe")});
    probe.setProcessChannelMode(QProcess::SeparateChannels);
    probe.setStandardErrorFile(QProcess::nullDevice());

    QElapsedTimer clock;
    clock.start();
    probe.start();
    CanopyProbeRun run;
    run.started = probe.waitForStarted(CANOPY_PROBE_TIMEOUT_MS);
    run.timed_out = false;
    run.over_cap = false;
    run.normal_exit = false;
    run.exit_code = -1;
    if (!run.started) {
        // Absent, not executable, or refused by the loader: the same named
        // outcome, because none of them produced a document.
        probe.kill();
        return canopy_classify_probe_run(&run);
    }

    QByteArray output;
    for (;;) {
        const qint64 left = CANOPY_PROBE_TIMEOUT_MS - clock.elapsed();
        if (left <= 0) {
            run.timed_out = true;
            break;
        }
        if (!probe.waitForReadyRead(static_cast<int>(left))) {
            if (probe.state() == QProcess::NotRunning)
                break;
            continue;
        }
        output += probe.readAllStandardOutput();
        if (output.size() > CANOPY_STATUS_MAX_BYTES) {
            run.over_cap = true;
            break;
        }
    }
    if (run.timed_out || run.over_cap) {
        // The reap is charged to the same deadline: kill() is immediate, but a
        // child that ignores it must not hold the GUI thread past the one clock
        // the run is promised. Worst case stays 250 ms, not 450.
        probe.kill();
        const qint64 reap = CANOPY_PROBE_TIMEOUT_MS - clock.elapsed();
        probe.waitForFinished(static_cast<int>(reap > 0 ? reap : 0));
        return canopy_classify_probe_run(&run);
    }
    output += probe.readAllStandardOutput();
    if (output.size() > CANOPY_STATUS_MAX_BYTES) {
        run.over_cap = true;
        return canopy_classify_probe_run(&run);
    }
    run.normal_exit = probe.exitStatus() == QProcess::NormalExit;
    run.exit_code = probe.exitCode();
    const CanopyProbeOutcome outcome = canopy_classify_probe_run(&run);
    if (outcome != CANOPY_PROBE_OK)
        return outcome;
    return canopy_parse_status_document(output.constData(),
                                        static_cast<std::size_t>(output.size()),
                                        document);
}

// Read-only host status backend for Classic quick controls. It is the compiled
// consumer of canopy_features/quick_controls/host_status_provider.py: one
// bounded snapshot of the facts Linux already exposes without root -- the
// kernel default route, the ALSA card list, a battery's capacity/status and the
// session environment. The operstate fallback named in that provider's contract
// is the provider's own reader, not this class's: `_network_from_operstate()`
// in host_status_provider.py reads /sys/class/net/*/operstate, while
// probeNetwork() below reads /proc/net/route alone. Each domain is either a
// bounded fact or one closed reason token; one domain never hides another.
//
// The facts now come from `canopy-status probe` (#1092), the Rust binary that
// serializes `StatusSnapshot.to_dict()`: one argv exec per refresh, one hard
// deadline, one byte cap, and a document that is refused by name rather than
// partially applied. Only when that child cannot be used (absent binary,
// non-zero exit, timeout, oversized or unparsable output, a field outside the
// contract) does this class fall back to the in-process readers below, which
// are kept unchanged and are the only /proc reader left here. Provenance
// follows the row: a probe row says `host-status-file`, a fallback row says
// `host-status`, and no row claims a path that did not produce it.
//
// Every input is opened read-only with a byte cap, nothing is written, and
// there is no shell string, socket, thread, daemon or timer. The probe does not
// run on every frame: view(domain) returns the cached snapshot, refresh()
// performs exactly one pass and is called when the overlay opens plus on an
// explicit refresh. The buttons stay exactly as they are -- control is always
// denied with the existing disclosure reasons.
class QuickControlsHostStatusBackend final : public QObject {
    Q_OBJECT
public:
    explicit QuickControlsHostStatusBackend(QObject *parent = nullptr)
        : QObject(parent) {}

    void setSettingsBridge(bool ready) { m_settingsBridge = ready; }

    // Measurement only: the stage clock calls are not available this early in
    // the file, so the owner hands one in. Null in a normal launch.
    void setMark(std::function<void(const char *)> mark)
    {
        m_mark = std::move(mark);
    }

    // One bounded pass: one child probe, then the in-process readers only for
    // what it did not answer. A refusal downgrades that row to `unknown` and
    // never turns into a confident answer or a silent switch of producer.
    Q_INVOKABLE void refresh() {
        CanopyStatusDocument document;
        if (m_mark) m_mark("qc_probe_begin");
        const CanopyProbeOutcome outcome = readCanopyStatusDocument(&document);
        if (m_mark) m_mark("qc_probe_done");
        m_probeOutcome = QString::fromLatin1(canopy_probe_outcome_token(outcome));
        if (outcome == CANOPY_PROBE_OK) {
            m_network = rowFromDocument(document.network, document.source);
            m_audio = rowFromDocument(document.audio, document.source);
            m_power = rowFromDocument(document.power, document.source);
        } else {
            m_network = inProcessRow(probeNetwork());
            m_audio = inProcessRow(probeAudio());
            m_power = inProcessRow(probePower());
        }
        // `status_contracts.DOMAINS` is audio, network and power: the document
        // has no session row, so this one keeps the in-process environment
        // read (it touches no /proc file) and its own provenance rather than
        // borrowing the probe's.
        m_session = inProcessRow(probeSession());
        qInfo() << "CANOPY_STATUS_PROBE:" << qPrintable(m_probeOutcome);
        emit viewChanged();
    }

    // Named outcome of the last child probe, one of the closed `probe-*`
    // tokens. Diagnostic only: no row text is derived from it and it is never
    // composed from child output. Empty before the first refresh.
    Q_INVOKABLE QString probeOutcome() const { return m_probeOutcome; }

    // The same single read-only view() surface the host-state controller
    // implements, so QuickControlsOverlay.qml keeps one bounded contract.
    Q_INVOKABLE QVariantMap view(const QString &domain) const {
        QVariantMap result;
        if (domain != QStringLiteral("network")
                && domain != QStringLiteral("audio")
                && domain != QStringLiteral("power")
                && domain != QStringLiteral("session")) {
            result.insert(QStringLiteral("domain"), QStringLiteral("unknown"));
            result.insert(QStringLiteral("status"), QStringLiteral("unknown"));
            result.insert(QStringLiteral("status_label"),
                          QStringLiteral("Unknown — no host status"));
            result.insert(QStringLiteral("source"), QStringLiteral("none"));
            result.insert(QStringLiteral("observed"), false);
            result.insert(QStringLiteral("availability"),
                          QStringLiteral("UNAVAILABLE"));
            insertDecision(result, QStringLiteral("control"), false,
                           QStringLiteral("invalid-domain"));
            insertDecision(result, QStringLiteral("settings"), false,
                           QStringLiteral("invalid-domain"));
            result.insert(QStringLiteral("detail_kind"), QString());
            result.insert(QStringLiteral("detail_value"), QString());
            return result;
        }

        const Reading &reading = readingFor(domain);
        result.insert(QStringLiteral("domain"), domain);
        result.insert(QStringLiteral("status"),
                      reading.available ? reading.status
                                        : QStringLiteral("unknown"));
        result.insert(QStringLiteral("status_label"),
                      labelFor(reading.available ? reading.status
                                                 : QStringLiteral("unknown")));
        result.insert(QStringLiteral("source"), reading.source);
        result.insert(QStringLiteral("observed"), reading.available);
        const bool privileged = domain == QStringLiteral("power")
                             || domain == QStringLiteral("session");
        insertDecision(result, QStringLiteral("control"), false,
                       privileged ? QStringLiteral("privileged-host-change")
                                  : QStringLiteral("no-host-interface"));
        insertDecision(result, QStringLiteral("settings"), m_settingsBridge,
                       m_settingsBridge ? QStringLiteral("ok")
                                        : QStringLiteral("bridge-disabled"));
        // Same meaning as the pure model: availability is about what the five
        // wired controls may do, never about whether a status was observed.
        result.insert(QStringLiteral("availability"),
                      m_settingsBridge ? QStringLiteral("AVAILABLE")
                                       : QStringLiteral("UNAVAILABLE"));
        result.insert(QStringLiteral("detail_kind"),
                      reading.available ? reading.detailKind : QString());
        result.insert(QStringLiteral("detail_value"),
                      reading.available ? reading.detailValue : QVariant());
        if (domain == QStringLiteral("power")) {
            // Additive metadata for the total power mapping. The row fields
            // above keep the published QML vocabulary byte-identical for
            // charging/discharging; these fields carry the cases the old
            // three-token mapper could not express.
            result.insert(QStringLiteral("power_present"), reading.powerPresent);
            result.insert(QStringLiteral("power_state"), reading.powerState);
            result.insert(QStringLiteral("power_state_label"), reading.powerLabel);
            result.insert(QStringLiteral("power_row"), reading.powerRowText);
            result.insert(QStringLiteral("power_raw_status"),
                          reading.powerRawStatus);
            result.insert(QStringLiteral("power_on_battery"),
                          reading.powerOnBattery);
            result.insert(QStringLiteral("power_on_mains"), reading.powerOnMains);
        }
        if (domain == QStringLiteral("session")) {
            // Additive key consumed by diagnostics, ignored by trustedView:
            // an unset type keeps a named reason instead of a default token.
            result.insert(QStringLiteral("reason"),
                          reading.available ? reading.reason
                                            : QStringLiteral("session-unset"));
            // The three facts the panel's Session row speaks. Each is its own
            // field, so the row can name the type and the seat independently
            // (and report the lock state as unknown, because this reader has no
            // lock signal). Extra view keys are ignored by trustedView, which
            // validates the fields it reads and no others.
            result.insert(QStringLiteral("session_type"),
                          reading.available ? reading.sessionType : QString());
            result.insert(QStringLiteral("seat"),
                          reading.available ? reading.seat : QString());
        }
        return result;
    }

signals:
    // Emitted only after a full pass so the compiled shell can rebind the same
    // object and invalidate view() bindings without a timer or a second model.
    void viewChanged();

public:
    // Proves the read bound ignores a device's reported st_size and treats an
    // over-limit read as truncation with a usable prefix. Real sysfs attributes
    // report one page (4096 bytes) while "Full\n" is five bytes, so a
    // stat-size comparison against a byte cap rejects a healthy battery.
    static bool selfTestReadBound() {
        class PageSizedBuffer final : public QBuffer {
        public:
            qint64 size() const override { return 4096; }
        };
        PageSizedBuffer shortDevice;
        shortDevice.setData(QByteArrayLiteral("Full\n"));
        // A QBuffer must be open before read(); setData() only stores the
        // bytes. Without this the read fails with "device not open" and the
        // proof below never runs.
        if (!shortDevice.open(QIODevice::ReadOnly)) {
            qCritical() << "POWER_STATUS_MATRIX_READ_BOUND_FAIL: short device"
                           " will not open";
            return false;
        }
        QString reason;
        const QString value = readDeviceBounded(shortDevice, 32, &reason);
        if (!reason.isEmpty() || value != QStringLiteral("Full\n")) {
            qCritical() << "POWER_STATUS_MATRIX_READ_BOUND_FAIL: short device"
                        << reason << value;
            return false;
        }
        PageSizedBuffer longDevice;
        longDevice.setData(QByteArray(64, 'x'));
        if (!longDevice.open(QIODevice::ReadOnly)) {
            qCritical() << "POWER_STATUS_MATRIX_READ_BOUND_FAIL: long device"
                           " will not open";
            return false;
        }
        reason.clear();
        const QString truncated = readDeviceBounded(longDevice, 32, &reason);
        if (truncated.size() != 32
                || reason != QStringLiteral("truncated")) {
            qCritical() << "POWER_STATUS_MATRIX_READ_BOUND_FAIL: long device"
                        << reason << truncated.size();
            return false;
        }
        return true;
    }

private:
    struct Reading {
        bool available = false;
        QString status = QStringLiteral("unknown");
        QString detailKind;
        QVariant detailValue;
        // Total power mapping metadata; defaults describe an absent battery.
        bool powerPresent = false;
        QString powerState = QStringLiteral("absent");
        QString powerLabel = QStringLiteral("No battery");
        QString powerRowText = QStringLiteral("No battery present");
        QString powerRawStatus;
        bool powerOnBattery = false;
        bool powerOnMains = false;
        // Session facts, published as their own view fields. The panel's row
        // reads `session_type`, `seat` and `locked` as three separate facts;
        // folding them into one `detail_kind`/`detail_value` pair could only
        // ever deliver one of them, which is why a Wayland host was reported
        // as "Session type unknown".
        QString sessionType;
        QString seat;
        // Provenance of this exact row: `none` until a producer answers, then
        // the token of the producer that did (`host-status-file` for the Rust
        // probe, `host-status` for the in-process readers).
        QString source = QStringLiteral("none");
        // Closed diagnostic reason for this snapshot (for example
        // "session-unset"). Empty for unobserved domains; QML never renders
        // it and keeps its existing disclosure.
        QString reason;
    };

    static Reading unavailable() {
        // The closed reason is diagnostic only; QML keeps its existing
        // disclosure and never renders provider text.
        return Reading();
    }

    // One row of the probe document. `available` is the document's own
    // `observed`, so an unobserved row stays `unknown` with its provenance
    // intact instead of being filled in from a weaker source.
    static Reading rowFromDocument(const CanopyStatusRow &row, const char *source) {
        Reading reading;
        reading.available = row.observed;
        reading.status = QString::fromLatin1(row.status);
        reading.source = QString::fromLatin1(source);
        // The contract permits one detail (bounded audio volume). It is mapped
        // only alongside an observation: a detail without one would have to
        // claim `observed` it does not have.
        if (row.observed && row.detail_kind[0] != '\0') {
            reading.detailKind = QString::fromLatin1(row.detail_kind);
            reading.detailValue = row.detail_value;
        }
        return reading;
    }

    // The existing producer's provenance token, unchanged: a fallback row says
    // `host-status` exactly as it did before the probe existed. Nothing else
    // about the row is touched, so the fallback keeps today's rows byte for
    // byte.
    static Reading inProcessRow(Reading reading) {
        if (reading.available)
            reading.source = QStringLiteral("host-status");
        return reading;
    }

    const Reading &readingFor(const QString &domain) const {
        if (domain == QStringLiteral("audio"))
            return m_audio;
        if (domain == QStringLiteral("power"))
            return m_power;
        if (domain == QStringLiteral("session"))
            return m_session;
        return m_network;
    }

    // Bound the bytes actually read, never a device-reported size. sysfs
    // attributes report st_size = 4096 (one page) while their content is a
    // handful of bytes; trusting st_size against a 16/32-byte cap rejected a
    // healthy BAT0 capacity/status read. A read longer than `limit` is
    // truncation, not a refusal: the caller still receives the prefix that was
    // read and learns the state from `reason`.
    static QString readDeviceBounded(QIODevice &device, qint64 limit,
                                     QString *reason) {
        const QByteArray data = device.read(limit + 1);
        const bool truncated = data.size() > limit;
        const QByteArray kept =
            truncated ? data.left(static_cast<qsizetype>(limit)) : data;
        for (const char byte : kept) {
            if (static_cast<unsigned char>(byte) > 0x7e) {
                *reason = QStringLiteral("malformed-content");
                return QString();
            }
        }
        reason->clear();
        if (truncated)
            *reason = QStringLiteral("truncated");
        return QString::fromLatin1(kept);
    }

    // The path wrapper keeps the four open-time states distinct and hands the
    // open device to the single owner of the limit rule, so the bound is
    // written once and this wrapper cannot drift from it.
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
        const QString value = readDeviceBounded(file, limit, reason);
        file.close();
        return value;
    }

    // Truncation is a reported state, not a failure: the caller may still use
    // the prefix it received. Every other reason means no usable bytes.
    static bool readFailed(const QString &reason) {
        return !reason.isEmpty()
            && reason != QStringLiteral("truncated");
    }

    static QStringList listBounded(const QString &path, QString *reason) {
        const QDir dir(path);
        if (!dir.exists()) {
            *reason = QStringLiteral("file-absent");
            return QStringList();
        }
        const QStringList names = dir.entryList(
            QDir::AllEntries | QDir::NoDotAndDotDot | QDir::System,
            QDir::Name);
        if (names.size() > 64) {
            *reason = QStringLiteral("file-too-large");
            return QStringList();
        }
        return names;
    }

    Reading probeNetwork() const {
        QString reason;
        QString route = readBounded(
            QStringLiteral("/proc/net/route"), 8192, &reason);
        // 8192 bytes is roughly sixty-four route rows, which a host with VPN,
        // container or multipath routes can exceed. /proc/net/route is a
        // seq_file regenerated whole on every open, so one re-read at a bound
        // above any real table is a fresh complete snapshot, not a
        // continuation of a stream. 1 MiB is about eight thousand 127-byte
        // rows: enough for every table this shell can meet, and still a single
        // bounded read that never grows.
        constexpr qint64 kRouteRetryLimit = 1024 * 1024;
        if (reason == QStringLiteral("truncated")) {
            reason.clear();
            route = readBounded(
                QStringLiteral("/proc/net/route"), kRouteRetryLimit, &reason);
        }
        // A prefix is not a route table. A cut inside the default-route row
        // leaves ten fields, so that row is skipped and `found` stays false --
        // which used to render "disconnected" on a host that is online and
        // typing. A cut before that row would do the same. Anything not read
        // whole, including a still-truncated retry, is unobserved: never a
        // confident status, and never a route that was not in the file.
        if (!reason.isEmpty())
            return unavailable();
        static const QRegularExpression hex32(
            QStringLiteral("\\A[0-9A-Fa-f]{8}\\z"));
        static const QRegularExpression interfaceName(
            QStringLiteral("\\A[A-Za-z0-9_.:-]{1,15}\\z"));
        int rows = 0;
        bool found = false;
        QString interface;
        for (const QString &line : route.split(QLatin1Char('\n'))) {
            const QStringList fields =
                line.simplified().split(QLatin1Char(' '));
            if (fields.size() != 11)
                continue;
            if (fields.at(1).toLower() == QStringLiteral("destination"))
                continue;
            if (!hex32.match(fields.at(1)).hasMatch()
                    || !hex32.match(fields.at(7)).hasMatch())
                continue;
            ++rows;
            if (fields.at(1) != QStringLiteral("00000000")
                    || fields.at(7) != QStringLiteral("00000000"))
                continue;
            bool ok = false;
            const uint flags = fields.at(3).toUInt(&ok, 16);
            if (!ok || !(flags & 0x1))
                continue;
            if (!interfaceName.match(fields.at(0)).hasMatch())
                continue;
            if (!found) {
                found = true;
                interface = fields.at(0);
            }
        }
        if (rows == 0)
            return unavailable();
        Reading reading;
        reading.available = true;
        if (found) {
            reading.status = QStringLiteral("connected");
            reading.detailKind = QStringLiteral("interface");
            reading.detailValue = interface;
        } else {
            reading.status = QStringLiteral("disconnected");
        }
        return reading;
    }

    Reading probeAudio() const {
        QString reason;
        QString cards = readBounded(
            QStringLiteral("/proc/asound/cards"), 4096, &reason);
        // Same rule as the route table. A cut inside a card header fails the
        // header pattern, so the card list used to disappear -- or, on a host
        // with several cards, stop at an earlier one. The file is regenerated
        // whole on open and 64 KiB holds 256 card blocks, the kernel's index
        // maximum, so one re-read settles it; only a still-truncated retry is
        // unobserved rather than an empty observation.
        constexpr qint64 kCardsRetryLimit = 64 * 1024;
        if (reason == QStringLiteral("truncated")) {
            reason.clear();
            cards = readBounded(
                QStringLiteral("/proc/asound/cards"), kCardsRetryLimit,
                &reason);
        }
        if (!reason.isEmpty())
            return unavailable();
        static const QRegularExpression card(
            QStringLiteral("\\A\\s*([0-9]{1,3})\\s+\\[([^\\[\\]]{1,64})\\]\\s*:"));
        for (const QString &line : cards.split(QLatin1Char('\n'))) {
            const QRegularExpressionMatch match = card.match(line);
            if (!match.hasMatch())
                continue;
            bool ok = false;
            const int index = match.captured(1).toInt(&ok);
            const QString name = match.captured(2).trimmed();
            if (!ok || index < 0 || index > 255 || name.isEmpty()
                    || name.size() > 64)
                continue;
            bool printable = true;
            for (const QChar ch : name) {
                const ushort code = ch.unicode();
                if (code < 0x20 || code > 0x7e) {
                    printable = false;
                    break;
                }
            }
            if (!printable)
                continue;
            Reading reading;
            reading.available = true;
            reading.status = QStringLiteral("unknown");
            reading.detailKind = QStringLiteral("audio_card");
            reading.detailValue = name;
            return reading;
        }
        return unavailable();
    }

    Reading probePower() const {
        QString reason;
        const QStringList names = listBounded(
            QStringLiteral("/sys/class/power_supply"), &reason);
        if (!reason.isEmpty())
            return unavailable();
        static const QRegularExpression device(
            QStringLiteral("\\A[A-Za-z0-9_.:-]{1,32}\\z"));
        QStringList candidates;
        for (const QString &name : names) {
            if (candidates.size() >= 8)
                break;
            if (device.match(name).hasMatch())
                candidates.append(name);
        }
        for (const QString &name : candidates) {
            const QString base = QStringLiteral("/sys/class/power_supply/")
                + name;
            QString typeReason;
            const QString kind = readBounded(
                base + QStringLiteral("/type"), 32, &typeReason).trimmed();
            if (readFailed(typeReason))
                continue;
            if (kind.toLower() != QStringLiteral("battery"))
                continue;

            // A missing or hostile capacity keeps the battery present; only
            // the number becomes unknown. Presence is never traded away for a
            // percentage, or a readable Full/Not charging status would vanish.
            QString capacityReason;
            const QString rawCapacity = readBounded(
                base + QStringLiteral("/capacity"), 16,
                &capacityReason).trimmed();
            bool percentKnown = false;
            int percent = -1;
            if (!readFailed(capacityReason)) {
                bool ok = false;
                const int parsed = rawCapacity.toInt(&ok);
                if (ok && !rawCapacity.isEmpty()
                        && rawCapacity.size() <= 3
                        && parsed >= 0 && parsed <= 100) {
                    percentKnown = true;
                    percent = parsed;
                }
            }

            // readBounded bounds the bytes actually read, so a sysfs st_size
            // of 4096 no longer rejects the five-byte "Full\n" status file.
            // A truncated read still yields usable bytes, so readFailed() —
            // not an empty reason — decides whether the word can be trusted.
            QString statusReason;
            const QString rawStatus = readBounded(
                base + QStringLiteral("/status"), 32, &statusReason).trimmed();
            const canopy_power::Row row = canopy_power::mapBatteryStatus(
                true, !readFailed(statusReason), rawStatus.toStdString(),
                percentKnown, percent);

            Reading reading;
            reading.available = true;
            // The vocabulary widened on integration: `full` and `not_charging`
            // are observations both panels now name (labelFor() here,
            // powerStatusLabel() in SettingsPanel.qml). The total mapper keeps
            // its three published tokens, so the two named observations are
            // carried onto the wider vocabulary and every other state keeps
            // the mapper's own token.
            const QString stateToken = QString::fromLatin1(row.state);
            if (stateToken == QStringLiteral("full")) {
                reading.status = QStringLiteral("full");
            } else if (stateToken == QStringLiteral("not-charging")) {
                reading.status = QStringLiteral("not_charging");
            } else {
                reading.status = QString::fromLatin1(row.token);
            }
            if (percentKnown) {
                reading.detailKind = QStringLiteral("battery");
                reading.detailValue = percent;
            }
            reading.powerPresent = row.present;
            reading.powerState = QString::fromLatin1(row.state);
            reading.powerLabel = QString::fromLatin1(row.label);
            reading.powerRowText = QString::fromStdString(row.row);
            reading.powerRawStatus = QString::fromStdString(row.raw);
            reading.powerOnBattery = row.onBattery;
            reading.powerOnMains = row.onMains;
            return reading;
        }
        return unavailable();
    }

    Reading probeSession() const {
        // Only these tokens name a desktop session. "tty" is deliberately
        // absent: a console or SSH login is not a desktop session type, and
        // over SSH XDG_SESSION_TYPE is commonly "tty" even when the machine's
        // graphical session is X11 or Wayland.
        static const QSet<QString> desktopSessionTypes = {
            QStringLiteral("x11"), QStringLiteral("wayland"),
            QStringLiteral("mir"), QStringLiteral("unspecified")};
        static const QRegularExpression desktopToken(
            QStringLiteral("\\A[A-Za-z0-9_.-]{1,32}\\z"));
        const bool haveType = qEnvironmentVariableIsSet("XDG_SESSION_TYPE");
        const bool haveDesktop =
            qEnvironmentVariableIsSet("XDG_CURRENT_DESKTOP");
        const QString rawType = haveType
            ? qEnvironmentVariable("XDG_SESSION_TYPE") : QString();
        const QString rawDesktop = haveDesktop
            ? qEnvironmentVariable("XDG_CURRENT_DESKTOP") : QString();
        QString sessionType;
        // Closed reason, never free text. The session type starts unset and
        // only a declared desktop type can fill it; there is no fallback that
        // turns an absent value into "tty".
        QString reason = QStringLiteral("session-unset");
        if (haveType) {
            const QString candidate = rawType.trimmed().toLower();
            // A declared "tty" is a console login, not a desktop session
            // type: it is refused instead of rendered as one.
            if (candidate.size() <= 16
                    && candidate != QStringLiteral("tty")
                    && desktopSessionTypes.contains(candidate)) {
                sessionType = candidate;
                reason = QStringLiteral("ok");
            } else if (!candidate.isEmpty()
                       && candidate != QStringLiteral("tty")) {
                reason = QStringLiteral("malformed-content");
            }
        }
        QString desktop;
        if (haveDesktop) {
            const QString candidate =
                rawDesktop.trimmed().split(QLatin1Char(':')).first();
            if (desktopToken.match(candidate).hasMatch())
                desktop = candidate;
        }
        // The seat is a third fact, not a synonym for the type or the desktop
        // name. It is bounded by the same token rule the panel accepts, and an
        // absent or malformed value leaves it empty so the row says "Seat
        // unknown" instead of borrowing another field.
        QString seat;
        const QString rawSeat = qEnvironmentVariableIsSet("XDG_SEAT")
            ? qEnvironmentVariable("XDG_SEAT") : QString();
        const QString seatCandidate = rawSeat.trimmed();
        if (seatCandidate.size() <= 16 && desktopToken.match(seatCandidate).hasMatch())
            seat = seatCandidate;
        Reading reading;
        if (sessionType.isEmpty() && desktop.isEmpty()) {
            // Neither XDG_SESSION_TYPE nor XDG_CURRENT_DESKTOP was exported:
            // this shell read no session fact at all, and "Active" would be a
            // state it never observed. Report the row as unobserved and keep
            // the closed reason for diagnosis; the panels then say which fact
            // is missing instead of inventing one from "the process runs".
            reading.reason = reason;
            return reading;
        }
        reading.available = true;
        // The provider has no lock signal on this path, so the honest token is
        // the current, running session; "locked" is never invented.
        reading.status = QStringLiteral("active");
        reading.reason = reason;
        // The type and the seat are published as their own fields. The row
        // reads them separately, so a desktop name can no longer displace the
        // session type: before this, a host reporting Wayland + KDE reached the
        // panel as `detail_kind=desktop` and the row said "Session type
        // unknown" about a session whose type it had just read.
        reading.sessionType = sessionType;
        reading.seat = seat;
        if (!desktop.isEmpty()) {
            // The desktop name is a fact even when the type is unset; it is
            // not a session type and does not fill one in.
            reading.detailKind = QStringLiteral("desktop");
            reading.detailValue = desktop;
        } else if (!sessionType.isEmpty()) {
            reading.detailKind = QStringLiteral("session_type");
            reading.detailValue = sessionType;
        }
        // A desktop name or a declared type was read, so the row reports the
        // running session with the detail it actually has. The no-fact case
        // returned above as unobserved.
        return reading;
    }

    static QString labelFor(const QString &token) {
        if (token == QStringLiteral("connected")) return QStringLiteral("Connected");
        if (token == QStringLiteral("disconnected")) return QStringLiteral("Not connected");
        if (token == QStringLiteral("muted")) return QStringLiteral("Muted");
        if (token == QStringLiteral("unmuted")) return QStringLiteral("Sound on");
        if (token == QStringLiteral("charging")) return QStringLiteral("Charging");
        if (token == QStringLiteral("discharging")) return QStringLiteral("On battery");
        if (token == QStringLiteral("full")) return QStringLiteral("Fully charged");
        if (token == QStringLiteral("not_charging")) return QStringLiteral("Plugged in, not charging");
        if (token == QStringLiteral("active")) return QStringLiteral("Active");
        if (token == QStringLiteral("locked")) return QStringLiteral("Locked");
        if (token == QStringLiteral("suspended")) return QStringLiteral("Suspended");
        return QStringLiteral("Unknown — no host status");
    }

    static void insertDecision(QVariantMap &view, const QString &key,
                               bool allowed, const QString &reason) {
        QString disclosure;
        if (reason == QStringLiteral("ok"))
            disclosure = QStringLiteral("Available");
        else if (reason == QStringLiteral("bridge-disabled"))
            disclosure = QStringLiteral("Unavailable — host control bridge disabled");
        else if (reason == QStringLiteral("privileged-host-change"))
            disclosure = QStringLiteral("Unavailable — privileged host changes are not performed");
        else if (reason == QStringLiteral("invalid-domain"))
            disclosure = QStringLiteral("Unavailable — unknown control domain");
        else
            disclosure = QStringLiteral("Unavailable — no host control interface");
        QVariantMap decision;
        decision.insert(QStringLiteral("allowed"), allowed);
        decision.insert(QStringLiteral("reason"), reason);
        decision.insert(QStringLiteral("disclosure"), disclosure);
        view.insert(key, decision);
    }

    Reading m_network;
    Reading m_audio;
    Reading m_power;
    Reading m_session;
    // Closed `probe-*` token of the last refresh; empty until the first one.
    QString m_probeOutcome;
    bool m_settingsBridge = false;
    std::function<void(const char *)> m_mark;
};

// Canonical fixture types and tables are declared before the class so the
// compiled self-test can consume the same vectors generated on the Python side.
struct NativeDisplayFixtureStep {
    const char *call; const char *connectors; const char *primary;
    int width; int height; double scale; const char *connector;
};
struct NativeDisplayFixtureCase {
    const char *id; int start; int count;
    const char *kind; const char *reason; int width; int height;
    const char *changes;
};
extern const NativeDisplayFixtureStep kNativeDisplaySteps[24];
extern const NativeDisplayFixtureCase kNativeDisplayCases[15];

// ---------------------------------------------------------------------------
// Native display host bridge (M2/M3/M4 wired boundary).
//
// This is the compiled consumer of the contract implemented by
// canopy_features/dock/display_change_response.py,
// canopy_features/dock/display_scaling_contract.py and
// canopy_features/quick_controls/native_display_contract.py. Observation comes
// only from Qt platform screen signals supplied by the running compositor
// (KWin/X11 or KWin/Wayland). There is no timer, poll, thread, socket, process,
// second compositor or duplicate Plasma service. The bridge is inert unless
// --native-display-host is passed, so every approved visual/screenshot fixture
// is unchanged by default.
class NativeDisplayHostBridge final : public QObject {
    Q_OBJECT
public:
    explicit NativeDisplayHostBridge(QObject *parent = nullptr) : QObject(parent) {}

    // Upstream-service reuse: one connection per Qt screen signal, no daemon.
    void install(QGuiApplication *app) {
        if (m_wired || app == nullptr)
            return;
        connect(app, &QGuiApplication::screenAdded,
                this, &NativeDisplayHostBridge::onScreenAdded);
        connect(app, &QGuiApplication::screenRemoved,
                this, &NativeDisplayHostBridge::onScreenRemoved);
        connect(app, &QGuiApplication::primaryScreenChanged,
                this, &NativeDisplayHostBridge::onPrimaryScreenChanged);
        for (QScreen *screen : QGuiApplication::screens())
            connectScreen(screen);
        m_wired = true;
        qInfo() << "CANOPY_NATIVE_DISPLAY_WIRED: qt screen signals only";
    }

    Q_INVOKABLE QVariantMap snapshot() const {
        QVariantMap out;
        out.insert(QStringLiteral("wired"), m_wired);
        out.insert(QStringLiteral("sequence"), m_sequence);
        out.insert(QStringLiteral("kind"), m_last.kind);
        out.insert(QStringLiteral("width"), m_last.width);
        out.insert(QStringLiteral("height"), m_last.height);
        out.insert(QStringLiteral("reason"), m_last.reason);
        out.insert(QStringLiteral("changes"), m_changes);
        out.insert(QStringLiteral("source"), m_last.source);
        out.insert(QStringLiteral("last_safe_width"), m_lastWidth);
        out.insert(QStringLiteral("last_safe_height"), m_lastHeight);
        return out;
    }

    Q_INVOKABLE QString json() const {
        return QString::fromUtf8(QJsonDocument(
            QJsonObject::fromVariantMap(snapshot())).toJson(QJsonDocument::Compact));
    }

    // One-shot, explicit refresh for the read-only adapter command. Not a loop.
    Q_INVOKABLE bool refreshFromScreens() {
        scanScreens(QStringLiteral("qt.manual-refresh"));
        return true;
    }

    // Trusted entry point 1: adapt one frozen topology snapshot through the
    // recovery decision contract (ScreenTopologyModel -> RecoveryResult ->
    // DisplayChangeResponse.handle_recovery_result).
    bool applyRecoverySnapshot(const QStringList &connectors,
                               const QString &primary, int width, int height,
                               const QString &source) {
        ++m_sequence;
        const Decision invalid = decision(
            QStringLiteral("hold"), m_lastWidth, m_lastHeight,
            QStringLiteral("invalid_event"), source);
        if (!validConnectorList(connectors)) {
            commit(invalid, QString(), false);
            return false;
        }
        if (connectors.isEmpty()) {
            if (!primary.isEmpty() || width != 0 || height != 0) {
                commit(invalid, QString(), false);
                return false;
            }
            // Mirror HandleRecoveryResult: the last monitor disappearing is
            // one bounded disconnect change, even though the plan suspends.
            const QString gone = changesToken(disconnectPairs(m_connectors));
            m_connectors.clear();
            m_primary.clear();
            m_width = 0;
            m_height = 0;
            m_hasTopology = true;
            m_changes = gone;
            commit(decision(QStringLiteral("suspend"), m_lastWidth, m_lastHeight,
                            QStringLiteral("no_display"), source),
                   signature(QStringLiteral("disconnect"), QString(), 0, 0,
                             1.0, gone),
                   true);
            return true;
        }
        if (!legalConnector(primary) || !connectors.contains(primary)
                || !validSize(width, 7680) || !validSize(height, 4320)) {
            commit(invalid, QString(), false);
            return false;
        }
        const QPair<int, int> safe = clampResolution(width, height);
        QStringList sorted = connectors;
        sorted.sort();
        QStringList pairs;
        bool resolutionChanged = false;
        bool primaryChanged = false;
        bool disconnected = false;
        if (!m_hasTopology) {
            for (const QString &name : sorted)
                pairs.append(QStringLiteral("connect:") + name);
        } else {
            for (const QString &name : m_connectors) {
                if (!sorted.contains(name)) {
                    pairs.append(QStringLiteral("disconnect:") + name);
                    disconnected = true;
                }
            }
            for (const QString &name : sorted) {
                if (!m_connectors.contains(name)) {
                    pairs.append(QStringLiteral("connect:") + name);
                    continue;
                }
                const bool wasPrimary = (name == m_primary);
                const bool isPrimary = (name == primary);
                if (wasPrimary != isPrimary) {
                    pairs.append(QStringLiteral("primary_changed:") + name);
                    primaryChanged = true;
                }
                if (isPrimary && (m_width != safe.first
                                  || m_height != safe.second)) {
                    pairs.append(QStringLiteral("resolution_changed:") + name);
                    resolutionChanged = true;
                }
            }
        }
        const QString changes = changesToken(pairs);
        m_changes = changes;
        m_connectors = sorted;
        m_primary = primary;
        m_width = safe.first;
        m_height = safe.second;
        m_hasTopology = true;
        // Mirror DisplayChangeResponse.handle_recovery_result at the #756
        // contract: resolution, then primary, then a surviving-primary
        // disconnect, then connect. Previously a removed secondary was
        // mislabelled "connect" and deduplicated as no_op.
        const QString kind = resolutionChanged ? QStringLiteral("resolution_changed")
            : primaryChanged ? QStringLiteral("primary_changed")
            : disconnected ? QStringLiteral("disconnect")
            : QStringLiteral("connect");
        const int layoutWidth = qMin(1200, safe.first);
        const int layoutHeight = qMin(750, safe.second);
        const Decision plan = (safe.first < 720 || safe.second < 480)
            ? decision(QStringLiteral("hold"), m_lastWidth, m_lastHeight,
                       QStringLiteral("below_minimum"), source)
            : !dockFits(layoutWidth, layoutHeight, 1.0)
            ? decision(QStringLiteral("hold"), m_lastWidth, m_lastHeight,
                       QStringLiteral("unsafe_geometry"), source)
            : decision(QStringLiteral("relayout"), layoutWidth, layoutHeight,
                       kind, source);
        // DisplayEvent.changes participates in the dedupe signature, so a
        // secondary add/remove is a distinct event even when the primary
        // geometry is identical.
        commit(plan, signature(kind, primary, safe.first, safe.second,
                               1.0, changes), true);
        return true;
    }

    // Trusted entry point 2: adapt one logical-DPI signal (physical pixels
    // plus the device scale reported by the platform) through the scaling
    // contract, including the half-up conversion and the 150% trap guard.
    bool applyLogicalDpiChange(int physicalWidth, int physicalHeight,
                               qreal scale, const QString &connector,
                               const QString &source) {
        ++m_sequence;
        if (!legalConnector(connector) || !validSize(physicalWidth, 7680)
                || !validSize(physicalHeight, 7680) || !validScale(scale)) {
            commit(decision(QStringLiteral("hold"), m_lastWidth, m_lastHeight,
                            QStringLiteral("invalid_event"), source),
                   QString(), false);
            return false;
        }
        const int logicalWidth = qRound(double(physicalWidth) / scale);
        const int logicalHeight = qRound(double(physicalHeight) / scale);
        if (logicalWidth < 720 || logicalHeight < 480) {
            commit(decision(QStringLiteral("hold"), m_lastWidth, m_lastHeight,
                            QStringLiteral("below_minimum"), source),
                   signature(QStringLiteral("dpi_changed"), connector,
                             physicalWidth, physicalHeight, scale),
                   true);
            return true;
        }
        const int width = qMin(1200, logicalWidth);
        const int height = qMin(750, logicalHeight);
        if (!dockFits(width, height, scale)) {
            commit(decision(QStringLiteral("hold"), m_lastWidth, m_lastHeight,
                            QStringLiteral("unsafe_geometry"), source),
                   signature(QStringLiteral("dpi_changed"), connector,
                             physicalWidth, physicalHeight, scale),
                   true);
            return true;
        }
        Decision plan;
        if (width == m_lastWidth && height == m_lastHeight) {
            plan = decision(QStringLiteral("no_op"), width, height,
                            QStringLiteral("logical_size_unchanged"), source);
        } else {
            plan = decision(QStringLiteral("relayout"), width, height,
                            QStringLiteral("logical_dpi_changed"), source);
        }
        commit(plan, signature(QStringLiteral("dpi_changed"), connector,
                               physicalWidth, physicalHeight, scale),
               true);
        return true;
    }

    static int selfTest() {
        int failures = 0;
        for (const NativeDisplayFixtureCase &fixture : kNativeDisplayCases) {
            NativeDisplayHostBridge bridge;
            for (int i = 0; i < fixture.count; ++i) {
                const NativeDisplayFixtureStep &step =
                    kNativeDisplaySteps[fixture.start + i];
                if (QString::fromUtf8(step.call) == QStringLiteral("recovery")) {
                    const QStringList names = QString::fromUtf8(step.connectors)
                        .split(QLatin1Char(','), Qt::SkipEmptyParts);
                    bridge.applyRecoverySnapshot(
                        names, QString::fromUtf8(step.primary),
                        step.width, step.height, QStringLiteral("qt.screen"));
                } else {
                    bridge.applyLogicalDpiChange(
                        step.width, step.height, step.scale,
                        QString::fromUtf8(step.connector),
                        QStringLiteral("qt.screen"));
                }
            }
            const QVariantMap out = bridge.snapshot();
            const QString kind = out.value(QStringLiteral("kind")).toString();
            const QString reason = out.value(QStringLiteral("reason")).toString();
            const int width = out.value(QStringLiteral("width")).toInt();
            const int height = out.value(QStringLiteral("height")).toInt();
            const QString changes = out.value(QStringLiteral("changes")).toString();
            const bool ok = kind == QString::fromUtf8(fixture.kind)
                && reason == QString::fromUtf8(fixture.reason)
                && width == fixture.width && height == fixture.height
                && changes == QString::fromUtf8(fixture.changes);
            qInfo().noquote() << "CANOPY_NATIVE_DISPLAY_VECTOR"
                              << QString::fromUtf8(fixture.id) << kind
                              << width << height << reason << changes;
            if (!ok) {
                qCritical() << "CANOPY_NATIVE_DISPLAY_VECTOR_FAIL"
                            << QString::fromUtf8(fixture.id);
                ++failures;
            }
        }
        if (failures == 0)
            qInfo() << "CANOPY_NATIVE_DISPLAY_SELF_TEST_PASS: vectors="
                    << int(sizeof(kNativeDisplayCases) / sizeof(kNativeDisplayCases[0]));
        else
            qCritical() << "CANOPY_NATIVE_DISPLAY_SELF_TEST_FAIL: vectors="
                        << failures;
        return failures == 0 ? 0 : 1;
    }

public slots:
    void onScreenAdded(QScreen *screen) {
        connectScreen(screen);
        scanScreens(QStringLiteral("qt.screenAdded"));
    }
    void onScreenRemoved(QScreen *) {
        scanScreens(QStringLiteral("qt.screenRemoved"));
    }
    void onPrimaryScreenChanged(QScreen *) {
        scanScreens(QStringLiteral("qt.primaryScreenChanged"));
    }
    void onScreenGeometryChanged(const QRect &) {
        scanScreens(QStringLiteral("qt.geometryChanged"));
    }
    void onLogicalDpiChanged(qreal) {
        applyDpiFromPlatform(QStringLiteral("qt.logicalDpiChanged"));
    }
    void onPhysicalDpiChanged(qreal) {
        applyDpiFromPlatform(QStringLiteral("qt.physicalDpiChanged"));
    }

signals:
    void planReady(const QVariantMap &plan);

private:
    struct Decision {
        int sequence;
        QString kind;
        int width;
        int height;
        QString reason;
        QString source;
    };

    static bool legalConnector(const QString &name) {
        if (name.isEmpty() || name.size() > 64)
            return false;
        const QChar first = name.at(0);
        if (!first.isLetterOrNumber() || first.unicode() > 127)
            return false;
        for (const QChar ch : name) {
            const ushort code = ch.unicode();
            const bool ok = (code >= 'a' && code <= 'z') || (code >= 'A' && code <= 'Z')
                || (code >= '0' && code <= '9') || code == '.' || code == '_'
                || code == '-';
            if (!ok)
                return false;
        }
        return true;
    }

    static bool validConnectorList(const QStringList &list) {
        if (list.size() > 16)
            return false;
        for (const QString &name : list) {
            if (!legalConnector(name))
                return false;
        }
        return QSet<QString>(list.cbegin(), list.cend()).size() == list.size();
    }

    static bool validSize(int value, int limit) {
        return value >= 1 && value <= limit;
    }

    static bool validScale(qreal scale) {
        return std::isfinite(scale) && scale > 0.0 && scale <= 4.0;
    }

    // Mirrors display_geometry_contract.validate_dock_bounds in logical pixels.
    static bool dockFits(int width, int height, qreal scale) {
        if (!validScale(scale) || width <= 0 || height <= 0)
            return false;
        const double rowWidth = 8 * 58 + 7 * 7;
        const double dockWidth = qMin(double(width) - 32.0, rowWidth + 24.0);
        const double x = (double(width) - dockWidth) / 2.0;
        const double y = double(height) - 22.0 - 88.0;
        return dockWidth > 0.0 && x >= -1.0 && x + dockWidth <= double(width) + 1.0
            && y >= 32.0 && y + 88.0 <= double(height) + 1.0
            && qAbs(x + dockWidth / 2.0 - double(width) / 2.0) <= 2.0;
    }

    // Mirrors screen_topology_change.SUPPORTED_RESOLUTIONS / nearest_supported_resolution.
    static QPair<int, int> clampResolution(int width, int height) {
        static const int sizes[][2] = {
            {640, 480}, {800, 600}, {1024, 768}, {1280, 720},
            {1366, 768}, {1440, 900}, {1600, 900}, {1920, 1080},
            {2560, 1440}, {3840, 2160},
        };
        QPair<int, int> best = {sizes[0][0], sizes[0][1]};
        int bestDistance = qAbs(width - sizes[0][0]) + qAbs(height - sizes[0][1]);
        for (const auto &size : sizes) {
            const int distance = qAbs(width - size[0]) + qAbs(height - size[1]);
            if (distance < bestDistance
                    || (distance == bestDistance
                        && (size[0] < best.first
                            || (size[0] == best.first && size[1] < best.second)))) {
                best = {size[0], size[1]};
                bestDistance = distance;
            }
        }
        return best;
    }

    static QStringList disconnectPairs(const QStringList &connectors) {
        QStringList names = connectors;
        names.sort();
        QStringList pairs;
        for (const QString &name : names)
            pairs.append(QStringLiteral("disconnect:") + name);
        return pairs;
    }

    static QString changesToken(const QStringList &pairs) {
        QStringList sorted = pairs;
        sorted.sort();
        return sorted.isEmpty() ? QStringLiteral("none") : sorted.join(QLatin1Char(';'));
    }

    static QString signature(const QString &kind, const QString &connector,
                             int width, int height, qreal scale,
                             const QString &changes = QString()) {
        QString sig = QStringLiteral("%1|%2|%3|%4|%5").arg(kind, connector)
            .arg(width).arg(height).arg(scale, 0, 'f', 3);
        if (!changes.isEmpty())
            sig += QLatin1Char('|') + changes;
        return sig;
    }

    Decision decision(const QString &kind, int width, int height,
                      const QString &reason, const QString &source) const {
        return Decision{m_sequence, kind, width, height, reason, source};
    }

    void commit(const Decision &raw, const QString &sig, bool dedupe) {
        Decision result = raw;
        // Pure model: identical signals are suppressed once; hostile events
        // bypass dedupe so repeated malformed data keeps reporting a hold.
        if (dedupe && sig == m_signature) {
            result = Decision{m_sequence, QStringLiteral("no_op"), raw.width,
                              raw.height, QStringLiteral("unchanged"), raw.source};
        } else if (dedupe) {
            m_signature = sig;
        }
        m_history.append(result);
        if (m_history.size() > 64)
            m_history.removeFirst();
        m_last = result;
        if (result.kind == QStringLiteral("relayout")) {
            m_lastWidth = result.width;
            m_lastHeight = result.height;
        }
        if (result.kind != QStringLiteral("no_op"))
            emit planReady(snapshot());
    }

    void connectScreen(QScreen *screen) {
        if (screen == nullptr)
            return;
        connect(screen, &QScreen::geometryChanged,
                this, &NativeDisplayHostBridge::onScreenGeometryChanged);
        connect(screen, &QScreen::logicalDotsPerInchChanged,
                this, &NativeDisplayHostBridge::onLogicalDpiChanged);
        connect(screen, &QScreen::physicalDotsPerInchChanged,
                this, &NativeDisplayHostBridge::onPhysicalDpiChanged);
    }

    void scanScreens(const QString &source) {
        const QList<QScreen *> screens = QGuiApplication::screens();
        QScreen *primaryScreen = QGuiApplication::primaryScreen();
        QStringList names;
        QString primary;
        int width = 0;
        int height = 0;
        for (QScreen *screen : screens) {
            if (screen == nullptr || !legalConnector(screen->name()))
                continue;
            names.append(screen->name());
            if (screen == primaryScreen) {
                primary = screen->name();
                const QSize size = screen->size();
                width = size.width();
                height = size.height();
            }
        }
        if (names.isEmpty()) {
            applyRecoverySnapshot(QStringList(), QString(), 0, 0, source);
            return;
        }
        applyRecoverySnapshot(names, primary, width, height, source);
    }

    void applyDpiFromPlatform(const QString &source) {
        QScreen *screen = QGuiApplication::primaryScreen();
        if (screen == nullptr || !legalConnector(screen->name())) {
            ++m_sequence;
            commit(decision(QStringLiteral("hold"), m_lastWidth, m_lastHeight,
                            QStringLiteral("invalid_event"), source),
                   QString(), false);
            return;
        }
        const qreal scale = screen->devicePixelRatio();
        if (!validScale(scale)) {
            ++m_sequence;
            commit(decision(QStringLiteral("hold"), m_lastWidth, m_lastHeight,
                            QStringLiteral("invalid_event"), source),
                   QString(), false);
            return;
        }
        const QSize size = screen->size();
        applyLogicalDpiChange(qRound(size.width() * scale),
                              qRound(size.height() * scale), scale,
                              screen->name(), source);
    }

    bool m_wired = false;
    bool m_hasTopology = false;
    int m_sequence = 0;
    int m_width = 0;
    int m_height = 0;
    int m_lastWidth = 1200;
    int m_lastHeight = 750;
    QString m_primary;
    QString m_changes = QStringLiteral("none");
    QString m_signature;
    QStringList m_connectors;
    QVector<Decision> m_history;
    Decision m_last{0, QStringLiteral("no_op"), 1200, 750,
                    QStringLiteral("unchanged"), QStringLiteral("none")};
};

// Canonical vectors shared with the Python producer (see the generator in
// scratch/native_host_wiring/). Kept in this compiled translation unit so the
// binary self-test needs no external fixture file.
// Generated by scratch/native_host_wiring/generate_vectors.py.
const NativeDisplayFixtureStep kNativeDisplaySteps[] = {
    {"recovery", "HDMI-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1,DP-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1,DP-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1", "HDMI-1", 1280, 720, 1.000, ""},
    {"recovery", "HDMI-1,DP-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1,DP-1", "DP-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1,DP-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1,DP-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "HDMI-1", "HDMI-1", 1600, 1000, 1.000, ""},
    {"recovery", "HDMI-1", "HDMI-1", 1920, 1080, 1.000, ""},
    {"recovery", "", "", 0, 0, 1.000, ""},
    {"dpi", "", "", 1920, 1080, 1.500, "HDMI-1"},
    {"dpi", "", "", 1920, 1080, 2.000, "HDMI-1"},
    {"dpi", "", "", 1200, 750, 1.000, "HDMI-1"},
    {"dpi", "", "", 1000, 600, 2.000, "HDMI-1"},
    {"dpi", "", "", 1920, 1080, 1.500, "HDMI-1"},
    {"dpi", "", "", 1920, 1080, 1.500, "HDMI-1"},
    {"dpi", "", "", 1920, 1080, 5.000, "HDMI-1"},
    {"dpi", "", "", 1920, 1080, 1.500, "bad|connector"},
};
const NativeDisplayFixtureCase kNativeDisplayCases[] = {
    {"recovery_initial", 0, 1, "relayout", "connect", 1200, 750, "connect:HDMI-1"},
    {"recovery_secondary_connect", 1, 2, "relayout", "connect", 1200, 750, "connect:DP-1"},
    {"recovery_secondary_disconnect", 3, 2, "relayout", "disconnect", 1200, 750, "disconnect:DP-1"},
    {"recovery_resolution_changed", 5, 2, "relayout", "resolution_changed", 1200, 720, "resolution_changed:HDMI-1"},
    {"recovery_primary_changed", 7, 2, "relayout", "primary_changed", 1200, 750, "primary_changed:DP-1;primary_changed:HDMI-1"},
    {"recovery_secondary_toggle", 9, 4, "relayout", "connect", 1200, 750, "connect:DP-1"},
    {"recovery_unsupported_clamped", 13, 1, "relayout", "connect", 1200, 750, "connect:HDMI-1"},
    {"recovery_last_monitor_removed", 14, 2, "suspend", "no_display", 1200, 750, "disconnect:HDMI-1"},
    {"dpi_150_percent", 16, 1, "relayout", "logical_dpi_changed", 1200, 720, "none"},
    {"dpi_200_percent", 17, 1, "relayout", "logical_dpi_changed", 960, 540, "none"},
    {"dpi_logical_unchanged", 18, 1, "no_op", "logical_size_unchanged", 1200, 750, "none"},
    {"dpi_below_minimum", 19, 1, "hold", "below_minimum", 1200, 750, "none"},
    {"dpi_duplicate_signal", 20, 2, "no_op", "unchanged", 1200, 720, "none"},
    {"dpi_hostile_scale", 22, 1, "hold", "invalid_event", 1200, 750, "none"},
    {"dpi_hostile_connector", 23, 1, "hold", "invalid_event", 1200, 750, "none"},
};

// ---- One Classic overlay ordering -------------------------------------------
// Topmost first. Both the stacking value (z) and the QML focus rank are
// derived from this one list; no overlay may carry an independent z or rank.
// "menu" is the popup layer: it has a rank but no item in the content scene,
// so it never receives a stacking value.
static const QStringList &classicOverlayOrder() {
    static const QStringList order{
        QStringLiteral("menu"),
        QStringLiteral("launcher"),
        QStringLiteral("quick_controls"),
        QStringLiteral("settings"),
        QStringLiteral("notifications")
    };
    return order;
}

static int classicOverlayRank(const QString &id) {
    const int index = classicOverlayOrder().indexOf(id);
    return index < 0 ? 0 : index + 1;
}

static int classicOverlayZ(const QString &id) {
    const int rank = classicOverlayRank(id);
    if (rank == 0)
        return 0;
    // Rank 1 is topmost and gets the largest value. Values stay above the dock
    // and chrome (z 20) and below the popup layer, which owns its own overlay.
    return 100 + (classicOverlayOrder().size() - rank);
}

// The overlay items in the compiled scene, in the one order. "menu" has no
// content item: it is the popup layer and is handled by ShellMenuBar.
struct ClassicOverlayEntry {
    const char *objectName;
    const char *overlayId;
};

static const ClassicOverlayEntry kClassicOverlayItems[] = {
    {"canopyApplicationLauncher", "launcher"},
    {"canopyQuickControlsOverlay", "quick_controls"},
    {"canopySettingsPanel", "settings"},
    {"canopyNotificationCenterOverlay", "notifications"}
};

// Receives the QML overlayStackEvent signal. A QObject slot is used because
// the signal is declared in QML, so only the string-based connect applies.
class ClassicOverlayEventLogger final : public QObject {
    Q_OBJECT
public slots:
    void onOverlayEvent(const QString &action, const QString &overlay,
                        const QString &target) {
        qInfo().noquote() << "CLASSIC_OVERLAY_EVENT" << action
                          << "overlay=" + overlay << "target=" + target
                          << "rank=" << classicOverlayRank(overlay);
    }
};

// Applies the one ordering to every overlay item: the stacking value and the
// rank the QML focus stack reads both come from classicOverlayOrder(). It
// refuses to run a scene where the two could disagree, and wires the
// observable open/close/focus handoff events.
//
// The two host-registered panels are built on first open, so they are absent
// from the scene when this runs at startup. Absence of exactly those two is
// expected, not a refusal: the arithmetic below is still computed and checked
// for every entry in the table, and each panel applies its own rank and z from
// the same table when it is created. A missing launcher or notification centre
// is still a hard failure.
static bool classicOverlayBuiltOnFirstOpen(const QString &overlayId) {
    return overlayId == QStringLiteral("quick_controls")
        || overlayId == QStringLiteral("settings");
}

static bool applyClassicOverlayOrder(QQuickWindow *window, QString *reason) {
    if (!window) {
        *reason = QStringLiteral("no window");
        return false;
    }
    QQuickItem *content = window->contentItem();
    // The popup layer is the first rank and has the largest stacking value;
    // every content overlay must descend from it in order.
    int previousRank = classicOverlayRank(QStringLiteral("menu"));
    int previousZ = classicOverlayZ(QStringLiteral("menu"));
    for (const ClassicOverlayEntry &entry : kClassicOverlayItems) {
        const QString id = QString::fromLatin1(entry.overlayId);
        const int rank = classicOverlayRank(id);
        const int z = classicOverlayZ(id);
        if (rank != previousRank + 1 || z >= previousZ) {
            *reason = QStringLiteral("order is not strictly topmost-first at ")
                    + id;
            return false;
        }
        previousRank = rank;
        previousZ = z;
        auto *item = findVisualItem(content, QString::fromLatin1(entry.objectName));
        if (!item) {
            if (classicOverlayBuiltOnFirstOpen(id)) {
                qInfo().noquote() << "CLASSIC_OVERLAY_DEFERRED" << id
                                  << "rank" << rank << "z" << z;
                continue;
            }
            *reason = QStringLiteral("missing overlay ") + id;
            return false;
        }
        item->setZ(z);
        item->setProperty("overlayPriority", rank);
        // Only the owned overlays declare the event signal; the launcher and
        // the notification centre keep their own files and simply have no
        // events to report.
        if (item->metaObject()->indexOfSignal(
                "overlayStackEvent(QString,QString,QString)") >= 0) {
            static ClassicOverlayEventLogger eventLogger;
            QObject::connect(item,
                             SIGNAL(overlayStackEvent(QString,QString,QString)),
                             &eventLogger,
                             SLOT(onOverlayEvent(QString,QString,QString)),
                             Qt::UniqueConnection);
        }
        qInfo().noquote() << "CLASSIC_OVERLAY_ORDER" << id << "rank" << rank
                          << "z" << z;
    }
    return true;
}

// A host panel built on its first open instead of before app.exec().
//
// QuickControlsOverlay.qml (1239 lines) and SettingsPanel.qml (1083) are the
// two largest documents in the shell and neither can be visible before the
// first frame: both are `visible: opened` with `opened: false`. Constructing
// them eagerly cost ~19 ms and ~21 ms of the first-frame budget (measured
// 2026-12-06), so the factory runs when the first open asks for the panel and
// every later caller gets the same instance.
//
// A construction failure must stay a hard error. The eager path ended the
// process before the window was shown; the lazy path prints the same
// *_FAIL diagnostic the factory produced, prints the panel's own tag, and
// asks the event loop to end with a non-zero status. It never falls back to a
// shortcut that silently does nothing. get() returns nullptr only so the
// caller can stop doing work in a process that is already exiting; the
// self-test fixtures treat a nullptr as a named failure and return non-zero.
class LazyHostPanel final {
public:
    using Factory = std::function<QQuickItem *()>;

    LazyHostPanel() = default;

    void setFactory(const char *failureTag, Factory factory)
    {
        m_failureTag = failureTag;
        m_factory = std::move(factory);
    }

    QQuickItem *get()
    {
        if (!m_item && m_factory) {
            Factory factory = std::move(m_factory);
            // One shot: a failed build is reported, not silently retried on
            // the next keypress.
            m_factory = nullptr;
            m_item = factory();
            if (!m_item) {
                qCritical().noquote() << m_failureTag
                    << "panel could not be built on first open; the shell "
                       "cannot continue without it";
                QCoreApplication::exit(EXIT_FAILURE);
            }
        }
        return m_item;
    }

    // True once the factory produced an item. The compiled fixtures read this
    // before pressing an entry point, so a panel that was built too early is a
    // named failure instead of a silently untested lazy path.
    bool built() const { return !m_item.isNull(); }

private:
    const char *m_failureTag = "";
    Factory m_factory;
    QPointer<QQuickItem> m_item;
};

// Narrow host bridge for the quick-controls pointer affordance in Main.qml.
// The panel is created here and parented to the window's content item, which is
// a sibling of the item Main.qml reaches as root.contentItem, so QML cannot
// find it by walking its own subtree. The bridge is the only pointer opener and
// it ends in the same overlay methods the Ctrl+Alt+Q shortcut uses; it declares
// no rank, no stacking value and no second panel.
//
// The panel is now built on first open, so the bridge holds the provider
// instead of the item: both entry points ask for it, and the first ask builds.
class QuickControlsBridge final : public QObject {
    Q_OBJECT
public:
    explicit QuickControlsBridge(QObject *parent = nullptr)
        : QObject(parent) {}

    void setProvider(std::function<QQuickItem *()> provider)
    {
        m_provider = std::move(provider);
    }

    void attach(QQuickItem *overlay) { m_overlay = overlay; }

    // Pointer entry point: open, never toggle, so a click cannot close a panel
    // the user just asked for.
    Q_INVOKABLE bool open()
    {
        ensureOverlay();
        if (!m_overlay)
            return false;
        return QMetaObject::invokeMethod(m_overlay, "openControls",
                                         Qt::DirectConnection);
    }

    // Keyboard entry point: the shortcut keeps its existing toggle semantics.
    Q_INVOKABLE bool toggle()
    {
        ensureOverlay();
        if (!m_overlay)
            return false;
        return QMetaObject::invokeMethod(m_overlay, "toggleControls",
                                         Qt::DirectConnection);
    }

private:
    void ensureOverlay()
    {
        if (!m_overlay && m_provider)
            m_overlay = m_provider();
    }

    std::function<QQuickItem *()> m_provider;
    QPointer<QQuickItem> m_overlay;
};

// Fault injection, self-test path only: CANOPY_SELFTEST_ROW_FAULT=<index>
// writes `text` into the <index>th item carrying `objectName` before the rows
// are verified. It exists so the non-zero exit these fixtures promise is
// observable by a test (run the binary with the variable set and watch it
// fail) instead of being a claim in a comment. Nothing on the desktop path
// reads the variable, and an absent or unusable value changes nothing.
static void applySelfTestRowFault(QQuickItem *root, const QString &objectName,
                                  const QString &text)
{
    const QString value = qEnvironmentVariable("CANOPY_SELFTEST_ROW_FAULT");
    if (value.isEmpty())
        return;
    bool numeric = false;
    const int index = value.toInt(&numeric);
    QVector<QQuickItem *> rows;
    collectVisualItems(root, objectName, &rows);
    if (!numeric || index < 0 || index >= rows.size()) {
        qWarning() << "CANOPY_SELFTEST_ROW_FAULT: no row" << value << "to poison";
        return;
    }
    rows.at(index)->setProperty("text", text);
    qWarning() << "CANOPY_SELFTEST_ROW_FAULT: row" << index << objectName
               << "poisoned with" << text;
}

// ---- Host self-tests: one verifier per panel, both fact-derived -----------
// A row is honest when its rendered sentence is the fact its own producer
// holds. These verifiers therefore ask the panel how many rows it declares and
// ask the adapter what it observed, instead of comparing against the row texts
// one panel revision happened to render. The census (rows, disclosures,
// controls) is read from the panel's declared properties; a literal 4 or 8 in
// an assertion is a snapshot, not a contract, and it goes stale without the
// panel changing at all.

// Quick controls: the fixture delivers a capabilities.report for network,
// audio and power, so those three rows are the payload rendered. The session
// row has no delivered fact -- the payload carries none -- so its truth is the
// read-only probe's own answer. A control's disclosure ("privileged host
// changes are not performed") is never a status line, and this verifier does
// not accept one in place of the observation the probe reported.
static bool verifyQuickControlsHostRows(QQuickItem *overlay,
                                        const QuickControlsHostStatusBackend &probe,
                                        QString *reason, QStringList *rows = nullptr)
{
    if (!overlay) {
        *reason = QStringLiteral("overlay missing from scene");
        return false;
    }
    const QStringList domains = overlay->property("domains").toStringList();
    if (domains.isEmpty() || overlay->property("domainCount").toInt()
            != domains.size()) {
        *reason = QStringLiteral("panel declares no row list");
        return false;
    }
    QVector<QQuickItem *> statuses;
    QVector<QQuickItem *> disclosures;
    QVector<QQuickItem *> controlButtons;
    collectVisualItems(overlay, QStringLiteral("canopyQuickStatus"), &statuses);
    collectVisualItems(overlay, QStringLiteral("canopyQuickDisclosure"),
                       &disclosures);
    collectVisualItems(overlay, QStringLiteral("canopyQuickControlButton"),
                       &controlButtons);
    if (statuses.size() != domains.size()
            || disclosures.size() != domains.size()
            || controlButtons.size() != domains.size()) {
        *reason = QStringLiteral(
            "row census: declared=%1 status=%2 disclosures=%3 controls=%4")
                .arg(domains.size()).arg(statuses.size())
                .arg(disclosures.size()).arg(controlButtons.size());
        return false;
    }
    // The three rows the delivered payload decides. Each string is the fact
    // itself rendered -- the payload says connected, unmuted at 42%, on
    // battery at 68% -- so an exact comparison is a statement about the
    // fixture, not about the host.
    static const QStringList delivered = {
        QStringLiteral("Connected"),
        QStringLiteral("Sound on · Volume 42%"),
        QStringLiteral("On battery · Brightness 68%"),
    };
    // The session row's fact: whatever the probe actually observed. On a host
    // with no XDG session environment that is "nothing", which is an honest
    // answer and is named as such, not as a failure.
    const QVariantMap session = probe.view(QStringLiteral("session"));
    const bool sessionObserved = session.value(QStringLiteral("observed")).toBool();
    static const QString noObservation =
        QStringLiteral("Unavailable — no session status was observed");
    static const QString noSource =
        QStringLiteral("Unavailable — no host status source is connected");

    for (int i = 0; i < domains.size(); ++i) {
        const QString text = statuses.at(i)->property("text").toString();
        if (rows)
            *rows << QStringLiteral("%1=\"%2\"").arg(domains.at(i), text);
        bool honest = false;
        QString fact;
        if (i < delivered.size()) {
            honest = text == delivered.at(i);
            fact = QStringLiteral("the delivered capabilities.report payload");
        } else if (sessionObserved) {
            // The row is whatever the three facts the view publishes mean, in
            // the panel's own rule: a row that carries a desktop name or a
            // session type speaks the three statements (unknown where a fact is
            // absent), and a row that carries neither falls back to the status
            // label. Expecting the status label in *both* cases is what let a
            // host that reported wayland + seat0 render "Session type
            // unknown · Seat unknown · Lock state unknown" and be called honest.
            const QString type =
                session.value(QStringLiteral("session_type")).toString();
            const QString seat = session.value(QStringLiteral("seat")).toString();
            const QString kind =
                session.value(QStringLiteral("detail_kind")).toString();
            const bool threeFacts = kind == QStringLiteral("desktop")
                    || kind == QStringLiteral("session_type");
            QString expected;
            if (threeFacts) {
                const QString typeStatement = type == QStringLiteral("wayland")
                        ? QStringLiteral("Wayland session")
                        : type == QStringLiteral("x11")
                        ? QStringLiteral("X11 session")
                        : type == QStringLiteral("mir")
                        ? QStringLiteral("Mir session")
                        : type == QStringLiteral("unspecified")
                        ? QStringLiteral("Session type unspecified")
                        : QStringLiteral("Session type unknown");
                const QString seatStatement = seat.isEmpty()
                        ? QStringLiteral("Seat unknown")
                        : QStringLiteral("Seat ") + seat;
                expected = typeStatement + QStringLiteral(" · ")
                        + seatStatement + QStringLiteral(" · Lock state unknown");
            } else {
                expected = session.value(QStringLiteral("status_label")).toString();
            }
            honest = text == expected;
            fact = QStringLiteral("the probe published session_type=\"%1\" "
                                  "seat=\"%2\" kind=\"%3\", so the row is \"%4\"")
                    .arg(type, seat, kind, expected);
        } else {
            honest = text == noObservation || text == noSource;
            fact = QStringLiteral("the probe observed no session at all on this"
                                  " host (no XDG_SESSION_TYPE/"
                                  "XDG_CURRENT_DESKTOP)");
        }
        if (!honest) {
            *reason = QStringLiteral("row %1 (%2) rendered \"%3\" but %4")
                          .arg(i).arg(domains.at(i), text, fact);
            return false;
        }
        if (!disclosures.at(i)->property("text").toString().startsWith(
                QStringLiteral("Unavailable — "))) {
            *reason = QStringLiteral("row %1 (%2) lost its control disclosure")
                          .arg(i).arg(domains.at(i));
            return false;
        }
        if (controlButtons.at(i)->property("enabled").toBool()) {
            *reason = QStringLiteral("row %1 (%2) offers a privileged or direct"
                                     " control").arg(i).arg(domains.at(i));
            return false;
        }
    }
    return true;
}

// Settings: the panel has one persisted preference row and the rest are
// disclosed placeholders, but which row can carry choices is the adapter's
// answer, not a count. The invariant is structural: a row shows either its
// placeholder badge or at least one choice it can actually set -- never dead
// controls, and never a badge that hides behind them.
static bool verifySettingsRows(QQuickItem *overlay, QString *reason,
                               QStringList *rows = nullptr)
{
    if (!overlay) {
        *reason = QStringLiteral("panel missing from scene");
        return false;
    }
    const int declared = overlay->property("rowCount").toInt();
    QVector<QQuickItem *> rendered;
    collectVisualItems(overlay, QStringLiteral("canopySettingsRow"), &rendered);
    if (declared <= 0 || rendered.size() != declared) {
        *reason = QStringLiteral("row census: declared=%1 rendered=%2")
                      .arg(declared).arg(rendered.size());
        return false;
    }
    // Every value token a row could offer, so a choice rendered as its raw
    // internal token ("system") is caught as a sentence that was never written
    // for a reader.
    QStringList tokens;
    const QStringList keys = overlay->property("keys").toStringList();
    for (const QString &key : keys) {
        QVariant values;
        if (QMetaObject::invokeMethod(overlay, "allowedValues",
                                      Q_RETURN_ARG(QVariant, values),
                                      Q_ARG(QVariant, QVariant(key)))) {
            const QVariantList list = values.toList();
            for (const QVariant &token : list)
                tokens << token.toString();
        }
    }
    QStringList titles;
    for (int i = 0; i < rendered.size(); ++i) {
        auto *row = rendered.at(i);
        auto *title = findVisualItem(row, QStringLiteral("canopySettingsTitle"));
        auto *disclosure =
            findVisualItem(row, QStringLiteral("canopySettingsDisclosure"));
        QVector<QQuickItem *> options;
        QVector<QQuickItem *> badges;
        collectVisualItems(row, QStringLiteral("canopySettingsOptionButton"),
                           &options);
        collectVisualItems(row,
                           QStringLiteral("canopySettingsUnavailableButton"),
                           &badges);
        const QString name = title ? title->property("text").toString() : QString();
        const QString sentence =
            disclosure ? disclosure->property("text").toString() : QString();
        if (name.isEmpty()) {
            *reason = QStringLiteral("row %1 has no title").arg(i);
            return false;
        }
        if (titles.contains(name)) {
            *reason = QStringLiteral("row %1 names itself \"%2\", which row %3"
                                     " already names")
                          .arg(i).arg(name).arg(titles.indexOf(name));
            return false;
        }
        titles << name;
        if (!sentence.startsWith(QStringLiteral("Unavailable — "))
                && !sentence.startsWith(QStringLiteral("Saved for the host"))
                && !sentence.startsWith(QStringLiteral(
                       "Saved in the XDG config directory; "))) {
            *reason = QStringLiteral("row %1 (%2) states \"%3\", which is"
                                     " neither a refusal nor a save")
                          .arg(i).arg(name, sentence);
            return false;
        }
        if (badges.size() != 1) {
            *reason = QStringLiteral("row %1 (%2) has %3 badges")
                          .arg(i).arg(name).arg(badges.size());
            return false;
        }
        auto *badge = badges.first();
        const QString badgeText = badge->property("text").toString();
        if (badgeText != QStringLiteral("Read-only")
                && badgeText != QStringLiteral("Editable")
                && badgeText != QStringLiteral("Unavailable")) {
            *reason = QStringLiteral("row %1 (%2) is badged \"%3\"")
                          .arg(i).arg(name, badgeText);
            return false;
        }
        int enabledOptions = 0;
        for (QQuickItem *option : options) {
            const QString label = option->property("text").toString();
            if (option->property("enabled").toBool())
                ++enabledOptions;
            if (label.isEmpty()) {
                *reason = QStringLiteral("row %1 (%2) offers a nameless choice")
                              .arg(i).arg(name);
                return false;
            }
            if (tokens.contains(label)) {
                *reason = QStringLiteral("row %1 (%2) offers the raw token"
                                         " \"%3\" as a choice label")
                              .arg(i).arg(name, label);
                return false;
            }
        }
        if (rows)
            *rows << QStringLiteral("%1 badge=%2 visible=%3 choices=%4 enabled=%5"
                                    " sentence=\"%6\"")
                         .arg(name, badgeText,
                              badge->isVisible() ? QStringLiteral("yes")
                                                 : QStringLiteral("no"))
                         .arg(options.size()).arg(enabledOptions).arg(sentence);
        if (options.isEmpty()) {
            if (!badge->isVisible()) {
                *reason = QStringLiteral("row %1 (%2) shows no choice and no"
                                         " badge").arg(i).arg(name);
                return false;
            }
        } else if (enabledOptions == 0) {
            *reason = QStringLiteral("row %1 (%2) offers %3 choices and none of"
                                     " them can be set")
                          .arg(i).arg(name).arg(options.size());
            return false;
        } else if (badge->isVisible()) {
            *reason = QStringLiteral("row %1 (%2) offers settable choices and a"
                                     " badge at once").arg(i).arg(name);
            return false;
        }
    }
    return true;
}

namespace canopy_startup {
// Opt-in stage clock. With CANOPY_STARTUP_TIMING in the environment it prints
// one "CANOPY_STARTUP_STAGE <stage> <ms>" line per stage on stderr; with the
// variable absent every mark() is a single bool test and nothing is printed.
// The clock starts at entry to main, so a stage value is "milliseconds since
// this process began running main", not wall clock and not the loader's own
// work. It is measurement only: no stage changes control flow.
//
// The same object is published to QML as canopyStartupClock so a child's own
// completion instant is stamped on this one monotonic clock instead of a
// second JavaScript Date.now() clock with different resolution. QML reads
// enabled and skips the call entirely when the variable is absent.
class StageClock final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool enabled READ enabled CONSTANT)
public:
    explicit StageClock(QObject *parent = nullptr) : QObject(parent) {
        m_timer.start();
    }
    bool enabled() const { return m_enabled; }
    Q_INVOKABLE void mark(const QString &stage) const {
        mark(stage.toUtf8().constData());
    }
    // One bounded integer for a stage that produces a count (entries parsed).
    // Same opt-in guard and same stderr path as mark(), so a reader sees the
    // number in the same log as the timing.
    Q_INVOKABLE void count(const QString &name, int value) const {
        if (!m_enabled)
            return;
        std::fprintf(stderr, "CANOPY_STARTUP_COUNT %s %d\n",
                     name.toUtf8().constData(), value);
        std::fflush(stderr);
    }
    void mark(const char *stage) const {
        if (!m_enabled)
            return;
        std::fprintf(stderr, "CANOPY_STARTUP_STAGE %s %lld\n", stage,
                     static_cast<long long>(m_timer.elapsed()));
        std::fflush(stderr);
    }
private:
    QElapsedTimer m_timer;
    const bool m_enabled = qEnvironmentVariableIsSet(
        "CANOPY_STARTUP_TIMING");
};
}  // namespace canopy_startup

// Deferred warm-up for the two hidden host panels.
//
// Both panels are `visible: opened` with `opened: false`, so neither can be
// seen before the first frame. Building them before `app.exec()` put that work
// on the first frame; building them on the first open instead moved it into the
// keystroke: a live build costs +25.5 ms (settings) and +38 ms (quick controls)
// against the same binary with this schedule off, 8/8 and 6/8 paired runs
// (2026-12-06, medians). This is the third option: the first presented frame is
// not delayed, the build happens while nothing is on screen, and the open only
// has to open - 4.5 ms instead of 30.5 ms for a Settings click 200 ms after the
// first frame.
//
// It is one block of work per panel, not a 16 ms slice: a QQmlEngine is not
// thread-safe, so the build cannot be moved off the GUI thread, and it cannot
// be interrupted half-way. Measured on this host, one build is 23-31 ms of GUI
// thread (settings 26.5-31 ms, quick controls 23-26.5 ms), so it is 2 frames,
// not 1. The two consequences are handled here, not hidden:
//
//  * order: the cheaper panel goes first, so a click in the first second meets
//    that one already built;
//  * yielding: any key, click, wheel or touch after the first frame postpones
//    the next build once, and a second check that still sees an active user
//    leaves the panel lazy instead of freezing an active window.
//
// `LazyHostPanel::get()` stays the only build site, so an open that arrives
// before this timer builds once and this then finds the item built - it never
// constructs a second panel.
class HostPanelWarmer final : public QObject
{
public:
    HostPanelWarmer(QQuickWindow *window, const canopy_startup::StageClock *stage,
                    QObject *parent)
        : QObject(parent), m_window(window), m_stage(stage)
    {
        m_window->installEventFilter(this);
    }

    void add(LazyHostPanel *panel, const char *name,
             const char *beginMark, const char *endMark)
    {
        m_queue.append(Entry{panel, name, beginMark, endMark});
    }

    // Arms the schedule. Nothing is built here: the first frame is presented
    // first (frameSwapped), then one delay of quiet, then one panel per step.
    void arm(int firstDelayMs, int gapMs)
    {
        m_gapMs = gapMs;
        QObject::connect(m_window, &QQuickWindow::frameSwapped, this,
                         [this, firstDelayMs]() {
            m_userActive = false;  // input before the window was up is not late
            schedule(firstDelayMs, false);
        }, Qt::SingleShotConnection);
    }

protected:
    bool eventFilter(QObject *watched, QEvent *event) override
    {
        switch (event->type()) {
        case QEvent::KeyPress:
        case QEvent::MouseButtonPress:
        case QEvent::Wheel:
        case QEvent::TouchBegin:
            m_userActive = true;
            break;
        default:
            break;
        }
        return QObject::eventFilter(watched, event);
    }

private:
    struct Entry {
        LazyHostPanel *panel;
        const char *name;
        const char *beginMark;
        const char *endMark;
    };

    void schedule(int delayMs, bool postponed)
    {
        QTimer::singleShot(delayMs, this,
                           [this, postponed]() { step(postponed); });
    }

    // postponed == this entry was already pushed back once by user input.
    void step(bool postponed)
    {
        if (m_queue.isEmpty())
            return;
        const Entry entry = m_queue.first();
        if (entry.panel->built()) {
            // An open won the race, or an earlier warm-up built it. get() is
            // the only build site, so this must not construct a second item.
            qInfo().noquote() << "CANOPY_HOST_PANEL_ALREADY_BUILT:" << entry.name;
        } else if (m_userActive && !postponed) {
            m_userActive = false;
            qInfo().noquote() << "CANOPY_HOST_PANEL_WARM_POSTPONED:" << entry.name;
            schedule(m_gapMs, true);
            return;
        } else if (m_userActive) {
            // Still busy: leave it lazy rather than block an active window.
            qInfo().noquote() << "CANOPY_HOST_PANEL_WARM_LEFT_LAZY:" << entry.name;
        } else {
            m_stage->mark(entry.beginMark);
            entry.panel->get();
            m_stage->mark(entry.endMark);
        }
        m_queue.removeFirst();
        schedule(m_gapMs, false);
    }

    QQuickWindow *m_window;
    const canopy_startup::StageClock *m_stage;
    QList<Entry> m_queue;
    int m_gapMs = 0;
    bool m_userActive = false;
};

// Bounded, event-driven compiled seam for the four reviewed protocol-v2 host
// event topics. A trusted host calls dispatch() only when a real, already
// produced event arrives: this class creates no bus, subscription, transport,
// socket, process, service, timer or poll loop. It adds no topic, payload field
// or protocol version; the topic set is the frozen one in HOST_EVENT_CONTRACT.
// Each destination bridge keeps its own fail-closed payload validation, so the
// dispatcher only guards the trust boundary (topic + whole-lifetime event cap),
// routes the payload to the matching already-merged bridge and records a fixed
// outcome token. No caller text is ever echoed into an outcome or a log.
class ClassicHostEventBridge final : public QObject {
    Q_OBJECT
public:
    // Hard ceilings, never caller-configurable: a repeated or hostile producer
    // cannot keep the shell busy, and the read-only history stays deterministic.
    static constexpr int kMaxEvents = 64;
    static constexpr int kMaxHistory = 16;

    explicit ClassicHostEventBridge(
        QuickControlsHostStateController &quickControls,
        WindowActivationState &activation, QObject *parent = nullptr)
        : QObject(parent), m_quickControls(&quickControls),
          m_activation(&activation) {}

    // The exact four topics of canopy_core.host_events protocol v2. Exact
    // spelling is required; there is no dynamic registration or fifth topic.
    QStringList allowedTopics() const {
        return {
            QStringLiteral("app.catalog.changed"),
            QStringLiteral("window.state.changed"),
            QStringLiteral("session.state.changed"),
            QStringLiteral("capabilities.report")
        };
    }

    Q_INVOKABLE bool dispatch(const QString &topic, const QVariantMap &payload) {
        if (m_total >= kMaxEvents) {
            record(QStringLiteral("refresh-limit"));
            return false;
        }
        ++m_total;
        if (!allowedTopics().contains(topic) || payload.isEmpty()) {
            record(QStringLiteral("rejected"));
            return false;
        }
        if (topic == QStringLiteral("capabilities.report")
                || topic == QStringLiteral("session.state.changed")) {
            // Quick-controls state and display power detail (brightness) are
            // the single read-only view of the existing controller. Session
            // observations stay fail-closed: view("session") remains unknown
            // until a reconciled source exists, so no privileged control opens.
            if (!m_quickControls->applyHostEvent(topic, payload)) {
                record(QStringLiteral("rejected"));
                return false;
            }
            record(topic == QStringLiteral("capabilities.report")
                   ? QStringLiteral("quick-controls-applied")
                   : QStringLiteral("session-observed"));
            return true;
        }
        if (topic == QStringLiteral("window.state.changed")) {
            // The window bridge owns the snapshot contract. Check only that
            // its frozen required keys are present before delegating, so a
            // malformed token cannot call clear() on live activation state.
            for (const QString &key : snapshotKeys()) {
                if (!payload.contains(key)) {
                    record(QStringLiteral("rejected"));
                    return false;
                }
            }
            if (!m_activation->applySnapshot(payload)) {
                record(QStringLiteral("window-rejected"));
                return false;
            }
            record(QStringLiteral("window-applied"));
            return true;
        }
        // app.catalog.changed: native catalog re-production belongs to the
        // already-merged host bridge, not to the compiled shell. Publish a
        // bounded refresh token only: no path discovery, process, poll or
        // visual/asset edit is introduced here.
        emit catalogRefreshRequested();
        record(QStringLiteral("catalog-refresh-requested"));
        return true;
    }

    Q_INVOKABLE int dispatchCount() const { return m_total; }
    Q_INVOKABLE int acceptedCount() const { return m_accepted; }
    Q_INVOKABLE int rejectedCount() const { return m_rejected; }
    Q_INVOKABLE QString lastOutcome() const { return m_lastOutcome; }
    Q_INVOKABLE QStringList outcomeHistory() const { return m_history; }
    Q_INVOKABLE bool frozen() const { return m_total >= kMaxEvents; }

signals:
    void catalogRefreshRequested();

private:
    static const QStringList &snapshotKeys() {
        static const QStringList keys = {
            QStringLiteral("schema"), QStringLiteral("backend"),
            QStringLiteral("negotiation"), QStringLiteral("sequence"),
            QStringLiteral("installed"), QStringLiteral("owners"),
            QStringLiteral("grants"), QStringLiteral("launcherEnabled")
        };
        return keys;
    }

    void record(const QString &outcome) {
        const bool rejected = outcome == QStringLiteral("rejected")
            || outcome == QStringLiteral("window-rejected")
            || outcome == QStringLiteral("refresh-limit");
        if (rejected)
            ++m_rejected;
        else
            ++m_accepted;
        m_lastOutcome = outcome;
        if (m_history.size() == kMaxHistory)
            m_history.removeFirst();
        m_history.append(outcome);
    }

    QuickControlsHostStateController *m_quickControls;
    WindowActivationState *m_activation;
    int m_total = 0;
    int m_accepted = 0;
    int m_rejected = 0;
    QString m_lastOutcome = QStringLiteral("unset");
    QStringList m_history;
};

int main(int argc, char *argv[]) {
    // No-compositor self-test for the total power mapping and the sysfs read
    // bound. Runs before QGuiApplication so a source/CI test needs no display.
    for (int i = 1; i < argc; ++i) {
        if (std::string(argv[i])
                == "--self-test-quick-controls-power-matrix") {
            if (canopy_power::selfTest() != 0)
                return 1;
            if (!QuickControlsHostStatusBackend::selfTestReadBound())
                return 1;
            std::printf("POWER_STATUS_MATRIX_READ_BOUND_PASS: "
                        "reported=4096 content=5 limit=32\n");
            return 0;
        }
    }
    canopy_startup::StageClock startupStage;
    QGuiApplication app(argc, argv);
    startupStage.mark("gui_app_constructed");
    // Validate Qt-filtered arguments before any window, QML load or event
    // loop. Unknown/malformed options used to be ignored and the app hung in
    // app.exec(); now they exit promptly with a stable stderr diagnostic.
    const QStringList args = QCoreApplication::arguments();
    std::vector<std::string> cliArgs;
    cliArgs.reserve(args.size());
    // QCoreApplication::arguments() keeps argv[0] on every platform.
    for (int i = 1; i < args.size(); ++i)
        cliArgs.push_back(args.at(i).toStdString());
    const canopy_classic_cli::ValidationResult cli =
        canopy_classic_cli::validateArguments(cliArgs);
    if (cli.help) {
        std::cout << canopy_classic_cli::usage();
        return 0;
    }
    if (!cli.ok) {
        std::cerr << "CANOPY_CLI_INVALID_OPTIONS: " << cli.error << std::endl;
        return 2;
    }
    // The interaction self-tests must read as a bounded report in CI. Suppress
    // Qt's per-control style warnings and QML binding noise for these two
    // runs only; the assertions themselves use qInfo (PASS) and qCritical
    // (FAIL), which remain visible.
    if (args.contains(QStringLiteral("--self-test-overlays"))
            || args.contains(QStringLiteral("--self-test-menus"))) {
        QLoggingCategory::setFilterRules(
            QStringLiteral("*.warning=false\n*.debug=false"));
    }
    if (args.contains(QStringLiteral("--self-test-native-host-events")))
        return NativeHostEventSource::selfTest();
    if (args.contains(QStringLiteral("--self-test-launch-window-fixture")))
        return launchWindowSelfTest();
    QGuiApplication::setApplicationDisplayName(QStringLiteral("Canopy Classic Spike"));
    // The native display bridge is opt-in: no signal connection, window
    // geometry change or new context property in any default/fixture run.
    const bool enableNativeDisplayHost = args.contains(
        QStringLiteral("--native-display-host"));
    if (args.contains(QStringLiteral("--self-test-native-display-host")))
        return NativeDisplayHostBridge::selfTest();
    if (args.contains(QStringLiteral("--native-display-json"))) {
        // One-shot adapter command for a trusted read-only Plasma probe.
        // No loop: the process exits after one bounded snapshot.
        NativeDisplayHostBridge adapter;
        adapter.refreshFromScreens();
        qInfo().noquote() << "CANOPY_NATIVE_DISPLAY_ADAPTER_JSON"
                          << adapter.json();
        return 0;
    }
    if (args.contains(QStringLiteral("--native-host-event-json"))) {
        // One-shot direct observation of the real Qt platform state. No
        // loop, subscription, synthetic row or host change; the process
        // exits after one bounded protocol-v2 snapshot.
        NativeHostEventSource adapter;
        adapter.refreshFromSignals();
        qInfo().noquote() << "CANOPY_NATIVE_HOST_EVENT_ADAPTER_JSON"
                          << adapter.json();
        return 0;
    }
    // Native Linux app launching is opt-in. Default preview visuals, dock
    // geometry and screenshot contracts are unchanged when the flag is absent.
    const bool enableSystemApps = args.contains(QStringLiteral("--enable-system-apps"));
    SystemAppLauncher systemLauncher(enableSystemApps);
    DockPopulationBridge dockPopulation(&systemLauncher);
    // The one argv-shaped launch entry: allowlisted program, at most one KCM
    // module. Same opt-in flag as the dock-label launcher, so a default preview
    // launches nothing through either path.
    SettingsTargetLaunch settingsTargetLaunch(enableSystemApps);
    // Ordered fallback probe for a real file-manager backend. It covers the
    // sessions where the GIO desktop-entry allowlist resolves nothing (Plasma 6
    // Dolphin) without inventing availability: it starts no process while
    // probing and is opt-in with the same flag as the GIO bridge.
    FileManagerBackend fileManagerBackend(enableSystemApps);
    // Ordered fallback probe for a real terminal program. Same rules as the
    // file-manager probe above: fixed name table, absolute PATH entries only,
    // a real executable or nothing, no process while probing. Same opt-in flag.
    TerminalBackend terminalBackend(enableSystemApps);
    WindowActivationState activationState;
    SettingsPreferencesBridge settingsPreferences;
    // PR #863's store, read once here (construction) and again only when
    // the panel opens. The legacy QSettings bridge above stays registered
    // as the fallback for hosts without this store.
    PreferencesStoreAdapter preferencesStore;
    // QML animation durations read this one policy object. It is declared
    // before the engine so it outlives every binding that references it.
    ReducedMotionBridge reducedMotion(preferencesStore.reducedMotion());
    // Declared before the engine so the QML status labels can reach the
    // version-guarded announcement path for their whole lifetime.
    StatusAnnounceBridge statusAnnouncer;
    QObject::connect(&settingsPreferences,
                     &SettingsPreferencesBridge::preferenceChanged,
                     &reducedMotion,
                     [&reducedMotion](const QString &key, const QString &value) {
        if (key == QStringLiteral("reduced_motion"))
            reducedMotion.setUserPreference(value);
    });
    // The panel now persists into the store, so the same one-shot signal
    // keeps the animation policy on the value the panel displays.
    QObject::connect(&preferencesStore,
                     &PreferencesStoreAdapter::preferenceChanged,
                     &reducedMotion,
                     [&reducedMotion](const QString &key,
                                      const QString &value) {
        if (key == QStringLiteral("reduced_motion"))
            reducedMotion.setUserPreference(value);
    });
#if QT_VERSION >= QT_VERSION_CHECK(6, 12, 0)
    QObject::connect(QGuiApplication::styleHints()->accessibility(),
                     &QAccessibilityHints::motionPreferenceChanged, &reducedMotion,
                     [&reducedMotion] { reducedMotion.refreshNativePreference(); });
#endif
    // Declared before the QQmlApplicationEngine below so this trusted controller
    // outlives the engine, the context property and every QML object using it.
    QuickControlsHostStateController hostStateController;
    // Read-only host status probe (compiled mirror of
    // canopy_features/quick_controls/host_status_provider.py). Declared before
    // the engine so the context property and QML bindings never outlive it.
    // It performs no read until the overlay is opened, so startup is unchanged.
    QuickControlsHostStatusBackend hostStatusBackend;
    // Measurement only: one bool test per mark when the clock is off.
    hostStatusBackend.setMark([&startupStage](const char *stage) {
        startupStage.mark(stage);
    });
    NativeDisplayHostBridge nativeDisplay;
    // Opt-in native host-event observer. Declared before the engine so every
    // context property and signal connection outlives the QML objects.
    NativeHostEventSource nativeHostEvents;
    // Opt-in desktop-entry catalogue: inactive unless --launcher-catalog is
    // given with a valid, bounded snapshot. Both objects outlive the engine.
    LauncherCatalogModel launcherCatalog;
    LauncherCatalogBridge launcherCatalogBridge(launcherCatalog);
    // One compiled host-event seam for the four reviewed protocol-v2 tokens.
    // It is declared before the engine and routes only to already-merged
    // bridges that outlive it; it owns no transport, timer or poll source.
    ClassicHostEventBridge hostEventBridge(hostStateController, activationState);
    const QString activationBackend = activationBackendId();
    activationState.applySnapshot(
        hostActivationSnapshot(systemLauncher, activationBackend, 1));
    const int activationSnapshotIndex = args.indexOf(
        QStringLiteral("--window-activation-snapshot"));
    if (activationSnapshotIndex >= 0) {
        if (activationSnapshotIndex + 1 >= args.size()
                || args.at(activationSnapshotIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "CANOPY_ACTIVATION_SNAPSHOT_FAIL: missing path";
            return 2;
        }
        if (loadActivationSnapshotFile(
                    activationState, args.at(activationSnapshotIndex + 1))) {
            qInfo() << "CANOPY_ACTIVATION_SNAPSHOT_APPLIED";
        } else {
            qWarning() << "CANOPY_ACTIVATION_SNAPSHOT_REJECTED_FAIL_CLOSED";
        }
    } else if (activationBackend.isEmpty()) {
        qWarning() << "CANOPY_ACTIVATION_BACKEND_UNKNOWN_FAIL_CLOSED";
    }
    if (args.contains(QStringLiteral("--self-test-launcher-catalog-model")))
        return LauncherCatalogModel::selfTest() ? 0 : 1;
    // Opt-in host bridge: one explicit, read-only snapshot file. Absence,
    // wrong arguments or any malformed row leaves the approved catalogue and
    // all visuals untouched. No XDG walk, network or privileged operation.
    const int launcherCatalogIndex = args.indexOf(
        QStringLiteral("--launcher-catalog"));
    if (launcherCatalogIndex >= 0) {
        if (launcherCatalogIndex + 1 >= args.size()
            || args.at(launcherCatalogIndex + 1).startsWith(QLatin1Char('-'))) {
            qWarning() << "CANOPY_LAUNCHER_CATALOG_REJECTED_FAIL_CLOSED: missing path";
        } else if (launcherCatalog.loadFromFile(
                       args.at(launcherCatalogIndex + 1))) {
            qInfo() << "CANOPY_LAUNCHER_CATALOG_CONNECTED: opt-in rows"
                    << launcherCatalog.rowCount();
        } else {
            qWarning() << "CANOPY_LAUNCHER_CATALOG_REJECTED_FAIL_CLOSED";
        }
    }
    const bool launcherFixture = args.contains(QStringLiteral("--self-test-launcher-launch-fixture"));
    if (args.contains(QStringLiteral("--self-test-system-apps-capability"))) {
#ifdef CANOPY_HAVE_GIO
        qInfo() << "CANOPY_GIO_ENABLED";
#else
        qInfo() << "CANOPY_GIO_DISABLED";
#endif
        return 0;
    }
    if (args.contains(QStringLiteral("--self-test-system-apps-fixture"))) {
        // CI supplies a disposable XDG_DATA_HOME with a nemo.desktop whose
        // Exec touches a marker. This exercises the real GIO launch path and
        // never opens any of the current user's applications.
        if (!enableSystemApps || !systemLauncher.canLaunch(QStringLiteral("Files"))
            || !systemLauncher.launchOutcome(QStringLiteral("Files")).accepted()) {
            qCritical() << "SYSTEM_APP_LAUNCH_FIXTURE_FAIL: GIO desktop launch unsuccessful";
            return 1;
        }
        qInfo() << "SYSTEM_APP_LAUNCH_FIXTURE_PASS: GIO accepted isolated desktop entry";
        return 0;
    }
    if (args.contains(QStringLiteral("--self-test-system-apps"))) {
        // Never executes a valid desktop app. Prove shell text, paths, desktop
        // IDs and free-form input cannot cross the fixed eight-name allowlist.
        const QStringList denied = {
            QStringLiteral("sh -c 'touch /tmp/canopy-bad'"),
            QStringLiteral("../firefox.desktop"),
            QStringLiteral("Browser;echo hacked"),
            QStringLiteral("firefox.desktop"),
            QStringLiteral(""),
            QStringLiteral("Unknown")
        };
        for (const QString &value : denied) {
            if (systemLauncher.canLaunch(value)
                    || systemLauncher.launchOutcome(value).accepted()) {
                qCritical() << "SYSTEM_APP_LAUNCH_TEST_FAIL: arbitrary launch accepted";
                return 1;
            }
        }
        if (!enableSystemApps && (systemLauncher.canLaunch(QStringLiteral("Browser"))
                                  || systemLauncher.launchOutcome(
                                         QStringLiteral("Browser")).accepted())) {
            qCritical() << "SYSTEM_APP_LAUNCH_TEST_FAIL: launch not opt-in";
            return 1;
        }
        qInfo() << "SYSTEM_APP_LAUNCH_TEST_PASS: unknown or dangerous actions refused, no application executed";
        return 0;
    }
    const int approvedIndex = args.indexOf(QStringLiteral("--approved-art-dir"));
    const bool approvedMode = approvedIndex >= 0;
    const int ownerIconsIndex = args.indexOf(
        QStringLiteral("--owner-icons-preview"));
    const bool ownerIconsMode = ownerIconsIndex >= 0;
    if (ownerIconsMode && !approvedMode) {
        qCritical() << "OWNER_ICONS_PREVIEW_FAIL: --owner-icons-preview requires --approved-art-dir";
        return 2;
    }
    if (ownerIconsMode && (ownerIconsIndex + 1 >= args.size()
        || args.at(ownerIconsIndex + 1).startsWith(QLatin1Char('-')))) {
        qCritical() << "OWNER_ICONS_PREVIEW_FAIL: missing --owner-icons-preview PATH";
        return 2;
    }
    const bool framingReviewMode = args.contains(QStringLiteral("--icon-framing-review"));
    if (framingReviewMode && !approvedMode) {
        qCritical() << "ICON_FRAMING_REVIEW_FAIL: exact SHA-locked approved art required";
        return 2;
    }
    // PR #580 registered the proven v3 five-icon renderer, but this shell
    // still constructed it with every review flag false, so the corrected
    // Mail/Terminal/Settings pixels never reached the default runtime.
    // Select the proven clean-matte + five-center composition by default;
    // the explicit flags below are exact, fail-closed rollbacks.
    const bool dockOriginalFitMode =
        args.contains(QStringLiteral("--dock-original-fit"));
    const bool dockInnerReviewMode =
        args.contains(QStringLiteral("--dock-inner-framing-review"));
    const bool dockBalancedFitReviewMode =
        args.contains(QStringLiteral("--dock-balanced-fit-review"));
    const bool explicitOpticalBalanceReview =
        args.contains(QStringLiteral("--dock-optical-balance-review"));
    const bool dockCleanEdgesReviewMode =
        args.contains(QStringLiteral("--dock-clean-edges-review"));
    const bool dockFiveCenterReviewMode =
        args.contains(QStringLiteral("--dock-five-center-review"));
    const int iconReviewFlags = (dockInnerReviewMode ? 1 : 0)
        + (dockBalancedFitReviewMode ? 1 : 0)
        + (explicitOpticalBalanceReview ? 1 : 0)
        + (dockCleanEdgesReviewMode ? 1 : 0)
        + (dockFiveCenterReviewMode ? 1 : 0);
    if (iconReviewFlags > 1) {
        qCritical() << "DOCK_OPTICAL_BALANCE_FAIL: conflicting dock visual modes";
        return 2;
    }
    if (dockOriginalFitMode && iconReviewFlags > 0) {
        qCritical() << "DOCK_OPTICAL_BALANCE_FAIL: original fit cannot combine with previews";
        return 2;
    }
    const bool dockOpticalBalanceReviewMode =
        approvedMode && explicitOpticalBalanceReview;
    const bool dockCleanEdgesReviewModeSelected =
        approvedMode && !dockOriginalFitMode &&
        !dockInnerReviewMode && !dockBalancedFitReviewMode &&
        !explicitOpticalBalanceReview;
    // --dock-clean-edges-review preserves the previous five-icon appearance
    // as an exact rollback; Calendar, Photos and Music are never targeted.
    const bool dockFiveCenterModeSelected =
        dockCleanEdgesReviewModeSelected &&
        (dockFiveCenterReviewMode || !dockCleanEdgesReviewMode);
    if (dockInnerReviewMode && !approvedMode) {
        qCritical() << "DOCK_INNER_FRAMING_REVIEW_FAIL: exact SHA-locked approved art required";
        return 2;
    }
    if (dockBalancedFitReviewMode && !approvedMode) {
        qCritical() << "DOCK_BALANCED_FIT_REVIEW_FAIL: approved SHA-locked art required";
        return 2;
    }
    if (explicitOpticalBalanceReview && !approvedMode) {
        qCritical() << "DOCK_OPTICAL_BALANCE_FAIL: approved SHA-locked originals required";
        return 2;
    }
    if (dockOriginalFitMode && !approvedMode) {
        qCritical() << "DOCK_OPTICAL_BALANCE_FAIL: original fit requires approved art";
        return 2;
    }
    if (dockCleanEdgesReviewMode && !approvedMode) {
        qCritical() << "DOCK_CLEAN_EDGES_FAIL: SHA-locked approved art required";
        return 2;
    }
    if (dockFiveCenterReviewMode && !approvedMode) {
        qCritical() << "DOCK_FIVE_CENTER_FAIL: exact approved icon masters required";
        return 2;
    }
    const bool requireApproved = args.contains(QStringLiteral("--self-test-approved"));
    const int landscapeIndex = args.indexOf(QStringLiteral("--landscape-wallpaper"));
    const bool landscapeMode = landscapeIndex >= 0;
    const int terminalRefinementIndex = args.indexOf(QStringLiteral("--terminal-refinement"));
    QString landscapePath;
    if (landscapeMode) {
        if (landscapeIndex + 1 >= args.size() ||
            args.at(landscapeIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "LANDSCAPE_WALLPAPER_FAIL: missing --landscape-wallpaper PATH";
            return 2;
        }
        QString error;
        if (!verifyLandscapeWallpaper(args.at(landscapeIndex + 1),
                                      &landscapePath, &error)) {
            qCritical().noquote() << "LANDSCAPE_WALLPAPER_FAIL:" << error;
            return 3;
        }
        qInfo() << "CANOPY_LANDSCAPE_WALLPAPER_VERIFIED: local PNG/JPEG";
    }
    if (requireApproved && !approvedMode) {
        qCritical() << "APPROVED_ART_FAIL: --self-test-approved requires --approved-art-dir";
        return 2;
    }
    QString approvedRoot;
    if (approvedMode) {
        if (approvedIndex + 1 >= args.size() || args.at(approvedIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "APPROVED_ART_FAIL: missing --approved-art-dir PATH";
            return 2;
        }
        const QString requested = args.at(approvedIndex + 1);
        QString error;
        if (!verifyExactArtwork(requested, !landscapeMode, &error)) {
            qCritical().noquote() << "APPROVED_ART_FAIL:" << error;
            return 3;
        }
        approvedRoot = QDir(requested).canonicalPath();
        qInfo() << (landscapeMode ?
            "CANOPY_APPROVED_ART_VERIFIED: eight exact PNG icons; landscape wallpaper separately checked" :
            "CANOPY_APPROVED_ART_VERIFIED: eight exact PNG icons and legacy blue wave");
    }
    QString ownerRoot;
    if (ownerIconsMode) {
        QString ownerError;
        if (!verifyOwnerIconsPreview(args.at(ownerIconsIndex + 1), &ownerError)) {
            qCritical().noquote() << "OWNER_ICONS_PREVIEW_FAIL:" << ownerError;
            return 3;
        }
        ownerRoot = QDir(args.at(ownerIconsIndex + 1)).canonicalPath();
    }
    // The new art is a proposal only; verify it separately and never
    // overwrite or bypass the eight SHA-locked, user-approved master PNGs.
    QString terminalCandidatePath;
    if (terminalRefinementIndex >= 0) {
        if (!approvedMode || terminalRefinementIndex + 1 >= args.size() ||
            args.at(terminalRefinementIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "TERMINAL_REFINEMENT_FAIL: requires approved art and a PNG path";
            return 2;
        }
        const QFileInfo candidate(args.at(terminalRefinementIndex + 1));
        if (!candidate.exists() || !candidate.isFile() || candidate.isSymLink() ||
            candidate.size() < 256 || candidate.size() > 5'000'000) {
            const bool regular = candidate.exists() && candidate.isFile() &&
                                 !candidate.isSymLink();
            QString refusal = QStringLiteral("unsafe or missing PNG");
            if (regular) {
                refusal = QStringLiteral(
                    "PNG is %1 bytes; expected 256-5000000 bytes")
                    .arg(candidate.size());
            }
            qCritical().noquote() << "TERMINAL_REFINEMENT_FAIL:" << refusal;
            return 3;
        }
        const QString filePath = candidate.canonicalFilePath();
        QImageReader reader(filePath);
        const QSize dimensions = reader.size();
        if (!reader.canRead() || reader.format().toLower() != "png" ||
            !dimensions.isValid() || dimensions.width() < 256 ||
            dimensions.width() > 2048 || dimensions.height() != dimensions.width()) {
            qCritical() << "TERMINAL_REFINEMENT_FAIL: expected square 256-2048px PNG";
            return 3;
        }
        const QImage image = reader.read();
        if (image.isNull() || !image.hasAlphaChannel() ||
            image.pixelColor(0, 0).alpha() > 32 ||
            image.pixelColor(image.width() - 1, 0).alpha() > 32 ||
            image.pixelColor(0, image.height() - 1).alpha() > 32 ||
            image.pixelColor(image.width() - 1,
                             image.height() - 1).alpha() > 32) {
            qCritical() << "TERMINAL_REFINEMENT_FAIL: image lacks transparent corners";
            return 3;
        }
        terminalCandidatePath = filePath;
        qInfo() << "CANOPY_TERMINAL_CANDIDATE_VERIFIED: optional, Terminal only";
    }
    // Explicit offline pack export, never normal user startup. The exact
    // SHA-locked master PNGs were verified before this point.
    const int packExportIndex =
        args.indexOf(QStringLiteral("--export-five-production-icons"));
    if (packExportIndex >= 0) {
        if (!approvedMode || !terminalCandidatePath.isEmpty() ||
            packExportIndex + 1 >= args.size() ||
            args.at(packExportIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "FIVE_PRODUCTION_EXPORT_FAIL: original masters and output directory required";
            return 2;
        }
        QString error;
        RoundedDockIconProvider productionSource(
            approvedRoot, QString(), false, &error, false, false, true, true);
        if (!productionSource.isValid() || !productionSource.allCornersClipped() ||
            !productionSource.exportFiveProductionPack(
                args.at(packExportIndex + 1), approvedRoot, &error)) {
            qCritical().noquote() << "FIVE_PRODUCTION_EXPORT_FAIL:" << error;
            return 3;
        }
        qInfo() << "FIVE_PRODUCTION_EXPORT_PASS: five verified original-master icons "
                   "at 192/384/576 pixels; Calendar/Photos/Music excluded";
        return 0;
    }
    // Single-instance guard: a second live host is refused before the QML
    // engine or any window exists. Declared before the engine so the lock is
    // released only after the window is gone; the RAII object also covers
    // every early return below.
    const QString singleInstanceLockPath = canopy_single_instance::defaultLockPath();
    canopy_single_instance::SingleInstanceGuard singleInstance(singleInstanceLockPath);
    const canopy_single_instance::Decision instanceDecision = singleInstance.acquire(
        QCoreApplication::applicationPid(), QStringLiteral("canopy-classic-spike"));
    if (!instanceDecision.granted()) {
        std::cerr << "CANOPY_SINGLE_INSTANCE_REJECTED: another Canopy Classic instance holds the lock"
                  << " (pid " << instanceDecision.previousPid << ", lock "
                  << singleInstanceLockPath.toStdString() << "; "
                  << instanceDecision.reason.toStdString() << ")" << std::endl;
        return 3;
    }
    canopy_single_instance::ScopedInstanceLock singleInstanceLock(
        singleInstance, QCoreApplication::applicationPid());
    startupStage.mark("instance_guard");
    // Declared before the engine so the context property never outlives it.
    QuickControlsBridge quickControlsBridge;
    QQmlApplicationEngine engine;
    startupStage.mark("engine_created");
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyQuickControls"), &quickControlsBridge);
    if (approvedMode) {
        if (ownerIconsMode) {
            // Exact source bytes only. The approved renderer below is left
            // unconstructed: no matte, crop, offset or any regenerated art.
            QString ownerProviderError;
            auto *ownerIcons = new OwnerIconsPreviewProvider(
                ownerRoot, &ownerProviderError);
            if (!ownerIcons->isValid()) {
                qCritical().noquote() << "OWNER_ICONS_PREVIEW_FAIL:"
                                      << ownerProviderError;
                delete ownerIcons;
                return 3;
            }
            engine.addImageProvider(QStringLiteral("canopy-dock"), ownerIcons);
            qInfo() << "CANOPY_OWNER_ICONS_VERIFIED: eight exact SHA-locked owner PNGs, transparent square, dark frosted dock preview";
        } else {
        // Source PNGs were SHA-verified above; transform copies IN MEMORY
        // only. The files and their immutable manifest remain unchanged.
        QString roundedError;
        // The v3 five-icon mode is now the default approved-art runtime:
        // the proven clean-matte source trim plus the bounded five-icon
        // centering correct only Mail, Terminal and Settings. Browser and
        // Files keep their prior rendered bytes; Calendar, Photos and Music
        // never enter this mode. Explicit flags above remain exact rollbacks.
        // A verified pack beside the binary (or in the install share dir)
        // supplies high-density rasters; a missing or SHA-invalid pack falls
        // back to the same v3 in-memory master-derived renderer, never to
        // substituted artwork.
        QString productionPackRoot =
            QCoreApplication::applicationDirPath() + QStringLiteral("/production-icons");
        if (!QFileInfo::exists(productionPackRoot + QStringLiteral("/manifest.json")))
            productionPackRoot = QDir(QCoreApplication::applicationDirPath())
                .absoluteFilePath(QStringLiteral("../share/canopy/classic/icons"));
        auto *roundedIcons = new RoundedDockIconProvider(
            approvedRoot, terminalCandidatePath, false, &roundedError,
            dockBalancedFitReviewMode, dockOpticalBalanceReviewMode,
            dockCleanEdgesReviewModeSelected, dockFiveCenterModeSelected,
            productionPackRoot);
        if (!roundedIcons->isValid() || !roundedIcons->allCornersClipped()) {
            qCritical().noquote() << "APPROVED_ART_FAIL: rounded dock rendering:"
                                   << roundedError;
            delete roundedIcons;
            return 3;
        }
        if (args.contains(QStringLiteral("--require-five-production-icons")) &&
            (!dockFiveCenterModeSelected || !roundedIcons->productionPackVerified())) {
            qCritical() << "FIVE_PRODUCTION_PACK_FAIL: pack absent or SHA-invalid";
            delete roundedIcons;
            return 3;
        }
        if (dockFiveCenterModeSelected) {
            qInfo() << (roundedIcons->productionPackVerified()
                ? "FIVE_PRODUCTION_PACK_VERIFIED: exactly five SHA-verified original-derived icons"
                : "FIVE_PRODUCTION_PACK_FALLBACK: exact original-derived Qt renderer");
        }
        if (dockCleanEdgesReviewModeSelected)
            qInfo() << "DOCK_CLEAN_EDGES_ACTIVE: exact approved source cleanup selected "
                       "for normal startup; frozen PNGs and QML geometry unchanged";
        if (dockFiveCenterModeSelected)
            qInfo() << "DOCK_FIVE_CENTER_ACTIVE: Browser, Mail, Files, Terminal, Settings "
                       "v3 composition inside unchanged mask; "
                       "Calendar/Photos/Music exact pixel lock retained";
        engine.addImageProvider(QStringLiteral("canopy-dock"), roundedIcons);
        qInfo() << "CANOPY_ROUNDED_DOCK_VERIFIED: eight original icons, padded, alpha-clipped";
        if (framingReviewMode) {
            QString reviewError;
            auto *launcherReviewIcons = new RoundedDockIconProvider(
                approvedRoot, terminalCandidatePath, true, &reviewError);
            if (!launcherReviewIcons->isValid() ||
                !launcherReviewIcons->allCornersClipped()) {
                qCritical().noquote()
                    << "ICON_FRAMING_REVIEW_FAIL: launcher-only rendering:"
                    << reviewError;
                delete launcherReviewIcons;
                return 3;
            }
            engine.addImageProvider(QStringLiteral("canopy-launcher-review"),
                                    launcherReviewIcons);
            qInfo() << "ICON_FRAMING_REVIEW_ACTIVE: launcher-only source-content"
                       " review, dock provider and original masters unchanged;"
                       " owner visual approval NOT granted";
        }
        }
    }
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyWindowActivationState"), &activationState);
    QQmlComponent activationComponent(
        &engine, QUrl(QStringLiteral(
            "qrc:/Canopy/Classic/WindowActivationIndicators.qml")));
    if (activationComponent.isError()) {
        qCritical() << "WINDOW_ACTIVATION_ADAPTER_FAIL: QML component error";
        return 1;
    }
    QObject *activationAdapter = activationComponent.create();
    if (!activationAdapter) {
        qCritical() << "WINDOW_ACTIVATION_ADAPTER_FAIL: no QML instance";
        return 1;
    }
    activationAdapter->setParent(&engine);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyWindowActivation"), activationAdapter);
    qInfo() << "WINDOW_ACTIVATION_ADAPTER_LOADED";

    // The default wallpaper must resolve independently of the caller's working
    // directory: a bare relative file: URL only works when the process starts
    // at the repository root. Probe a fixed, deterministic order and take the
    // first existing file:
    //   1. the co-located qrc copy compiled into the binary, when present;
    //   2. the --approved-art-dir the host already verified;
    //   3. paths derived from the executable's own directory;
    //   4. the historical repo-root-relative path, last, so nothing that works
    //      today breaks.
    // No network, per-user cache or newly invented location is consulted.
    const QString approvedWallpaperFile =
        QStringLiteral("Canopy_Classic_Master_Wallpaper_1920x1080.png");
    QString approvedMasterWallpaperUrl;
    const QString qrcApprovedWallpaper =
        QStringLiteral(":/Canopy/Classic/assets/approved/wallpaper/") +
        approvedWallpaperFile;
    if (QFile::exists(qrcApprovedWallpaper)) {
        approvedMasterWallpaperUrl =
            QStringLiteral("qrc:/Canopy/Classic/assets/approved/wallpaper/") +
            approvedWallpaperFile;
    }
    if (approvedMasterWallpaperUrl.isEmpty() && !approvedRoot.isEmpty()) {
        const QString approvedCandidate =
            approvedRoot + QStringLiteral("/wallpaper/") + approvedWallpaperFile;
        if (QFileInfo::exists(approvedCandidate))
            approvedMasterWallpaperUrl =
                QUrl::fromLocalFile(approvedCandidate).toString();
    }
    if (approvedMasterWallpaperUrl.isEmpty()) {
        const QString executableDir = QCoreApplication::applicationDirPath();
        const QStringList executableRelativeRoots = {
            // Bundle that carries the exact approved art beside the binary.
            QStringLiteral("/assets/approved/wallpaper/"),
            // Installed layout for the same tree.
            QStringLiteral("/../share/canopy/classic/assets/approved/wallpaper/"),
            // In-tree build directories: build/, build/classic/,
            // build/prototype/classic/.
            QStringLiteral("/../prototype/classic/assets/approved/wallpaper/"),
            QStringLiteral("/../../prototype/classic/assets/approved/wallpaper/"),
            QStringLiteral("/../../../prototype/classic/assets/approved/wallpaper/"),
        };
        for (const QString &relativeRoot : executableRelativeRoots) {
            const QString candidate = QDir::cleanPath(
                executableDir + relativeRoot + approvedWallpaperFile);
            if (QFileInfo::exists(candidate)) {
                approvedMasterWallpaperUrl =
                    QUrl::fromLocalFile(candidate).toString();
                break;
            }
        }
    }
    if (approvedMasterWallpaperUrl.isEmpty()) {
        approvedMasterWallpaperUrl =
            QStringLiteral("file:prototype/classic/assets/approved/wallpaper/") +
            approvedWallpaperFile;
    }
    engine.rootContext()->setContextProperty(QStringLiteral("canopyApprovedMode"), approvedMode);
    // Measurement only: publishing the clock (not just a boolean) lets Main.qml
    // and LauncherOverlay.qml stamp their own completion instants on this one
    // monotonic clock. Absent the environment variable QML sees enabled=false
    // and every mark is skipped; no behaviour depends on this object.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyStartupClock"), &startupStage);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyOwnerIconsPreview"), ownerIconsMode);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySystemLaunchEnabled"), enableSystemApps);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySystemLauncher"), &systemLauncher);
    // The dock asks this instead of the launcher: population and the withheld
    // sentence, nothing else (Main.qml must not hold the launch surface).
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyDockPopulation"), &dockPopulation);
    // The argv-shaped settings entry, beside the dock-label launcher. QML reaches
    // it only through launchProgram()/launchControlCentre(), both allowlisted.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySettingsTargetLauncher"), &settingsTargetLaunch);
    // The producer for that entry: the resolved SettingsTarget as plain data,
    // registered beside the launcher and before engine.load(). No launch,
    // spawn or open happens here: registration is data only. The panel document
    // is constructed later with this map as its `settingsTarget` initial
    // property, so every opener receives the same value and none of them
    // assigns it. An unknown or unreadable row is a `refused` map with an empty
    // argv, which the panel refuses visibly; it is never null or an empty
    // string.
    const QVariantMap resolvedSettingsTarget =
        canopy_settings_target::publishedTarget();
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySettingsTarget"), resolvedSettingsTarget);
    qInfo() << "CANOPY_SETTINGS_TARGET_PUBLISHED:"
            << resolvedSettingsTarget.value(QStringLiteral("status")).toString()
            << resolvedSettingsTarget.value(QStringLiteral("reason")).toString();
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyFileManagerBackend"), &fileManagerBackend);
    // The Files sidebar's Trash row and the (legacy) Trash dock tile resolve
    // one location, so the two surfaces cannot name different folders. QML
    // derives no path of its own; an empty value is a fact the row refuses on
    // rather than a reason to show some other folder.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyTrashLocation"),
        TrashDockLaunchBridge::trashLocation());
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySettingsPreferences"), &settingsPreferences);
    // The exact name SettingsPanel.qml binds (canopyPreferencesStore) and
    // the exact adapter methods it calls: view(key),
    // setPreference(key, value), lastError(), reload(). Registered before
    // the panel component is created below.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyPreferencesStore"), &preferencesStore);
    // Non-visual policy for QML animation durations; no visual input changes.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyReducedMotion"), &reducedMotion);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyIconFramingReview"), framingReviewMode);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyLandscapeWallpaperUrl"),
        landscapeMode ? QUrl::fromLocalFile(landscapePath).toString() : QString());
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyApprovedIconBase"),
        approvedMode ? QUrl::fromLocalFile(approvedRoot + QStringLiteral("/icons/")).toString()
                     : QString());
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyApprovedWallpaperUrl"),
        approvedMode ? QUrl::fromLocalFile(
            approvedRoot + QStringLiteral("/wallpaper/canopy-wave-preview.png")).toString()
                     : QString());
    // Cwd-independent default wallpaper resolved above; QML prefers it and
    // keeps its old derivation only as a fallback.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyApprovedMasterWallpaperUrl"),
        approvedMasterWallpaperUrl);
    // Trusted, disconnected host boundary for the notification centre. It is
    // registered before QML load but exposes no notifications and no new event
    // topic; the panel therefore opens to a disclosure in every preview run.
    NotificationHostSource notificationSource;
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyNotificationSource"), &notificationSource);
    // The panel model is registered on the same root context before Main.qml
    // is loaded (#1078's ordering rule: registration precedes component
    // creation). The panel therefore resolves render()/dismiss() from the
    // moment it exists, not only after a host injects one.
    NotificationPanelModelBridge notificationPanelModel;
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyNotificationPanelModel"),
        &notificationPanelModel);
    // The dock's per-application unread badge. The seed is registered before
    // QML loads, so the dock never sees a status it does not handle. The
    // publisher then re-registers one whole document every time the host's rows
    // snapshot changes; every write goes through publish(), so there is exactly
    // one way the value moves and nothing here counts a row.
    NotificationBadgePublisher badgePublisher(engine.rootContext());
    badgePublisher.publish(NotificationBadgePublisher::seedDocument());
    QFileSystemWatcher badgeWatcher;
    const QString badgeDocumentSetting = defaultNotificationBadgeDocumentPath();
    const QString badgeDocumentPath =
        badgeDocumentSetting.isEmpty()
            ? QString()
            : QFileInfo(badgeDocumentSetting).absoluteFilePath();
    if (!badgeDocumentPath.isEmpty()) {
        const QFileInfo badgeDocument(badgeDocumentPath);
        // Watch the directory as well: an atomic replace swaps the inode and a
        // file watch would go quiet. Still event driven - no timer, no poll.
        badgeWatcher.addPath(badgeDocument.absolutePath());
        if (badgeDocument.exists())
            badgeWatcher.addPath(badgeDocumentPath);
        const auto reread = [&badgeWatcher, &badgePublisher, badgeDocumentPath]() {
            const bool present = QFileInfo::exists(badgeDocumentPath);
            if (present && !badgeWatcher.files().contains(badgeDocumentPath))
                badgeWatcher.addPath(badgeDocumentPath);
            // An unrelated event in the same directory is not news: only a
            // document that exists, or one that has just been removed after
            // being published, changes the badge.
            if (present || badgePublisher.followsHost())
                badgePublisher.refresh(badgeDocumentPath);
        };
        QObject::connect(&badgeWatcher, &QFileSystemWatcher::fileChanged,
                         &badgeWatcher, reread);
        QObject::connect(&badgeWatcher, &QFileSystemWatcher::directoryChanged,
                         &badgeWatcher, reread);
        if (badgeDocument.exists())
            badgePublisher.refresh(badgeDocumentPath);
        else
            qInfo() << "CANOPY_NOTIFICATION_BADGES_WAITING" << badgeDocumentPath;
    } else {
        qInfo() << "CANOPY_NOTIFICATION_BADGES_UNWATCHED";
    }
    // The read-only catalogue bridge is always registered so QML can use a
    // plain typeof guard; it reports active=false unless a valid opt-in
    // snapshot was loaded above.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyLauncherCatalog"), &launcherCatalogBridge);
    // app.catalog.changed is dispatched to the read-only catalogue bridge as
    // a bounded refresh token. Rebinding the same context property invalidates
    // existing QML bindings without a second file read, a new path, a process
    // or any visual/asset edit. Native catalog re-production stays in the
    // already-merged Python host bridge.
    QObject::connect(&hostEventBridge,
                     &ClassicHostEventBridge::catalogRefreshRequested,
                     &app, [&engine, &launcherCatalogBridge]() {
        engine.rootContext()->setContextProperty(
            QStringLiteral("canopyLauncherCatalog"), &launcherCatalogBridge);
    });
    // Real in-process host-state injection: the trusted shell delivers one
    // bounded, already-produced payload on an existing host-event topic. No
    // bus, transport, process or privileged write is created. The controller
    // is read-only to QML and declared before the engine, so it outlives every
    // object that points at it.
    {
        QVariantMap hostFacts;
        hostFacts.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        hostFacts.insert(QStringLiteral("settings_bridge"),
                         enableSystemApps
                         && systemLauncher.canLaunch(QStringLiteral("Settings")));
        if (!hostStateController.applyHostEvent(
                QStringLiteral("capabilities.report"), hostFacts))
            qWarning() << "CANOPY_QUICK_CONTROLS_HOST_REJECTED_FAIL_CLOSED";
    }
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyHostState"), &hostStateController);
    // Read-only status: one bounded probe per overlay open/explicit refresh,
    // never a timer. The Settings bridge fact is fixed here, before QML load.
    hostStatusBackend.setSettingsBridge(
        enableSystemApps && systemLauncher.canLaunch(QStringLiteral("Settings")));
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyHostStatus"), &hostStatusBackend);
    qInfo() << "CANOPY_QUICK_CONTROLS_HOST_INJECTED: in-process view() only";
    qInfo() << "CANOPY_QUICK_CONTROLS_STATUS_INJECTED: bounded read-only probe";
    // Opt-in native host source: only real Qt platform/GIO/GDBus signals are
    // observed. No QML change, no new event topic, no timer/thread/poll loop.
    if (args.contains(QStringLiteral("--native-host-events"))) {
        if (nativeHostEvents.install(&app)) {
            QObject::connect(
                &nativeHostEvents, &NativeHostEventSource::eventReady, &app,
                [&hostStateController](const QString &topic,
                                       const QVariantMap &payload) {
                    if (!hostStateController.applyHostEvent(topic, payload))
                        qWarning() << "CANOPY_NATIVE_HOST_EVENT_CONTROL_REFUSED_FAIL_CLOSED";
                });
            engine.rootContext()->setContextProperty(
                QStringLiteral("canopyNativeHostEvents"), &nativeHostEvents);
            qInfo() << "CANOPY_NATIVE_HOST_EVENTS_INJECTED: os signals only";
        } else {
            qWarning() << "CANOPY_NATIVE_HOST_EVENTS_UNAVAILABLE_FAIL_CLOSED";
        }
    }
    // Non-visual: one guarded announcement bridge for the five status labels.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyStatusAnnouncer"), &statusAnnouncer);
    if (enableNativeDisplayHost) {
        // One install per process: Qt/KWin signals are the only observation
        // source; one initial snapshot is a direct call, never a polling loop.
        nativeDisplay.install(&app);
        nativeDisplay.refreshFromScreens();
        engine.rootContext()->setContextProperty(
            QStringLiteral("canopyNativeDisplay"), &nativeDisplay);
    }
    if (args.contains(QStringLiteral("--self-test-menus"))) {
        // Every menu entry must report ACTS or DISCLOSES, an ACTS entry must
        // not be disabled, and a DISCLOSES entry must carry a reason. The
        // popup set is instantiated fresh with all ACTS preconditions true,
        // before Main.qml loads, so the report is not drowned by scene noise.
        return runMenuContractSelfTest(engine, nullptr);
    }
    startupStage.mark("engine_context_ready");
    engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")));
    startupStage.mark("main_qml_loaded");
    if (engine.rootObjects().isEmpty())
        return 1;
    auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
    if (!window || !window->isVisible()) {
        qCritical() << "Canopy Classic: QML root did not create a visible window";
        return 1;
    }
    startupStage.mark("window_visible");
    // Enter activates the focused Classic control exactly as Space does. One
    // filter for the whole process: the two dock capsules, the dock tiles (a
    // frozen component this must not edit), the top-bar menu buttons and every
    // panel button take the same rule, and popups - their own windows - are
    // covered because the filter is installed on the application, not on this
    // window. Controls that handle Return themselves are untouched; see
    // EnterActivation.h for the exact condition.
    canopy::classic::EnterActivation enterActivation;
    enterActivation.install();
    // First presented frame, not merely a created window: one shot, so the
    // stage is the first swap and never a per-frame cost afterwards.
    QObject::connect(window, &QQuickWindow::frameSwapped, window,
                     [&startupStage]() { startupStage.mark("frame.first"); },
                     Qt::SingleShotConnection);
    // Measurement only: the frame the warm-up could disturb first. With the
    // deferred schedule it should be a normal interval after frame.first; a
    // build placed on the startup path would show up here as a long gap.
    QObject::connect(window, &QQuickWindow::frameSwapped, window,
                     [&startupStage]() { startupStage.mark("frame.second"); },
                     Qt::SingleShotConnection);
    // Measurement-only probe, off by default: with CANOPY_STARTUP_TIMING and
    // CANOPY_STARTUP_OPEN_LAUNCHER both set, the application launcher is
    // opened once the first frame is presented. That lets one run time the
    // catalogue scan where it now happens (on open) on the same clock and
    // prove the deferred scan still populates, without a second timeline.
    // The process exits by itself after a bounded wait.
    if (startupStage.enabled()
        && qEnvironmentVariableIsSet("CANOPY_STARTUP_OPEN_LAUNCHER")) {
        QObject::connect(
            window, &QQuickWindow::frameSwapped, window,
            [window]() {
                QQuickItem *launcherItem = window->findChild<QQuickItem *>(
                    QStringLiteral("canopyApplicationLauncher"));
                if (launcherItem != nullptr
                    && !QMetaObject::invokeMethod(
                        launcherItem, "openLauncher")) {
                    qWarning() << "CANOPY_STARTUP_LAUNCHER_OPEN_FAILED";
                }
                QTimer::singleShot(1000, qApp,
                                   []() { QCoreApplication::quit(); });
            },
            Qt::SingleShotConnection);
    }
    if (enableNativeDisplayHost) {
        // Only a relayout plan touches the existing window; no window is
        // created, no compositor is replaced and no QML binding is edited.
        QObject::connect(&nativeDisplay, &NativeDisplayHostBridge::planReady,
                         &app, [window](const QVariantMap &plan) {
            if (plan.value(QStringLiteral("kind")).toString()
                    != QStringLiteral("relayout"))
                return;
            QScreen *screen = QGuiApplication::primaryScreen();
            if (screen == nullptr)
                return;
            const QSize size(plan.value(QStringLiteral("width")).toInt(),
                             plan.value(QStringLiteral("height")).toInt());
            const QRect area = screen->availableGeometry();
            const QPoint origin = area.topLeft() + QPoint(
                (area.width() - size.width()) / 2,
                (area.height() - size.height()) / 2);
            window->setGeometry(QRect(origin, size));
            qInfo() << "CANOPY_NATIVE_DISPLAY_RELAYOUT_APPLIED"
                    << size.width() << size.height()
                    << plan.value(QStringLiteral("source")).toString();
        });
    }
    qInfo() << "CANOPY_CLASSIC_WINDOW_READY";
    // The observer is the trusted producer the dock's FOCUS decision was
    // missing: on xcb it publishes _NET_CLIENT_LIST as owners + windowRefs.
    // An explicit host snapshot file is authoritative; it is never overridden.
    const bool windowObserverFixture = args.contains(
        QStringLiteral("--self-test-window-observer-fixture"));
    WindowObservationFeed *windowObserver = nullptr;
    if (windowObserverFixture) {
        // The self-test drives the fold directly; no timer starts.
    } else if (args.contains(QStringLiteral("--window-activation-snapshot"))) {
        qInfo() << "CANOPY_WINDOW_OBSERVER_DEFERRED: explicit host snapshot";
    } else {
        windowObserver = new WindowObservationFeed(
            activationState, systemLauncher, activationBackend, &app);
        windowObserver->start(window);
        if (!windowObserver->isActive()) {
            // No timer means no readable client list on this backend. Keep the
            // source null so a launch says launch_window=unsupported at once
            // instead of waiting out a poll that cannot succeed.
            delete windowObserver;
            windowObserver = nullptr;
        }
    }
    if (ownerIconsMode) {
        // Dark frosted slate dock from the owner's scratch preview:
        // rgba(31,42,51,.64) face and rgba(198,216,228,.20) edge. Applied
        // only to the live item from trusted host code, so every QML byte
        // and the default approved dock stay exactly unchanged.
        auto *ownerDock = window->findChild<QQuickItem *>(
            QStringLiteral("canopyDock"));
        if (!ownerDock
            || window->property("ownerIconsPreviewActive").toBool()
                != ownerIconsMode) {
            qCritical() << "OWNER_ICONS_PREVIEW_FAIL: frozen dock item missing";
            return 1;
        }
        QQmlProperty face(ownerDock, QStringLiteral("color"),
                          QQmlEngine::contextForObject(ownerDock));
        QQmlProperty edge(ownerDock, QStringLiteral("border.color"),
                          QQmlEngine::contextForObject(ownerDock));
        if (!face.write(QColor(QStringLiteral("#a31f2a33")))
            || !edge.write(QColor(QStringLiteral("#33c6d8e4")))) {
            qCritical() << "OWNER_ICONS_PREVIEW_FAIL: dock frost unavailable";
            return 1;
        }
        qInfo() << "CANOPY_OWNER_DOCK_FROST_ACTIVE: dark frosted slate face and edge";
    }
    QObject::connect(&activationState, &WindowActivationState::stateChanged,
                     &app, [window, &activationState, activationAdapter]() {
        updateDockActivationProperties(
            window->contentItem(), activationState, activationAdapter);
    });
    updateDockActivationProperties(
        window->contentItem(), activationState, activationAdapter);

    // Register the PR #582 overlay in the compiled shell without changing
    // Main.qml or any approved QML/asset bytes. The panel is built on its
    // first open, not before app.exec(): it is hidden until requested, so its
    // construction was first-frame budget spent on nothing the user could see
    // (the two panels together cost 25 ms median, 19-43 ms, between
    // main_qml_loaded and event_loop_enter in 16/16 paired runs, 2026-12-06).
    // The shortcut is registered now, so the keyboard path
    // exists from the first frame; the factory below runs once, on that first
    // open. A build failure is printed and ends the process, exactly as the
    // eager path did.
    QShortcut *quickControlsShortcut = nullptr;
    LazyHostPanel quickControlsPanel;
    {
        QVariantMap initial;
        initial.insert(QStringLiteral("width"), window->contentItem()->width());
        initial.insert(QStringLiteral("height"), window->contentItem()->height());
        initial.insert(QStringLiteral("hostState"),
                       QVariant::fromValue(static_cast<QObject *>(&hostStateController)));
        initial.insert(QStringLiteral("hostStatus"),
                       QVariant::fromValue(static_cast<QObject *>(&hostStatusBackend)));
        // Rank comes from the one ordering; the QML derives its focus rank
        // from this number and declares none of its own.
        initial.insert(QStringLiteral("overlayPriority"),
                       classicOverlayRank(QStringLiteral("quick_controls")));
        quickControlsPanel.setFactory("QUICK_CONTROLS_FAIL:",
            [&engine, &startupStage, window, &hostStateController,
             &hostStatusBackend, &quickControlsBridge, initial]() -> QQuickItem * {
                // Measurement only: split the build into the pieces that can
                // be deferred separately - the component load (parse or
                // compiled-cache fetch), the instantiation, and the ordering
                // pass. Each mark is one bool test when the clock is off.
                startupStage.mark("qc_build_begin");
                QQmlComponent component(&engine,
                    QUrl(QStringLiteral("qrc:/Canopy/Classic/QuickControlsOverlay.qml")));
                if (!component.isReady() || component.isError()) {
                    qCritical().noquote() << "QUICK_CONTROLS_FAIL: QML component:"
                                          << component.errorString();
                    return nullptr;
                }
                startupStage.mark("qc_component_ready");
                // The window may have been resized while the panel waited.
                QVariantMap properties = initial;
                properties.insert(QStringLiteral("width"),
                                  window->contentItem()->width());
                properties.insert(QStringLiteral("height"),
                                  window->contentItem()->height());
                QQuickItem *quickControlsOverlay = qobject_cast<QQuickItem *>(
                    component.createWithInitialProperties(properties,
                                                          engine.rootContext()));
                if (!quickControlsOverlay) {
                    qCritical().noquote() << "QUICK_CONTROLS_FAIL: could not instantiate overlay:"
                                          << component.errorString();
                    return nullptr;
                }
                startupStage.mark("qc_instantiated");
                auto *content = window->contentItem();
                quickControlsOverlay->setParent(content);
                quickControlsOverlay->setParentItem(content);
                // QML cannot reach this item by walking the tree; the bridge is the
                // only pointer path, and it holds the same instance the shortcut owns.
                quickControlsBridge.attach(quickControlsOverlay);
                // Stacking value from the same order as the focus rank (was z=100).
                quickControlsOverlay->setZ(classicOverlayZ(QStringLiteral("quick_controls")));
                const auto syncGeometry = [quickControlsOverlay, content]() {
                    quickControlsOverlay->setWidth(content->width());
                    quickControlsOverlay->setHeight(content->height());
                };
                syncGeometry();
                QObject::connect(content, &QQuickItem::widthChanged,
                                 quickControlsOverlay, syncGeometry);
                QObject::connect(content, &QQuickItem::heightChanged,
                                 quickControlsOverlay, syncGeometry);
                // A trusted host update invalidates the live view() bindings without
                // touching any visual QML: rebind the same controller on the overlay.
                // The connection is scoped to the overlay, which is owned by the QML
                // engine; the controller is declared before the engine and outlives it.
                QObject::connect(&hostStateController,
                                 &QuickControlsHostStateController::viewChanged,
                                 quickControlsOverlay,
                                 [quickControlsOverlay, &hostStateController]() {
                    quickControlsOverlay->setProperty("hostState", QVariant());
                    quickControlsOverlay->setProperty("hostState",
                        QVariant::fromValue(static_cast<QObject *>(&hostStateController)));
                });
                // The read-only probe returns one bounded snapshot per refresh. Rebind
                // the same object so the four view() bindings re-read it; no timer and
                // no second model is involved.
                QObject::connect(&hostStatusBackend,
                                 &QuickControlsHostStatusBackend::viewChanged,
                                 quickControlsOverlay,
                                 [quickControlsOverlay, &hostStatusBackend]() {
                    quickControlsOverlay->setProperty("hostStatus", QVariant());
                    quickControlsOverlay->setProperty("hostStatus",
                        QVariant::fromValue(static_cast<QObject *>(&hostStatusBackend)));
                });
                // The startup pass skipped this panel because it did not exist
                // yet. Run the same pass now so the created item takes its rank,
                // z and the open/close/focus logger from the one table; the
                // logger connect is Qt::UniqueConnection, so the overlays that
                // were already present are not connected twice.
                QString orderReason;
                const bool ordered = applyClassicOverlayOrder(window, &orderReason);
                if (!ordered) {
                    qCritical().noquote() << "QUICK_CONTROLS_FAIL: overlay order:"
                                          << orderReason;
                    return nullptr;
                }
                startupStage.mark("qc_ordered");
                // The stage now dates the build, not the registration: a
                // startup run legitimately has no such mark at all, which is
                // what "built on first open" means on this clock.
                startupStage.mark("quick_controls_created");
                return quickControlsOverlay;
            });
        quickControlsBridge.setProvider([&quickControlsPanel]() {
            return quickControlsPanel.get();
        });
        quickControlsShortcut = new QShortcut(
            QKeySequence(QStringLiteral("Ctrl+Alt+Q")), window);
        // One bridge, two entry points: the shortcut toggles, the pointer
        // affordance in Main.qml opens. Both end in the same overlay methods.
        QObject::connect(quickControlsShortcut, &QShortcut::activated,
                         &quickControlsBridge, [&quickControlsBridge]() {
            quickControlsBridge.toggle();
        });
        qInfo() << "CANOPY_QUICK_CONTROLS_REGISTERED: hidden until requested, "
                   "one narrow pointer bridge, no visual asset changes";
    }

    // Classic settings panel: host-side registration without editing any
    // approved QML or artwork. Only the trusted preference bridge is injected;
    // the panel starts hidden and every unimplemented setting stays disclosed.
    // Like quick controls it is built on its first open, while the Ctrl+Alt+S
    // registration is up from the first frame.
    QAction *settingsOpener = nullptr;
    QShortcut *settingsShortcut = nullptr;
    LazyHostPanel settingsPanel;
    {
        QVariantMap initial;
        initial.insert(QStringLiteral("width"), window->contentItem()->width());
        initial.insert(QStringLiteral("height"), window->contentItem()->height());
        initial.insert(QStringLiteral("controller"),
                       QVariant::fromValue<QObject *>(&preferencesStore));
        // The published target is a construction input, never an open-time
        // mutation: the panel document is created with this map applied, so
        // every opener (dock tile, Ctrl+Alt+S, a QML caller of openPanel())
        // gets a panel that already carries the page the host resolved. #1110
        // wrote the map from the dock bridge only, which made the keyboard
        // path depend on the dock having run first in the same process.
        initial.insert(QStringLiteral("settingsTarget"), resolvedSettingsTarget);
        initial.insert(QStringLiteral("overlayPriority"),
                       classicOverlayRank(QStringLiteral("settings")));
        settingsPanel.setFactory("SETTINGS_PANEL_FAIL:",
            [&engine, &startupStage, window, initial]() -> QQuickItem * {
                QQmlComponent component(&engine,
                    QUrl(QStringLiteral("qrc:/Canopy/Classic/SettingsPanel.qml")));
                if (!component.isReady() || component.isError()) {
                    qCritical().noquote() << "SETTINGS_PANEL_FAIL: QML component:"
                                          << component.errorString();
                    return nullptr;
                }
                QVariantMap properties = initial;
                properties.insert(QStringLiteral("width"),
                                  window->contentItem()->width());
                properties.insert(QStringLiteral("height"),
                                  window->contentItem()->height());
                QQuickItem *settingsOverlay = qobject_cast<QQuickItem *>(
                    component.createWithInitialProperties(properties,
                                                          engine.rootContext()));
                if (!settingsOverlay) {
                    qCritical().noquote() << "SETTINGS_PANEL_FAIL: could not instantiate:"
                                          << component.errorString();
                    return nullptr;
                }
                auto *content = window->contentItem();
                settingsOverlay->setParent(content);
                settingsOverlay->setParentItem(content);
                // Stacking value from the same order as the focus rank (was z=101).
                settingsOverlay->setZ(classicOverlayZ(QStringLiteral("settings")));
                const auto syncSettingsGeometry = [settingsOverlay, content]() {
                    settingsOverlay->setWidth(content->width());
                    settingsOverlay->setHeight(content->height());
                };
                syncSettingsGeometry();
                QObject::connect(content, &QQuickItem::widthChanged,
                                 settingsOverlay, syncSettingsGeometry);
                QObject::connect(content, &QQuickItem::heightChanged,
                                 settingsOverlay, syncSettingsGeometry);
                // Re-run the one ordering pass for the same reason the quick
                // controls factory does: this panel was absent at startup.
                QString orderReason;
                const bool ordered = applyClassicOverlayOrder(window, &orderReason);
                if (!ordered) {
                    qCritical().noquote() << "SETTINGS_PANEL_FAIL: overlay order:"
                                          << orderReason;
                    return nullptr;
                }
                startupStage.mark("settings_created");
                return settingsOverlay;
            });
        // Ctrl+Alt+S. An action shortcut is only dispatched when the action is
        // in a widget action list, and a Qt Quick window has none: neither
        // QWindow nor QQuickWindow exposes addAction, which is exactly why the
        // old `new QAction(window)` never fired. The QAction stays the single
        // registration point for the sequence and the handler, and one
        // window-scoped keyboard shortcut on `window` is the dispatcher. Both
        // keep Qt::WindowShortcut: the key works anywhere in this window and
        // nowhere else — no application-wide, session-wide or global grab is
        // installed.
        settingsOpener = new QAction(window);
        settingsOpener->setShortcut(QKeySequence(QStringLiteral("Ctrl+Alt+S")));
        settingsOpener->setShortcutContext(Qt::WindowShortcut);
        QObject::connect(settingsOpener, &QAction::triggered,
                         window, [&settingsPanel]() {
            // The one open entry. This is the panel's first open when it has
            // not been asked for yet, so the build happens here; a failed
            // build has already reported the reason and asked the process to
            // stop, so there is no panel to fall back to and nothing to open.
            // No target is assigned here: the panel document is constructed
            // with the published map, which is what the dock path, this key and
            // a QML caller of openPanel() all receive.
            QQuickItem *settingsOverlay = settingsPanel.get();
            if (!settingsOverlay)
                return;
            QMetaObject::invokeMethod(settingsOverlay, "openPanel",
                                      Qt::DirectConnection);
        });
        settingsShortcut = new QShortcut(settingsOpener->shortcut(), window);
        settingsShortcut->setContext(Qt::WindowShortcut);
        QObject::connect(settingsShortcut, SIGNAL(activated()),
                         settingsOpener, SLOT(trigger()));
        qInfo() << "CANOPY_SETTINGS_PANEL_REGISTERED: hidden until requested, "
                   "one contract-backed preference, no approved visual changes";
    }

    // Both panels are registered and absent. Build each one after the first
    // presented frame, while the window is quiet, so the first open finds it
    // ready: the first frame keeps the lazy win and the keystroke stops paying
    // for a build. See HostPanelWarmer for why this is not a 16 ms slice and
    // what it does when the user is faster than it is.
    //
    // Cheaper panel first (settings, the smaller document), so a click in the
    // first second meets that one built. Both entries end in
    // LazyHostPanel::get(), the only build site, so an open that arrives first
    // wins and nothing is ever constructed twice.
    //
    // CANOPY_STARTUP_WARM_OFF is measurement plumbing, not a product switch: it
    // is honoured only when CANOPY_STARTUP_TIMING is set (which no normal launch
    // sets), so one binary can carry both arms of a paired measurement.
    HostPanelWarmer panelWarmer(window, &startupStage, &app);
    panelWarmer.add(&settingsPanel, "settings",
                    "settings_warm_begin", "settings_warm_end");
    panelWarmer.add(&quickControlsPanel, "quick_controls",
                    "quick_controls_warm_begin", "quick_controls_warm_end");
    const bool warmUp = !(startupStage.enabled()
                          && qEnvironmentVariableIsSet("CANOPY_STARTUP_WARM_OFF"));
    if (warmUp)
        panelWarmer.arm(120, 180);

    // CANOPY_PANEL_PROBE_BEGIN -- measurement only, never in a normal launch.
    // With CANOPY_STARTUP_TIMING and CANOPY_STARTUP_OPEN_PANEL both set, one
    // host panel is opened once through its real entry point -- a panel's
    // keyboard shortcut, or for "settings_dock" the dock tile's activated
    // signal -- a configurable delay after the first presented frame, so the
    // first open is timed where a user performs it and the wait it caused is
    // visible. The process exits by itself afterwards so the stage lines are
    // flushed.
    if (startupStage.enabled()
        && qEnvironmentVariableIsSet("CANOPY_STARTUP_OPEN_PANEL")) {
        const QString panelToOpen =
            qEnvironmentVariable("CANOPY_STARTUP_OPEN_PANEL");
        const int openDelayMs =
            qEnvironmentVariableIntValue("CANOPY_STARTUP_OPEN_DELAY_MS");
        // "settings_dock" is the pointer path a user takes (the dock tile's
        // activated signal), not the keyboard shortcut: same panel, same
        // get(), but the click is the case a first open has to answer for.
        const bool dockClick = panelToOpen == QLatin1String("settings_dock");
        QObject::connect(
            window, &QQuickWindow::frameSwapped, window,
            [&startupStage, window, panelToOpen, openDelayMs, dockClick,
             quickControlsShortcut, settingsShortcut]() {
                QTimer::singleShot(openDelayMs, qApp,
                    [&startupStage, window, panelToOpen, dockClick,
                     quickControlsShortcut, settingsShortcut]() {
                        QShortcut *entry = panelToOpen == QLatin1String("settings")
                            ? settingsShortcut : quickControlsShortcut;
                        QQuickItem *dockTile = dockClick
                            ? findDockTile(window->contentItem(),
                                           QStringLiteral("Settings"))
                            : nullptr;
                        if (dockClick && !dockTile)
                            startupStage.mark("panel_probe_no_dock_tile");
                        const auto press = [entry, dockTile]() {
                            if (dockTile)
                                QMetaObject::invokeMethod(
                                    dockTile, "activated", Qt::DirectConnection,
                                    Q_ARG(QString, QStringLiteral("Settings")));
                            else
                                QMetaObject::invokeMethod(entry, "activated",
                                                          Qt::DirectConnection);
                        };
                        startupStage.mark("panel_open_begin");
                        press();
                        // The first frame that can contain the new panel: the
                        // user-visible cost of an open, not just the build.
                        QObject::connect(
                            window, &QQuickWindow::frameSwapped, window,
                            [&startupStage]() {
                                startupStage.mark("panel_open_frame");
                            }, Qt::SingleShotConnection);
                        startupStage.mark("panel_open_end");
                        press();
                        startupStage.mark("panel_open_close_end");
                        startupStage.mark("panel_reopen_begin");
                        press();
                        startupStage.mark("panel_reopen_end");
                        QTimer::singleShot(1500, qApp,
                                           []() { QCoreApplication::quit(); });
                    });
            },
            Qt::SingleShotConnection);
    }
    // CANOPY_PANEL_PROBE_END

    // Measurement only: CANOPY_STARTUP_PROBE_KEYS="50,220" posts harmless key
    // presses that many ms after the first presented frame, so the warm-up's
    // yield-to-input path is observed instead of asserted. Shift matches no
    // shortcut in this shell, so the noise opens nothing.
    if (startupStage.enabled()
        && qEnvironmentVariableIsSet("CANOPY_STARTUP_PROBE_KEYS")) {
        const QStringList keyTimes = qEnvironmentVariable("CANOPY_STARTUP_PROBE_KEYS")
                                         .split(QLatin1Char(','), Qt::SkipEmptyParts);
        QObject::connect(
            window, &QQuickWindow::frameSwapped, window,
            [keyTimes, window]() {
                for (const QString &ms : keyTimes) {
                    QTimer::singleShot(ms.toInt(), window, [window]() {
                        QCoreApplication::postEvent(
                            window, new QKeyEvent(QEvent::KeyPress, Qt::Key_Shift,
                                                  Qt::NoModifier));
                    });
                }
                QTimer::singleShot(1500, qApp,
                                   []() { QCoreApplication::quit(); });
            },
            Qt::SingleShotConnection);
    }

    // One ordering for stacking, focus and Escape.
    // notification centre are declared by Main.qml, so their QML z values are
    // creation-order defaults only: the shipped shell always overwrites both
    // items (and the two host-registered overlays above) from this table.
    {
        QString orderReason;
        if (!applyClassicOverlayOrder(window, &orderReason)) {
            qCritical().noquote() << "CLASSIC_OVERLAY_ORDER_FAIL:"
                                  << orderReason;
            return 1;
        }
        qInfo() << "CLASSIC_OVERLAY_ORDER_OK: one ordering drives z and focus rank";
    }

    // The dock's status line. Declared before the opt-in gate because both the
    // system-application bridges and the tiles that need no desktop entry
    // (Files preview, Settings panel, Trash) report refusals on this one
    // surface. The card is created on first use, so the resting composition is
    // untouched.
    DockDisclosure dockDisclosure(engine, window->contentItem(), &app);

    // One raiser for every approved application tile: an app window belongs to
    // another process (see ForeignWindowRaiser above), so a click on a running
    // app requests `_NET_ACTIVE_WINDOW` instead of starting a second instance.
    auto *windowRaiser = new X11ForeignWindowRaiser(&app);

    // One observer for the read-back. It reads _NET_ACTIVE_WINDOW from the
    // root through Qt's own xcb connection; on any other platform it reports
    // `unsupported` and every accepted raise keeps its `focused` outcome.
    auto *activeWindowObserver = new X11ActiveWindowObserver(&app);
    if (activeWindowObserver->supported())
        activeWindowObserver->attach(window);
    // Report, never apply: this snapshot carries the observed owner in the
    // existing shape, but the intent state was already fed from the trusted
    // snapshot, so no FOCUS/LAUNCH decision consumes it.
    if (activeWindowObserver->supported()) {
        const ActiveWindowObservation startupObservation =
            activeWindowObserver->observe();
        const QVariantMap observedSnapshot = hostActivationSnapshot(
            systemLauncher, activationBackend, 1, &startupObservation);
        qInfo().noquote() << QStringLiteral("CANOPY_ACTIVE_WINDOW_SNAPSHOT %1")
            .arg(QString::fromUtf8(QJsonDocument(
                QJsonObject::fromVariantMap(observedSnapshot))
                .toJson(QJsonDocument::Compact)));
    }

    // The in-window files view is a local surface, not a system application:
    // it is resolved once here and shared by the Files relay and Trash.
    auto *filesView = findVisualItem(window->contentItem(),
                                     QStringLiteral("canopyPreviewWindow"));

    // Files: the frozen delegate owns the toggle (its branch is inside the
    // byte-pinned approved dock block). The relay only proves the view exists
    // and logs the activation, so Files has one action and one log line.
    if (auto *filesRelayTile = findDockTile(window->contentItem(),
                                            QStringLiteral("Files"))) {
        if (filesView) {
            auto *filesRelay = new FilesPreviewDockRelay(filesView,
                                                         &dockDisclosure, &app);
            QObject::connect(filesRelayTile, SIGNAL(activated(QString)),
                             filesRelay, SLOT(activate(QString)));
            qInfo() << "CANOPY_FILES_DOCK_PREVIEW_CONNECTED: toggle owned by the dock delegate";
        }
    }

    // Trash: a location in the files view, never a desktop entry. It needs no
    // GIO, so it is wired here in both configurations - inside the opt-in gate
    // with its own bridge when the flag is present (below), and here when it is
    // absent. The two are exclusive so the tile is never connected twice.
    if (!enableSystemApps) {
        if (auto *trashTile = findDockTile(window->contentItem(),
                                           QStringLiteral("Trash"))) {
            if (filesView) {
                auto *trashBridge = new TrashDockLaunchBridge(filesView,
                                                              &dockDisclosure, &app);
                QObject::connect(trashTile, SIGNAL(activated(QString)),
                                 trashBridge, SLOT(activate(QString)));
                qInfo() << "CANOPY_TRASH_DOCK_FILES_VIEW_CONNECTED";
            } else {
                QObject::connect(trashTile, SIGNAL(activated(QString)),
                                 &systemLauncher, SLOT(launch(QString)));
            }
        }
    }

    // Settings is wired with the approved-name loops below (the in-process
    // panel needs no desktop entry, and those loops run regardless of the
    // native-launch opt-in), so there is exactly one connection.

    if (enableSystemApps) {
        // Dock integration without editing the frozen dock QML bytes: wire the
        // existing DockTile `activated` signal to the host-owned GIO service.
        static const QStringList dockNames = {
            QStringLiteral("Browser"), QStringLiteral("Mail"),
            QStringLiteral("Files"), QStringLiteral("Calendar"),
            QStringLiteral("Photos"), QStringLiteral("Music"),
            QStringLiteral("Terminal"), QStringLiteral("Settings"),
            QStringLiteral("Trash")
        };
        for (const QString &name : dockNames) {
            // Files, Browser and Mail are wired to the same host service
            // below, with a fail-closed status path; other tiles keep their
            // original direct connection.
            if (name == QStringLiteral("Files") || name == QStringLiteral("Browser"))
                continue;
            if (name == QStringLiteral("Mail"))
                continue;
            if (name != QStringLiteral("Trash"))
                continue;  // approved names use the intent gate below
            auto *tile = findDockTile(window->contentItem(), name);
            if (!tile)
                continue;
            if (filesView) {
                // Trash is a location, not a desktop entry: the files view is
                // the target, and no app-launch request is made at all.
                auto *trashBridge = new TrashDockLaunchBridge(filesView,
                                                              &dockDisclosure, &app);
                QObject::connect(tile, SIGNAL(activated(QString)),
                                 trashBridge, SLOT(activate(QString)));
                qInfo() << "CANOPY_TRASH_DOCK_FILES_VIEW_CONNECTED";
                continue;
            }
            QObject::connect(tile, SIGNAL(activated(QString)),
                             &systemLauncher, SLOT(launch(QString)));
        }
        qInfo() << "CANOPY_SYSTEM_APP_DOCK_CONNECTED: opt-in, fixed allowlist only";
    }


        // The frozen Files interaction (`activated("Files")`) is owned by the
        // dock delegate, which toggles the in-window preview. That is the single
        // action, so the GIO adapter is connected only when that view is
        // missing: then it is the fallback target and its refusal is visible.
        // The relay above and this branch are mutually exclusive, which is what
        // keeps one click to one action and one log line.
        auto *filesLaunchTile = findDockTile(window->contentItem(),
                                              QStringLiteral("Files"));
        if (filesLaunchTile && !filesView) {
            auto *filesBridge = new FilesDockLaunchBridge(
                systemLauncher, activationState, windowRaiser, windowObserver, activeWindowObserver,
                &dockDisclosure, &app);
            QObject::connect(filesLaunchTile, SIGNAL(activated(QString)),
                             filesBridge, SLOT(activate(QString)));
            qInfo() << "CANOPY_FILES_DOCK_NATIVE_LAUNCH_CONNECTED";
        }

        // Same host-side adapter for the existing Browser dock interaction.
        // No QML/asset edits: the frozen `activated("Browser")` signal alone is
        // connected, and Browser is removed from the direct-connect loop above.
        // The same catalogue overlay stays Browser's fallback target; only the
        // refusal surface moves to the dock card.
        auto *browserLaunchTile = findDockTile(window->contentItem(),
                                                QStringLiteral("Browser"));
        if (browserLaunchTile) {
            auto *browserBridge = new BrowserDockLaunchBridge(
                systemLauncher, activationState, windowRaiser, windowObserver, activeWindowObserver,
                &dockDisclosure, &app);
            QObject::connect(browserLaunchTile, SIGNAL(activated(QString)),
                             browserBridge, SLOT(activate(QString)));
            qInfo() << "CANOPY_BROWSER_DOCK_NATIVE_LAUNCH_CONNECTED";
        }

        // Same host-side adapter for the existing Mail dock interaction.
        // Mail is present in the approved eight-icon dock; the frozen QML
        // `activated("Mail")` signal alone is connected and Mail is removed
        // from the direct-connect loop above. No QML or asset bytes change.
        auto *mailLaunchTile = findDockTile(window->contentItem(),
                                            QStringLiteral("Mail"));
        if (mailLaunchTile) {
            auto *mailBridge = new MailDockLaunchBridge(
                systemLauncher, activationState, windowRaiser, windowObserver, activeWindowObserver,
                &dockDisclosure, &app);
            QObject::connect(mailLaunchTile, SIGNAL(activated(QString)),
                             mailBridge, SLOT(activate(QString)));
            qInfo() << "CANOPY_MAIL_DOCK_NATIVE_LAUNCH_CONNECTED";
        }

        auto *intentBridge = new IntentDockBridge(
            systemLauncher, activationState, windowRaiser, windowObserver, activeWindowObserver,
            &dockDisclosure, &app);
        // Terminal has its own backend. It reports on the dock status line
        // declared above, so the card is shared with Files and Trash and is
        // still created on first use: startup composition is untouched.
        auto *terminalDockBridge = new TerminalDockLaunchBridge(
            systemLauncher, terminalBackend, activationState, windowRaiser,
            windowObserver, activeWindowObserver, &dockDisclosure, &app);
        static const QStringList remainingDockNames = {
            QStringLiteral("Calendar"), QStringLiteral("Photos"),
            QStringLiteral("Terminal")
        };
        for (const QString &name : remainingDockNames) {
            if (auto *tile = findDockTile(window->contentItem(), name)) {
                if (name == QStringLiteral("Terminal")) {
                    // Never the launcher footer: a terminal that cannot start
                    // says so on the dock status line instead.
                    QObject::connect(tile, SIGNAL(activated(QString)),
                                     terminalDockBridge, SLOT(activate(QString)));
                    qInfo() << "CANOPY_TERMINAL_DOCK_NATIVE_LAUNCH_CONNECTED";
                    continue;
                }
                auto *bridge = new RemainingDockLaunchBridge(
                    systemLauncher, activationState, windowRaiser, windowObserver, activeWindowObserver,
                    &dockDisclosure, name, &app);
                QObject::connect(tile, SIGNAL(activated(QString)),
                                 bridge, SLOT(activate(QString)));
                qInfo() << "CANOPY_REMAINING_DOCK_NATIVE_LAUNCH_CONNECTED" << name;
            }
        }
        static const QStringList gatedDockNames = {
            QStringLiteral("Music"), QStringLiteral("Settings")
        };
        for (const QString &name : gatedDockNames) {
            if (auto *tile = findDockTile(window->contentItem(), name)) {
                if (name == QStringLiteral("Settings")) {
                    // Settings is the in-process panel, not a GIO app: the
                    // intent gate would answer REJECT here every time. The
                    // panel is the target; the application launch is the
                    // #1063 fallback only when the panel cannot open.
                    auto *settingsFallback = new SettingsAppLaunchFallback(
                        systemLauncher, &app);
                    auto settingsPanelProvider = [&settingsPanel]() -> QObject * {
                        return static_cast<QObject *>(settingsPanel.get());
                    };
                    auto *settingsBridge = new SettingsDockLaunchBridge(
                        settingsPanelProvider, settingsFallback,
                        &dockDisclosure, &app);
                    QObject::connect(tile, SIGNAL(activated(QString)),
                                     settingsBridge, SLOT(activate(QString)));
                    qInfo() << "CANOPY_SETTINGS_DOCK_PANEL_CONNECTED";
                    continue;
                }
                QObject::connect(tile, SIGNAL(activated(QString)),
                                 intentBridge, SLOT(activate(QString)));
                qInfo() << "CANOPY_INTENT_DOCK_CONNECTED" << name;
            }
        }
    // The dock's population policy, stated in the log so a tile that is not
    // drawn is never a silent absence: one line per declared label the dock did
    // not render, naming the launcher's own reason. The withheld-tile capsule
    // reads the same answer, and the click harness reconciles these lines
    // against the tiles it finds in the accessibility tree.
    {
        int offered = 0;
        for (const QString &name : (approvedMode ? approvedDockLabels()
                                                 : previewDockLabels())) {
            if (findDockTile(window->contentItem(), name)) {
                ++offered;
                continue;
            }
            qInfo().noquote() << QStringLiteral(
                "CANOPY_DOCK_TILE_WITHHELD %1 %2")
                .arg(name, SystemAppLauncher::refusalToken(
                               systemLauncher.refusalFor(name)));
        }
        qInfo().noquote() << QStringLiteral(
            "CANOPY_DOCK_TILES_OFFERED offered=%1 declared=%2")
            .arg(offered)
            .arg((approvedMode ? approvedDockLabels() : previewDockLabels()).size());
    }

    // The published target must reach the panel's one action from every entry
    // point, and each mode below runs in its own process. That is the shape the
    // defect required: the dock tile wrote the target and Ctrl+Alt+S did not, so
    // a process that used only the keyboard opened an untargeted panel. One
    // process per entry point makes the old order-dependence impossible to
    // observe, and comparing the panel's settingsTarget with the map published
    // before engine.load() makes a re-introduced assignment fail here.
    if (args.contains(QStringLiteral("--self-test-settings-entrypoint"))) {
        const int entryPointIndex = args.indexOf(
            QStringLiteral("--self-test-settings-entrypoint"));
        if (entryPointIndex + 1 >= args.size()) {
            qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL: mode missing";
            return 2;
        }
        const QString mode = args.at(entryPointIndex + 1);
        const bool qmlEntry = mode == QStringLiteral("qml");
        if (mode == QStringLiteral("dock")) {
            // The QML pointer: the frozen tile's own activated signal, the
            // same one a mouse press emits.
            auto *tile = findDockTile(window->contentItem(),
                                      QStringLiteral("Settings"));
            if (!tile) {
                qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL: dock tile missing";
                return 1;
            }
            if (!QMetaObject::invokeMethod(
                    tile, "activated", Qt::DirectConnection,
                    Q_ARG(QString, QStringLiteral("Settings")))) {
                qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL: dock signal not invokable";
                return 1;
            }
        } else if (mode == QStringLiteral("keyboard")) {
            // The real Ctrl+Alt+S dispatcher: the window-scoped QShortcut
            // calls the QAction, exactly as a key press does.
            if (!settingsShortcut
                || !QMetaObject::invokeMethod(
                    settingsShortcut, "activated", Qt::DirectConnection)) {
                qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL: Ctrl+Alt+S not invokable";
                return 1;
            }
        } else if (!qmlEntry) {
            qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL: unknown mode" << mode;
            return 2;
        }
        // One accessor read for all three modes. The dock and keyboard routes
        // built the panel on the way here; the QML mode builds it now and opens
        // it through its own slot, with no host opener in front. A panel built
        // without the published target fails that mode even when both host
        // openers are correct.
        QQuickItem *settingsOverlay = settingsPanel.get();
        if (qmlEntry
            && (!settingsOverlay
                || !QMetaObject::invokeMethod(settingsOverlay, "openPanel",
                                              Qt::DirectConnection))) {
            qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL: QML open not invokable";
            return 1;
        }
        if (!settingsOverlay || !settingsOverlay->property("opened").toBool()
            || !settingsOverlay->isVisible()) {
            qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL:" << mode
                        << "panel did not open";
            return 1;
        }
        const QVariantMap received =
            settingsOverlay->property("settingsTarget").toMap();
        // Every field the panel's action can read, not just the module: a
        // second assignment with the same module but a different title or
        // argv would still be a different target than the host published.
        for (const QString &key : {QStringLiteral("status"),
                                   QStringLiteral("module"),
                                   QStringLiteral("title"),
                                   QStringLiteral("reason"),
                                   QStringLiteral("requested")}) {
            if (received.value(key) != resolvedSettingsTarget.value(key)) {
                qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL:" << mode
                            << "panel target field differs:" << key;
                return 1;
            }
        }
        if (received.value(QStringLiteral("argv")).toStringList()
            != resolvedSettingsTarget.value(QStringLiteral("argv")).toStringList()) {
            qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL:" << mode
                        << "panel target argv differs";
            return 1;
        }
        // This fixture is run with a page requested; a home or refused map
        // means the producer, not the panel, is being tested.
        if (resolvedSettingsTarget.value(QStringLiteral("status")).toString()
                != QStringLiteral("module")
            || resolvedSettingsTarget.value(QStringLiteral("argv"))
                   .toStringList().size() != 2) {
            qCritical() << "SETTINGS_ENTRYPOINT_FIXTURE_FAIL:" << mode
                        << "no page was published for this run";
            return 1;
        }
        qInfo().noquote()
            << QStringLiteral("SETTINGS_ENTRYPOINT_FIXTURE_PASS: %1 target=%2 %3")
                   .arg(mode,
                        received.value(QStringLiteral("status")).toString(),
                        received.value(QStringLiteral("module")).toString());
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    // Compiled evidence for the owner's directive: every dock tile must lead
    // where it says it leads and must say so in one log line. This drives the
    // real click path for each rendered tile and fails on a silent or
    // double-acting tile.
    if (args.contains(QStringLiteral("--self-test-dock-activation"))) {
        if (!runDockActivationFixture(window, systemLauncher, &dockDisclosure)) {
            qCritical() << "DOCK_ACTIVATION_FIXTURE_FAIL";
            return 1;
        }
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    // The sidebar's Trash row is the only Trash affordance the approved dock
    // renders, so its click is driven here as well as the tiles'.
    if (args.contains(QStringLiteral("--self-test-files-trash-row"))) {
        if (!runFilesTrashRowFixture(window)) {
            qCritical() << "TRASH_ROW_FIXTURE_FAIL";
            return 1;
        }
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-dock-disclosure-queue"))) {
        if (!runDockDisclosureQueueFixture(&dockDisclosure)) {
            qCritical() << "DOCK_DISCLOSURE_QUEUE_FAIL";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: the dock card keeps every message it owes";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (windowObserverFixture) {
        const QString nautilus = QString::fromLatin1("Nautilus\0Nautilus\0", 18);
        QVector<ObservedWindow> synthetic;
        synthetic.append(ObservedWindow{7, 4242,
                                        QStringLiteral("/usr/bin/nemo"), nautilus});
        synthetic.append(ObservedWindow{8, 5000,
                                        QStringLiteral("/usr/bin/wrapper"),
                                        QStringLiteral("thunar")});
        synthetic.append(ObservedWindow{9, 6000,
                                        QStringLiteral("/usr/bin/firefox"), nautilus});
        synthetic.append(ObservedWindow{10, 0, QString(), nautilus});
        synthetic.append(ObservedWindow{11, 7000,
                                        QStringLiteral("/usr/bin/evolution"),
                                        QStringLiteral("Evolution")});
        // The guest's measured Elisa window: WM_CLASS instance and class are
        // both `elisa`, and /usr/bin/elisa is the executable. It is a real,
        // visible window that used to fold to nothing and read `not_found`.
        const QString elisaClass = QString::fromLatin1("elisa\0elisa\0", 12);
        const QString musicTile = QStringLiteral("Music");
        synthetic.append(ObservedWindow{12, 8000,
                                        QStringLiteral("/usr/bin/elisa"),
                                        elisaClass});

        const WindowAttribution byPid = attributeObservedWindow(synthetic.at(0));
        const WindowAttribution byClass = attributeObservedWindow(synthetic.at(1));
        const WindowAttribution disagree = attributeObservedWindow(synthetic.at(2));
        const WindowAttribution ambiguous = attributeObservedWindow(synthetic.at(4));
        const WindowAttribution elisaByPid = attributeObservedWindow(synthetic.at(5));
        const WindowAttribution elisaByClass = attributeObservedWindow(
            ObservedWindow{12, 8000, QString(), elisaClass});
        if (byPid.appId != QStringLiteral("Files")
                || byPid.via != QStringLiteral("pid")
                || byClass.appId != QStringLiteral("Files")
                || byClass.via != QStringLiteral("class")
                // A disagreement is a conflict with no app: the window
                // is unattributed, never silently assigned a side.
                || !disagree.conflict || !disagree.appId.isEmpty()
                || !ambiguous.appId.isEmpty()
                // Elisa reaches Music by either route; before the token fix
                // both were empty and the window was unattributable.
                || elisaByPid.appId != QStringLiteral("Music")
                || elisaByPid.via != QStringLiteral("pid")
                || elisaByClass.appId != QStringLiteral("Music")
                || elisaByClass.via != QStringLiteral("class")) {
            qCritical() << "WINDOW_OBSERVER_FIXTURE_FAIL: attribution rule";
            return 1;
        }

        const WindowObservation folded = foldObservedWindows(synthetic, {}, 1);
        const auto serialFor = [](const WindowObservation &observation, int id) {
            for (const QVariant &value : observation.windowRefs) {
                const QVariantMap ref = value.toMap();
                if (ref.value(QStringLiteral("window_id")).toInt() == id)
                    return ref.value(QStringLiteral("serial")).toInt();
            }
            return 0;
        };
        // Window 9 disagrees (firefox pid, Nautilus class): it earns no
        // ref and no serial, but its pid still makes Browser running.
        // Window 12 is Elisa and must earn a Music ref and serial 3.
        if (folded.observed != 6 || folded.owners.size() != 4
                || folded.windowRefs.size() != 3 || folded.grants.size() != 3
                || folded.attributed != 3
                || folded.missingPid != 1 || folded.conflicts != 1
                || serialFor(folded, 7) != 1 || serialFor(folded, 8) != 2
                || serialFor(folded, 9) != 0 || serialFor(folded, 12) != 3) {
            qCritical() << "WINDOW_OBSERVER_FIXTURE_FAIL: fold bounds"
                        << folded.observed << folded.owners.size()
                        << folded.windowRefs.size() << folded.grants.size()
                        << folded.missingPid << folded.conflicts
                        << folded.attributed << folded.unknown
                        << folded.overLimit
                        << "owners" << folded.owners
                        << "grants" << folded.grants;
            return 1;
        }

        // The folded output must satisfy the compiled state component and
        // make FOCUS reachable for the attributed app.
        QVariantMap snapshot;
        snapshot.insert(QStringLiteral("schema"), WindowActivationState::kSchema);
        snapshot.insert(QStringLiteral("backend"), QStringLiteral("x11"));
        snapshot.insert(QStringLiteral("negotiation"), QStringLiteral("SUPPORTED"));
        snapshot.insert(QStringLiteral("sequence"), 1);
        snapshot.insert(QStringLiteral("launcherEnabled"), true);
        snapshot.insert(QStringLiteral("installed"),
                        QVariantList{QStringLiteral("Files"), musicTile});
        snapshot.insert(QStringLiteral("owners"), folded.owners);
        snapshot.insert(QStringLiteral("grants"), folded.grants);
        snapshot.insert(QStringLiteral("windowRefs"), folded.windowRefs);
        WindowActivationState fixtureState;
        if (!fixtureState.applySnapshot(snapshot)
                || fixtureState.status() != QStringLiteral("READY")
                || fixtureState.resolveActivation(
                       QStringLiteral("Files"), QStringLiteral("Canopy"))
                       != QStringLiteral("FOCUS")
                || fixtureState.referenceStatus(7, serialFor(folded, 7),
                                                QStringLiteral("Files"))
                       != QStringLiteral("LIVE")
                // The contested pid is live evidence for Browser, but it
                // addresses no window: FOCUS with nothing to raise.
                || fixtureState.resolveActivation(
                       QStringLiteral("Browser"), QStringLiteral("Canopy"))
                       != QStringLiteral("FOCUS")
                // The measured defect, end to end: a running Elisa makes
                // Music addressable, its window LIVE and the click a FOCUS.
                || fixtureState.liveWindowFor(musicTile) != 12
                || fixtureState.resolveActivationWithReference(
                       musicTile, QStringLiteral("Canopy"), 12,
                       serialFor(folded, 12), musicTile)
                       != QStringLiteral("FOCUS")) {
            qCritical() << "WINDOW_OBSERVER_FIXTURE_FAIL: focus not reachable";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: client list fold makes FOCUS reachable";

        // Shrinking list: 8 leaves and returns; its retired serial is never
        // reissued, so an old reference cannot revive a recycled X id.
        QVector<ObservedWindow> twoWindows{synthetic.at(0), synthetic.at(1)};
        const WindowObservation broad = foldObservedWindows(twoWindows, {}, 1);
        const WindowObservation shrunk = foldObservedWindows(
            QVector<ObservedWindow>{synthetic.at(0)},
            broad.serials, broad.nextSerial);
        const WindowObservation regrown = foldObservedWindows(
            QVector<ObservedWindow>{synthetic.at(1)},
            shrunk.serials, shrunk.nextSerial);
        if (serialFor(shrunk, 8) != 0
                || serialFor(regrown, 8) <= serialFor(broad, 8)) {
            qCritical() << "WINDOW_OBSERVER_FIXTURE_FAIL: serial reuse";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: shrink/regrow mints a new generation";

        // Negative control: an empty list must NOT reach FOCUS. If it did,
        // this test would pass for a reader that invents windows.
        const WindowObservation none = foldObservedWindows({}, {}, 1);
        QVariantMap emptySnapshot = snapshot;
        emptySnapshot.insert(QStringLiteral("sequence"), 2);
        emptySnapshot.insert(QStringLiteral("owners"), none.owners);
        emptySnapshot.insert(QStringLiteral("grants"), none.grants);
        emptySnapshot.insert(QStringLiteral("windowRefs"), none.windowRefs);
        if (!fixtureState.applySnapshot(emptySnapshot)
                || fixtureState.resolveActivation(
                       QStringLiteral("Files"), QStringLiteral("Canopy"))
                       != QStringLiteral("LAUNCH")) {
            qCritical() << "WINDOW_OBSERVER_FIXTURE_FAIL: negative control";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: empty client list cannot reach FOCUS";

        if (windowObserverRefusalReason()
                != QStringLiteral("activation unsupported on this platform")) {
            qCritical() << "WINDOW_OBSERVER_FIXTURE_FAIL: refusal sentence";
            return 1;
        }
        qInfo() << "WINDOW_OBSERVER_SELF_TEST_PASS"
                << "attribution=ok focus=reachable shrink=ok negative=ok";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool activationFixture = args.contains(
        QStringLiteral("--self-test-window-activation-fixture"));
    if (activationFixture) {
        // Trusted host snapshot: running + active + explicit grant.
        const QByteArray trusted = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 10, "launcherEnabled": true,
          "installed": ["Files"],
          "owners": [{"pid": 4242, "app_id": "Files"}],
          "grants": [["Canopy", "Files"]],
          "focus": {"app_id": "Files", "window_id": 7,
                    "serial": 1, "status": "GRANTED"}
        })JSON";
        auto *filesTile = findDockTile(window->contentItem(),
                                       QStringLiteral("Files"));
        auto *status = findVisualItem(
            window->contentItem(), QStringLiteral("canopyLauncherStatus"));
        if (!applyActivationJson(activationState, trusted)
                || !filesTile || !status
                || activationState.status() != QStringLiteral("READY")) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: trusted snapshot";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!tileProperty(filesTile, QStringLiteral("windowRunning")).toBool()
                || !tileProperty(filesTile, QStringLiteral("windowActive")).toBool()
                || tileProperty(filesTile, QStringLiteral("activationIntent")).toString()
                        != QStringLiteral("FOCUS")
                || !activationAdapter->property("indicatorsAvailable").toBool()) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: indicators";
            return 1;
        }
        const QQmlProperty trustedDescription(
            filesTile, QStringLiteral("Accessible.description"),
            QQmlEngine::contextForObject(filesTile));
        if (!trustedDescription.isValid()
                || !trustedDescription.read().toString().contains(
                       QStringLiteral("active window"))) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: accessibility disclosure";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: dock running and active indicators reflect trusted snapshot";
        // Fixture-only focus path: production ties the Files tile to the
        // preview relay when a files view exists; the disclosing bridge is
        // the mutually exclusive fallback. Give the fixture its own bridge.
        auto *fixtureFilesBridge = new FilesDockLaunchBridge(
            systemLauncher, activationState, windowRaiser, windowObserver,
            activeWindowObserver, &dockDisclosure, &app);
        QObject::connect(filesTile, SIGNAL(activated(QString)),
                         fixtureFilesBridge, SLOT(activate(QString)));
        if (!QMetaObject::invokeMethod(
                    filesTile, "activated", Qt::DirectConnection,
                    Q_ARG(QString, QStringLiteral("Files")))) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: activation";
            return 1;
        }
        QCoreApplication::processEvents();
        // The dock's own card is the one refusal surface, including an intent
        // the host cannot honour. The launcher footer is not read here: it is
        // not an error surface any more.
        if (!dockDisclosure.isOpen()
                || !dockDisclosure.message().contains(
                       QStringLiteral("focus is unavailable"))) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: focus disclosed";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: dock activation intent reaches host gate without false focus";

        // Closed state: no owners and no focus for the same app.
        const QByteArray closed = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 11, "launcherEnabled": true,
          "installed": ["Files"], "owners": [], "grants": []
        })JSON";
        if (!applyActivationJson(activationState, closed)) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: closed snapshot";
            return 1;
        }
        QCoreApplication::processEvents();
        if (tileProperty(filesTile, QStringLiteral("windowRunning")).toBool()
                || tileProperty(filesTile, QStringLiteral("windowActive")).toBool()
                || tileProperty(filesTile, QStringLiteral("activationIntent")).toString()
                        != QStringLiteral("LAUNCH")) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: closed state";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: closed snapshot clears running and active indicators";

        // Unknown backend must clear every indicator and remove trust.
        const QByteArray invalid = R"JSON({
          "schema": 1, "backend": "unknown", "negotiation": "SUPPORTED",
          "sequence": 12, "launcherEnabled": true,
          "installed": ["Files"],
          "owners": [{"pid": 4242, "app_id": "Files"}], "grants": []
        })JSON";
        QCoreApplication::processEvents();
        if (applyActivationJson(activationState, invalid)
                || activationState.status() != QStringLiteral("UNAVAILABLE")
                || tileProperty(filesTile, QStringLiteral("activationAvailable")).toBool()
                || tileProperty(filesTile, QStringLiteral("windowRunning")).toBool()
                || tileProperty(filesTile, QStringLiteral("activationIntent")).toString()
                        != QStringLiteral("REJECT")
                || activationAdapter->property("indicatorsAvailable").toBool()) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: fail closed";
            return 1;
        }
        const QQmlProperty clearedDescription(
            filesTile, QStringLiteral("Accessible.description"),
            QQmlEngine::contextForObject(filesTile));
        if (!clearedDescription.isValid()
                || !clearedDescription.read().toString().contains(
                       QStringLiteral("window activation state unavailable"))) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: cleared disclosure";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: untrusted snapshot clears all indicators";
        // Dock focus actuation seam. A recording raiser proves which window id
        // a click on a running app targets, that an uninstalled app and an
        // untrusted id never raise anything, and that a refused request keeps
        // the disclosure sentence on the dock card. No display and no window
        // are touched: the raiser records the id it was handed instead of
        // sending EWMH.
        class RecordingRaiser final : public ForeignWindowRaiser {
        public:
            using ForeignWindowRaiser::ForeignWindowRaiser;
            int calls = 0;
            int lastWindowId = 0;
            bool succeed = true;
            bool available = true;
            bool supported() const override { return available; }
            bool requestRaise(int windowId) override
            {
                ++calls;
                lastWindowId = windowId;
                return succeed;
            }
        };
        RecordingRaiser recording;
        auto *focusBridge = new IntentDockBridge(
            systemLauncher, activationState, &recording, nullptr, nullptr,
            &dockDisclosure, &app);

        // 1. Running app with a live, owned window: the click raises THAT id
        //    and opens no card, because the window coming forward is the reply.
        const QByteArray runningWithWindow = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 13, "launcherEnabled": true,
          "installed": ["Files"],
          "owners": [{"pid": 4242, "app_id": "Files"}],
          "grants": [["Canopy", "Files"]],
          "windowRefs": [{"window_id": 7, "serial": 1, "owner": "Files"}]
        })JSON";
        dockDisclosure.dismiss();
        if (!applyActivationJson(activationState, runningWithWindow)
                || activationState.liveWindowFor(QStringLiteral("Files")) != 7) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: live window ref not published";
            return 1;
        }
        QMetaObject::invokeMethod(focusBridge, "activate", Qt::DirectConnection,
                                  Q_ARG(QString, QStringLiteral("Files")));
        QCoreApplication::processEvents();
        if (recording.calls != 1 || recording.lastWindowId != 7) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: running app did not raise"
                        << recording.calls << recording.lastWindowId;
            return 1;
        }
        if (dockDisclosure.isOpen()) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: successful raise disclosed";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: running dock app raises its live window id";

        // 2. Running app, but no live window in the trusted snapshot: no send,
        //    and the intent disclosure is shown on the dock card.
        const QByteArray runningNoWindow = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 14, "launcherEnabled": true,
          "installed": ["Files"],
          "owners": [{"pid": 4242, "app_id": "Files"}],
          "grants": [["Canopy", "Files"]]
        })JSON";
        dockDisclosure.dismiss();
        if (!applyActivationJson(activationState, runningNoWindow)) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: no-window snapshot";
            return 1;
        }
        QMetaObject::invokeMethod(focusBridge, "activate", Qt::DirectConnection,
                                  Q_ARG(QString, QStringLiteral("Files")));
        QCoreApplication::processEvents();
        if (recording.calls != 1
                || !dockDisclosure.isOpen()
                || !dockDisclosure.message().contains(
                       QStringLiteral("is running; focus is unavailable"))) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: unaddressable window not disclosed";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: no live window keeps the focus disclosure";

        // 3. The raiser refused the request: report the failure, never silence.
        const QByteArray runningAgain = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 15, "launcherEnabled": true,
          "installed": ["Files"],
          "owners": [{"pid": 4242, "app_id": "Files"}],
          "grants": [["Canopy", "Files"]],
          "windowRefs": [{"window_id": 9, "serial": 2, "owner": "Files"}]
        })JSON";
        recording.succeed = false;
        dockDisclosure.dismiss();
        if (!applyActivationJson(activationState, runningAgain)) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: refused-raise snapshot";
            return 1;
        }
        QMetaObject::invokeMethod(focusBridge, "activate", Qt::DirectConnection,
                                  Q_ARG(QString, QStringLiteral("Files")));
        QCoreApplication::processEvents();
        if (recording.lastWindowId != 9
                || !dockDisclosure.isOpen()
                || !dockDisclosure.message().contains(
                       QStringLiteral("is running; focus is unavailable"))) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: raise failure not reported";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: refused raise reports the disclosure";
        recording.succeed = true;

        // 4. Uninstalled: REJECT, and the raiser is never reached.
        const QByteArray uninstalled = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 16, "launcherEnabled": true,
          "installed": [], "owners": [], "grants": []
        })JSON";
        const int callsBeforeUninstalled = recording.calls;
        dockDisclosure.dismiss();
        if (!applyActivationJson(activationState, uninstalled)) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: uninstalled snapshot";
            return 1;
        }
        QMetaObject::invokeMethod(focusBridge, "activate", Qt::DirectConnection,
                                  Q_ARG(QString, QStringLiteral("Files")));
        QCoreApplication::processEvents();
        if (recording.calls != callsBeforeUninstalled) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: uninstalled app raised";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: uninstalled app never raises";

        // 5. Untrusted id: REJECT, and the raiser is never reached.
        if (applyActivationJson(activationState, QByteArray("{not json"))) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: hostile snapshot accepted";
            return 1;
        }
        const int callsBeforeUntrusted = recording.calls;
        dockDisclosure.dismiss();
        QMetaObject::invokeMethod(focusBridge, "activate", Qt::DirectConnection,
                                  Q_ARG(QString, QStringLiteral("Files")));
        QCoreApplication::processEvents();
        if (recording.calls != callsBeforeUntrusted
                || !dockDisclosure.isOpen()
                || !dockDisclosure.message().contains(
                       QStringLiteral("window activation state unavailable"))) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: untrusted app raised";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: untrusted id never raises";

        // 6. A backend that cannot address another client's surface (Wayland):
        //    refused by name, and still no request sent.
        const QByteArray unsupportedBackend = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 17, "launcherEnabled": true,
          "installed": ["Files"],
          "owners": [{"pid": 4242, "app_id": "Files"}],
          "grants": [["Canopy", "Files"]],
          "windowRefs": [{"window_id": 11, "serial": 3, "owner": "Files"}]
        })JSON";
        recording.available = false;
        const int callsBeforeUnsupported = recording.calls;
        dockDisclosure.dismiss();
        if (!applyActivationJson(activationState, unsupportedBackend)) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: unsupported-backend snapshot";
            return 1;
        }
        QMetaObject::invokeMethod(focusBridge, "activate", Qt::DirectConnection,
                                  Q_ARG(QString, QStringLiteral("Files")));
        QCoreApplication::processEvents();
        if (recording.calls != callsBeforeUnsupported
                || !dockDisclosure.isOpen()
                || !dockDisclosure.message().contains(
                       QStringLiteral("is running; focus is unavailable"))) {
            qCritical() << "DOCK_FOCUS_FIXTURE_FAIL: unsupported backend raised";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: unsupported backend refuses by name";
        recording.available = true;

        qInfo() << "WINDOW_ACTIVATION_HOST_SELF_TEST_PASS"
                << "running=ok active=ok closed=ok fail_closed=ok"
                << "focus=raised no_window=disclosed refused=disclosed"
                << "uninstalled=no_raise untrusted=no_raise";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-quick-controls"))) {
        // The QML button follows canOpenSettings(): #1110 publishes the
        // allowlisted argv-entry resolver unconditionally beside the dock-label
        // launcher, so with system apps enabled the row is enabled by design.
        // A refused target still discloses its own refusal, so no refusal path
        // is dropped by using the flag the host was actually given.
        const bool settingsExpected = enableSystemApps;
        // Built on first open: the fixture builds it here, before it reads any
        // property, and names a null instead of dereferencing it.
        QQuickItem *quickControlsOverlay = quickControlsPanel.get();
        if (!quickControlsShortcut || !quickControlsOverlay) {
            qCritical() << "QUICK_CONTROLS_FIXTURE_FAIL: overlay or opener missing";
            return 1;
        }
        // Trigger the real host shortcut connection, not the QML function
        // directly, so the compiled-shell opener is part of the evidence.
        if (!QMetaObject::invokeMethod(quickControlsShortcut, "activated",
                                       Qt::DirectConnection)) {
            qCritical() << "QUICK_CONTROLS_FIXTURE_FAIL: opener not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!quickControlsOverlay->property("opened").toBool()
            || !quickControlsOverlay->isVisible()) {
            qCritical() << "QUICK_CONTROLS_FIXTURE_FAIL: opener did not open overlay";
            return 1;
        }
        if (!QMetaObject::invokeMethod(quickControlsOverlay, "closeControls",
                                       Qt::DirectConnection)) {
            qCritical() << "QUICK_CONTROLS_FIXTURE_FAIL: overlay close failed";
            return 1;
        }
        QCoreApplication::processEvents();
        QString reason;
        if (!verifyQuickControlsScene(window->contentItem(), settingsExpected,
                                      &reason)) {
            qCritical().noquote() << "QUICK_CONTROLS_FIXTURE_FAIL:" << reason;
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: quick controls registered in compiled shell";
        qInfo() << "QUICK_CONTROLS_FIXTURE_PASS: opener wired, four domains fail closed,"
                   " approved visuals unchanged";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-quick-controls-host"))) {
        // Prove the *compiled* path: a trusted in-process host event updates
        // the injected controller and the live QML scene renders bounded real
        // values, while privileged controls stay denied and hostile input is
        // rejected atomically. No bus, socket, process or host change is used.
        //
        // The panel is built on first open, so this fixture presses the real
        // shortcut before it reads any pointer: that press is what proves the
        // registered keyboard path builds the panel. Reading the pointer first
        // would test a null and pass for the wrong reason.
        if (!quickControlsShortcut) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: opener missing";
            return 1;
        }
        if (quickControlsPanel.built()) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: panel built before its first open";
            return 1;
        }
        if (!QMetaObject::invokeMethod(quickControlsShortcut, "activated",
                                       Qt::DirectConnection)) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: opener not invokable";
            return 1;
        }
        QQuickItem *quickControlsOverlay = quickControlsPanel.get();
        if (!quickControlsOverlay) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: overlay missing after first open";
            return 1;
        }
        QCoreApplication::processEvents();
        QObject *wired = quickControlsOverlay->property("hostState").value<QObject *>();
        if (wired != &hostStateController) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: controller not wired";
            return 1;
        }
        // The read-only probe is the second injected adapter; it is wired even
        // when the platform has no /proc or /sys to report.
        QObject *probeWired =
            quickControlsOverlay->property("hostStatus").value<QObject *>();
        if (probeWired != &hostStatusBackend) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: status probe not wired";
            return 1;
        }
        QVariantMap facts;
        facts.insert(QStringLiteral("network_connected"), true);
        facts.insert(QStringLiteral("audio_muted"), false);
        facts.insert(QStringLiteral("battery_charging"), false);
        facts.insert(QStringLiteral("volume_percent"), 42);
        facts.insert(QStringLiteral("brightness_percent"), 68);
        facts.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        if (!hostStateController.applyHostEvent(
                QStringLiteral("capabilities.report"), facts)) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: bounded event rejected";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!quickControlsOverlay->property("opened").toBool()) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: overlay did not open";
            return 1;
        }
        QString reason;
        QStringList renderedRows;
        applySelfTestRowFault(quickControlsOverlay,
                              QStringLiteral("canopyQuickStatus"),
                              QStringLiteral("Unavailable"));
        if (!verifyQuickControlsHostRows(quickControlsOverlay, hostStatusBackend,
                                         &reason, &renderedRows)) {
            qCritical().noquote() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL:" << reason;
            return 1;
        }
        qInfo().noquote() << "QUICK_CONTROLS_HOST_ROW:"
                          << renderedRows.join(QStringLiteral(" "));
        // Host-dependent, named rather than hidden: the session row has no
        // delivered observation, so it reports the probe's answer. A host
        // without XDG_SESSION_TYPE/XDG_CURRENT_DESKTOP has no session fact to
        // report and says exactly that; a host with one reports it.
        const QVariantMap sessionView =
            hostStatusBackend.view(QStringLiteral("session"));
        qInfo().noquote()
            << "QUICK_CONTROLS_HOST_SESSION:"
            << (sessionView.value(QStringLiteral("observed")).toBool()
                    ? QStringLiteral("observed as %1 — this host exports a"
                                     " session environment")
                          .arg(sessionView.value(
                                   QStringLiteral("status_label")).toString())
                    : QStringLiteral("unobserved — this host exports no"
                                     " XDG_SESSION_TYPE/XDG_CURRENT_DESKTOP, so"
                                     " \"no session status was observed\" is the"
                                     " honest sentence"));
        // Atomic rejection: malformed value or unlisted topic must leave the
        // rendered observations byte-for-byte unchanged.
        QVariantMap hostile;
        hostile.insert(QStringLiteral("volume_percent"), 999);
        hostile.insert(QStringLiteral("network_connected"), QStringLiteral("true"));
        if (hostStateController.applyHostEvent(
                QStringLiteral("capabilities.report"), hostile)
                || hostStateController.applyHostEvent(
                    QStringLiteral("wifi.scan.changed"), facts)) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: hostile event accepted";
            return 1;
        }
        QCoreApplication::processEvents();
        QStringList afterHostile;
        if (!verifyQuickControlsHostRows(quickControlsOverlay, hostStatusBackend,
                                         &reason, &afterHostile)) {
            qCritical().noquote()
                << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: hostile event mutated the"
                   " view:" << reason;
            return 1;
        }
        if (afterHostile != renderedRows) {
            qCritical().noquote()
                << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: hostile event mutated the"
                   " rows:" << afterHostile.join(QStringLiteral(" "));
            return 1;
        }
        // Negative control, run by the fixture itself: the check above must
        // reject a row whose sentence is not the fact. The string written here
        // is the exact one the old fixture demanded -- a control's disclosure
        // standing in for the host's status -- so a verifier that accepted it
        // would let that defect through while reporting a pass. Writing the
        // text detaches the label's binding, which is why the healthy state is
        // verified before this runs; the overlay closes immediately after.
        QVector<QQuickItem *> probeRows;
        collectVisualItems(quickControlsOverlay,
                           QStringLiteral("canopyQuickStatus"), &probeRows);
        if (probeRows.size() != 4) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: negative control"
                           " could not find the rows";
            return 1;
        }
        const QString honestSession = probeRows.at(3)->property("text").toString();
        probeRows.at(3)->setProperty(
            "text",
            QStringLiteral("Unavailable — privileged host changes are not performed"));
        QString controlReason;
        const bool controlRejected = !verifyQuickControlsHostRows(
            quickControlsOverlay, hostStatusBackend, &controlReason);
        probeRows.at(3)->setProperty("text", honestSession);
        if (!controlRejected) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: a dishonest row"
                           " passed the check";
            return 1;
        }
        qInfo().noquote() << "QUICK_CONTROLS_HOST_NEGATIVE_CONTROL: rejected a"
                             " dishonest session row —" << controlReason;
        if (!QMetaObject::invokeMethod(quickControlsOverlay, "closeControls",
                                       Qt::DirectConnection)) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: overlay close failed";
            return 1;
        }
        QCoreApplication::processEvents();
        qInfo() << "SELF_TEST_PASS: quick-controls host state rendered in compiled shell";
        qInfo() << "QUICK_CONTROLS_HOST_SELF_TEST_PASS: wired=ok details=ok "
                   "privileged=denied hostile=rejected visuals=unchanged";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-launcher-lifecycle"))) {
        // Offscreen launcher lifecycle contract: the shipped Ctrl+Space
        // shortcut, typed search, filtered selection, Return into the
        // Files preview, the dock tile toggle and Escape dismissal.
        return runLauncherLifecycleSelfTest(window);
    }
    if (args.contains(QStringLiteral("--self-test-overlays"))) {
        // Offscreen interaction contract: overlay exclusivity, Escape
        // precedence and focus restoration on the compiled QML scene. The
        // helper prints one PASS/FAIL line per assertion and exits non-zero
        // on the first violation.
        return runOverlayContractSelfTest(
            window,
            [&quickControlsPanel]() { return quickControlsPanel.get(); },
            [&settingsPanel]() { return settingsPanel.get(); });
    }
    if (args.contains(QStringLiteral("--self-test-host-event-bridge"))) {
        // Prove the *compiled* dispatch seam: each reviewed token reaches its
        // merged bridge, unlisted or malformed input is fail closed, outcomes
        // are fixed tokens and the history/caps stay bounded. No QML, geometry,
        // timer-driven observation, process or host change is involved.
        if (hostEventBridge.allowedTopics().size() != 4
                || hostEventBridge.dispatchCount() != 0) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: bad initial state";
            return 1;
        }
        int refreshes = 0;
        QObject::connect(&hostEventBridge,
                         &ClassicHostEventBridge::catalogRefreshRequested,
                         &app, [&refreshes]() { ++refreshes; });

        QVariantMap facts;
        facts.insert(QStringLiteral("network_connected"), true);
        facts.insert(QStringLiteral("audio_muted"), false);
        facts.insert(QStringLiteral("battery_charging"), true);
        facts.insert(QStringLiteral("volume_percent"), 33);
        facts.insert(QStringLiteral("brightness_percent"), 61);
        facts.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        if (!hostEventBridge.dispatch(QStringLiteral("capabilities.report"), facts)) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: quick-controls token lost";
            return 1;
        }
        QVariantMap session;
        session.insert(QStringLiteral("settings_bridge"), true);
        if (!hostEventBridge.dispatch(QStringLiteral("session.state.changed"), session)) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: session token lost";
            return 1;
        }
        // A partial window snapshot is rejected before delegation, so the
        // window bridge never clears live activation state on a malformed token.
        QVariantMap partialWindow;
        partialWindow.insert(QStringLiteral("focus_app"), QStringLiteral("Files"));
        if (hostEventBridge.dispatch(QStringLiteral("window.state.changed"),
                                     partialWindow)) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: partial snapshot accepted";
            return 1;
        }
        QVariantMap tokenOnly;
        tokenOnly.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        if (!hostEventBridge.dispatch(QStringLiteral("app.catalog.changed"), tokenOnly)
                || refreshes != 1) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: catalog token lost";
            return 1;
        }
        QVariantMap hostile;
        hostile.insert(QStringLiteral("volume_percent"), 999);
        if (hostEventBridge.dispatch(QStringLiteral("wifi.scan.changed"), facts)
                || hostEventBridge.dispatch(QStringLiteral("capabilities.report"), hostile)) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: hostile event accepted";
            return 1;
        }
        if (hostEventBridge.dispatchCount() != 6
                || hostEventBridge.acceptedCount() != 3
                || hostEventBridge.rejectedCount() != 3
                || hostEventBridge.outcomeHistory().size() != 6
                || hostEventBridge.lastOutcome() != QStringLiteral("rejected")
                || hostEventBridge.frozen()) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: bounded counters wrong";
            return 1;
        }
        qInfo() << "HOST_EVENT_BRIDGE_SELF_TEST_PASS: topics=4 routed=4 "
                   "fail_closed=ok bounded=6/64 history=6/16 visuals=unchanged";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-notification-center"))) {
        auto *center = findVisualItem(
            window->contentItem(), QStringLiteral("canopyNotificationCenterOverlay"));
        auto *opener = window->findChild<QObject *>(
            QStringLiteral("canopyNotificationCenterShortcut"));
        if (!center) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: centre missing from visual scene";
            return 1;
        }
        if (!opener) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: opener shortcut missing";
            return 1;
        }
        // Trigger the real QML shortcut connection rather than calling the
        // QML function directly, so compiled-shell wiring is under test.
        if (!QMetaObject::invokeMethod(opener, "activated", Qt::DirectConnection)) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: opener not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!center->property("opened").toBool() || !center->isVisible()) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: opener did not open centre";
            return 1;
        }
        // The verifier expects the resting (closed) state, as in the quick
        // controls fixture: close through the real QML path first.
        if (!QMetaObject::invokeMethod(center, "closeCenter", Qt::DirectConnection)) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: close not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        QString reason;
        if (!verifyNotificationCenterScene(window->contentItem(), &reason)) {
            qCritical().noquote() << "NOTIFICATION_CENTER_FIXTURE_FAIL:" << reason;
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: notification centre registered in compiled shell";
        qInfo() << "NOTIFICATION_CENTER_FIXTURE_PASS: opener wired, zero host rows,"
                   " disclosure visible, refresh disabled, close works";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    // Cold Escape at home for the Files window.
    //
    // The close key used to hang on the file list, which is visible only after
    // a folder is entered: at home Escape did nothing and Ctrl+W was the only
    // close. This fixture starts where the shell starts -- Files visible at
    // home -- asserts the root owns the focus claim, and delivers a real
    // QKeyEvent to the window, so the whole path (window -> focus item ->
    // Keys handler) is exercised instead of a meta-invoked slot.
    if (args.contains(QStringLiteral("--self-test-files-escape-at-home"))) {
        auto *filesWindow = findVisualItem(
            window->contentItem(), QStringLiteral("canopyPreviewWindow"));
        if (!filesWindow) {
            qCritical() << "FILES_ESCAPE_FIXTURE_FAIL: Files window missing";
            return 1;
        }
        if (!filesWindow->isVisible()) {
            qCritical() << "FILES_ESCAPE_FIXTURE_FAIL: Files window is not visible";
            return 1;
        }
        const QString currentPath = filesWindow->property("currentPath").toString();
        const QString homePath = filesWindow->property("homePath").toString();
        if (homePath.isEmpty() || currentPath != homePath) {
            qCritical() << "FILES_ESCAPE_FIXTURE_FAIL: window is not at home"
                        << currentPath << homePath;
            return 1;
        }
        if (!filesWindow->property("focus").toBool()) {
            qCritical() << "FILES_ESCAPE_FIXTURE_FAIL: root does not claim focus";
            return 1;
        }
        QCoreApplication::processEvents();
        // The offscreen platform may never activate the window, and then no
        // item holds active focus. Focus the root exactly as Tab would, so the
        // keys below still travel through the window's own delivery path.
        if (window->activeFocusItem() != filesWindow)
            filesWindow->forceActiveFocus();
        QCoreApplication::processEvents();
        // Backspace at home has nothing to go up to: it must neither navigate
        // nor close. This is the half of the old handler that has to stay
        // path-dependent, and it is the reason the guard is on the root.
        QKeyEvent backspace(QEvent::KeyPress, Qt::Key_Backspace, Qt::NoModifier);
        QCoreApplication::sendEvent(window, &backspace);
        QCoreApplication::processEvents();
        if (!filesWindow->isVisible()
            || filesWindow->property("currentPath").toString() != homePath) {
            qCritical() << "FILES_ESCAPE_FIXTURE_FAIL: Backspace at home changed state";
            return 1;
        }
        QKeyEvent press(QEvent::KeyPress, Qt::Key_Escape, Qt::NoModifier);
        QCoreApplication::sendEvent(window, &press);
        QKeyEvent release(QEvent::KeyRelease, Qt::Key_Escape, Qt::NoModifier);
        QCoreApplication::sendEvent(window, &release);
        QCoreApplication::processEvents();
        if (filesWindow->isVisible()) {
            qCritical().noquote()
                << "FILES_ESCAPE_FIXTURE_FAIL: Escape did not close Files at home";
            return 1;
        }
        qInfo() << "FILES_ESCAPE_AT_HOME_PASS: root Escape closed Files at home";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-settings"))) {
        if (!settingsOpener || !settingsShortcut) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel or opener missing";
            return 1;
        }
        // The panel is built on first open, so the old "panel must start
        // hidden" check becomes the stronger one: nothing has built it yet, so
        // it cannot have been opened, and the dock tile below is the first
        // entry point that can build it. That ordering is also the only way to
        // prove the dock route builds the panel instead of falling back to the
        // application launch.
        if (settingsPanel.built()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel built before its first open";
            return 1;
        }
        // Dock intent first: the tile must open the same panel directly, and it
        // must never use the application launcher as an error surface.
        auto *settingsTile = findDockTile(window->contentItem(),
                                          QStringLiteral("Settings"));
        auto *launcherOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        if (!settingsTile || !launcherOverlay) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: Settings tile or launcher missing";
            return 1;
        }
        if (!QMetaObject::invokeMethod(settingsTile, "activated",
                                       Qt::DirectConnection,
                                       Q_ARG(QString, QStringLiteral("Settings")))) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: dock activation not invokable";
            return 1;
        }
        // The panel exists only because that click built it: a null here is a
        // named failure, never a skipped check.
        QQuickItem *settingsOverlay = settingsPanel.get();
        if (!settingsOverlay) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel missing after first open";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!settingsOverlay->property("opened").toBool()
            || !settingsOverlay->isVisible()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: dock Settings intent did not open panel";
            return 1;
        }
        if (launcherOverlay->property("opened").toBool()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: dock Settings used the launcher";
            return 1;
        }
        qInfo() << "SETTINGS_DOCK_FIXTURE_PASS: dock Settings intent opens the panel";
        if (settingsOverlay->property("rowCount").toInt() != 8) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: expected eight setting rows";
            return 1;
        }
        // Close it again so every path below proves its own open from closed.
        if (!QMetaObject::invokeMethod(settingsOverlay, "closePanel",
                                       Qt::DirectConnection)) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel cannot close";
            return 1;
        }
        QCoreApplication::processEvents();
        // The row count is the panel's own declaration (keys.length); the
        // verifier run once the panel is open compares it with the rows
        // actually instantiated, so the fixture never restates a number the
        // panel owns.
        // The dead-shortcut defect: the QAction existed but nothing dispatched
        // it. Prove the window-scoped dispatcher is registered on this window,
        // and that activating it (the real Ctrl+Alt+S path) opens the panel.
        if (!settingsShortcut
                || settingsShortcut->parent() != window
                || settingsShortcut->context() != Qt::WindowShortcut
                || settingsOpener->shortcutContext() != Qt::WindowShortcut
                || settingsOpener->shortcut() != QKeySequence(QStringLiteral("Ctrl+Alt+S"))) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: Ctrl+Alt+S not registered on the window";
            return 1;
        }
        if (!QMetaObject::invokeMethod(settingsShortcut, "activated",
                                       Qt::DirectConnection)) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: shortcut dispatcher not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!settingsOverlay->property("opened").toBool()
            || !settingsOverlay->isVisible()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: shortcut did not open panel";
            return 1;
        }
        qInfo() << "SETTINGS_SHORTCUT_FIXTURE_PASS: window-scoped Ctrl+Alt+S opens the panel";
        // Close it again so the direct-trigger check below proves the action
        // path independently of the shortcut.
        if (!QMetaObject::invokeMethod(settingsOverlay, "closePanel",
                                       Qt::DirectConnection)) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel cannot close";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!QMetaObject::invokeMethod(settingsOpener, "triggered",
                                       Qt::DirectConnection)) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: opener not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!settingsOverlay->property("opened").toBool()
            || !settingsOverlay->isVisible()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: opener did not open panel";
            return 1;
        }
        QString reason;
        QStringList renderedRows;
        applySelfTestRowFault(settingsOverlay,
                              QStringLiteral("canopySettingsDisclosure"),
                              QStringLiteral("Fine."));
        if (!verifySettingsRows(settingsOverlay, &reason, &renderedRows)) {
            qCritical().noquote() << "SETTINGS_FIXTURE_FAIL:" << reason;
            return 1;
        }
        for (const QString &line : renderedRows)
            qInfo().noquote() << "SETTINGS_ROW:" << line;
        // Negative control: the Appearance row's old shape was a row with no
        // placeholder badge and three choices it could never set -- a control
        // that said nothing. Reproduce the silent half on the first row that
        // has a badge and no choices; the check must reject it, or the check
        // is only echoing the panel back at itself.
        QVector<QQuickItem *> shapedRows;
        collectVisualItems(settingsOverlay, QStringLiteral("canopySettingsRow"),
                           &shapedRows);
        QQuickItem *silentBadge = nullptr;
        QString silentTitle;
        for (QQuickItem *row : shapedRows) {
            QVector<QQuickItem *> choices;
            collectVisualItems(row, QStringLiteral("canopySettingsOptionButton"),
                               &choices);
            auto *badge = findVisualItem(
                row, QStringLiteral("canopySettingsUnavailableButton"));
            if (!choices.isEmpty() || !badge || !badge->isVisible())
                continue;
            auto *title = findVisualItem(row, QStringLiteral("canopySettingsTitle"));
            silentBadge = badge;
            silentTitle = title ? title->property("text").toString() : QString();
            break;
        }
        if (!silentBadge) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: negative control found no"
                           " disclosed placeholder row";
            return 1;
        }
        silentBadge->setProperty("visible", false);
        QString controlReason;
        const bool controlRejected =
            !verifySettingsRows(settingsOverlay, &controlReason);
        silentBadge->setProperty("visible", true);
        if (!controlRejected) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: a row with no badge and no"
                           " choice passed the check";
            return 1;
        }
        qInfo().noquote()
            << "SETTINGS_NEGATIVE_CONTROL: rejected a silent row ("
               + silentTitle
               + QStringLiteral(") —")
            << controlReason;
        // The system button's gate is the host's, not this fixture's: the panel
        // enables it only when `canopySystemLaunchEnabled` is true and an entry
        // for it exists. #1110 publishes that entry -- the allowlisted argv
        // `canopySettingsTargetLauncher` -- unconditionally, so on a run with
        // --enable-system-apps the button is enabled by design and a refusal
        // comes from the entry itself (a `refused` target opens nothing and says
        // so). The check is therefore against the flag this run was given, not
        // the pre-#1063 "always closed" shape: that only held while this host
        // had no Settings entry at all, which is no longer what the tree
        // publishes. An enabled button without an entry behind it is still a
        // failure, and so is a closed one on a run that enabled system apps.
        auto *systemButton = findVisualItem(window->contentItem(),
            QStringLiteral("canopySettingsOpenSystem"));
        if (!systemButton) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: system bridge button missing";
            return 1;
        }
        if (systemButton->property("enabled").toBool() != enableSystemApps) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: system bridge does not follow"
                           " the host's system-app decision";
            return 1;
        }
        // Persist only the contract-backed value; refusal must not write.
        const QString original = settingsPreferences.reducedMotion();
        const QString probe = original == QStringLiteral("reduce")
                ? QStringLiteral("full") : QStringLiteral("reduce");
        if (!settingsPreferences.setPreference(QStringLiteral("reduced_motion"), probe)
            || settingsPreferences.reducedMotion() != probe
            || settingsPreferences.setPreference(
                QStringLiteral("power"), QStringLiteral("suspend"))
            || settingsPreferences.setPreference(
                QStringLiteral("reduced_motion"), QStringLiteral("danger"))
            || settingsPreferences.reducedMotion() != probe) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: persistence allowlist broken";
            return 1;
        }
        settingsPreferences.setPreference(QStringLiteral("reduced_motion"), original);
        if (!QMetaObject::invokeMethod(settingsOverlay, "closePanel",
                                       Qt::DirectConnection)
            || settingsOverlay->isVisible()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel close failed";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: Classic settings panel fail closed in compiled shell";
        // The census in the pass line is counted from the scene that was just
        // verified, so it cannot disagree with the rows above it.
        int choiceRows = 0;
        for (QQuickItem *row : shapedRows) {
            QVector<QQuickItem *> choices;
            collectVisualItems(row, QStringLiteral("canopySettingsOptionButton"),
                               &choices);
            if (!choices.isEmpty())
                ++choiceRows;
        }
        qInfo().noquote() << QStringLiteral(
            "SETTINGS_FIXTURE_PASS: %1 rows, %2 with settable choices, %3"
            " disclosed placeholders, approved visuals unchanged")
            .arg(shapedRows.size()).arg(choiceRows)
            .arg(shapedRows.size() - choiceRows);
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (launcherFixture) {
        // Drive the actual QML overlay's choose("Files") path. CI supplies a
        // disposable GIO desktop entry and checks its marker, not a real app.
        if (!enableSystemApps) {
            qCritical() << "LAUNCHER_LAUNCH_FIXTURE_FAIL: native apps not enabled";
            return 1;
        }
        auto *overlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        if (!overlay || !QMetaObject::invokeMethod(
                overlay, "choose", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Files")))
            || overlay->property("opened").toBool()) {
            qCritical() << "LAUNCHER_LAUNCH_FIXTURE_FAIL: QML launcher activation failed";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: QML launcher choose() activated native GIO app";
        qInfo() << "LAUNCHER_LAUNCH_FIXTURE_PASS: QML launcher activation verified";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool filesDockStatusFixture = args.contains(
        QStringLiteral("--self-test-files-dock-status"));
    const bool filesDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-files-dock-fixture"));
    if (filesDockStatusFixture || filesDockLaunchFixture) {
        if (!enableSystemApps) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: native launch not enabled";
            return 1;
        }
        const bool canLaunchFiles =
            systemLauncher.canLaunch(QStringLiteral("Files"));
        if (filesDockStatusFixture && canLaunchFiles) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: status case needs no file manager";
            return 1;
        }
        if (filesDockLaunchFixture && !canLaunchFiles) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: GIO file manager unavailable";
            return 1;
        }
        auto *filesTile = findDockTile(
            window->contentItem(), QStringLiteral("Files"));
        auto *filesOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        auto *filesStatus = findVisualItem(
            window->contentItem(), QStringLiteral("canopyLauncherStatus"));
        if (!filesTile || !filesOverlay || !filesStatus) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: frozen dock or status footer missing";
            return 1;
        }
        const QString initialStatus = filesStatus->property("text").toString();
        const bool previewWasVisible = filesView && filesView->isVisible();
        // A hostile lookalike label must change neither launcher nor status.
        if (!QMetaObject::invokeMethod(
                filesTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Browser;echo bad")))) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: signal not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (filesOverlay->property("opened").toBool()
            || filesStatus->property("text").toString() != initialStatus) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: unknown action accepted";
            return 1;
        }
        if (!QMetaObject::invokeMethod(
                filesTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Files")))) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: dock activation failed";
            return 1;
        }
        QCoreApplication::processEvents();
        if (filesDockStatusFixture) {
            const bool launcherOpened = filesOverlay->property("opened").toBool();
            if (launcherOpened || !dockDisclosure.isOpen()
                    || !dockDisclosure.message().contains(
                           QStringLiteral("Files"))) {
                qCritical() << "FILES_DOCK_FIXTURE_FAIL: refusal not visible to user";
                return 1;
            }
            qInfo() << "FILES_DOCK_STATUS_FIXTURE_PASS: refusal named on the dock status card";
        } else {
            // Files leads to the in-window preview: the frozen delegate owns
            // the toggle and the host only logs it. Nothing is launched, so
            // the old GIO marker assertion was measuring the wrong outcome.
            if (filesOverlay->property("opened").toBool()
                || filesStatus->property("text").toString() != initialStatus) {
                qCritical() << "FILES_DOCK_FIXTURE_FAIL: native launch reported a refusal";
                return 1;
            }
            // The Files window is the desktop's own window, so it may already
            // be open. The click must flip it, and when the flip closed it the
            // next click must open it again: the dock tile owns the toggle.
            const bool previewBefore = previewWasVisible;
            if (filesView->isVisible() == previewBefore) {
                qCritical() << "FILES_DOCK_FIXTURE_FAIL: preview did not toggle";
                return 1;
            }
            if (!filesView->isVisible()
                && !QMetaObject::invokeMethod(
                       filesTile, "activated", Qt::DirectConnection,
                       Q_ARG(QString, QStringLiteral("Files")))) {
                qCritical() << "FILES_DOCK_FIXTURE_FAIL: dock activation failed";
                return 1;
            }
            QCoreApplication::processEvents();
            if (!filesView->isVisible()) {
                qCritical() << "FILES_DOCK_FIXTURE_FAIL: preview did not open";
                return 1;
            }
            qInfo() << "SELF_TEST_PASS: Files dock leads to the in-window preview";
            qInfo() << "FILES_DOCK_PREVIEW_FIXTURE_PASS: preview opened, no process spawned";
        }
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool browserDockStatusFixture = args.contains(
        QStringLiteral("--self-test-browser-dock-status"));
    const bool browserDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-browser-dock-fixture"));
    if (browserDockStatusFixture || browserDockLaunchFixture) {
        if (!enableSystemApps) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: native launch not enabled";
            return 1;
        }
        const bool canLaunchBrowser =
            systemLauncher.canLaunch(QStringLiteral("Browser"));
        if (browserDockStatusFixture && canLaunchBrowser) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: status case needs no browser";
            return 1;
        }
        if (browserDockLaunchFixture && !canLaunchBrowser) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: GIO browser unavailable";
            return 1;
        }
        auto *browserTile = findDockTile(
            window->contentItem(), QStringLiteral("Browser"));
        auto *browserOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        auto *browserStatus = findVisualItem(
            window->contentItem(), QStringLiteral("canopyLauncherStatus"));
        // The dock does not draw a tile it cannot lead anywhere. In the status
        // case the refusal is still on screen - as the dock's own capsule,
        // carrying the launcher's sentence - and that shape is accepted here.
        // A missing tile with no such statement is still a failure.
        if (!browserTile) {
            if (!browserDockStatusFixture
                    || !withheldStatusStated(window, &dockPopulation,
                                             QStringLiteral("Browser"))) {
                qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: frozen dock missing and the withheld tile is not stated";
                return 1;
            }
            if (dockPopulation.withheldSentence(QStringLiteral("Browser"))
                    != QStringLiteral(
                        "Browser is not installed on this system")) {
                qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: withheld sentence does not name the missing program";
                return 1;
            }
            qInfo() << "BROWSER_DOCK_WITHHELD_FIXTURE_PASS: Browser withheld, sentence stated by the shell";
            qInfo() << "BROWSER_DOCK_STATUS_FIXTURE_PASS: refusal named on the dock capsule";
            QTimer::singleShot(0, &app, &QCoreApplication::quit);
            return 0;
        }
        if (!browserOverlay || !browserStatus) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: frozen dock or status footer missing";
            return 1;
        }
        const QString initialStatus = browserStatus->property("text").toString();
        // A hostile lookalike label must change neither launcher nor status.
        if (!QMetaObject::invokeMethod(
                browserTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Browser;echo bad")))) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: signal not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (browserOverlay->property("opened").toBool()
            || browserStatus->property("text").toString() != initialStatus) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: unknown action accepted";
            return 1;
        }
        if (!QMetaObject::invokeMethod(
                browserTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Browser")))) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: dock activation failed";
            return 1;
        }
        QCoreApplication::processEvents();
        if (browserDockStatusFixture) {
            const bool launcherOpened = browserOverlay->property("opened").toBool();
            if (launcherOpened || !dockDisclosure.isOpen()
                    || !dockDisclosure.message().contains(
                           QStringLiteral("Browser"))) {
                qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: refusal not visible to user";
                return 1;
            }
            // This fixture only runs where no browser program exists, so the
            // card must state that fact. "could not be launched" or an intent
            // rejection would read as a policy opinion about a missing app.
            if (dockDisclosure.message() != QStringLiteral(
                    "Browser is not installed on this system")) {
                qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: refusal does not name the missing program";
                return 1;
            }
            qInfo() << "BROWSER_DOCK_STATUS_FIXTURE_PASS: refusal named on the dock status card";
        } else {
            if (browserOverlay->property("opened").toBool()
                || browserStatus->property("text").toString() != initialStatus) {
                qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: native launch reported a refusal";
                return 1;
            }
            qInfo() << "SELF_TEST_PASS: Browser dock activated native GIO launch";
            qInfo() << "BROWSER_DOCK_LAUNCH_FIXTURE_PASS: dock signal reached GIO service";
        }
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool mailDockStatusFixture = args.contains(
        QStringLiteral("--self-test-mail-dock-status"));
    const bool mailDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-mail-dock-fixture"));
    if (mailDockStatusFixture || mailDockLaunchFixture) {
        if (!enableSystemApps) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: native launch not enabled";
            return 1;
        }
        // Mail is a tile only in the approved eight-icon dock. Requesting it
        // explicitly keeps the frozen visual source untouched.
        if (!approvedMode) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: approved dock required";
            return 1;
        }
        const bool canLaunchMail = systemLauncher.canLaunch(QStringLiteral("Mail"));
        if (mailDockStatusFixture && canLaunchMail) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: status case needs no mail app";
            return 1;
        }
        if (mailDockLaunchFixture && !canLaunchMail) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: GIO mail app unavailable";
            return 1;
        }
        auto *mailTile = findDockTile(
            window->contentItem(), QStringLiteral("Mail"));
        auto *mailOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        auto *mailStatus = findVisualItem(
            window->contentItem(), QStringLiteral("canopyLauncherStatus"));
        if (!mailTile) {
            if (!mailDockStatusFixture
                    || !withheldStatusStated(window, &dockPopulation,
                                             QStringLiteral("Mail"))) {
                qCritical() << "MAIL_DOCK_FIXTURE_FAIL: frozen dock missing and the withheld tile is not stated";
                return 1;
            }
            qInfo() << "MAIL_DOCK_WITHHELD_FIXTURE_PASS: Mail withheld, sentence stated by the shell";
            qInfo() << "MAIL_DOCK_STATUS_FIXTURE_PASS: refusal named on the dock capsule";
            QTimer::singleShot(0, &app, &QCoreApplication::quit);
            return 0;
        }
        if (!mailOverlay || !mailStatus) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: frozen dock or status footer missing";
            return 1;
        }
        const QString initialStatus = mailStatus->property("text").toString();
        // A hostile lookalike label must change neither launcher nor status.
        if (!QMetaObject::invokeMethod(
                mailTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Mail;echo bad")))) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: signal not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (mailOverlay->property("opened").toBool()
            || mailStatus->property("text").toString() != initialStatus) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: unknown action accepted";
            return 1;
        }
        if (!QMetaObject::invokeMethod(
                mailTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Mail")))) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: dock activation failed";
            return 1;
        }
        QCoreApplication::processEvents();
        if (mailDockStatusFixture) {
            const bool launcherOpened = mailOverlay->property("opened").toBool();
            if (launcherOpened || !dockDisclosure.isOpen()
                    || !dockDisclosure.message().contains(
                           QStringLiteral("Mail"))) {
                qCritical() << "MAIL_DOCK_FIXTURE_FAIL: refusal not visible to user";
                return 1;
            }
            qInfo() << "MAIL_DOCK_STATUS_FIXTURE_PASS: refusal named on the dock status card";
        } else {
            if (mailOverlay->property("opened").toBool()
                || mailStatus->property("text").toString() != initialStatus) {
                qCritical() << "MAIL_DOCK_FIXTURE_FAIL: native launch reported a refusal";
                return 1;
            }
            qInfo() << "SELF_TEST_PASS: Mail dock activated native GIO launch";
            qInfo() << "MAIL_DOCK_LAUNCH_FIXTURE_PASS: dock signal reached GIO service";
        }
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool calendarDockStatusFixture = args.contains(
        QStringLiteral("--self-test-calendar-dock-status"));
    const bool calendarDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-calendar-dock-fixture"));
    const bool photosDockStatusFixture = args.contains(
        QStringLiteral("--self-test-photos-dock-status"));
    const bool photosDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-photos-dock-fixture"));
    const bool terminalDockStatusFixture = args.contains(
        QStringLiteral("--self-test-terminal-dock-status"));
    const bool terminalDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-terminal-dock-fixture"));
    // The two observation cases: a child that exits inside the window and one
    // that survives it. They are the only fixtures that can tell `launched`
    // apart from `refused:launch_unverified` at the dock level.
    const bool terminalDockExitFixture = args.contains(
        QStringLiteral("--self-test-terminal-dock-exit"));
    const bool terminalDockSurviveFixture = args.contains(
        QStringLiteral("--self-test-terminal-dock-survive"));
    if (calendarDockStatusFixture || calendarDockLaunchFixture
            || photosDockStatusFixture || photosDockLaunchFixture
            || terminalDockStatusFixture || terminalDockLaunchFixture
            || terminalDockExitFixture || terminalDockSurviveFixture) {
        if (!enableSystemApps || !approvedMode) {
            qCritical() << "REMAINING_DOCK_FIXTURE_FAIL: native launch and approved dock required";
            return 1;
        }
        auto runRemaining = [&](const QString &name, bool statusCase) {
            // A withheld program tile is not drawn; the status case accepts
            // only the shape where the dock capsule states the same name.
            if (statusCase && !findDockTile(window->contentItem(), name)) {
                if (!withheldStatusStated(window, &dockPopulation, name)) {
                    qCritical().noquote()
                        << (name.toUpper()
                            + QStringLiteral("_DOCK_FIXTURE_FAIL: withheld tile is not stated"));
                    return false;
                }
                qInfo().noquote()
                    << (name.toUpper()
                        + QStringLiteral("_DOCK_STATUS_FIXTURE_PASS: withheld, reason named on the dock capsule"));
                QTimer::singleShot(0, &app, &QCoreApplication::quit);
                return true;
            }
            return runRemainingDockFixture(window, systemLauncher,
                                           &dockDisclosure, name, statusCase);
        };
        auto runTerminal = [&](bool statusCase) {
            if (statusCase
                    && !findDockTile(window->contentItem(),
                                     QStringLiteral("Terminal"))) {
                if (!withheldStatusStated(window, &dockPopulation,
                                          QStringLiteral("Terminal"))) {
                    qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: withheld tile is not stated";
                    return false;
                }
                qInfo() << "TERMINAL_DOCK_STATUS_FIXTURE_PASS: withheld, reason named on the dock capsule";
                QTimer::singleShot(0, &app, &QCoreApplication::quit);
                return true;
            }
            return runTerminalDockFixture(window, systemLauncher,
                                          terminalBackend,
                                          &dockDisclosure, statusCase);
        };
        if ((calendarDockStatusFixture || calendarDockLaunchFixture)
                && !runRemaining(QStringLiteral("Calendar"),
                                 calendarDockStatusFixture))
            return 1;
        if ((photosDockStatusFixture || photosDockLaunchFixture)
                && !runRemaining(QStringLiteral("Photos"),
                                 photosDockStatusFixture))
            return 1;
        if (terminalDockStatusFixture || terminalDockLaunchFixture) {
            if (!runTerminal(terminalDockStatusFixture))
                return 1;
            QTimer::singleShot(0, QCoreApplication::instance(),
                               &QCoreApplication::quit);
        }
        if (terminalDockExitFixture || terminalDockSurviveFixture) {
            if (!runTerminalDockOutcomeFixture(window, &dockDisclosure,
                                               terminalDockSurviveFixture))
                return 1;
            QTimer::singleShot(0, QCoreApplication::instance(),
                               &QCoreApplication::quit);
        }
    }
    const int sizeIndex = args.indexOf(QStringLiteral("--self-test-size"));
    if (sizeIndex >= 0) {
        if (sizeIndex + 1 >= args.size()) {
            qCritical() << "Missing --self-test-size WIDTHxHEIGHT";
            return 2;
        }
        const auto match = QRegularExpression(QStringLiteral("^(\\d+)x(\\d+)$")).match(args.at(sizeIndex + 1));
        if (!match.hasMatch()) {
            qCritical() << "Invalid --self-test-size value";
            return 2;
        }
        const int width = match.captured(1).toInt();
        const int height = match.captured(2).toInt();
        if (width < 720 || height < 480 || width > 3840 || height > 2160) {
            qCritical() << "Self-test size outside supported test range";
            return 2;
        }
        window->resize(width, height);
    }
    const int launcherShotIndex = args.indexOf(
        QStringLiteral("--self-test-launcher-screenshot"));
    if (launcherShotIndex >= 0 &&
        (launcherShotIndex + 1 >= args.size() ||
         !args.at(launcherShotIndex + 1).endsWith(QStringLiteral(".png")) ||
         !args.contains(QStringLiteral("--self-test-screenshot")))) {
        qCritical() << "Missing or invalid --self-test-launcher-screenshot PNG path";
        return 2;
    }
    if (launcherShotIndex >= 0 &&
        launcherShotIndex + 1 < args.size() &&
        args.at(launcherShotIndex + 1) == args.value(
            args.indexOf(QStringLiteral("--self-test-screenshot")) + 1)) {
        qCritical() << "Launcher screenshot must not replace desktop screenshot";
        return 2;
    }
    const bool quickSettingsExpected =
        enableSystemApps && systemLauncher.canLaunch(QStringLiteral("Settings"));
    // The dock renders only candidates this machine can resolve (plus the
    // in-window surfaces). The count is an expectation, not a constant: a
    // clean image without a calendar program draws seven approved tiles, and
    // that is the composition working, not missing artwork.
    const int expectedDockTileCount = countOfferedDockTiles(
        systemLauncher, approvedMode ? approvedDockLabels() : previewDockLabels());
    QStringList offeredDockLabels;
    for (const QString &name : (approvedMode ? approvedDockLabels()
                                             : previewDockLabels())) {
        if (dockTileOfferedByHost(systemLauncher, name))
            offeredDockLabels.append(name);
    }
    // The opt-in catalogue changes only the result set; default approved
    // ordering and geometry stay exactly as before.
    const bool launcherCatalogActive = launcherCatalog.active();
    const int expectedLauncherCount = launcherCatalogActive
        ? launcherCatalog.rowCount() : (approvedMode ? 8 : 6);
    const QStringList expectedLauncherTitles = launcherCatalogActive
        ? launcherCatalog.titles() : QStringList();
    const int screenshotIndex = args.indexOf(QStringLiteral("--self-test-screenshot"));
    if (screenshotIndex >= 0) {
        if (screenshotIndex + 1 >= args.size()) {
            qCritical() << "Missing screenshot output path";
            return 2;
        }
        const QString screenshotPath = args.at(screenshotIndex + 1);
        const QString launcherScreenshotPath = launcherShotIndex >= 0
            ? args.at(launcherShotIndex + 1) : QString();
        QTimer::singleShot(1000, window,
            [window, screenshotPath, launcherScreenshotPath, approvedMode,
             ownerIconsMode, landscapeMode,
             launcherCatalogActive, expectedLauncherCount, expectedLauncherTitles,
             framingReviewMode, quickSettingsExpected, &quickControlsPanel,
             &settingsPanel, expectedDockTileCount, offeredDockLabels,
             settingsOpen = args.contains(QStringLiteral("--self-test-settings-open")),
             terminalCandidateMode = !terminalCandidatePath.isEmpty()]() {
            auto *bar = window->findChild<QQuickItem *>(QStringLiteral("canopyTopBar"));
            auto *clock = window->findChild<QQuickItem *>(QStringLiteral("canopyTopBarClock"));
            auto *dock = window->findChild<QQuickItem *>(QStringLiteral("canopyDock"));
            auto *launcher = window->findChild<QQuickItem *>(QStringLiteral("canopyLauncher"));
            auto *preview = window->findChild<QQuickItem *>(QStringLiteral("canopyPreviewWindow"));
            auto *wallpaper = window->findChild<QQuickItem *>(QStringLiteral("canopyWallpaper"));
            if (!bar || !dock || !launcher || !preview || !wallpaper) {
                qCritical() << "SELF_TEST_FAIL: missing required desktop chrome";
                QCoreApplication::exit(1);
                return;
            }
            // The panel is built on first open, and this capture is one: the
            // same accessor the shortcuts use, so a build failure is the same
            // named failure instead of a silently empty screenshot.
            QQuickItem *settingsOverlay = settingsOpen ? settingsPanel.get() : nullptr;
            if (settingsOpen && !settingsOverlay) {
                qCritical() << "SELF_TEST_FAIL: settings panel could not be built for capture";
                QCoreApplication::exit(1);
                return;
            }
            if (settingsOpen
                && !QMetaObject::invokeMethod(settingsOverlay, "openPanel",
                                              Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: settings panel could not open for capture";
                QCoreApplication::exit(1);
                return;
            }
            // Exercise the real QML binding and the one-minute wakeup contract
            // without waiting in CI. Restore the current value before capture.
            if (!clock || !clock->isVisible()
                || !clock->property("refreshScheduled").toBool()) {
                qCritical() << "SELF_TEST_FAIL: local date/time clock absent or inactive";
                QCoreApplication::exit(1);
                return;
            }
            const QVariant originalTime = clock->property("currentTime");
            const QString originalText = clock->property("text").toString();
            const QDateTime controlledMoment(QDate(2037, 4, 5), QTime(9, 41));
            const bool injected = clock->setProperty("currentTime", controlledMoment);
            const QString updatedText = clock->property("text").toString();
            clock->setProperty("currentTime", originalTime);
            if (!injected || originalText.isEmpty() || updatedText == originalText
                || !updatedText.contains(QStringLiteral("9:41"))) {
                qCritical() << "SELF_TEST_FAIL: local clock text is frozen";
                QCoreApplication::exit(1);
                return;
            }
            const QPointF clockOrigin = clock->mapToItem(window->contentItem(), QPointF(0, 0));
            if (clockOrigin.x() < 0 || clockOrigin.y() < 0
                || clockOrigin.x() + clock->width() > window->width()
                || clockOrigin.y() + clock->height() > bar->height() + 1) {
                qCritical() << "SELF_TEST_FAIL: local clock clipped outside top bar";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: local top bar clock updates and fits";

            // Exercise the registered quick-controls overlay on the real
            // compiled scene, then leave it closed so the captured desktop
            // remains the approved resting composition at every resolution.
            //
            // Both host panels are built on first open, so this self-test has
            // to open them itself. Reading the accessor is not enough on its
            // own either: a null here is a panel that could not be built, and
            // the check below must fail for that reason rather than pass on an
            // absent overlay (which is how a lazy panel would hide a fixture
            // that never proves anything).
            if (quickControlsPanel.get() == nullptr) {
                qCritical() << "SELF_TEST_FAIL: quick controls panel could not be built";
                QCoreApplication::exit(1);
                return;
            }
            if (quickSettingsExpected && settingsPanel.get() == nullptr) {
                qCritical() << "SELF_TEST_FAIL: settings panel could not be built";
                QCoreApplication::exit(1);
                return;
            }
            QString quickReason;
            if (!verifyQuickControlsScene(window->contentItem(),
                                          quickSettingsExpected, &quickReason)) {
                qCritical().noquote() << "SELF_TEST_FAIL: quick controls:"
                                      << quickReason;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: quick controls registered and fail closed";

            // Exercise the compiled notification centre and leave it closed
            // so the captured frame stays the approved resting composition.
            QString notificationReason;
            if (!verifyNotificationCenterScene(window->contentItem(),
                                               &notificationReason)) {
                qCritical().noquote() << "SELF_TEST_FAIL: notification centre:"
                                      << notificationReason;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: notification centre registered and fail closed";

            // Exercise the integrated QML launcher on the actual compiled
            // scene, then close it before capturing the resting desktop.
            auto *applicationLauncher = findVisualItem(
                window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
            auto *launcherSearch = findVisualItem(
                window->contentItem(), QStringLiteral("canopyLauncherSearch"));
            if (!applicationLauncher || !launcherSearch
                || applicationLauncher->property("catalogCount").toInt() !=
                    expectedLauncherCount
                || !QMetaObject::invokeMethod(applicationLauncher, "openLauncher",
                                               Qt::DirectConnection)
                || !applicationLauncher->isVisible() || !dock->isVisible()) {
                qCritical() << "SELF_TEST_FAIL: original application search failed to open";
                QCoreApplication::exit(1);
                return;
            }
            if (!launcherSearch->isVisible()) {
                qCritical() << "SELF_TEST_FAIL: launcher search field is not visible after open";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: launcher overlay opens with the search field present";
            // Inspect actual QML image components, not just catalog strings.
            QCoreApplication::processEvents();
            const int launcherImageCount = countVisualItems(
                applicationLauncher, QStringLiteral("canopyLauncherIcon"));
            if (launcherImageCount != expectedLauncherCount
                || countReadyLauncherImages(applicationLauncher) != launcherImageCount) {
                qCritical() << "SELF_TEST_FAIL: incomplete launcher image catalogue"
                            << launcherImageCount;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: actual launcher image component count"
                    << launcherImageCount;
            int centeredLauncherButtons = 0;
            if (!launcherButtonImagesAreCentered(applicationLauncher,
                                                  &centeredLauncherButtons) ||
                centeredLauncherButtons != launcherImageCount) {
                qCritical() << "SELF_TEST_FAIL: launcher icon not centered"
                            << "checked" << centeredLauncherButtons
                            << "images" << launcherImageCount;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: actual launcher button image geometry centered"
                    << centeredLauncherButtons;
            const bool selectedMatch =
                applicationLauncher->setProperty("searchQuery", QStringLiteral("fIlEs"))
                && applicationLauncher->property("filteredCount").toInt() == 1;
            const bool emptyMatch =
                applicationLauncher->setProperty("searchQuery", QStringLiteral("no-such-canopy-application"))
                && applicationLauncher->property("filteredCount").toInt() == 0;
            const bool restoredMatch =
                applicationLauncher->setProperty("searchQuery", QString())
                && applicationLauncher->property("filteredCount").toInt() ==
                    expectedLauncherCount;
            // Compiled proof that the host snapshot, not a copied QML list,
            // reached the actual launcher: titles must match in order.
            bool catalogMatches = true;
            if (launcherCatalogActive) {
                const QVariantList actual =
                    applicationLauncher->property("applications").toList();
                catalogMatches = actual.size() == expectedLauncherTitles.size();
                for (int i = 0; catalogMatches && i < actual.size(); ++i) {
                    catalogMatches =
                        actual.at(i).toMap().value(QStringLiteral("title")).toString()
                        == expectedLauncherTitles.at(i);
                }
            }
            // Restoring the query to empty leaves the launcher's own
            // resetSelection() to place the selection on the first tile; read
            // it back rather than driving a second entry point into the
            // overlay (the registry gate allows only open/close/toggle).
            auto *launcherGrid = findVisualItem(
                applicationLauncher, QStringLiteral("canopyLauncherGrid"));
            if (!launcherGrid || !launcherGrid->isVisible()
                || launcherGrid->property("currentIndex").toInt() != 0) {
                qCritical() << "SELF_TEST_FAIL: launcher grid selection is not the first tile";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: launcher grid selection starts at the first tile";
            const bool closed = QMetaObject::invokeMethod(
                applicationLauncher, "closeLauncher", Qt::DirectConnection)
                && !applicationLauncher->isVisible() && dock->isVisible();
            if (!selectedMatch || !emptyMatch || !restoredMatch || !catalogMatches
                || !closed) {
                qCritical() << "SELF_TEST_FAIL: launcher search or dismissal inconsistent";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: actual Qt launcher opens, searches and closes";
            qInfo() << "SELF_TEST_PASS: launcher dismissal leaves the overlay closed";
            if (!QMetaObject::invokeMethod(applicationLauncher, "openLauncher",
                                           Qt::DirectConnection)
                || !applicationLauncher->isVisible()) {
                qCritical() << "SELF_TEST_FAIL: launcher did not reopen after dismissal";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            qInfo() << "SELF_TEST_PASS: launcher reopens after the dismissal";
            // Leave the resting composition closed for the captured frame.
            if (!QMetaObject::invokeMethod(applicationLauncher, "closeLauncher",
                                           Qt::DirectConnection)
                || applicationLauncher->isVisible() || !dock->isVisible()) {
                qCritical() << "SELF_TEST_FAIL: launcher did not close again before capture";
                QCoreApplication::exit(1);
                return;
            }
            if (launcherCatalogActive)
                qInfo() << "SELF_TEST_PASS: opt-in desktop-entry catalogue reached QML"
                        << expectedLauncherCount;
            if (framingReviewMode)
                qInfo() << "SELF_TEST_PASS: launcher-only Qt frame review enabled; dock frozen";

            const QPointF barOrigin = bar->mapToItem(window->contentItem(), QPointF(0, 0));
            const QPointF dockOrigin = dock->mapToItem(window->contentItem(), QPointF(0, 0));
            const bool barFits = qAbs(barOrigin.x()) <= 2 && qAbs(barOrigin.y()) <= 2
                && qAbs(bar->width() - window->width()) <= 2 && bar->height() >= 30;
            const bool dockFits = dockOrigin.x() >= 0 && dockOrigin.y() >= bar->height()
                && dockOrigin.x() + dock->width() <= window->width() + 1
                && dockOrigin.y() + dock->height() <= window->height() + 1
                && qAbs(dockOrigin.x() + dock->width() / 2 - window->width() / 2) <= 2;
            if (!launcher->property("imageReady").toBool()) {
                qCritical() << "SELF_TEST_FAIL: original Canopy launcher icon did not load";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: original Canopy penguin launcher loaded";
            const QPointF launcherOrigin = launcher->mapToItem(window->contentItem(), QPointF(0, 0));
            const bool launcherFits = launcher->width() >= 24 && launcher->height() >= 28
                && launcherOrigin.x() >= 0 && launcherOrigin.y() >= 0
                && launcherOrigin.x() + launcher->width() <= window->width()
                && launcherOrigin.y() + launcher->height() <= bar->height() + 1;
            if (!barFits || !dockFits || !launcherFits) {
                qCritical() << "SELF_TEST_FAIL: desktop chrome geometry invalid"
                            << "window" << window->size() << "bar" << barOrigin << bar->size()
                            << "dock" << dockOrigin << dock->size()
                            << "launcher" << launcherOrigin << launcher->size();
                QCoreApplication::exit(1);
                return;
            }
            const QPointF previewOrigin = preview->mapToItem(window->contentItem(), QPointF(0, 0));
            const bool previewFits = previewOrigin.x() >= 0
                && previewOrigin.y() >= bar->height() - 1
                && previewOrigin.x() + preview->width() <= window->width() + 1
                && previewOrigin.y() + preview->height() <= dockOrigin.y() - 12
                && preview->width() >= 480 && preview->height() >= 250;
            if (!previewFits) {
                qCritical() << "SELF_TEST_FAIL: preview overlaps desktop chrome or is too small"
                            << "window" << window->size() << "preview" << previewOrigin
                            << preview->size() << "dock" << dockOrigin << dock->size();
                QCoreApplication::exit(1);
                return;
            }
            const int dockTileCount = countVisualItems(dock, QStringLiteral("canopyDockTile"));
            if (!wallpaper->property("imageReady").toBool()) {
                if (landscapeMode)
                    qCritical() << "SELF_TEST_FAIL: validated landscape wallpaper did not decode";
                else
                    qCritical() << "SELF_TEST_FAIL: Blue Current wallpaper image did not load"
                                << "check Qt SVG plugin and embedded artwork";
                QCoreApplication::exit(1);
                return;
            }
            if (landscapeMode)
                qInfo() << "SELF_TEST_PASS: validated custom landscape wallpaper loaded";
            else
                qInfo() << "SELF_TEST_PASS: original SVG wallpaper image loaded";
            const QPointF wallpaperOrigin = wallpaper->mapToItem(window->contentItem(), QPointF(0, 0));
            const bool wallpaperFits = qAbs(wallpaperOrigin.x()) <= 1
                && qAbs(wallpaperOrigin.y()) <= 1
                && qAbs(wallpaper->width() - window->width()) <= 1
                && qAbs(wallpaper->height() - window->height()) <= 1;
            const int iconReadyCount = countReadyDockTiles(dock);
            if (iconReadyCount != dockTileCount) {
                qCritical() << "SELF_TEST_FAIL: original dock artwork failed to load"
                            << "ready icons" << iconReadyCount
                            << "drawn tiles" << dockTileCount;
                QCoreApplication::exit(1);
                return;
            }
            if (approvedMode && terminalCandidateMode)
                qInfo() << "SELF_TEST_PASS: seven original dock PNGs plus one Terminal candidate loaded";
            else if (approvedMode && dockTileCount == 8)
                qInfo() << "SELF_TEST_PASS: all eight exact approved dock PNGs loaded";
            else if (approvedMode)
                qInfo() << "SELF_TEST_PASS:" << dockTileCount
                        << "approved dock PNGs loaded;"
                        << (approvedDockLabels().size() - dockTileCount)
                        << "tile(s) not offered on this machine";
            else if (dockTileCount == 6)
                qInfo() << "SELF_TEST_PASS: all six SVG dock candidates loaded (legacy demo only)";
            else
                qInfo() << "SELF_TEST_PASS:" << dockTileCount
                        << "SVG dock candidates loaded (legacy demo only)";
            {
                // Also exercise this geometry check in CI's six-icon legacy
                // scene so the layout cannot regress when approved PNGs are
                // unavailable on the runner. Full eight-icon QA runs locally.
                // A successful icon decoder doesn't prove the dock looks aligned.
                // Test all eight ACTUAL QML image rectangles in the running scene.
                // Each 54px art slot must be centred on its 58x70px button,
                // and its button must be centered vertically inside the dock.
                const QStringList names = offeredDockLabels;
                qreal previousRight = -1;
                for (const QString &name : names) {
                    auto *button = findDockTile(dock, name);
                    auto *art = button ? findVisualItem(button, QStringLiteral("canopyDockIcon"))
                                       : nullptr;
                    if (!button || !art) {
                        qCritical() << "SELF_TEST_FAIL: dock centering missing control" << name;
                        QCoreApplication::exit(1);
                        return;
                    }
                    const QPointF iconStart = art->mapToItem(dock, QPointF(0, 0));
                    const QPointF tileStart = button->mapToItem(dock, QPointF(0, 0));
                    const qreal iconMidX = iconStart.x() + art->width() / 2;
                    const qreal iconMidY = iconStart.y() + art->height() / 2;
                    const qreal buttonMidX = tileStart.x() + button->width() / 2;
                    const qreal buttonMidY = tileStart.y() + button->height() / 2;
                    if (qAbs(iconMidX - buttonMidX) > 0.75 ||
                        qAbs(iconMidY - buttonMidY) > 0.75 ||
                        qAbs(iconMidY - dock->height() / 2) > 1.0 ||
                        iconStart.y() < 7 || iconStart.y() + art->height()
                             > dock->height() - 7 ||
                        tileStart.x() < previousRight ||
                        art->width() < 50 || art->width() > 56 ||
                        art->height() != art->width()) {
                        qCritical() << "SELF_TEST_FAIL: dock icon optical alignment"
                                    << name << "image" << iconStart << art->size()
                                    << "tile" << tileStart << button->size()
                                    << "dock" << dock->size();
                        QCoreApplication::exit(1);
                        return;
                    }
                    previousRight = tileStart.x() + button->width();
                }
                qInfo() << "SELF_TEST_PASS: dock icons horizontally/vertically centred"
                        << "count" << names.size()
                        << "with equal 54px art slots and 7px minimum dock insets";
            }
            {
                // Keyboard reachability of the dock: a tile that cannot take
                // active focus cannot be reached by Tab or an arrow key.  This
                // used to rest on the centring marker above, which says nothing
                // about focus.
                auto *focusTile = offeredDockLabels.isEmpty()
                    ? nullptr
                    : findDockTile(dock, offeredDockLabels.first());
                if (!focusTile) {
                    qCritical() << "SELF_TEST_FAIL: no offered dock tile for the focus check";
                    QCoreApplication::exit(1);
                    return;
                }
                focusTile->forceActiveFocus(Qt::TabFocusReason);
                QCoreApplication::processEvents();
                if (window->activeFocusItem() != focusTile) {
                    qCritical() << "SELF_TEST_FAIL: dock tile did not take keyboard focus";
                    QCoreApplication::exit(1);
                    return;
                }
                qInfo() << "SELF_TEST_PASS: dock" << offeredDockLabels.first()
                        << "tile takes keyboard focus";
                // Restore the unfocused resting composition for the capture.
                window->contentItem()->forceActiveFocus();
            }
            if (ownerIconsMode) {
                const QColor face = dock->property("color").value<QColor>();
                QQmlProperty edgeProperty(dock, QStringLiteral("border.color"),
                                          QQmlEngine::contextForObject(dock));
                const QColor edge = edgeProperty.read().value<QColor>();
                QVector<QQuickItem *> ownerArt;
                collectVisualItems(dock, QStringLiteral("canopyDockIcon"),
                                   &ownerArt);
                bool exactSources = ownerArt.size() == expectedDockTileCount;
                for (QQuickItem *art : ownerArt) {
                    const QString source = art->property("source").toString();
                    // Frozen DockTile.qml requests image://canopy-dock/...;
                    // in opt-in mode that URI is served by the exact-PNG
                    // provider, never the approved renderer.
                    if (!source.startsWith(QStringLiteral(
                            "image://canopy-dock/")) ||
                        qAbs(art->width() - 54) > 0.5 ||
                        qAbs(art->height() - 54) > 0.5)
                        exactSources = false;
                }
                if (face.name(QColor::HexArgb).toLower()
                        != QStringLiteral("#a31f2a33") ||
                    edge.name(QColor::HexArgb).toLower()
                        != QStringLiteral("#33c6d8e4") ||
                    !exactSources) {
                    qCritical() << "SELF_TEST_FAIL: owner preview scene invalid"
                                << "face" << face.name(QColor::HexArgb)
                                << "edge" << edge.name(QColor::HexArgb)
                                << "exactSources" << exactSources
                                << "art" << ownerArt.size();
                    QCoreApplication::exit(1);
                    return;
                }
                qInfo() << "SELF_TEST_PASS: owner exact-PNG icons and dark frosted dock at frozen 54px slots";
            }
            if (!wallpaperFits || dockTileCount != expectedDockTileCount) {
                qCritical() << "SELF_TEST_FAIL: wallpaper bounds or dock icon count invalid;"
                            << "the dock does not draw the offered composition"
                            << "wallpaper" << wallpaperOrigin << wallpaper->size()
                            << "icon count" << dockTileCount
                            << "expected" << expectedDockTileCount;
                QCoreApplication::exit(1);
                return;
            }
            const int folderCount = countVisualItems(preview, QStringLiteral("canopyFolderTile"));
            const int searchCount = countVisualItems(preview, QStringLiteral("canopyPreviewSearch"));
            if (folderCount != 8 || searchCount != 1) {
                qCritical() << "SELF_TEST_FAIL: sample Files preview content incomplete"
                            << "sample folders" << folderCount << "search inputs" << searchCount;
                QCoreApplication::exit(1);
                return;
            }
            auto *folderScroller = findVisualItem(
                preview, QStringLiteral("canopyFolderScroller"));
            // An always-visible scrollbar previously masked clipped folder
            // rows at 760x500. Require two fully visible rows on compact
            // captures and a four-column cap at larger resolutions.
            auto *folderFlow = findVisualItem(
                preview, QStringLiteral("canopyFolderFlow"));
            const bool compactGrid = window->width() <= 800;
            const bool folderGridFits = folderScroller &&
                folderScroller->property("contentHeight").toDouble()
                    <= folderScroller->height() + 3;
            const bool fourColumnGrid = folderFlow &&
                folderFlow->width() <= 462.5 &&
                folderFlow->width() >= 449.5;
            if (!folderScroller || !folderScroller->clip() || !fourColumnGrid
                || (compactGrid && !folderGridFits)) {
                qCritical() << "SELF_TEST_FAIL: Files folder grid clipped or unbalanced"
                            << "compact" << compactGrid
                            << "viewport" << (folderScroller ? folderScroller->height() : 0)
                            << "content" << (folderScroller ?
                                folderScroller->property("contentHeight").toDouble() : 0)
                            << "gridWidth" << (folderFlow ? folderFlow->width() : 0);
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: compact folder grid fits and four-column cap verified";
            const int folderArtworkReady = countReadyFolderTiles(preview);
            if (folderArtworkReady != 8) {
                qCritical() << "SELF_TEST_FAIL: folder artwork did not load"
                            << "ready sample folders" << folderArtworkReady;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: all eight original sample folder images loaded";
            qInfo() << "SELF_TEST_PASS: eight demo folders and one search control present";
            if (approvedMode && landscapeMode)
                qInfo() << "SELF_TEST_PASS: eight SHA-locked icon PNGs and separate landscape wallpaper present";
            else if (approvedMode)
                qInfo() << "SELF_TEST_PASS: verified user-supplied blue wave and eight selected PNG icons present";
            else
                qInfo() << "SELF_TEST_PASS: original wallpaper and six dock icon candidates present";
            qInfo() << "SELF_TEST_PASS: preview window fits above dock" << previewOrigin
                    << preview->size();
            qInfo() << "SELF_TEST_PASS: desktop chrome geometry" << window->size();
            // Exercise the actual QML Button clicked signal, not only source strings.
            // Toggle twice so the screenshot remains the original visible scene.
            auto *filesTile = findDockTile(dock, QStringLiteral("Files"));
            if (!filesTile || !preview->isVisible() ||
                !filesTile->property("previewActive").toBool() ||
                !QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files dock click setup invalid";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (preview->isVisible() || filesTile->property("previewActive").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files dock did not hide preview";
                QCoreApplication::exit(1);
                return;
            }
            if (!QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files dock second click failed";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (!preview->isVisible() || !filesTile->property("previewActive").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files dock did not restore preview";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: Files dock hide/restore and activity indicator";
            auto *closeControl = findVisualItem(preview, QStringLiteral("canopyPreviewClose"));
            if (!closeControl ||
                !QMetaObject::invokeMethod(closeControl, "clicked", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files close control missing or inactive";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (preview->isVisible() || filesTile->property("previewActive").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files close control did not hide preview";
                QCoreApplication::exit(1);
                return;
            }
            if (!QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files dock could not reopen closed preview";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (!preview->isVisible() || !filesTile->property("previewActive").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files preview failed to reopen after close";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: Files close control and dock reopen";
            // Trigger the QML shortcut signals directly to verify bindings;
            // this does not claim OS-level keyboard dispatch or global hooks.
            auto *closeShortcut = window->findChild<QObject *>(
                QStringLiteral("canopyFilesCloseShortcut"));
            auto *openShortcut = window->findChild<QObject *>(
                QStringLiteral("canopyFilesOpenShortcut"));
            if (!closeShortcut || !openShortcut ||
                !closeShortcut->property("enabled").toBool() ||
                !QMetaObject::invokeMethod(closeShortcut, "activated", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files keyboard close shortcut unavailable";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (preview->isVisible() || !openShortcut->property("enabled").toBool() ||
                !QMetaObject::invokeMethod(openShortcut, "activated", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files keyboard shortcut close/open failed";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (!preview->isVisible() || !closeShortcut->property("enabled").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files keyboard shortcut did not reopen preview";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: Files keyboard close and reopen bindings";
            const QImage frame = window->grabWindow();
            if (frame.isNull() || frame.width() < 720 || frame.height() < 480) {
                qCritical() << "SELF_TEST_FAIL: invalid screenshot dimensions";
                QCoreApplication::exit(1);
                return;
            }
            QSet<QRgb> sampledColors;
            for (int y = 0; y < frame.height(); y += qMax(1, frame.height() / 12)) {
                for (int x = 0; x < frame.width(); x += qMax(1, frame.width() / 12)) {
                    sampledColors.insert(frame.pixel(x, y));
                }
            }
            // Prove the *visible wallpaper* varies, without trusting just one
            // chosen sky/foreground pair. Scenic photos may give two similar
            // colors at a narrow display's left edge; both outer strips remain
            // unobscured by the central demo Files window at supported sizes.
            const int edgeX = qMax(2, frame.width() / 100);
            const int edgeXs[] = { edgeX, frame.width() - edgeX - 1 };
            QVector<QRgb> wallpaperSamples;
            for (int x : edgeXs) {
                for (int y = qMax(50, frame.height() / 8);
                     y < frame.height() - 10;
                     y += qMax(1, frame.height() / 10)) {
                    wallpaperSamples.append(frame.pixel(x, y));
                }
            }
            int maxArtworkDifference = 0;
            for (int i = 0; i < wallpaperSamples.size(); ++i) {
                for (int j = 0; j < i; ++j) {
                    const QRgb a = wallpaperSamples.at(i);
                    const QRgb b = wallpaperSamples.at(j);
                    maxArtworkDifference = qMax(maxArtworkDifference,
                        qAbs(qRed(a) - qRed(b)) +
                        qAbs(qGreen(a) - qGreen(b)) +
                        qAbs(qBlue(a) - qBlue(b)));
                }
            }
            if (maxArtworkDifference < 55) {
                qCritical() << "SELF_TEST_FAIL: wallpaper regions unexpectedly uniform"
                            << "maximum color distance" << maxArtworkDifference;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: wallpaper regions visually distinct";
            if (sampledColors.size() < 8) {
                qCritical() << "SELF_TEST_FAIL: screenshot appears blank or uniform";
                QCoreApplication::exit(1);
                return;
            }
            if (!frame.save(screenshotPath, "PNG")) {
                qCritical() << "SELF_TEST_FAIL: could not capture window" << screenshotPath;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: nonuniform window screenshot captured" << frame.size()
                    << "sampled colors" << sampledColors.size();
            if (!launcherScreenshotPath.isEmpty()) {
                if (!QMetaObject::invokeMethod(applicationLauncher, "openLauncher",
                                               Qt::DirectConnection)) {
                    qCritical() << "SELF_TEST_FAIL: could not open launcher for capture";
                    QCoreApplication::exit(1);
                    return;
                }
                // Neutralize Xvfb's default pointer hover so transient tooltips
                // cannot obscure the owner's actual-open visual evidence.
                QCursor::setPos(window->mapToGlobal(QPoint(
                    8, window->height() - 8)));
                // QQuickWindow::grabWindow() returns PHYSICAL pixels.
                // Never compare those dimensions to logical QQuickWindow
                // geometry: at 150% scale, a 1200x750 window is 1800x1125.
                // Require both actual Qt captures to share the exact same
                // pixel dimensions instead; this catches clipped/stale frames
                // while allowing legitimate high-DPI device pixel ratios.
                const QSize desktopPhysicalPixels = frame.size();
                QTimer::singleShot(250, window,
                    [window, applicationLauncher, launcherScreenshotPath,
                     desktopPhysicalPixels]() {
                        const QImage launcherFrame = window->grabWindow();
                        if (!applicationLauncher->isVisible() ||
                            launcherFrame.isNull() ||
                            launcherFrame.size() != desktopPhysicalPixels ||
                            !launcherFrame.save(launcherScreenshotPath, "PNG")) {
                            qCritical() << "SELF_TEST_FAIL: actual launcher screenshot unavailable";
                            QCoreApplication::exit(1);
                            return;
                        }
                        qInfo() << "SELF_TEST_PASS: actual launcher overlay screenshot captured"
                                << launcherFrame.size();
                        QCoreApplication::quit();
                    });
                return;
            }
            QCoreApplication::quit();
        });
    }
    startupStage.mark("event_loop_enter");
    return app.exec();
}

#include "main.moc"
