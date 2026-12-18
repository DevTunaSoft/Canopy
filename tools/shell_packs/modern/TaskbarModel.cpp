#include "TaskbarModel.h"

#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonValue>
#include <QRegularExpression>

#include <cmath>

namespace {
bool validAppId(const QString &appId)
{
    static const QRegularExpression pattern(
        QStringLiteral("^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"));
    return pattern.match(appId).hasMatch();
}
} // namespace

TaskbarModel::TaskbarModel(QObject *parent) : QAbstractListModel(parent) {}

int TaskbarModel::rowCount(const QModelIndex &parent) const
{
    return parent.isValid() ? 0 : m_pinned.size();
}

QVariant TaskbarModel::data(const QModelIndex &index, int role) const
{
    if (!index.isValid() || index.row() < 0 || index.row() >= m_pinned.size())
        return QVariant();
    const QString appId = m_pinned.at(index.row());
    switch (role) {
    case AppIdRole:
        return appId;
    case LabelRole:
        return labelFor(appId);
    case RunningRole:
        return runningFor(appId);
    case PinnedRole:
        return true;
    case BadgeRole: {
        const int running = runningFor(appId);
        return running >= groupBadgeThreshold() ? running : 0;
    }
    default:
        return QVariant();
    }
}

QHash<int, QByteArray> TaskbarModel::roleNames() const
{
    return {{AppIdRole, "appId"}, {LabelRole, "label"},
            {RunningRole, "running"}, {PinnedRole, "pinned"},
            {BadgeRole, "badge"}};
}

QVariantList TaskbarModel::hostWindows() const
{
    return m_windows;
}

QStringList TaskbarModel::pinnedApps() const
{
    return m_pinned;
}

QString TaskbarModel::activationRequest() const
{
    return m_activationRequest;
}

bool TaskbarModel::overflowOpen() const
{
    return m_overflowOpen;
}

QString TaskbarModel::density() const
{
    return m_density;
}

QString TaskbarModel::position() const
{
    return m_position;
}

QString TaskbarModel::appearance() const
{
    return m_appearance;
}

int TaskbarModel::maxPins() const
{
    return 64;
}

int TaskbarModel::visibleCapacity() const
{
    return 12;
}

int TaskbarModel::groupBadgeThreshold() const
{
    return 2;
}

QVariantMap TaskbarModel::badgeDocument() const
{
    return m_badgeDocument;
}

bool TaskbarModel::addWindow(const QString &appId, const QString &label)
{
    if (!validAppId(appId))
        return false;
    QVariantMap window;
    window.insert(QStringLiteral("appId"), appId);
    window.insert(QStringLiteral("label"), label.isEmpty() ? appId : label);
    m_windows.append(window);
    emit hostWindowsChanged();
    return true;
}

bool TaskbarModel::pin(const QString &appId)
{
    if (!validAppId(appId) || m_pinned.contains(appId)
        || m_pinned.size() >= maxPins())
        return false;
    beginInsertRows(QModelIndex(), m_pinned.size(), m_pinned.size());
    m_pinned.append(appId);
    endInsertRows();
    emit pinnedAppsChanged();
    return true;
}

bool TaskbarModel::unpin(const QString &appId)
{
    const int at = m_pinned.indexOf(appId);
    if (at < 0)
        return false;
    beginRemoveRows(QModelIndex(), at, at);
    m_pinned.removeAt(at);
    endRemoveRows();
    emit pinnedAppsChanged();
    return true;
}

bool TaskbarModel::reorder(int from, int to)
{
    if (from < 0 || to < 0 || from >= m_pinned.size() || to >= m_pinned.size())
        return false;
    beginResetModel();
    m_pinned.move(from, to);
    endResetModel();
    emit pinnedAppsChanged();
    return true;
}

bool TaskbarModel::activate(const QString &appId)
{
    if (appId.isEmpty())
        return false;
    m_activationRequest = appId;
    emit activationRequestChanged();
    return true;
}

bool TaskbarModel::reset()
{
    beginResetModel();
    m_windows.clear();
    m_pinned.clear();
    m_activationRequest.clear();
    m_overflowOpen = false;
    m_density = QStringLiteral("comfortable");
    m_position = QStringLiteral("bottom");
    m_appearance = QStringLiteral("system");
    m_badgeDocument.clear();
    endResetModel();
    emit hostWindowsChanged();
    emit pinnedAppsChanged();
    emit activationRequestChanged();
    emit overflowOpenChanged();
    emit settingsChanged();
    emit badgeDocumentChanged();
    return true;
}

bool TaskbarModel::setDensity(const QString &value)
{
    if (value != QStringLiteral("compact") && value != QStringLiteral("comfortable")
        && value != QStringLiteral("roomy"))
        return false;
    m_density = value;
    emit settingsChanged();
    return true;
}

bool TaskbarModel::setPosition(const QString &value)
{
    if (value != QStringLiteral("bottom") && value != QStringLiteral("top")
        && value != QStringLiteral("left") && value != QStringLiteral("right"))
        return false;
    m_position = value;
    emit settingsChanged();
    return true;
}

bool TaskbarModel::setAppearance(const QString &value)
{
    if (value != QStringLiteral("system") && value != QStringLiteral("light")
        && value != QStringLiteral("dark"))
        return false;
    m_appearance = value;
    emit settingsChanged();
    return true;
}

bool TaskbarModel::restoreDefaults()
{
    m_density = QStringLiteral("comfortable");
    m_position = QStringLiteral("bottom");
    m_appearance = QStringLiteral("system");
    emit settingsChanged();
    return true;
}

bool TaskbarModel::setBadgeDocument(const QString &json)
{
    QJsonParseError error;
    const QJsonDocument document = QJsonDocument::fromJson(json.toUtf8(), &error);
    if (error.error != QJsonParseError::NoError || !document.isObject())
        return false;
    const QJsonObject object = document.object();
    const QString status = object.value(QStringLiteral("status")).toString();
    if (status != QStringLiteral("ok") && status != QStringLiteral("absent")
        && status != QStringLiteral("stale"))
        return false;
    if (status == QStringLiteral("ok")) {
        const QJsonValue counts = object.value(QStringLiteral("counts"));
        if (!counts.isObject())
            return false;
        const QJsonObject countObject = counts.toObject();
        for (auto it = countObject.constBegin(); it != countObject.constEnd(); ++it) {
            if (!validAppId(it.key()) || !it.value().isDouble())
                return false;
            const double count = it.value().toDouble();
            if (count < 0 || std::floor(count) != count)
                return false;
        }
    }
    // A malformed document never clears the last valid one: fail closed.
    m_badgeDocument = object.toVariantMap();
    emit badgeDocumentChanged();
    return true;
}

QVariantMap TaskbarModel::badgeDocumentObject() const
{
    return m_badgeDocument;
}

QString TaskbarModel::labelFor(const QString &appId) const
{
    for (const QVariant &value : m_windows) {
        const QVariantMap window = value.toMap();
        if (window.value(QStringLiteral("appId")).toString() == appId)
            return window.value(QStringLiteral("label")).toString();
    }
    return appId;
}

int TaskbarModel::runningFor(const QString &appId) const
{
    int running = 0;
    for (const QVariant &value : m_windows) {
        if (value.toMap().value(QStringLiteral("appId")).toString() == appId)
            ++running;
    }
    return running;
}
