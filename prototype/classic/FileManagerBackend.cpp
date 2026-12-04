#include "FileManagerBackend.h"

#include <QDebug>
#include <QDir>
#include <QFileInfo>
#include <QProcess>

namespace {

// Fixed standard locations, consulted only when PATH is unusable. Never the
// process working directory: a relative or empty PATH entry is skipped so a
// stray "./dolphin" in the current folder can never be picked up.
const char *const kFallbackDirectories[] = {
    "/usr/local/bin", "/usr/bin", "/bin", "/usr/games",
};

QString joinNames(const QStringList &names)
{
    return names.join(QLatin1String(", "));
}

}  // namespace

FileManagerBackend::FileManagerBackend(bool enabled, QObject *parent)
    : QObject(parent), m_enabled(enabled) {}

// Explicit, ordered probe. Dolphin first: it is the Plasma 6 default and the
// exact backend the reported dead end was hiding. Everything after it is an
// installed-binary fallback in the order a desktop user would expect, ending
// with the generic xdg-open handler that only needs a directory argument.
QList<FileManagerBackend::Candidate> FileManagerBackend::candidates()
{
    static const QList<Candidate> table = {
        {QStringLiteral("dolphin"), QStringLiteral("Dolphin"), false},
        {QStringLiteral("nautilus"), QStringLiteral("Files"), false},
        {QStringLiteral("nemo"), QStringLiteral("Files"), false},
        {QStringLiteral("thunar"), QStringLiteral("Thunar"), false},
        {QStringLiteral("caja"), QStringLiteral("Caja"), false},
        {QStringLiteral("pcmanfm-qt"), QStringLiteral("PCManFM-Qt"), false},
        {QStringLiteral("pcmanfm"), QStringLiteral("PCManFM"), false},
        {QStringLiteral("spacefm"), QStringLiteral("SpaceFM"), false},
        {QStringLiteral("xdg-open"), QStringLiteral("system file manager"), true},
    };
    return table;
}

QStringList FileManagerBackend::orderedProgramNames()
{
    QStringList names;
    for (const Candidate &candidate : candidates())
        names.append(candidate.program);
    return names;
}

QStringList FileManagerBackend::searchDirectories()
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

QStringList FileManagerBackend::fileNamesFor(const QString &program)
{
    QStringList names{program};
#ifdef Q_OS_WIN
    // The probe is deployed on Linux, but keeping the same contract testable on
    // a Windows build host needs the native executable suffixes.
    for (const char *suffix : {".exe", ".bat", ".cmd", ".com"})
        names.append(program + QLatin1String(suffix));
#endif
    return names;
}

QString FileManagerBackend::resolveProgram(const QStringList &directories,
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

QList<FileManagerBackend::Probe> FileManagerBackend::probe() const
{
    QList<Probe> probes;
    const QStringList directories = searchDirectories();
    for (const Candidate &candidate : candidates()) {
        Probe entry;
        entry.program = candidate.program;
        entry.label = candidate.label;
        entry.path = resolveProgram(directories, candidate.program,
                                    &entry.presentButNotExecutable);
        probes.append(entry);
    }
    return probes;
}

bool FileManagerBackend::available() const
{
    if (!m_enabled)
        return false;
    for (const Probe &entry : probe()) {
        if (!entry.path.isEmpty())
            return true;
    }
    return false;
}

QString FileManagerBackend::backendLabel() const
{
    if (!m_enabled)
        return QString();
    for (const Probe &entry : probe()) {
        if (!entry.path.isEmpty())
            return entry.label;
    }
    return QString();
}

QStringList FileManagerBackend::probedNames() const
{
    return orderedProgramNames();
}

QString FileManagerBackend::reason() const
{
    if (!m_enabled) {
        return QStringLiteral(
            "File manager launching is disabled; restart with --enable-system-apps");
    }
    const QList<Probe> probes = probe();
    for (const Probe &entry : probes) {
        if (!entry.path.isEmpty()) {
            return QStringLiteral("File manager backend ready: %1").arg(entry.label);
        }
    }
    QString reason = QStringLiteral(
        "No file manager backend found; probed %1 on PATH")
        .arg(joinNames(orderedProgramNames()));
    // Name a name-level miss only; the directory it was seen in is never shown.
    for (const Probe &entry : probes) {
        if (entry.presentButNotExecutable) {
            reason += QStringLiteral("; %1 is present but not executable")
                          .arg(entry.program);
            break;
        }
    }
    return reason;
}

bool FileManagerBackend::open()
{
    if (!m_enabled) {
        qWarning() << "CANOPY_FILE_MANAGER_DISABLED";
        return false;
    }
    QString program;
    bool needsDirectory = false;
    for (const Candidate &candidate : candidates()) {
        const QString resolved = resolveProgram(searchDirectories(),
                                                candidate.program, nullptr);
        if (resolved.isEmpty())
            continue;
        program = resolved;
        needsDirectory = candidate.needsDirectory;
        break;
    }
    if (program.isEmpty()) {
        qWarning() << "CANOPY_FILE_MANAGER_UNAVAILABLE";
        return false;
    }
    QStringList arguments;
    if (needsDirectory) {
        // The target is the process's own home directory, computed here: no
        // QML property, path, URL or search text ever becomes an argument.
        const QFileInfo home(QDir::homePath());
        if (!home.isAbsolute() || !home.isDir() || !home.isReadable()) {
            qWarning() << "CANOPY_FILE_MANAGER_HOME_UNAVAILABLE";
            return false;
        }
        arguments.append(home.canonicalFilePath());
    }
    // Absolute resolved program + argv list + no shell. Detached so the Files
    // window never waits on the file manager.
    const bool started = QProcess::startDetached(program, arguments);
    if (!started) {
        qWarning() << "CANOPY_FILE_MANAGER_LAUNCH_FAILED";
        return false;
    }
    qInfo() << "CANOPY_FILE_MANAGER_LAUNCH_REQUESTED" << QFileInfo(program).fileName();
    return true;
}
