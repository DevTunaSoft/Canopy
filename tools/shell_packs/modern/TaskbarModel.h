#ifndef TASKBARMODEL_H
#define TASKBARMODEL_H

// Synthetic, in-memory host seam for the standalone Modern spike. It mirrors
// the document shape consumed by ui/Main.qml and by the existing Python
// persistence module. No pin store, timer, network, service or daemon exists
// here: nothing is written to disk and nothing observes the real desktop.

#include <QAbstractListModel>
#include <QHash>
#include <QString>
#include <QStringList>
#include <QVariantList>
#include <QVector>

class TaskbarModel : public QAbstractListModel
{
    Q_OBJECT

    Q_PROPERTY(QVariantList hostWindows READ hostWindows WRITE setHostWindows NOTIFY hostWindowsChanged)
    Q_PROPERTY(QStringList pinnedApps READ pinnedApps WRITE setPinnedApps NOTIFY pinnedAppsChanged)
    Q_PROPERTY(QString activationRequest READ activationRequest NOTIFY activationRequestChanged)
    Q_PROPERTY(bool overflowOpen READ overflowOpen WRITE setOverflowOpen NOTIFY overflowOpenChanged)
    Q_PROPERTY(QString density READ density WRITE setDensity NOTIFY densityChanged)
    Q_PROPERTY(QString position READ position WRITE setPosition NOTIFY positionChanged)
    Q_PROPERTY(QString appearance READ appearance WRITE setAppearance NOTIFY appearanceChanged)
    Q_PROPERTY(int entryCount READ entryCount NOTIFY modelChanged)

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
    QVariant data(const QModelIndex &index, int role = Qt::DisplayRole) const override;
    QHash<int, QByteArray> roleNames() const override;

    QVariantList hostWindows() const { return m_hostWindows; }
    void setHostWindows(const QVariantList &windows);
    QStringList pinnedApps() const { return m_pinnedApps; }
    void setPinnedApps(const QStringList &apps);
    QString activationRequest() const { return m_activationRequest; }
    bool overflowOpen() const { return m_overflowOpen; }
    void setOverflowOpen(bool open);
    QString density() const { return m_density; }
    QString position() const { return m_position; }
    QString appearance() const { return m_appearance; }
    int entryCount() const;

    Q_INVOKABLE bool activate(const QString &appId);
    Q_INVOKABLE bool pin(const QString &appId);
    Q_INVOKABLE bool unpin(const QString &appId);
    Q_INVOKABLE bool reorder(int from, int to);
    Q_INVOKABLE bool setDensity(const QString &value);
    Q_INVOKABLE bool setPosition(const QString &value);
    Q_INVOKABLE bool setAppearance(const QString &value);
    Q_INVOKABLE bool restoreDefaults();
    Q_INVOKABLE int overflowCount() const;

signals:
    void hostWindowsChanged();
    void pinnedAppsChanged();
    void activationRequestChanged();
    void overflowOpenChanged();
    void densityChanged();
    void positionChanged();
    void appearanceChanged();
    void modelChanged();

private:
    struct Entry {
        QString appId;
        QString label;
        int running = 0;
        bool pinned = false;
        int badge = 0;
    };

    QVector<Entry> entries() const;
    void beginModelReset();
    void endModelReset();

    static int maxPins() { return 64; }
    static int visibleCapacity() { return 12; }
    static int badgeThreshold() { return 2; }

    QVariantList m_hostWindows;
    QStringList m_pinnedApps;
    QString m_activationRequest;
    bool m_overflowOpen = false;
    QString m_density = QStringLiteral("comfortable");
    QString m_position = QStringLiteral("bottom");
    QString m_appearance = QStringLiteral("system");
};

#endif // TASKBARMODEL_H
