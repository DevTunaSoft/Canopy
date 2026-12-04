// Offline QTest for the ordered file-manager backend probe.
//
// Every case uses a throwaway directory of fake commands on PATH: no real file
// manager, desktop session, GIO database or process launch is involved. The
// production FileManagerBackend.cpp is compiled unmodified, so these cases test
// the shipped decision, not a copy of it.
#include "FileManagerBackend.h"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QStringList>
#include <QTemporaryDir>
#include <QtTest>

namespace {

// The probe is deployed on Linux; on a Windows build host the executable
// suffix is part of a real command name, so the fixture writes the same shape.
QString commandFileName(const QString &base)
{
#ifdef Q_OS_WIN
    return base + QStringLiteral(".exe");
#else
    return base;
#endif
}

QString writeFake(const QString &directory, const QString &name, bool executable)
{
    const QString path = directory + QLatin1Char('/') + name;
    QFile file(path);
    if (!file.open(QIODevice::WriteOnly))
        return QString();
    file.write("#!/bin/sh\nexit 0\n");
    file.close();
    if (executable) {
        QFile::setPermissions(path, QFileDevice::ReadOwner | QFileDevice::WriteOwner
                                        | QFileDevice::ExeOwner | QFileDevice::ReadGroup
                                        | QFileDevice::ExeGroup | QFileDevice::ReadOther
                                        | QFileDevice::ExeOther);
    }
    return path;
}

// Scoped PATH replacement: the probe reads PATH at call time, exactly like a
// real session, so the fixture controls it without a production test hook.
class ScopedPath {
public:
    explicit ScopedPath(const QString &value)
        : m_previous(qgetenv("PATH"))
    {
        qputenv("PATH", value.toLocal8Bit());
    }
    ~ScopedPath()
    {
        if (m_previous.isNull())
            qunsetenv("PATH");
        else
            qputenv("PATH", m_previous);
    }
    ScopedPath(const ScopedPath &) = delete;
    ScopedPath &operator=(const ScopedPath &) = delete;

private:
    QByteArray m_previous;
};

}  // namespace

class FileManagerBackendTest : public QObject {
    Q_OBJECT

private slots:
    void orderedProbeIsExplicitAndStartsWithDolphin();
    void availableWhenBackendIsPresent();
    void unavailableWhenNoBackendExists();
    void presentButNotExecutableIsRefusedAndReported();
    void probePrefersTheFirstCandidateInOrder();
    void disabledBackendIsNeverAvailableAndRefusesToOpen();
    void reasonNamesEveryProbedProgram();
    void nonExecutableCandidateNeverBecomesTheBackend();
};

void FileManagerBackendTest::orderedProbeIsExplicitAndStartsWithDolphin()
{
    const QStringList names = FileManagerBackend::orderedProgramNames();
    // Plasma 6's Dolphin is the backend the old GIO allowlist missed.
    QCOMPARE(names.first(), QStringLiteral("dolphin"));
    QCOMPARE(names.last(), QStringLiteral("xdg-open"));
    QCOMPARE(names,
             QStringList({QStringLiteral("dolphin"), QStringLiteral("nautilus"),
                          QStringLiteral("nemo"), QStringLiteral("thunar"),
                          QStringLiteral("caja"), QStringLiteral("pcmanfm-qt"),
                          QStringLiteral("pcmanfm"), QStringLiteral("spacefm"),
                          QStringLiteral("xdg-open")}));
}

void FileManagerBackendTest::availableWhenBackendIsPresent()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(!writeFake(directory.path(), commandFileName(QStringLiteral("dolphin")), true)
                 .isEmpty());
    ScopedPath path(directory.path());

    FileManagerBackend backend(true);
    QVERIFY(backend.available());
    QCOMPARE(backend.backendLabel(), QStringLiteral("Dolphin"));
    QCOMPARE(backend.reason(), QStringLiteral("File manager backend ready: Dolphin"));
}

void FileManagerBackendTest::unavailableWhenNoBackendExists()
{
    QTemporaryDir directory;  // Empty: nothing on PATH at all.
    QVERIFY(directory.isValid());
    ScopedPath path(directory.path());

    FileManagerBackend backend(true);
    QVERIFY(!backend.available());
    QVERIFY(backend.backendLabel().isEmpty());
    const QString reason = backend.reason();
    QVERIFY2(reason.startsWith(QStringLiteral("No file manager backend found")),
             qPrintable(reason));
}

void FileManagerBackendTest::presentButNotExecutableIsRefusedAndReported()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    // A file with the exact command name that the OS will not execute.
    QVERIFY(!writeFake(directory.path(), QStringLiteral("dolphin"), false).isEmpty());
    ScopedPath path(directory.path());

    FileManagerBackend backend(true);
    QVERIFY2(!backend.available(), "a non-executable file must not count as a backend");
    const QString reason = backend.reason();
    QVERIFY2(reason.contains(QStringLiteral("dolphin is present but not executable")),
             qPrintable(reason));
}

void FileManagerBackendTest::probePrefersTheFirstCandidateInOrder()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(!writeFake(directory.path(), commandFileName(QStringLiteral("nemo")), true)
                 .isEmpty());
    QVERIFY(!writeFake(directory.path(), commandFileName(QStringLiteral("dolphin")), true)
                 .isEmpty());
    ScopedPath path(directory.path());

    FileManagerBackend backend(true);
    QVERIFY(backend.available());
    QCOMPARE(backend.backendLabel(), QStringLiteral("Dolphin"));
}

void FileManagerBackendTest::disabledBackendIsNeverAvailableAndRefusesToOpen()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(!writeFake(directory.path(), commandFileName(QStringLiteral("dolphin")), true)
                 .isEmpty());
    ScopedPath path(directory.path());

    FileManagerBackend backend(false);  // --enable-system-apps absent
    QVERIFY(!backend.available());
    QVERIFY(!backend.open());
    QVERIFY(backend.reason().contains(QStringLiteral("--enable-system-apps")));
}

void FileManagerBackendTest::reasonNamesEveryProbedProgram()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    ScopedPath path(directory.path());

    FileManagerBackend backend(true);
    const QString reason = backend.reason();
    for (const QString &name : FileManagerBackend::orderedProgramNames()) {
        QVERIFY2(reason.contains(name), qPrintable(name + QStringLiteral(" missing from ")
                                               + reason));
    }
}

void FileManagerBackendTest::nonExecutableCandidateNeverBecomesTheBackend()
{
    // Present-but-broken first candidate, usable second candidate: the probe
    // skips the broken one instead of giving up or launching it.
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(!writeFake(directory.path(), QStringLiteral("dolphin"), false).isEmpty());
    QVERIFY(!writeFake(directory.path(), commandFileName(QStringLiteral("nemo")), true)
                 .isEmpty());
    ScopedPath path(directory.path());

    FileManagerBackend backend(true);
    QVERIFY(backend.available());
    QCOMPARE(backend.backendLabel(), QStringLiteral("Files"));
    QCOMPARE(backend.reason(), QStringLiteral("File manager backend ready: Files"));
}

QTEST_GUILESS_MAIN(FileManagerBackendTest)
#include "FileManagerBackendTest.moc"
