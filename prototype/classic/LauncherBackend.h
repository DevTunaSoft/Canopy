#pragma once

#include <QObject>
#include <QString>
#include <QStringList>
#include <QVariantList>
#include <QVector>
#include <QtQml/qqmlregistration.h>

// Read-only discovery of installed XDG desktop entries for the Classic
// launcher.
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
// The class is Qt Core only: no widgets, no shell, no process execution, no
// network, no polling and no writes.
class LauncherBackend : public QObject
{
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(bool active READ active NOTIFY changed)
    Q_PROPERTY(int count READ count NOTIFY changed)
    Q_PROPERTY(bool empty READ empty NOTIFY changed)
    Q_PROPERTY(QString emptyMessage READ emptyMessage CONSTANT)
    Q_PROPERTY(QVariantList applications READ applications NOTIFY changed)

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

signals:
    void changed();

private:
    bool m_active = false;
    QVector<Entry> m_entries;
    QVariantList m_applications;
};
