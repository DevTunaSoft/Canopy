#include "LauncherBackend.h"

#include <QDir>
#include <QDebug>
#include <QFile>
#include <QFileInfo>
#include <QProcess>
#include <QSet>
#include <QStringDecoder>
#include <QVariantMap>

#include <algorithm>

namespace {

constexpr int MaxPathChars = 4096;
constexpr int MaxFileNameChars = 256;

// Same fixed standard locations the Terminal and Files probes fall back to.
// Never the process working directory: relative and empty PATH entries are
// dropped, so a stray "./app" in the current folder can never be picked up.
const char *const kFallbackDirectories[] = {
    "/usr/local/bin", "/usr/bin", "/bin", "/usr/games",
};

// Absolute, bounded and free of control characters and ".." components.
bool validPath(const QString &path)
{
    if (path.isEmpty() || path.size() > MaxPathChars
        || !QDir::isAbsolutePath(path))
        return false;
    QString component;
    for (int i = 0; i <= path.size(); ++i) {
        const bool separator = i == path.size()
            || path.at(i) == QLatin1Char('/') || path.at(i) == QLatin1Char('\\');
        if (!separator) {
            const QChar character = path.at(i);
            const ushort code = character.unicode();
            if (character.isSurrogate() || code < 0x20 || code == 0x7f)
                return false;
            component.append(character);
            continue;
        }
        if (component == QLatin1String(".."))
            return false;
        component.clear();
    }
    return true;
}

// Display/launch text: non-empty, bounded, no control or line-separator
// scalars. Non-ASCII is deliberately allowed.
bool validText(const QString &text, int maxChars)
{
    if (text.isEmpty() || text.size() > maxChars)
        return false;
    for (const QChar character : text) {
        const ushort code = character.unicode();
        if (character.isSurrogate() || code < 0x20 || code == 0x7f
            || code == 0x2028 || code == 0x2029)
            return false;
    }
    return true;
}

bool parseBoolean(const QString &value, bool *out)
{
    if (!out)
        return false;
    if (value == QLatin1String("true")) {
        *out = true;
        return true;
    }
    if (value == QLatin1String("false")) {
        *out = false;
        return true;
    }
    return false;
}

// Desktop Entry Exec quoting: whitespace separates tokens, double quotes
// group them, backslash escapes only " ` $ and \ inside those quotes.
// Field codes are dropped; the raw line is never retained.
bool splitExec(const QString &raw, LauncherBackend::LaunchIntent *out)
{
    if (!out || raw.isEmpty() || raw.size() > LauncherBackend::MaxValueChars)
        return false;
    QStringList tokens;
    QString token;
    bool inQuote = false;
    bool tokenStarted = false;
    for (int i = 0; i < raw.size(); ++i) {
        const QChar character = raw.at(i);
        if (inQuote) {
            if (character == QLatin1Char('\\')) {
                if (++i >= raw.size())
                    return false;
                const QChar escaped = raw.at(i);
                if (escaped != QLatin1Char('"') && escaped != QLatin1Char('\\')
                    && escaped != QLatin1Char('$') && escaped != QLatin1Char('`'))
                    return false;
                token.append(escaped);
            } else if (character == QLatin1Char('"')) {
                inQuote = false;
            } else {
                token.append(character);
            }
            tokenStarted = true;
        } else if (character == QLatin1Char('"')) {
            inQuote = true;
            tokenStarted = true;
        } else if (character == QLatin1Char('\\')) {
            if (++i >= raw.size())
                return false;
            token.append(raw.at(i));
            tokenStarted = true;
        } else if (character.isSpace()) {
            if (tokenStarted) {
                tokens.append(token);
                token.clear();
                tokenStarted = false;
            }
        } else {
            token.append(character);
            tokenStarted = true;
        }
    }
    if (inQuote)
        return false;
    if (tokenStarted)
        tokens.append(token);

    QStringList argv;
    for (const QString &candidate : tokens) {
        if (candidate == QLatin1String("%%")) {
            argv.append(QStringLiteral("%"));
            continue;
        }
        if (candidate.startsWith(QLatin1Char('%'))) {
            static const QString codes = QStringLiteral("fFuUidDnNickvm");
            if (candidate.size() != 2
                || !codes.contains(candidate.at(1)))
                return false;
            continue;
        }
        argv.append(candidate);
    }
    if (argv.isEmpty() || argv.size() > LauncherBackend::MaxExecTokens)
        return false;
    out->program = argv.takeFirst();
    out->arguments = argv;
    return out->isValid();
}

// Shell syntax inside one parsed argv token. splitExec() already turned the
// Exec line into literal arguments, so a pipe, redirect, command separator,
// command substitution or variable reference means the entry expected a shell
// to interpret it. Such an entry is refused, never passed to /bin/sh.
bool hasShellSyntax(const QString &token)
{
    static const QString forbidden = QStringLiteral("|&;<>`$");
    for (const QChar character : token) {
        if (forbidden.contains(character))
            return true;
        const ushort code = character.unicode();
        if (code < 0x20 || code == 0x7f)
            return true;
    }
    return false;
}

// True only for a path strictly inside `prefix`. Both sides are cleaned
// first, so "/usr/bin/../bin/app" cannot claim to sit in "/usr/bin" by text.
bool underPrefix(const QString &path, const QString &prefix)
{
    if (path.isEmpty() || prefix.isEmpty())
        return false;
    QString root = QDir::cleanPath(prefix);
    while (root.endsWith(QLatin1Char('/')))
        root.chop(1);
    const QString candidate = QDir::cleanPath(path);
    if (candidate.size() <= root.size() + 1)
        return false;
    if (candidate.at(root.size()) != QLatin1Char('/'))
        return false;
    const QString head = candidate.left(root.size());
#ifdef Q_OS_WIN
    return head.compare(root, Qt::CaseInsensitive) == 0;
#else
    return head == root;
#endif
}

QStringList candidateFileNames(const QString &program)
{
    QStringList names{program};
#ifdef Q_OS_WIN
    // The launcher is deployed on Linux; the native suffixes keep the same
    // resolution contract testable on a Windows build host, exactly as the
    // Files and Terminal probes do.
    for (const char *suffix : {".exe", ".bat", ".cmd", ".com"})
        names.append(program + QLatin1String(suffix));
#endif
    return names;
}

// A display title for one bounded sentence: never a path, never unbounded.
QString displayTitle(const QString &title)
{
    const QString trimmed = title.trimmed();
    if (trimmed.isEmpty())
        return QStringLiteral("This application");
    if (trimmed.size() <= LauncherBackend::MaxDisplayTitleChars)
        return trimmed;
    return trimmed.left(LauncherBackend::MaxDisplayTitleChars - 1) + QChar(0x2026);
}

QString boundedMessage(QString text)
{
    if (text.size() > LauncherBackend::MaxLaunchMessageChars)
        text = text.left(LauncherBackend::MaxLaunchMessageChars - 1)
            + QChar(0x2026);
    return text;
}

// Fixed reason code -> fixed sentence. Nothing from the Exec line, no path and
// no argv element is ever interpolated.
QString messageFor(const QString &reason, const QString &title)
{
    const QString name = displayTitle(title);
    if (reason == QLatin1String("disabled"))
        return QStringLiteral("Application launching is disabled");
    if (reason == QLatin1String("unknown_application"))
        return QStringLiteral("This application is no longer available");
    if (reason == QLatin1String("no_launch_intent"))
        return boundedMessage(name + QStringLiteral(" has no launch command"));
    if (reason == QLatin1String("terminal_required"))
        return boundedMessage(name + QStringLiteral(" needs a terminal window"));
    if (reason == QLatin1String("shell_construct")
        || reason == QLatin1String("shell_interpreter"))
        return boundedMessage(name + QStringLiteral(" needs a shell to start"));
    if (reason == QLatin1String("exec_wrapper"))
        return boundedMessage(
            name + QStringLiteral(" asks the system to run another command"));
    if (reason == QLatin1String("too_many_arguments"))
        return boundedMessage(name + QStringLiteral(" has too many arguments"));
    if (reason == QLatin1String("invalid_argument"))
        return boundedMessage(name + QStringLiteral(" has an invalid launch command"));
    if (reason == QLatin1String("program_not_found"))
        return boundedMessage(name + QStringLiteral(" is not installed"));
    if (reason == QLatin1String("program_outside_prefix"))
        return boundedMessage(
            name + QStringLiteral(" is outside the trusted program folders"));
    if (reason == QLatin1String("program_not_executable"))
        return boundedMessage(name + QStringLiteral(" is not executable"));
    if (reason == QLatin1String("launch_failed"))
        return boundedMessage(name + QStringLiteral(" could not be started"));
    if (reason == QLatin1String("already_launching"))
        return boundedMessage(name + QStringLiteral(" is already launching"));
    return boundedMessage(name + QStringLiteral(" could not be launched"));
}

bool readEntryFile(const QString &path, QByteArray *data)
{
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly))
        return false;
    const qint64 size = file.size();
    if (size < 0 || size > LauncherBackend::MaxFileBytes)
        return false;
    *data = file.read(LauncherBackend::MaxFileBytes + 1);
    if (data->size() > LauncherBackend::MaxFileBytes)
        return false;
    return file.error() == QFile::NoError;
}

struct ScanState {
    QVector<LauncherBackend::Entry> entries;
    QSet<QString> seenIds;
    int budget = LauncherBackend::MaxScanEntries;
};

void collectRoot(const QString &root, const QString &relative, int depth,
                 ScanState *state)
{
    if (!state || depth > LauncherBackend::MaxDepth
        || state->budget <= 0
        || state->entries.size() >= LauncherBackend::MaxEntries)
        return;
    const QString directory = relative.isEmpty()
        ? root : root + QLatin1Char('/') + relative;
    QDir dir(directory);

    const QFileInfoList files = dir.entryInfoList(
        QStringList{QStringLiteral("*.desktop")},
        QDir::Files | QDir::NoDotAndDotDot, QDir::Name);
    int listed = 0;
    for (const QFileInfo &info : files) {
        if (++listed > LauncherBackend::MaxDirectoryEntries
            || --state->budget < 0)
            return;
        const QString fileName = info.fileName();
        if (fileName.isEmpty() || fileName.size() > MaxFileNameChars
            || !validText(fileName, MaxFileNameChars))
            continue;
        const QString path = relative.isEmpty()
            ? fileName : relative + QLatin1Char('/') + fileName;
        QString appId = path;
        appId.replace(QLatin1Char('/'), QLatin1Char('-'));
        if (appId.size() > MaxPathChars || state->seenIds.contains(appId))
            continue;
        // A higher-precedence id masks a lower one even when this file is
        // unreadable, malformed or filtered out.
        state->seenIds.insert(appId);
        if (state->entries.size() >= LauncherBackend::MaxEntries)
            continue;
        QByteArray data;
        if (!readEntryFile(info.absoluteFilePath(), &data))
            continue;
        LauncherBackend::Entry entry;
        if (!LauncherBackend::parseEntry(data, &entry))
            continue;
        entry.appId = appId;
        state->entries.append(entry);
    }

    const QFileInfoList subdirectories = dir.entryInfoList(
        QDir::Dirs | QDir::NoDotAndDotDot | QDir::NoSymLinks, QDir::Name);
    listed = 0;
    for (const QFileInfo &info : subdirectories) {
        if (++listed > LauncherBackend::MaxDirectoryEntries
            || --state->budget < 0)
            return;
        const QString name = info.fileName();
        if (name.isEmpty() || name.size() > MaxFileNameChars
            || !validText(name, MaxFileNameChars))
            continue;
        const QString child = relative.isEmpty()
            ? name : relative + QLatin1Char('/') + name;
        collectRoot(root, child, depth + 1, state);
    }
}

QStringList splitPathList(const QString &text)
{
    // XDG lists are colon-separated. A single leading letter followed by
    // '/' is a Windows drive, not a separator, so "C:/a:C:/b" stays two
    // absolute paths instead of becoming four unusable fragments.
    QStringList parts;
    int start = 0;
    for (int i = 0; i <= text.size(); ++i) {
        const bool end = i == text.size();
        if (!end && text.at(i) != QLatin1Char(':'))
            continue;
        if (!end) {
            const bool driveColon = i - start == 1
                && text.at(start).isLetter()
                && i + 1 < text.size()
                && (text.at(i + 1) == QLatin1Char('/')
                    || text.at(i + 1) == QLatin1Char('\\'));
            if (driveColon)
                continue;
        }
        const QString part = text.mid(start, i - start);
        if (!part.isEmpty())
            parts.append(part);
        start = i + 1;
    }
    return parts;
}

QStringList environmentPaths(const QByteArray &value)
{
    QStringList paths;
    const QStringList parts = splitPathList(QString::fromUtf8(value));
    for (const QString &part : parts) {
        if (validPath(part))
            paths.append(part);
    }
    return paths;
}

} // namespace

LauncherBackend::LauncherBackend(QObject *parent)
    : QObject(parent)
{
}

QString LauncherBackend::emptyMessage() const
{
    return QStringLiteral("No applications found");
}

LauncherBackend::LaunchIntent LauncherBackend::launchIntent(
    const QString &appId) const
{
    for (const Entry &entry : m_entries) {
        if (entry.appId == appId)
            return entry.intent;
    }
    return LaunchIntent();
}

int LauncherBackend::refresh(const QStringList &applicationDirs)
{
    QStringList dataDirs;
    const QByteArray dataHome = qgetenv("XDG_DATA_HOME");
    if (!dataHome.isEmpty())
        dataDirs.append(environmentPaths(dataHome));

    QStringList dataDirsFromEnvironment =
        environmentPaths(qgetenv("XDG_DATA_DIRS"));
    if (dataDirsFromEnvironment.isEmpty())
        dataDirsFromEnvironment
            << QStringLiteral("/usr/local/share") << QStringLiteral("/usr/share");
    dataDirs.append(dataDirsFromEnvironment);

    m_entries = discover(applicationDirs, dataDirs);
    m_applications.clear();
    m_applications.reserve(m_entries.size());
    for (const Entry &entry : m_entries) {
        QVariantMap row;
        row.insert(QStringLiteral("appId"), entry.appId);
        row.insert(QStringLiteral("title"), entry.name);
        if (!entry.icon.isEmpty())
            row.insert(QStringLiteral("icon"), entry.icon);
        m_applications.append(row);
    }
    m_active = true;
    // One bounded line: the count only, never an app id, title or Exec.
    qInfo().noquote() << "CANOPY_LAUNCHER_DISCOVERY_ENTRIES" << m_entries.size();
    emit changed();
    return m_entries.size();
}

QVector<LauncherBackend::Entry> LauncherBackend::discover(
    const QStringList &applicationDirs, const QStringList &xdgDataDirs)
{
    QStringList roots;
    QSet<QString> seenRoots;
    const auto addRoot = [&roots, &seenRoots](const QString &path) {
        if (roots.size() >= MaxRoots || !validPath(path))
            return;
        const QString cleaned = QDir::cleanPath(path);
        if (seenRoots.contains(cleaned))
            return;
        seenRoots.insert(cleaned);
        roots.append(cleaned);
    };
    for (const QString &directory : applicationDirs)
        addRoot(directory);
    for (const QString &directory : xdgDataDirs) {
        if (!validPath(directory))
            continue;
        addRoot(QDir(directory).filePath(QStringLiteral("applications")));
    }

    ScanState state;
    for (const QString &root : roots) {
        collectRoot(root, QString(), 0, &state);
        if (state.entries.size() >= MaxEntries || state.budget <= 0)
            break;
    }
    std::stable_sort(state.entries.begin(), state.entries.end(),
                     [](const Entry &a, const Entry &b) {
                         return a.appId < b.appId;
                     });
    return state.entries;
}

bool LauncherBackend::parseEntry(const QByteArray &data, Entry *out)
{
    if (!out || data.isEmpty() || data.size() > MaxFileBytes)
        return false;
    QStringDecoder decoder(QStringDecoder::Utf8);
    const QString text = decoder.decode(data);
    if (decoder.hasError())
        return false;

    bool inMainGroup = false;
    bool sawMainGroup = false;
    bool haveName = false;
    bool haveExec = false;
    bool haveType = false;
    bool hidden = false;
    bool noDisplay = false;
    bool terminal = false;
    QString type;
    QString name;
    QString exec;
    QString icon;
    QString workingDirectory;
    QSet<QString> seenKeys;

    const QStringList lines = text.split(QLatin1Char('\n'));
    for (QString line : lines) {
        if (line.endsWith(QLatin1Char('\r')))
            line.chop(1);
        if (line.trimmed().isEmpty() || line.startsWith(QLatin1Char('#')))
            continue;
        if (line.startsWith(QLatin1Char('['))) {
            if (!line.endsWith(QLatin1Char(']')))
                return false;
            const QString group = line.mid(1, line.size() - 2).trimmed();
            if (group.isEmpty())
                return false;
            inMainGroup = group == QLatin1String("Desktop Entry");
            if (inMainGroup)
                sawMainGroup = true;
            continue;
        }
        if (!inMainGroup)
            continue;
        const int equals = line.indexOf(QLatin1Char('='));
        if (equals <= 0)
            return false;
        const QString key = line.left(equals).trimmed();
        const QString value = line.mid(equals + 1).trimmed();
        if (key.isEmpty())
            return false;
        if (key.contains(QLatin1Char('[')))
            continue; // localized value: not the plain contract
        if (key != QLatin1String("Type") && key != QLatin1String("Name")
            && key != QLatin1String("Exec") && key != QLatin1String("Icon")
            && key != QLatin1String("Path") && key != QLatin1String("NoDisplay")
            && key != QLatin1String("Hidden") && key != QLatin1String("Terminal"))
            continue;
        if (seenKeys.contains(key))
            return false;
        seenKeys.insert(key);
        if (!value.isEmpty() && !validText(value, MaxValueChars))
            return false;
        if (key == QLatin1String("Type")) {
            type = value;
            haveType = true;
        } else if (key == QLatin1String("Name")) {
            name = value;
            haveName = true;
        } else if (key == QLatin1String("Exec")) {
            exec = value;
            haveExec = true;
        } else if (key == QLatin1String("Icon")) {
            icon = value;
        } else if (key == QLatin1String("Path")) {
            workingDirectory = value;
        } else if (key == QLatin1String("NoDisplay")) {
            if (!value.isEmpty() && !parseBoolean(value, &noDisplay))
                return false;
        } else if (key == QLatin1String("Hidden")) {
            if (!value.isEmpty() && !parseBoolean(value, &hidden))
                return false;
        } else if (key == QLatin1String("Terminal")) {
            if (!value.isEmpty() && !parseBoolean(value, &terminal))
                return false;
        }
    }

    if (!sawMainGroup || !haveName || !haveExec)
        return false;
    if (!validText(name, MaxNameChars))
        return false;
    if (haveType && type != QLatin1String("Application"))
        return false;
    if (hidden || noDisplay || terminal)
        return false;

    LaunchIntent intent;
    if (!splitExec(exec, &intent))
        return false;
    if (!workingDirectory.isEmpty()) {
        if (!validPath(workingDirectory))
            workingDirectory.clear();
    }
    if (!icon.isEmpty() && !validText(icon, MaxNameChars))
        icon.clear();

    out->name = name;
    out->icon = icon;
    out->intent = intent;
    out->intent.workingDirectory = workingDirectory;
    return true;
}

// ---- gated launch -------------------------------------------------------

void LauncherBackend::setLaunchEnabled(bool enabled)
{
    if (m_launchEnabled == enabled)
        return;
    m_launchEnabled = enabled;
    emit launchEnabledChanged();
}

QString LauncherBackend::titleFor(const QString &appId) const
{
    for (const Entry &entry : m_entries) {
        if (entry.appId == appId)
            return entry.name;
    }
    return QString();
}

// Exact mirror of TerminalBackend::orderedProgramNames(). A launcher tile that
// resolves to a terminal emulator would need a terminal to run its own
// command, so it is refused exactly like a Terminal=true entry.
QStringList LauncherBackend::terminalPrograms()
{
    return {QStringLiteral("konsole"), QStringLiteral("gnome-terminal"),
            QStringLiteral("kgx"), QStringLiteral("xfce4-terminal"),
            QStringLiteral("mate-terminal"), QStringLiteral("lxterminal"),
            QStringLiteral("tilix"), QStringLiteral("kitty"),
            QStringLiteral("alacritty"), QStringLiteral("terminology"),
            QStringLiteral("xterm"), QStringLiteral("x-terminal-emulator")};
}

// Programs whose whole job is to parse and run another command line.
QStringList LauncherBackend::shellInterpreters()
{
    return {QStringLiteral("sh"), QStringLiteral("bash"), QStringLiteral("dash"),
            QStringLiteral("zsh"), QStringLiteral("ksh"), QStringLiteral("mksh"),
            QStringLiteral("csh"), QStringLiteral("tcsh"), QStringLiteral("fish")};
}

// Programs that exist only to start a different program: an Exec that names
// one is asking for a second, ungated command line.
QStringList LauncherBackend::execWrappers()
{
    return {QStringLiteral("env"), QStringLiteral("xargs"),
            QStringLiteral("nohup"), QStringLiteral("setsid"),
            QStringLiteral("busybox"), QStringLiteral("script"),
            QStringLiteral("sudo"), QStringLiteral("pkexec"),
            QStringLiteral("su"), QStringLiteral("doas")};
}

QStringList LauncherBackend::trustedPrefixes()
{
    QStringList prefixes;
    const QString raw = qEnvironmentVariable("PATH");
    const auto entries = raw.split(QDir::listSeparator(), Qt::SkipEmptyParts);
    for (const QString &entry : entries) {
        const QString trimmed = entry.trimmed();
        // Relative, empty and unreadable entries are not trusted at all.
        if (trimmed.isEmpty() || !QDir::isAbsolutePath(trimmed))
            continue;
        const QString canonical = QDir(trimmed).canonicalPath();
        if (canonical.isEmpty() || prefixes.contains(canonical))
            continue;
        prefixes.append(canonical);
        if (prefixes.size() >= MaxSearchPrefixes)
            break;
    }
    if (prefixes.isEmpty()) {
        for (const char *directory : kFallbackDirectories) {
            const QString candidate = QString::fromLatin1(directory);
            if (QDir(candidate).exists())
                prefixes.append(candidate);
        }
    }
    return prefixes;
}

LauncherBackend::LaunchDecision LauncherBackend::evaluate(
    const LaunchIntent &intent, bool enabled, const QStringList &prefixes)
{
    LaunchDecision decision;
    const auto refuse = [&decision](const char *reason) {
        decision.allowed = false;
        decision.reason = QString::fromLatin1(reason);
        decision.message = messageFor(decision.reason, QString());
        decision.program.clear();
        decision.arguments.clear();
        return decision;
    };

    if (!enabled)
        return refuse("disabled");
    if (!intent.isValid())
        return refuse("no_launch_intent");
    if (intent.arguments.size() > MaxLaunchArguments)
        return refuse("too_many_arguments");

    const QString program = intent.program;
    if (program.isEmpty() || program.size() > MaxValueChars)
        return refuse("invalid_argument");

    // 1. The Exec must be argv data, never a command line: no pipe, redirect,
    //    separator, substitution or variable reference anywhere in argv.
    for (const QString &token : QStringList{program} + intent.arguments) {
        if (token.size() > MaxValueChars)
            return refuse("invalid_argument");
        if (hasShellSyntax(token))
            return refuse("shell_construct");
    }

    // 2. The program itself must not be a shell, an exec wrapper or a terminal.
    const QString name = QFileInfo(program).fileName().toLower();
    if (name.isEmpty())
        return refuse("invalid_argument");
    if (terminalPrograms().contains(name))
        return refuse("terminal_required");
    if (shellInterpreters().contains(name))
        return refuse("shell_interpreter");
    if (execWrappers().contains(name))
        return refuse("exec_wrapper");

    // 3. Resolve to a real executable inside a trusted prefix. An absolute
    //    path outside every prefix is refused even when it exists and is
    //    executable: the trusted prefixes are the permission surface.
    QString resolved;
    if (QDir::isAbsolutePath(program)) {
        if (!validPath(program))
            return refuse("invalid_argument");
        const QFileInfo info(program);
        if (!info.exists() || info.isDir())
            return refuse("program_not_found");
        if (!info.isFile() || !info.isExecutable())
            return refuse("program_not_executable");
        const QString canonical = info.canonicalFilePath();
        if (canonical.isEmpty())
            return refuse("program_not_found");
        bool inside = false;
        for (const QString &prefix : prefixes) {
            if (underPrefix(canonical, prefix)) {
                inside = true;
                break;
            }
        }
        if (!inside)
            return refuse("program_outside_prefix");
        resolved = canonical;
    } else {
        // A bare name is searched only inside the trusted prefixes; any other
        // relative form is refused instead of being resolved against the
        // working directory.
        if (program.contains(QLatin1Char('/')) || program.contains(QLatin1Char('\\')))
            return refuse("program_not_found");
        bool presentButNotExecutable = false;
        for (const QString &prefix : prefixes) {
            for (const QString &candidate : candidateFileNames(program)) {
                const QFileInfo info(prefix + QLatin1Char('/') + candidate);
                if (!info.exists() || info.isDir())
                    continue;
                if (!info.isFile() || !info.isExecutable()) {
                    presentButNotExecutable = true;
                    continue;
                }
                const QString canonical = info.canonicalFilePath();
                if (canonical.isEmpty() || !underPrefix(canonical, prefix))
                    continue;
                resolved = canonical;
                break;
            }
            if (!resolved.isEmpty())
                break;
        }
        if (resolved.isEmpty())
            return refuse(presentButNotExecutable ? "program_not_executable"
                                                  : "program_not_found");
    }

    // 4. Arguments are literal data, including empty ones and any quote the
    //    desktop entry escaped. The working directory from Path is not
    //    applied: the child inherits the host's, like the Terminal and Files
    //    backends, so no user-controlled path becomes a launch parameter.
    decision.allowed = true;
    decision.reason.clear();
    decision.message.clear();
    decision.program = resolved;
    decision.arguments = intent.arguments;
    return decision;
}

LauncherBackend::LaunchDecision LauncherBackend::resolve(const QString &appId) const
{
    LaunchDecision decision;
    if (m_launching) {
        decision.reason = QStringLiteral("already_launching");
        decision.message = messageFor(decision.reason, titleFor(appId));
        return decision;
    }
    if (!m_launchEnabled) {
        decision.reason = QStringLiteral("disabled");
        decision.message = messageFor(decision.reason, QString());
        return decision;
    }
    const Entry *entry = nullptr;
    for (const Entry &candidate : m_entries) {
        if (candidate.appId == appId) {
            entry = &candidate;
            break;
        }
    }
    if (!entry) {
        decision.reason = QStringLiteral("unknown_application");
        decision.message = messageFor(decision.reason, QString());
        return decision;
    }
    decision = evaluate(entry->intent, true, trustedPrefixes());
    if (!decision.allowed)
        decision.message = messageFor(decision.reason, entry->name);
    return decision;
}

bool LauncherBackend::launch(const QString &appId)
{
    if (m_launching) {
        // A second click while the first spawn is in flight. No state change:
        // the request already running owns launchMessage().
        qWarning() << "CANOPY_LAUNCHER_LAUNCH_REJECTED: already_launching";
        return false;
    }

    const LaunchDecision decision = resolve(appId);
    if (!decision.allowed) {
        m_launchMessage = decision.message;
        emit launchStateChanged();
        // The reason code only: never a path, an argv or the Exec text.
        qWarning() << "CANOPY_LAUNCHER_LAUNCH_REJECTED:" << decision.reason;
        return false;
    }

    m_launchMessage.clear();
    m_launching = true;
    // Published before the spawn: a reentrant click from a connected handler
    // sees launching() == true and is refused instead of starting a second
    // process.
    emit launchStateChanged();
    // The launcher's single spawn: absolute program, argv list, no shell.
    const bool started = QProcess::startDetached(decision.program,
                                                 decision.arguments);
    m_launching = false;
    if (!started) {
        m_launchMessage = messageFor(QStringLiteral("launch_failed"),
                                     titleFor(appId));
        emit launchStateChanged();
        qWarning() << "CANOPY_LAUNCHER_LAUNCH_FAILED";
        return false;
    }
    // No app id, title, path or argv in the log line.
    qInfo() << "CANOPY_LAUNCHER_LAUNCH_REQUESTED";
    emit launchStateChanged();
    return true;
}
