#pragma once

#include <QObject>
#include <QString>
#include <QStringList>
#include <QVariantList>
#include <QVector>
#include <QtQml/qqmlregistration.h>

// Read-only discovery of installed XDG desktop entries for the Classic
// launcher, plus the launcher's single gated launch action.
//
// The backend walks only application directories it is given plus the
// standard XDG data directories, parses each regular *.desktop file with a
// fixed byte bound, and keeps nothing but an app id, a display name, an icon
// name and a parsed launch intent. The Exec value is never retained as text:
// it is split into program/arguments once and the raw line is discarded.
//
// A hidden, NoDisplay or Terminal entry, an entry missing Name or Exec, a
// malformed entry, an oversized entry and an unreadable entry are all skipped
// without failing the scan. Identical desktop file ids collapse to the first
// entry found in precedence order, and a higher-precedence file masks a lower
// one even when the higher file is itself skipped.
//
// Launching is a separate, explicitly enabled action. It applies the same
// rules the Terminal and Files backends already use: the program must resolve
// to a real executable inside the sanitized PATH prefixes (absolute or by
// name; never the working directory), and the child receives an argv list.
// There is exactly one spawn call site and it is QProcess::startDetached with
// an absolute program, so no token is ever shell-interpreted. An Exec that
// needs a shell (a pipe, a redirect, a substitution, several commands or a
// shell/interpreter program) is refused rather than guessed at; a Terminal
// entry is refused too. SafeUriOpen stays the gate for URI opens and is
// deliberately not reused here: an Exec is argv data, not a URI.
//
// Scanning is Qt Core only: no widgets, no shell, no network, no polling and
// no writes. launch() is the only member that starts a process, and it is
// disabled unless the host passes the same permission the dock bridges use.
class LauncherBackend : public QObject
{
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(bool active READ active NOTIFY changed)
    Q_PROPERTY(int count READ count NOTIFY changed)
    Q_PROPERTY(bool empty READ empty NOTIFY changed)
    Q_PROPERTY(QString emptyMessage READ emptyMessage CONSTANT)
    Q_PROPERTY(QVariantList applications READ applications NOTIFY changed)
    // Mirrors the host's --enable-system-apps permission. False by default, so
    // a backend that nobody wired refuses every launch.
    Q_PROPERTY(bool launchEnabled READ launchEnabled WRITE setLaunchEnabled NOTIFY launchEnabledChanged)
    Q_PROPERTY(bool launching READ launching NOTIFY launchStateChanged)
    // Bounded, path-free text for the launcher footer. Empty after a success.
    Q_PROPERTY(QString launchMessage READ launchMessage NOTIFY launchStateChanged)

public:
    static constexpr int MaxFileBytes = 64 * 1024;
    static constexpr int MaxEntries = 1024;
    static constexpr int MaxRoots = 64;
    static constexpr int MaxDirectoryEntries = 512;
    static constexpr int MaxScanEntries = 4096;
    static constexpr int MaxDepth = 4;
    static constexpr int MaxNameChars = 256;
    static constexpr int MaxExecTokens = 64;
    static constexpr int MaxValueChars = 4096;
    static constexpr int MaxLaunchArguments = 64;
    static constexpr int MaxLaunchMessageChars = 96;
    static constexpr int MaxSearchPrefixes = 32;
    static constexpr int MaxDisplayTitleChars = 40;

    // The only form in which an Exec line survives: a parsed program plus its
    // literal arguments. Nothing here is shell-evaluated or executed by this
    // class.
    struct LaunchIntent {
        QString program;
        QStringList arguments;
        QString workingDirectory;

        bool isValid() const { return !program.isEmpty(); }
    };

    struct Entry {
        QString appId;
        QString name;
        QString icon;
        LaunchIntent intent;
    };

    // One gated launch request. `reason` uses a fixed vocabulary
    // (disabled, unknown_application, no_launch_intent, terminal_required,
    // shell_construct, shell_interpreter, exec_wrapper, too_many_arguments,
    // invalid_argument, program_not_found, program_outside_prefix,
    // program_not_executable, launch_failed, already_launching) and
    // `message` is the bounded, path-free text the footer shows.
    struct LaunchDecision {
        bool allowed = false;
        QString reason;
        QString message;
        QString program;      // absolute and canonical; only when allowed
        QStringList arguments;

        bool isValid() const { return allowed && !program.isEmpty(); }
    };

    explicit LauncherBackend(QObject *parent = nullptr);

    bool active() const { return m_active; }
    int count() const { return m_entries.size(); }
    bool empty() const { return m_entries.isEmpty(); }
    QString emptyMessage() const;
    // QML-facing shape: [{"appId": id, "title": name, "icon": icon}, ...].
    // The Exec line and the launch intent are deliberately absent.
    QVariantList applications() const { return m_applications; }
    QVector<Entry> entries() const { return m_entries; }
    LaunchIntent launchIntent(const QString &appId) const;

    bool launchEnabled() const { return m_launchEnabled; }
    void setLaunchEnabled(bool enabled);
    bool launching() const { return m_launching; }
    QString launchMessage() const { return m_launchMessage; }

    // Caller directories have the highest precedence, in the order given.
    // They are followed by $XDG_DATA_HOME/applications and every
    // $XDG_DATA_DIRS entry (or /usr/local/share:/usr/share when unset).
    // Returns the number of usable entries; zero is a reported, valid result.
    Q_INVOKABLE int refresh(const QStringList &applicationDirs = QStringList());

    // Pure scan over explicit roots. Caller directories are used verbatim;
    // XDG data directories receive an "applications" child. Presentation
    // order is ascending desktop file id, never directory iteration order.
    static QVector<Entry> discover(const QStringList &applicationDirs,
                                   const QStringList &xdgDataDirs);
    // One bounded desktop entry. False means skip, never that the scan fails.
    static bool parseEntry(const QByteArray &data, Entry *out);

    // Pure policy for one already-parsed launch intent. Reads nothing, resolves
    // nothing and starts nothing: `prefixes` are the trusted program
    // directories the caller already sanitised. Every refusal is a fixed
    // reason code; nothing of the Exec line is ever echoed back.
    static LaunchDecision evaluate(const LaunchIntent &intent, bool enabled,
                                   const QStringList &prefixes);
    // Gate this catalogue entry: refuses while another launch is in flight,
    // when the host has not enabled launching, when the app id is unknown, and
    // whenever evaluate() refuses. Resolution is a read-only filesystem walk.
    LaunchDecision resolve(const QString &appId) const;

    // The launcher's only spawn. True only when the OS accepted the request;
    // a refusal or failure publishes a bounded reason on launchMessage().
    Q_INVOKABLE bool launch(const QString &appId);

    // Test seams. The terminal table mirrors
    // TerminalBackend::orderedProgramNames() on purpose: LauncherBackend stays
    // compilable on its own, exactly as the Files and Terminal probes
    // deliberately keep their own copy of the directory table.
    static QStringList terminalPrograms();
    static QStringList shellInterpreters();
    static QStringList execWrappers();
    // $PATH split on the platform separator; empty and relative entries are
    // dropped, directories are canonicalised and de-duplicated, and the fixed
    // standard bin directories are the fallback when PATH is unusable.
    static QStringList trustedPrefixes();

signals:
    void changed();
    void launchEnabledChanged();
    void launchStateChanged();

private:
    QString titleFor(const QString &appId) const;
    bool m_active = false;
    bool m_launchEnabled = false;
    bool m_launching = false;
    QString m_launchMessage;
    QVector<Entry> m_entries;
    QVariantList m_applications;
};
