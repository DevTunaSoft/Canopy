#include "TaskbarModel.h"

#include <QModelIndex>
#include <QVariantMap>

// The three bounds are the values pinned by tests/test_red02_taskbar_wiring.py
// and by tools/shell_packs/modern/ui/Main.qml. They are repeated here only as
// in-memory guards: no pin file, QSettings, daemon or desktop observation.

TaskbarModel::TaskbarModel(QObject *parent) : QAbstractListModel(parent)
{
    // Synthetic seed data so the compiled window and the self-test have a real
    // model to render. It is not a snapshot of the host's window list.
    QVariantList windows;
    QVariantMap terminal;
    terminal.insert(QStringLiteral("appId"), QStringLiteral("terminal"));
    terminal.insert(QStringLiteral("label"), QStringLiteral("Terminal"));
    windows.append(terminal);
    QVariantMap files = terminal;
    files.insert(QStringLiteral("appId"), QStringLiteral("files"));
    files.insert(QStringLiteral("label"), QStringLiteral("Files"));
    windows.append(files);
    QVariantMap browser = terminal;
    browser.insert(QStringLiteral("appId"), QStringLiteral("browser"));
    browser.insert(QStringLiteral("label"), QStringLiteral("Browser"));
    windows.append(browser);
    m_hostWindows = windows;
    m_pinnedApps = QStringList{QStringLiteral("terminal"), QStringLiteral("files")};
}

QVector<TaskbarModel::Entry> TaskbarModel::entries() const
{
    QVector<Entry> result;
    QHash<QString, int> byApp;
    for (const QVariant &value : m_hostWindows) {
        const QVariantMap window = value.toMap();
        const QString appId = window.value(QStringLiteral("appId")).toString();
        if (appId.isEmpty())
            continue;
        auto it = byApp.constFind(appId);
        if (it == byApp.constEnd()) {
            Entry entry;
            entry.appId = appId;
            entry.label = window.value(QStringLiteral("label"), appId).toString();
            byApp.insert(appId, result.size());
            result.append(entry);
            it = byApp.constFind(appId);
        }
        Entry &entry = result[*it];
        entry.running += 1;
    }
    for (const QString &appId : m_pinnedApps) {
        auto it = byApp.constFind(appId);
        if (it == byApp.constEnd()) {
            Entry entry;
            entry.appId = appId;
            entry.label = appId;
            entry.pinned = true;
            byApp.insert(appId, result.size());
            result.append(entry);
        } else {
            result[*it].pinned = true;
        }
    }
    QVector<Entry> ordered;
    ordered.reserve(result.size());
    for (const QString &appId : m_pinnedApps) {
        const auto it = byApp.constFind(appId);
        if (it != byApp.constEnd())
            ordered.append(result[*it]);
    }
    for (const Entry &entry : result) {
        if (!entry.pinned)
            ordered.append(entry);
    }
    for (Entry &entry : ordered)
        entry.badge = entry.running >= badgeThreshold() ? entry.running : 0;
    return ordered;
}

int TaskbarModel::rowCount(const QModelIndex &parent) const
{
    if (parent.isValid())
        return 0;
    return entries().size();
}

QVariant TaskbarModel::data(const QModelIndex &index, int role) const
{
    if (!index.isValid() || index.row() < 0)
        return QVariant();
    const QVector<Entry> model = entries();
    if (index.row() >= model.size())
        return QVariant();
    const Entry &entry = model.at(index.row());
    switch (role) {
    case AppIdRole: return entry.appId;
    case LabelRole: return entry.label;
    case RunningRole: return entry.running;
    case PinnedRole: return entry.pinned;
    case BadgeRole: return entry.badge;
    default: return QVariant();
    }
}

QHash<int, QByteArray> TaskbarModel::roleNames() const
{
    QHash<int, QByteArray> names;
    names.insert(AppIdRole, "appId");
    names.insert(LabelRole, "label");
    names.insert(RunningRole, "running");
    names.insert(PinnedRole, "pinned");
    names.insert(BadgeRole, "badge");
    return names;
}

void TaskbarModel::beginModelReset()
{
    beginResetModel();
}

void TaskbarModel::endModelReset()
{
    endResetModel();
    emit modelChanged();
}

void TaskbarModel::setHostWindows(const QVariantList &windows)
{
    beginModelReset();
    m_hostWindows = windows;
    endModelReset();
    emit hostWindowsChanged();
}

void TaskbarModel::setPinnedApps(const QStringList &apps)
{
    beginModelReset();
    m_pinnedApps = apps.mid(0, maxPins());
    endModelReset();
    emit pinnedAppsChanged();
}

void TaskbarModel::setOverflowOpen(bool open)
{
    if (m_overflowOpen == open)
        return;
    m_overflowOpen = open;
    emit overflowOpenChanged();
}

int TaskbarModel::entryCount() const
{
    return entries().size();
}

int TaskbarModel::overflowCount() const
{
    return qMax(0, entryCount() - visibleCapacity());
}

bool TaskbarModel::activate(const QString &appId)
{
    if (appId.isEmpty())
        return false;
    m_activationRequest = appId;
    emit activationRequestChanged();
    return true;
}

bool TaskbarModel::pin(const QString &appId)
{
    if (appId.isEmpty() || m_pinnedApps.contains(appId)
            || m_pinnedApps.size() >= maxPins())
        return false;
    beginModelReset();
    m_pinnedApps.append(appId);
    endModelReset();
    emit pinnedAppsChanged();
    return true;
}

bool TaskbarModel::unpin(const QString &appId)
{
    const int at = m_pinnedApps.indexOf(appId);
    if (at < 0)
        return false;
    beginModelReset();
    m_pinnedApps.removeAt(at);
    endModelReset();
    emit pinnedAppsChanged();
    return true;
}

bool TaskbarModel::reorder(int from, int to)
{
    if (from < 0 || to < 0 || from >= m_pinnedApps.size()
            || to >= m_pinnedApps.size())
        return false;
    beginModelReset();
    m_pinnedApps.move(from, to);
    endModelReset();
    emit pinnedAppsChanged();
    return true;
}

bool TaskbarModel::setDensity(const QString &value)
{
    if (value != QStringLiteral("compact") && value != QStringLiteral("comfortable")
            && value != QStringLiteral("roomy"))
        return false;
    m_density = value;
    emit densityChanged();
    return true;
}

bool TaskbarModel::setPosition(const QString &value)
{
    if (value != QStringLiteral("bottom") && value != QStringLiteral("top")
            && value != QStringLiteral("left") && value != QStringLiteral("right"))
        return false;
    m_position = value;
    emit positionChanged();
    return true;
}

bool TaskbarModel::setAppearance(const QString &value)
{
    if (value != QStringLiteral("system") && value != QStringLiteral("light")
            && value != QStringLiteral("dark"))
        return false;
    m_appearance = value;
    emit appearanceChanged();
    return true;
}

bool TaskbarModel::restoreDefaults()
{
    setDensity(QStringLiteral("comfortable"));
    setPosition(QStringLiteral("bottom"));
    setAppearance(QStringLiteral("system"));
    setOverflowOpen(false);
    return true;
}
