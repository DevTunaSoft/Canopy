#pragma once

#include <QObject>
#include <QString>
#include <QStringList>

// Host-owned, opt-in launching of named Linux desktop applications.
// Uses the system's GIO desktop database (no shell, no user-provided Exec).
// Prototype only: this is NOT a Canopy session, app index or sandbox.
class SystemAppLauncher final : public QObject {
    Q_OBJECT
public:
    explicit SystemAppLauncher(bool enabled, QObject *parent = nullptr);

    Q_INVOKABLE bool canLaunch(const QString &dockName) const;
    bool isEnabled() const { return m_enabled; }

public slots:
    // Slot form lets the frozen dock's existing `activated` signal connect
    // from C++ without changing any visual QML bytes.
    bool launch(const QString &dockName) const;

    // Opens one URI with the named dock app. The URI must pass SafeUriOpen
    // (http, https, mailto only) before GIO is touched; it is handed over as a
    // URI list, never through a shell or an argv string.
    Q_INVOKABLE bool launchUri(const QString &dockName, const QString &uri) const;

private:
    static QStringList candidatesFor(const QString &dockName);
    bool m_enabled;
};
