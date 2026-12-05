// Offline QTest for the ordered terminal probe and its launch outcome.
//
// Every case uses a throwaway directory of fake commands on PATH: no real
// terminal, desktop session, GIO database or display is involved. The
// production TerminalBackend.cpp and LaunchObservation.cpp are compiled
// unmodified, so these cases test the shipped decision, not a copy of it.
//
// The two cases this file exists for:
//   * a spawned child that exits immediately must come back Accepted, never
//     Started -- that is the guest defect at 4eaf1fba, where an accepted
//     request was logged as `launched` while nothing appeared;
//   * a spawned child that outlives the window comes back Started with its pid.
#include "LaunchObservation.h"
#include "TerminalBackend.h"

#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QProcess>
#include <QStringList>
#include <QTemporaryDir>
#include <QtTest>

namespace {

QString commandFileName(const QString &base)
{
#ifdef Q_OS_WIN
    return base + QStringLiteral(".bat");
#else
    return base;
#endif
}

// Writes the throwaway `konsole` the probe will resolve. `survive` keeps the
// child alive past the observation window; otherwise it exits at once.
bool writeFakeTerminal(const QString &directory, bool survive)
{
    const QString path = directory + QLatin1Char('/')
            + commandFileName(QStringLiteral("konsole"));
    QFile file(path);
    if (!file.open(QIODevice::WriteOnly | QIODevice::Truncate))
        return false;
#ifdef Q_OS_WIN
    // PATH is the throwaway directory, so a bare command name would not
    // resolve; the delay uses an absolute system binary instead.
    file.write("@echo off\r\n");
    if (survive) {
        QString systemRoot = qEnvironmentVariable("SystemRoot");
        if (systemRoot.isEmpty())
            systemRoot = QStringLiteral("C:/Windows");
        file.write("\"");
        file.write(QDir::toNativeSeparators(
                       systemRoot + QStringLiteral("/System32/ping.exe"))
                       .toLocal8Bit());
        file.write("\" -n 3 127.0.0.1 >nul\r\n");
    }
#else
    file.write("#!/bin/sh\n");
    if (survive)
        file.write("sleep 2\n");
#endif
    file.close();
    QFile::setPermissions(path, QFileDevice::ReadOwner | QFileDevice::WriteOwner
                                    | QFileDevice::ExeOwner | QFileDevice::ReadGroup
                                    | QFileDevice::ExeGroup | QFileDevice::ReadOther
                                    | QFileDevice::ExeOther);
    return true;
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

QStringList *g_messages = nullptr;

void captureMessages(QtMsgType, const QMessageLogContext &, const QString &message)
{
    if (g_messages)
        g_messages->append(message);
}

// Installs the capture handler for one call and restores the previous one on
// scope exit, so QTest's own output is never routed through it.
class ScopedMessageCapture {
public:
    explicit ScopedMessageCapture(QStringList *target)
        : m_previous(qInstallMessageHandler(captureMessages))
    {
        g_messages = target;
    }
    ~ScopedMessageCapture()
    {
        g_messages = nullptr;
        qInstallMessageHandler(m_previous);
    }
    ScopedMessageCapture(const ScopedMessageCapture &) = delete;
    ScopedMessageCapture &operator=(const ScopedMessageCapture &) = delete;

private:
    QtMessageHandler m_previous;
};

bool saw(const QStringList &messages, const QString &prefix)
{
    for (const QString &message : messages) {
        if (message.startsWith(prefix))
            return true;
    }
    return false;
}

}  // namespace

class TerminalBackendTest : public QObject {
    Q_OBJECT

private slots:
    void orderedProbeIsExplicitAndStartsWithKonsole();
    void unavailableWhenNoTerminalExists();
    void disabledBackendRefusesWithoutSpawning();
    void spawnedChildThatExitsImmediatelyIsAcceptedNotStarted();
    void survivingChildIsStartedWithItsPid();
    void observationWindowIsBounded();
    void processAliveRejectsImpossiblePids();
    void processAliveTurnsFalseOnceTheChildHasExited();

private:
    QStringList m_messages;
};

void TerminalBackendTest::orderedProbeIsExplicitAndStartsWithKonsole()
{
    const QStringList names = TerminalBackend::orderedProgramNames();
    QCOMPARE(names.first(), QStringLiteral("konsole"));
    QCOMPARE(names.last(), QStringLiteral("x-terminal-emulator"));
}

void TerminalBackendTest::unavailableWhenNoTerminalExists()
{
    QTemporaryDir directory;  // Empty: nothing on PATH at all.
    QVERIFY(directory.isValid());
    ScopedPath path(directory.path());

    TerminalBackend backend(true);
    QVERIFY(!backend.available());
    QStringList messages;
    LaunchOutcome outcome;
    {
        ScopedMessageCapture capture(&messages);
        outcome = backend.open();
    }
    QVERIFY(outcome.refused());
    QCOMPARE(outcome.reason, QStringLiteral("unavailable"));
    QVERIFY(!outcome.accepted());
    QVERIFY(!outcome.started());
    QCOMPARE(outcome.pid, qint64(0));
    QVERIFY(saw(messages, QStringLiteral("CANOPY_TERMINAL_UNAVAILABLE")));
}

void TerminalBackendTest::disabledBackendRefusesWithoutSpawning()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(writeFakeTerminal(directory.path(), true));
    ScopedPath path(directory.path());

    TerminalBackend backend(false);  // --enable-system-apps absent
    QStringList messages;
    LaunchOutcome outcome;
    {
        ScopedMessageCapture capture(&messages);
        outcome = backend.open();
    }
    QVERIFY(outcome.refused());
    QCOMPARE(outcome.reason, QStringLiteral("disabled"));
    QVERIFY(saw(messages, QStringLiteral("CANOPY_TERMINAL_DISABLED")));
    // Nothing was spawned, so there is no launch request at all.
    QVERIFY(!saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_REQUESTED")));
}

void TerminalBackendTest::spawnedChildThatExitsImmediatelyIsAcceptedNotStarted()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(writeFakeTerminal(directory.path(), false));
    ScopedPath path(directory.path());

    TerminalBackend backend(true);
    QVERIFY(backend.available());
    QStringList messages;
    LaunchOutcome outcome;
    {
        ScopedMessageCapture capture(&messages);
        outcome = backend.open();
    }
    // The OS accepted the spawn -- and the child is gone. That is exactly the
    // state the guest logged as `launched`; it must not be Started.
    QVERIFY2(outcome.accepted(), "the spawn itself was accepted");
    QVERIFY2(!outcome.started(), "a child that already exited is not a start");
    QVERIFY(!outcome.refused());
    // The request was made and then found unverified, in that order.
    QVERIFY(saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_REQUESTED")));
    QVERIFY(saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_UNVERIFIED")));
    QVERIFY(!saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_OBSERVED")));
}

void TerminalBackendTest::survivingChildIsStartedWithItsPid()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(writeFakeTerminal(directory.path(), true));
    ScopedPath path(directory.path());

    TerminalBackend backend(true);
    QStringList messages;
    LaunchOutcome outcome;
    {
        ScopedMessageCapture capture(&messages);
        outcome = backend.open();
    }
    QVERIFY2(outcome.started(), "a child that outlives the window is a start");
    QVERIFY(outcome.accepted());
    QVERIFY(!outcome.refused());
    QVERIFY2(outcome.pid > 0, "a start carries the pid that was observed");
    QVERIFY(LaunchObservation::processAlive(outcome.pid));
    QVERIFY(saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_OBSERVED")));
    QVERIFY(!saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_UNVERIFIED")));
}

void TerminalBackendTest::observationWindowIsBounded()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QVERIFY(writeFakeTerminal(directory.path(), true));
    ScopedPath path(directory.path());

    TerminalBackend backend(true);
    QElapsedTimer clock;
    clock.start();
    const LaunchOutcome outcome = backend.open();
    const qint64 elapsed = clock.elapsed();
    QVERIFY(outcome.started());
    // One short held breath on the click path, never a wait on the desktop.
    QVERIFY2(elapsed >= LaunchObservation::kSurvivalWindowMs,
             qPrintable(QStringLiteral("window not waited out: %1 ms")
                                .arg(elapsed)));
    QVERIFY2(elapsed < 5000,
             qPrintable(QStringLiteral("unbounded observation: %1 ms").arg(elapsed)));
}

void TerminalBackendTest::processAliveRejectsImpossiblePids()
{
    QVERIFY(!LaunchObservation::processAlive(0));
    QVERIFY(!LaunchObservation::processAlive(-1));
    QVERIFY(!LaunchObservation::observeSurvival(0));
}

void TerminalBackendTest::processAliveTurnsFalseOnceTheChildHasExited()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    // A false pid would make this pass by accident; use a real exited child.
    QVERIFY(writeFakeTerminal(directory.path(), false));
    qint64 pid = 0;
    QVERIFY(QProcess::startDetached(
        directory.path() + QLatin1Char('/')
            + commandFileName(QStringLiteral("konsole")),
        QStringList(), QString(), &pid));
    QVERIFY(pid > 0);
    // A zombie is not a running application: kill(pid, 0) still succeeds until
    // the child is reaped, which is why this must consult the state, not just
    // the syscall.
    QTRY_VERIFY_WITH_TIMEOUT(!LaunchObservation::processAlive(pid), 5000);
}

QTEST_GUILESS_MAIN(TerminalBackendTest)
#include "TerminalBackendTest.moc"
