#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QCommandLineParser>
#include <QQuickWindow>
#include <QTimer>
#include <QDir>
#include <QDebug>

#include "TaskbarModel.h"

// Standalone compiled Modern taskbar spike. It is a second top-level project,
// not a replacement shell: it does not switch the installed shell, start a
// second compositor or add a service/daemon/timer/poller.
int main(int argc, char *argv[])
{
    QGuiApplication app(argc, argv);
    QCoreApplication::setApplicationName(QStringLiteral("canopy-modern-spike"));
    QCoreApplication::setApplicationVersion(QStringLiteral("1.0"));

    QCommandLineParser parser;
    parser.setApplicationDescription(
        QStringLiteral("Compiled-offscreen Canopy Modern taskbar spike"));
    parser.addHelpOption();
    parser.addVersionOption();
    parser.addOption(QCommandLineOption(QStringLiteral("self-test"),
        QStringLiteral("Load the surface, print markers and exit.")));
    parser.addOption(QCommandLineOption(QStringLiteral("self-test-screenshot"),
        QStringLiteral("Write an offscreen PNG to FILE."), QStringLiteral("FILE")));
    parser.addOption(QCommandLineOption(QStringLiteral("self-test-size"),
        QStringLiteral("Set the window size to WxH."), QStringLiteral("WxH")));
    parser.addOption(QCommandLineOption(QStringLiteral("modern-root"),
        QStringLiteral("Load Main.qml from DIR instead of the qrc resource."),
        QStringLiteral("DIR")));
    parser.process(app);

    const bool selfTest = parser.isSet(QStringLiteral("self-test"))
        || parser.isSet(QStringLiteral("self-test-screenshot"))
        || parser.isSet(QStringLiteral("self-test-size"));
    const QString screenshot = parser.value(QStringLiteral("self-test-screenshot"));

    TaskbarModel model;
    if (selfTest) {
        // Synthetic, bounded fixture. No network, no host services, no second
        // durable store; the badge document follows the shared schema.
        model.addWindow(QStringLiteral("canopy-terminal"), QStringLiteral("Terminal"));
        model.addWindow(QStringLiteral("canopy-files"), QStringLiteral("Files"));
        model.addWindow(QStringLiteral("canopy-files"), QStringLiteral("Files"));
        model.pin(QStringLiteral("canopy-terminal"));
        model.pin(QStringLiteral("canopy-files"));
        model.setBadgeDocument(QStringLiteral(
            "{\"status\":\"ok\",\"counts\":{\"canopy-files\":2}}"));
    }

    QQmlApplicationEngine engine;
    // Registered before load: the owned Main.qml reads these values in its
    // Component.onCompleted hook without re-declaring a second model.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyModernTaskbar"), &model);

    QUrl source;
    if (parser.isSet(QStringLiteral("modern-root"))) {
        const QString dir = parser.value(QStringLiteral("modern-root"));
        source = QUrl::fromLocalFile(
            QDir(dir).filePath(QStringLiteral("ui/ModernShellWindow.qml")));
    } else {
        source = QUrl(QStringLiteral(
            "qrc:/qt/qml/Canopy/Modern/ui/ModernShellWindow.qml"));
    }

    bool loadFailed = false;
    QObject::connect(&engine, &QQmlApplicationEngine::objectCreationFailed,
                     &app, [&loadFailed]() { loadFailed = true; },
                     Qt::DirectConnection);
    engine.load(source);
    if (loadFailed || engine.rootObjects().isEmpty()) {
        qCritical() << "MODERN_SURFACE_FAIL: could not load" << source.toString();
        return 2;
    }

    if (!selfTest)
        return app.exec();

    if (parser.isSet(QStringLiteral("self-test-size"))) {
        const QStringList parts =
            parser.value(QStringLiteral("self-test-size")).split(QLatin1Char('x'));
        bool okWidth = false;
        bool okHeight = false;
        const int width = parts.value(0).toInt(&okWidth);
        const int height = parts.value(1).toInt(&okHeight);
        if (!okWidth || !okHeight || width <= 0 || height <= 0) {
            qCritical() << "MODERN_SURFACE_FAIL: bad --self-test-size";
            return 2;
        }
        if (auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().first())) {
            window->setWidth(width);
            window->setHeight(height);
        }
    }

    qInfo() << "MODERN_SURFACE_READY";
    qInfo() << "MODERN_SURFACE_SELF_TEST_PASS";
    qInfo() << "MODERN_SURFACE_LABEL=SYNTHETIC";
    qInfo() << "native_session=NOT_RUN owner_visual=AWAITING_OWNER release_ready=false";

    QTimer::singleShot(120, &app, [&app, &engine, screenshot]() {
        if (!screenshot.isEmpty()) {
            auto *window =
                qobject_cast<QQuickWindow *>(engine.rootObjects().value(0));
            if (!window || !window->grabWindow().save(screenshot)) {
                qCritical() << "MODERN_SURFACE_FAIL: could not capture window";
                app.exit(3);
                return;
            }
            qInfo() << "MODERN_SCREENSHOT_OK" << screenshot;
        }
        app.quit();
    });
    return app.exec();
}
