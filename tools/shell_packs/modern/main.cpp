// Standalone, synthetic host for the existing Modern shell pack descriptor.
// It compiles tools/shell_packs/modern/ui/Main.qml as a qrc resource and hosts
// it in a real offscreen QQuickWindow. It does not install a shell, start a
// compositor, open a socket/file store, poll the desktop or launch anything.
// This is CI-scoped SYNTHETIC evidence, never owner visual acceptance.

#include "TaskbarModel.h"

#include <QColor>
#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QGuiApplication>
#include <QImage>
#include <QList>
#include <QQmlApplicationEngine>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlError>
#include <QQuickItem>
#include <QQuickWindow>
#include <QSize>
#include <QStringList>
#include <QUrl>
#include <QVariant>

#include <cstdio>

namespace {

struct Options {
    bool selfTest = false;
    bool showHelp = false;
    QSize size = QSize(1280, 720);
    QString screenshot;
    QString modernRoot;
};

void printUsage()
{
    std::printf("usage: canopy-modern-spike [--self-test] [--self-test-size WxH] "
                "[--self-test-screenshot FILE] [--modern-root DIR]\n");
}

bool parseSize(const QString &text, QSize *size)
{
    const QStringList parts = text.split('x', Qt::KeepEmptyParts);
    if (parts.size() != 2)
        return false;
    bool okWidth = false;
    bool okHeight = false;
    const int width = parts.at(0).toInt(&okWidth);
    const int height = parts.at(1).toInt(&okHeight);
    if (!okWidth || !okHeight || width < 320 || height < 240
            || width > 7680 || height > 4320)
        return false;
    *size = QSize(width, height);
    return true;
}

bool parseOptions(const QStringList &args, Options *options, QString *error)
{
    for (int i = 0; i < args.size(); ++i) {
        const QString arg = args.at(i);
        if (arg == QStringLiteral("--self-test")) {
            options->selfTest = true;
        } else if (arg == QStringLiteral("--help") || arg == QStringLiteral("-h")) {
            options->showHelp = true;
        } else if (arg == QStringLiteral("--self-test-size")
                   || arg == QStringLiteral("--self-test-screenshot")
                   || arg == QStringLiteral("--modern-root")) {
            if (i + 1 >= args.size()) {
                *error = QStringLiteral("missing value for ") + arg;
                return false;
            }
            const QString value = args.at(++i);
            if (arg == QStringLiteral("--self-test-size")) {
                if (!parseSize(value, &options->size)) {
                    *error = QStringLiteral("invalid --self-test-size ") + value;
                    return false;
                }
            } else if (arg == QStringLiteral("--self-test-screenshot")) {
                options->screenshot = value;
            } else {
                options->modernRoot = value;
            }
        } else {
            *error = QStringLiteral("unknown argument ") + arg;
            return false;
        }
    }
    if (!options->screenshot.isEmpty() && !options->selfTest) {
        *error = QStringLiteral("--self-test-screenshot requires --self-test");
        return false;
    }
    return true;
}

int failClosed(const char *marker, const QString &detail)
{
    std::fprintf(stderr, "MODERN_SURFACE_FAIL: %s: %s\n", marker,
                 detail.toUtf8().constData());
    std::fflush(stderr);
    return 2;
}

void reportQmlErrors(const QList<QQmlError> &errors, const char *phase,
                     int *count)
{
    for (const QQmlError &error : errors) {
        const QString text = error.toString();
        if (text.isEmpty())
            continue;
        ++*count;
        std::fprintf(stderr, "QML_DIAGNOSTIC[%s]: %s\n", phase,
                     text.toUtf8().constData());
    }
    std::fflush(stderr);
}

// One Accessible, keyboard-operable control group is owned by this host: it
// is instantiated here, beside the read-only descriptor, so the compiled
// object tree has an a11y subject that tst_accessibility.qml can also create
// from the same qrc resource. No existing owned file is edited.
bool attachSpikeControlGroup(QQmlApplicationEngine *engine, QQuickItem *descriptor)
{
    const QUrl url(QStringLiteral("qrc:/qt/qml/Canopy/Modern/ui/SpikeControls.qml"));
    QQmlComponent component(engine, url);
    if (!component.isReady()) {
        std::fprintf(stderr, "MODERN_SURFACE_FAIL: CONTROL_GROUP_NOT_READY: %s\n",
                     component.errorString().toUtf8().constData());
        return false;
    }
    QObject *created = component.create();
    if (!created) {
        std::fprintf(stderr, "MODERN_SURFACE_FAIL: CONTROL_GROUP_NULL: %s\n",
                     component.errorString().toUtf8().constData());
        return false;
    }
    QQuickItem *group = qobject_cast<QQuickItem *>(created);
    if (!group) {
        delete created;
        std::fprintf(stderr, "MODERN_SURFACE_FAIL: CONTROL_GROUP_NOT_AN_ITEM\n");
        return false;
    }
    group->setParentItem(descriptor);
    group->setObjectName(QStringLiteral("canopyModernSpikeHostControlGroup"));
    group->setX(12);
    group->setY(qMax<int>(0, descriptor->height() - group->height() - 12));
    return true;
}

} // namespace

int main(int argc, char *argv[])
{
    QGuiApplication app(argc, argv);

    Options options;
    QString parseError;
    if (!parseOptions(app.arguments().mid(1), &options, &parseError)) {
        printUsage();
        return failClosed("INVALID_ARGUMENT", parseError);
    }
    if (options.showHelp) {
        printUsage();
        return 0;
    }

    TaskbarModel model;
    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty(QStringLiteral("canopyModernTaskbar"),
                                             &model);

    int diagnosticCount = 0;
    bool objectCreationFailed = false;
    QObject::connect(&engine, &QQmlApplicationEngine::warnings,
                     [&diagnosticCount](const QList<QQmlError> &errors) {
                         reportQmlErrors(errors, "load", &diagnosticCount);
                     });
    QObject::connect(&engine, &QQmlApplicationEngine::objectCreationFailed,
                     [&objectCreationFailed]() { objectCreationFailed = true; });

    QUrl descriptorUrl(QStringLiteral("qrc:/qt/qml/Canopy/Modern/ui/Main.qml"));
    if (!options.modernRoot.isEmpty()) {
        const QDir root(options.modernRoot);
        const QString local = root.filePath(QStringLiteral("ui/Main.qml"));
        if (!QFileInfo::exists(local))
            return failClosed("MODERN_ROOT_MISSING", local);
        descriptorUrl = QUrl::fromLocalFile(QDir::cleanPath(local));
    }

    engine.load(descriptorUrl);
    if (objectCreationFailed || engine.rootObjects().isEmpty())
        return failClosed("ROOT_OBJECT_NULL", descriptorUrl.toString());

    auto *descriptor = qobject_cast<QQuickItem *>(engine.rootObjects().first());
    if (!descriptor)
        return failClosed("ROOT_OBJECT_NOT_AN_ITEM", descriptorUrl.toString());

    // The descriptor consumes host-owned data; the model is the only store.
    descriptor->setProperty("hostWindows", QVariant::fromValue(model.hostWindows()));
    descriptor->setProperty("pinnedApps", QVariant::fromValue(model.pinnedApps()));
    descriptor->setProperty("density", model.density());
    descriptor->setProperty("position", model.position());
    descriptor->setProperty("appearance", model.appearance());

    QQuickWindow window;
    window.setColor(QColor::fromRgb(0x12, 0x18, 0x20));
    window.setTitle(QStringLiteral("Canopy Modern Spike (SYNTHETIC)"));
    window.resize(options.size);
    descriptor->setWidth(window.width());
    descriptor->setHeight(window.height());
    // QQuickWindow has no setter: the engine-owned root becomes a child of the
    // window's content item. Detach it on every exit so the window never
    // deletes an object the engine also owns.
    descriptor->setParentItem(window.contentItem());
    auto detach = [descriptor]() { descriptor->setParentItem(nullptr); };
    if (!attachSpikeControlGroup(&engine, descriptor)) {
        detach();
        return 2;
    }

    window.show();
    if (diagnosticCount > 0) {
        detach();
        return failClosed("QML_DIAGNOSTICS", QStringLiteral("count=%1").arg(diagnosticCount));
    }

    if (options.selfTest) {
        std::printf("SELF_TEST_PASS: MODERN_SURFACE_READY\n");
        std::printf("SELF_TEST_PASS: ROOT_OBJECT=%s\n",
                    descriptor->objectName().toUtf8().constData());
        std::printf("SELF_TEST_PASS: ACCESSIBLE_CONTROL_GROUP=present\n");
        std::printf("SELF_TEST_PASS: MODEL_ENTRIES=%d\n", model.entryCount());
        std::printf("SELF_TEST_PASS: WINDOW_SIZE=%dx%d\n",
                    window.width(), window.height());
        std::printf("SYNTHETIC: native_session=NOT_RUN owner_visual=AWAITING_OWNER "
                    "release_ready=false\n");
        std::fflush(stdout);

        if (!options.screenshot.isEmpty()) {
            app.processEvents();
            const QImage frame = window.grabWindow();
            if (frame.isNull()) {
                detach();
                return failClosed("SCREENSHOT_NULL", options.screenshot);
            }
            if (!frame.save(options.screenshot)) {
                detach();
                return failClosed("SCREENSHOT_SAVE_FAILED", options.screenshot);
            }
            std::printf("SELF_TEST_PASS: SCREENSHOT_SAVED=%s %dx%d\n",
                        options.screenshot.toUtf8().constData(),
                        frame.width(), frame.height());
            std::fflush(stdout);
        }
        std::printf("SELF_TEST_DONE: status=PASS\n");
        std::fflush(stdout);
        detach();
        return 0;
    }

    const int result = app.exec();
    detach();
    return result;
}
