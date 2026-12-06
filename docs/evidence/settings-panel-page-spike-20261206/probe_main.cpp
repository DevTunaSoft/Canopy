// Offscreen construction/open probe for prototype/classic/SettingsPanel.qml.
//
// SYNTHETIC: this is not the compiled shell and not the guest. It answers one
// question the shell's own startup probe answers on the guest - what one panel
// costs to construct and open - from source QML, compiled per run in a fresh
// QQmlEngine. Absolute milliseconds are therefore NOT comparable to the
// guest's cached build; only the paired difference between two documents
// measured in the same regime is.

#include <QGuiApplication>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQuickItem>
#include <QQuickWindow>
#include <QVariantMap>
#include <QElapsedTimer>
#include <QFile>
#include <QHash>
#include <QImage>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QTextStream>
#include <QCommandLineParser>

#include <algorithm>

namespace {

// The trusted preference bridge shape SettingsPanel.qml validates. Every row
// answers as it does on a host with no persisted store, so both arms see the
// same bindings.
class PreferencesStub final : public QObject {
    Q_OBJECT
public:
    using QObject::QObject;
    Q_INVOKABLE QVariantMap view(const QString &key) const
    {
        // The panel's own titleFor() vocabulary, so a screenshot shows the
        // product's row names instead of raw preference keys.
        static const QHash<QString, QString> titles{
            {QStringLiteral("reduced_motion"), QStringLiteral("Reduced motion")},
            {QStringLiteral("network"), QStringLiteral("Network")},
            {QStringLiteral("audio"), QStringLiteral("Sound")},
            {QStringLiteral("power"), QStringLiteral("Power")},
            {QStringLiteral("session"), QStringLiteral("Session")},
            {QStringLiteral("shell_pack"), QStringLiteral("Shell pack")},
            {QStringLiteral("notifications"), QStringLiteral("Notifications")},
            {QStringLiteral("theme"), QStringLiteral("Appearance")},
        };
        QVariantMap row;
        row.insert(QStringLiteral("key"), key);
        row.insert(QStringLiteral("title"), titles.value(key, key));
        row.insert(QStringLiteral("value"), QString());
        row.insert(QStringLiteral("available"), false);
        row.insert(QStringLiteral("disclosure"),
                   QStringLiteral("Unavailable — no persisted preference store"));
        row.insert(QStringLiteral("source"), QStringLiteral("none"));
        return row;
    }
    Q_INVOKABLE bool setPreference(const QString &, const QString &) { return false; }
    Q_INVOKABLE QString lastError() const { return QString(); }
    Q_INVOKABLE void reload() {}
};

// The compiled read-only host-status surface: one observed network reading,
// nothing else observed. This is what main.cpp's view() publishes today.
class HostStatusStub final : public QObject {
    Q_OBJECT
public:
    using QObject::QObject;
    Q_INVOKABLE QVariantMap view(const QString &domain) const
    {
        QVariantMap row;
        row.insert(QStringLiteral("domain"), domain);
        const bool observed = domain == QStringLiteral("network");
        row.insert(QStringLiteral("status"),
                   observed ? QStringLiteral("connected") : QStringLiteral("unknown"));
        row.insert(QStringLiteral("status_label"),
                   observed ? QStringLiteral("Connected")
                            : QStringLiteral("Unknown — no host status"));
        row.insert(QStringLiteral("source"),
                   observed ? QStringLiteral("host-status") : QStringLiteral("none"));
        row.insert(QStringLiteral("observed"), observed);
        row.insert(QStringLiteral("availability"), QStringLiteral("AVAILABLE"));
        row.insert(QStringLiteral("detail_kind"), QString());
        row.insert(QStringLiteral("detail_value"), QString());
        return row;
    }
};

class LauncherStub final : public QObject {
    Q_OBJECT
public:
    using QObject::QObject;
    Q_INVOKABLE bool launchProgram(const QString &, const QStringList &) { return true; }
    Q_INVOKABLE bool launchControlCentre() { return true; }
    Q_INVOKABLE bool canLaunch(const QString &) { return true; }
    Q_INVOKABLE QString refusal(const QString &) const
    {
        return QStringLiteral("available");
    }
};

class AnnouncerStub final : public QObject {
    Q_OBJECT
public:
    explicit AnnouncerStub(QObject *parent = nullptr) : QObject(parent) {}
    Q_PROPERTY(bool nativeAnnounceAvailable READ nativeAnnounceAvailable CONSTANT)
    bool nativeAnnounceAvailable() const { return false; }
    Q_INVOKABLE void announce(QObject *, const QString &) {}
};

int countItems(QQuickItem *item)
{
    if (!item)
        return 0;
    int total = 0;
    for (QQuickItem *child : item->childItems()) {
        ++total;
        total += countItems(child);
    }
    return total;
}

QVariantMap targetMap(const QString &mode)
{
    QVariantMap target;
    if (mode == QStringLiteral("none")) {
        target.insert(QStringLiteral("status"), QStringLiteral("none"));
        return target;
    }
    if (mode == QStringLiteral("page")) {
        target.insert(QStringLiteral("status"), QStringLiteral("module"));
        target.insert(QStringLiteral("argv"),
                      QStringList{QStringLiteral("systemsettings"),
                                  QStringLiteral("kcm_networkmanagement")});
        target.insert(QStringLiteral("module"), QStringLiteral("kcm_networkmanagement"));
        target.insert(QStringLiteral("title"), QStringLiteral("Network"));
        target.insert(QStringLiteral("reason"), QStringLiteral("module-targeted"));
        return target;
    }
    target.insert(QStringLiteral("status"), QStringLiteral("control-centre"));
    target.insert(QStringLiteral("argv"), QStringList{QStringLiteral("systemsettings")});
    target.insert(QStringLiteral("module"), QString());
    target.insert(QStringLiteral("title"), QStringLiteral("Settings"));
    target.insert(QStringLiteral("reason"), QStringLiteral("control-centre"));
    return target;
}

struct Run {
    double createMs = 0.0;
    double openMs = 0.0;
    double reopenMs = 0.0;
    int items = 0;
    QString error;
};

Run runOnce(const QString &qmlPath, const QString &targetMode, bool grab,
            const QString &grabPath, bool hidePage = false)
{
    Run run;
    QQmlEngine engine;
    PreferencesStub preferences;
    HostStatusStub hostStatus;
    LauncherStub launcher;
    AnnouncerStub announcer;

    engine.rootContext()->setContextProperty(QStringLiteral("canopySettingsPreferences"),
                                             &preferences);
    engine.rootContext()->setContextProperty(QStringLiteral("canopyHostStatus"),
                                             &hostStatus);
    engine.rootContext()->setContextProperty(QStringLiteral("canopySettingsTargetLauncher"),
                                             &launcher);
    engine.rootContext()->setContextProperty(QStringLiteral("canopySystemLauncher"),
                                             &launcher);
    engine.rootContext()->setContextProperty(QStringLiteral("canopyStatusAnnouncer"),
                                             &announcer);
    engine.rootContext()->setContextProperty(QStringLiteral("canopySystemLaunchEnabled"),
                                             QVariant(true));

    QElapsedTimer clock;
    clock.start();
    QQmlComponent component(&engine, QUrl::fromLocalFile(qmlPath));
    if (!component.isReady()) {
        run.error = component.errorString();
        return run;
    }
    QVariantMap initial;
    initial.insert(QStringLiteral("width"), 1280);
    initial.insert(QStringLiteral("height"), 800);
    initial.insert(QStringLiteral("controller"),
                   QVariant::fromValue<QObject *>(&preferences));
    if (targetMode == QStringLiteral("none"))
        initial.insert(QStringLiteral("settingsTarget"), QVariant());
    else
        initial.insert(QStringLiteral("settingsTarget"), targetMap(targetMode));
    initial.insert(QStringLiteral("overlayPriority"), 4);

    QObject *object = component.createWithInitialProperties(initial, engine.rootContext());
    run.createMs = clock.nsecsElapsed() / 1.0e6;
    auto *panel = qobject_cast<QQuickItem *>(object);
    if (!panel) {
        run.error = component.errorString();
        return run;
    }
    clock.restart();
    if (!QMetaObject::invokeMethod(panel, "openPanel", Qt::DirectConnection)) {
        run.error = QStringLiteral("openPanel not invokable");
        return run;
    }
    run.openMs = clock.nsecsElapsed() / 1.0e6;

    // Reopen an existing panel: close by state, then open again. The page's
    // one-time build must not be paid twice.
    panel->setProperty("opened", false);
    clock.restart();
    QMetaObject::invokeMethod(panel, "openPanel", Qt::DirectConnection);
    run.reopenMs = clock.nsecsElapsed() / 1.0e6;

    run.items = countItems(panel) + 1;

    if (hidePage)
        QMetaObject::invokeMethod(panel, "hidePage", Qt::DirectConnection);

    if (grab) {
        QQuickWindow window;
        window.resize(1280, 800);
        panel->setParentItem(window.contentItem());
        panel->setWidth(1280);
        panel->setHeight(800);
        window.show();
        QCoreApplication::processEvents();
        QCoreApplication::processEvents();
        const QImage image = window.grabWindow();
        if (!grabPath.isEmpty())
            image.save(grabPath);
    }
    delete object;
    return run;
}

double median(QVector<double> values)
{
    std::sort(values.begin(), values.end());
    const int n = values.size();
    if (n == 0)
        return 0.0;
    return n % 2 ? values[n / 2] : 0.5 * (values[n / 2 - 1] + values[n / 2]);
}

} // namespace

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    QCommandLineParser parser;
    parser.addOption({QStringLiteral("qml"), QStringLiteral("panel document"),
                      QStringLiteral("path")});
    parser.addOption({QStringLiteral("target"), QStringLiteral("page|home|none"),
                      QStringLiteral("mode"), QStringLiteral("page")});
    parser.addOption({QStringLiteral("runs"), QStringLiteral("runs"),
                      QStringLiteral("n"), QStringLiteral("9")});
    parser.addOption({QStringLiteral("json"), QStringLiteral("report path"),
                      QStringLiteral("path")});
    parser.addOption({QStringLiteral("grab"), QStringLiteral("png path"),
                      QStringLiteral("path")});
    parser.addOption({QStringLiteral("hide-page"),
                      QStringLiteral("step back to the index before grabbing")});
    parser.process(app);

    const QString qml = parser.value(QStringLiteral("qml"));
    const QString mode = parser.value(QStringLiteral("target"));
    const int runs = parser.value(QStringLiteral("runs")).toInt();
    const QString jsonPath = parser.value(QStringLiteral("json"));
    const QString grabPath = parser.value(QStringLiteral("grab"));
    const bool hidePage = parser.isSet(QStringLiteral("hide-page"));

    QVector<double> creates, opens, reopens;
    QVector<int> items;
    QString error;
    for (int i = 0; i < runs; ++i) {
        const bool grab = !grabPath.isEmpty() && i == runs - 1;
        const Run run = runOnce(qml, mode, grab, grabPath, hidePage);
        if (!run.error.isEmpty()) {
            error = run.error;
            break;
        }
        creates.push_back(run.createMs);
        opens.push_back(run.openMs);
        reopens.push_back(run.reopenMs);
        items.push_back(run.items);
    }

    QJsonObject report;
    report.insert(QStringLiteral("qml"), qml);
    report.insert(QStringLiteral("target"), mode);
    report.insert(QStringLiteral("runs"), runs);
    report.insert(QStringLiteral("label"), QStringLiteral("SYNTHETIC_OFFSCREEN_HOST"));
    if (!error.isEmpty()) {
        report.insert(QStringLiteral("error"), error);
    } else {
        report.insert(QStringLiteral("median_create_ms"), median(creates));
        report.insert(QStringLiteral("median_open_ms"), median(opens));
        report.insert(QStringLiteral("median_reopen_ms"), median(reopens));
        report.insert(QStringLiteral("min_create_ms"), *std::min_element(creates.begin(), creates.end()));
        report.insert(QStringLiteral("min_open_ms"), *std::min_element(opens.begin(), opens.end()));
        report.insert(QStringLiteral("items"), items.last());
    }
    const QByteArray payload = QJsonDocument(report).toJson(QJsonDocument::Indented);
    if (!jsonPath.isEmpty()) {
        QFile file(jsonPath);
        if (file.open(QIODevice::WriteOnly | QIODevice::Truncate))
            file.write(payload);
    }
    QTextStream(stdout) << QString::fromUtf8(payload);
    return error.isEmpty() ? 0 : 1;
}

#include "main.moc"
