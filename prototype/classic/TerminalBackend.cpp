#include "TerminalBackend.h"

#include <QDebug>
#include <QDir>
#include <QFileInfo>
#include <QProcess>

namespace {

// Fixed standard locations, consulted only when PATH is unusable. Never the
// process working directory: a relative or empty PATH entry is skipped so a
// stray "./konsole" in the current folder can never be picked up. Same table as
// FileManagerBackend, deliberately duplicated rather than shared so each
// filesystem walk stays reviewable on its own.
const char *const kFallbackDirectories[] = {
    "/usr/local/bin", "/usr/bin", "/bin", "/usr/games",
};

QString joinNames(const QStringList &names)
{
    return names.join(QLatin1String(", "));
}

}  // namespace

TerminalBackend::TerminalBackend(bool enabled, QObject *parent)
    : QObject(parent), m_enabled(enabled) {}

// Explicit, ordered probe. Plasma 6's default terminal comes first, then the
// terminals a desktop user would expect, ending with the Debian alternatives
// symlink. Only these fixed names are ever resolved.
QList<TerminalBackend::Candidate> TerminalBackend::candidates()
{
    static const QList<Candidate> table = {
        { QStringLiteral("konsole") },
        { QStringLiteral("gnome-terminal") },
        { QStringLiteral("kgx") },
        { QStringLiteral("xfce4-terminal") },
        { QStringLiteral("mate-terminal") },
        { QStringLiteral("lxterminal") },
        { QStringLiteral("tilix") },
        { QStringLiteral("kitty") },
        { QStringLiteral("alacritty") },
        { QStringLiteral("terminology") },
        { QStringLiteral("xterm") },
        { QStringLiteral("x-terminal-emulator") },
    };
    return table;
}

QStringList TerminalBackend::orderedProgramNames()
{
    QStringList names;
    for (const Candidate &candidate : candidates())
        names.append(candidate.program);
    return names;
}

QStringList TerminalBackend::searchDirectories()
{
    QStringList directories;
    const QString raw = qEnvironmentVariable("PATH");
    const auto entries = raw.split(QDir::listSeparator(), Qt::SkipEmptyParts);
    for (const QString &entry : entries) {
        const QString trimmed = entry.trimmed();
        // Relative, empty and unreadable entries are not searched at all.
        if (trimmed.isEmpty() || !QDir::isAbsolutePath(trimmed))
            continue;
        const QString canonical = QDir(trimmed).canonicalPath();
        if (canonical.isEmpty() || directories.contains(canonical))
            continue;
        directories.append(canonical);
    }
    if (directories.isEmpty()) {
        for (const char *directory : kFallbackDirectories) {
            const QString candidate = QString::fromLatin1(directory);
            if (QDir(candidate).exists())
                directories.append(candidate);
        }
    }
    return directories;
}

QStringList TerminalBackend::fileNamesFor(const QString &program)
{
    QStringList names{program};
#ifdef Q_OS_WIN
    // The probe is deployed on Linux; the native suffixes keep the same
    // contract testable on a Windows build host.
    for (const char *suffix : {".exe", ".bat", ".cmd", ".com"})
        names.append(program + QLatin1String(suffix));
#endif
    return names;
}

QString TerminalBackend::resolveProgram(const QStringList &directories,
                                        const QString &program,
                                        bool *presentButNotExecutable)
{
    for (const QString &directory : directories) {
        for (const QString &name : fileNamesFor(program)) {
            const QString path = directory + QLatin1Char('/') + name;
            const QFileInfo info(path);
            if (!info.exists() || info.isDir())
                continue;
            if (info.isFile() && info.isExecutable()) {
                const QString canonical = info.canonicalFilePath();
                if (canonical.isEmpty())
                    continue;
                return canonical;
            }
            // A matching name that cannot be executed is reported, never used.
            if (presentButNotExecutable)
                *presentButNotExecutable = true;
        }
    }
    return QString();
}

TerminalBackend::Probe TerminalBackend::probeFirst()
{
    Probe result;
    const QStringList directories = searchDirectories();
    for (const Candidate &candidate : candidates()) {
        Probe entry;
        entry.program = candidate.program;
        entry.path = resolveProgram(directories, candidate.program,
                                    &entry.presentButNotExecutable);
        if (!entry.path.isEmpty()) {
            entry.presentButNotExecutable = false;
            return entry;
        }
        // Keep the first name-level miss so reason() can report it by name.
        if (entry.presentButNotExecutable && !result.presentButNotExecutable)
            result = entry;
    }
    return result;
}

bool TerminalBackend::available() const
{
    if (!m_enabled)
        return false;
    return !probeFirst().path.isEmpty();
}

QString TerminalBackend::backendLabel() const
{
    if (!m_enabled)
        return QString();
    const Probe probe = probeFirst();
    return probe.path.isEmpty() ? QString() : probe.program;
}

QStringList TerminalBackend::probedNames() const
{
    return orderedProgramNames();
}

QString TerminalBackend::reason() const
{
    // A failed attempt explains itself, not the current state of the probe:
    // "Terminal backend ready: konsole" under "Terminal unavailable" told the
    // person two contradictory things at once.
    if (!m_lastFailure.isEmpty())
        return m_lastFailure;
    return statusReason();
}

QString TerminalBackend::statusReason() const
{
    if (!m_enabled) {
        return QStringLiteral(
            "Terminal launching is disabled; restart with --enable-system-apps");
    }
    const Probe found = probeFirst();
    if (!found.path.isEmpty())
        return QStringLiteral("Terminal backend ready: %1").arg(found.program);
    QString reason = QStringLiteral(
        "No terminal program found; probed %1 on PATH")
        .arg(joinNames(orderedProgramNames()));
    // Name-level miss only; the directory it was seen in is never shown.
    if (found.presentButNotExecutable) {
        reason += QStringLiteral("; %1 is present but not executable")
                      .arg(found.program);
    }
    return reason;
}

bool TerminalBackend::open()
{
    m_lastFailure.clear();
    if (!m_enabled) {
        qWarning() << "CANOPY_TERMINAL_DISABLED";
        m_lastFailure = QStringLiteral(
            "Terminal launching is disabled; restart with --enable-system-apps");
        return false;
    }
    const Probe found = probeFirst();
    if (found.path.isEmpty()) {
        qWarning() << "CANOPY_TERMINAL_UNAVAILABLE";
        m_lastFailure = statusReason();
        return false;
    }
    // Absolute resolved program + empty argv list + no shell. Detached so the
    // desktop never waits on the terminal.
    const bool started = QProcess::startDetached(found.path, QStringList());
    if (!started) {
        qWarning() << "CANOPY_TERMINAL_LAUNCH_FAILED";
        // The probe *found* a real executable; what failed is the spawn. Say
        // that, never "no terminal program found".
        m_lastFailure = QStringLiteral(
            "%1 is installed but could not be started").arg(found.program);
        return false;
    }
    qInfo() << "CANOPY_TERMINAL_LAUNCH_REQUESTED" << found.program;
    return true;
}
