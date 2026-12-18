#pragma once

#include <QAbstractListModel>
#include <QHash>
#include <QVariantList>
#include <QVariantMap>
#include <QStringList>
#include <QtQmlIntegration/qqmlintegration.h>
#include <QtCore/qglobal.h>

// Bounded C++ host seam for the standalone Modern shell spike. It mirrors the
// shared window/pinned inputs and the persisted setting descriptors that the
// owned Main.qml already declares; it owns no second compositor, task service,
// timer, poller or durable pin store.
class Q_DECL_EXPORT TaskbarModel : public QAbstractListModel
{
    Q_OBJECT
    QML_ELEMENT

public:
    enum Role {
        AppIdRole = Qt::UserRole + 1,
        LabelRole,
        RunningRole,
        PinnedRole,
        BadgeRole
    };
    Q_ENUM(Role)

    explicit TaskbarModel(QObject *parent = nullptr);

    int rowCount(const QModelIndex &parent = QModelIndex()) const override;
    QVariant data(const QModelIndex &index, int role) const override;
    QHash<int, QByteArray> roleNames() const override;

    Q_PROPERTY(QVariantList hostWindows READ hostWindows NOTIFY hostWindowsChanged)
    Q_PROPERTY(QStringList pinnedApps READ pinnedApps NOTIFY pinnedAppsChanged)
    Q_PROPERTY(QString activationRequest READ activationRequest NOTIFY activationRequestChanged)
    Q_PROPERTY(bool overflowOpen READ overflowOpen NOTIFY overflowOpenChanged)
    Q_PROPERTY(QString density READ density NOTIFY settingsChanged)
    Q_PROPERTY(QString position READ position NOTIFY settingsChanged)
    Q_PROPERTY(QString appearance READ appearance NOTIFY settingsChanged)
    Q_PROPERTY(int maxPins READ maxPins CONSTANT)
    Q_PROPERTY(int visibleCapacity READ visibleCapacity CONSTANT)
    Q_PROPERTY(int groupBadgeThreshold READ groupBadgeThreshold CONSTANT)
    Q_PROPERTY(QVariantMap badgeDocument READ badgeDocument NOTIFY badgeDocumentChanged)

    QVariantList hostWindows() const;
    QStringList pinnedApps() const;
    QString activationRequest() const;
    bool overflowOpen() const;
    QString density() const;
    QString position() const;
    QString appearance() const;
    int maxPins() const;
    int visibleCapacity() const;
    int groupBadgeThreshold() const;
    QVariantMap badgeDocument() const;

    Q_INVOKABLE bool addWindow(const QString &appId, const QString &label);
    Q_INVOKABLE bool pin(const QString &appId);
    Q_INVOKABLE bool unpin(const QString &appId);
    Q_INVOKABLE bool reorder(int from, int to);
    Q_INVOKABLE bool activate(const QString &appId);
    Q_INVOKABLE bool reset();
    Q_INVOKABLE bool setDensity(const QString &value);
    Q_INVOKABLE bool setPosition(const QString &value);
    Q_INVOKABLE bool setAppearance(const QString &value);
    Q_INVOKABLE bool restoreDefaults();
    Q_INVOKABLE bool setBadgeDocument(const QString &json);
    Q_INVOKABLE QVariantMap badgeDocumentObject() const;

signals:
    void hostWindowsChanged();
    void pinnedAppsChanged();
    void activationRequestChanged();
    void overflowOpenChanged();
    void settingsChanged();
    void badgeDocumentChanged();

private:
    QString labelFor(const QString &appId) const;
    int runningFor(const QString &appId) const;

    QVariantList m_windows;
    QStringList m_pinned;
    QString m_activationRequest;
    bool m_overflowOpen = false;
    QString m_density = QStringLiteral("comfortable");
    QString m_position = QStringLiteral("bottom");
    QString m_appearance = QStringLiteral("system");
    QVariantMap m_badgeDocument;
};
