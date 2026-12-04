#include "LauncherBackend.h"

#include <QDir>
#include <QDebug>
#include <QFile>
#include <QFileInfo>
#include <QSet>
#include <QStringDecoder>
#include <QVariantMap>

#include <algorithm>

namespace {

constexpr int MaxPathChars = 4096;
constexpr int MaxFileNameChars = 256;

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
