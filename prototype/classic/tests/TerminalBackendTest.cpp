// Offline QTest for the ordered terminal probe and for both launch
// observations the dock uses.
//
// Every case uses a throwaway directory of fake commands on PATH or a throwaway
// copy of a host binary under a chosen name: no real terminal, desktop
// session, GIO database, display or application is involved. The production
// TerminalBackend.cpp and LaunchObservation.cpp are compiled unmodified, so
// these cases test the shipped decision, not a copy of it.
//
// The three cases this file exists for, all measured at 4eaf1fba where an
// accepted request was logged as `launched` while nothing appeared:
//   * a spawned child that exits immediately must come back Accepted, never
//     Started;
//   * a spawned child that outlives the window comes back Started with its pid;
//   * a GIO launch, which reports no pid at all, is observed by process name:
//     a process named like the launched entry that is still there when the
//     window closes is Started, one that has already exited (or one that was
//     already running before the request) is not.
#include "LaunchObservation.h"
#include "LaunchOutcome.h"
#include "TerminalBackend.h"

#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QProcess>
#include <QStringList>
#include <QTemporaryDir>
#include <QtTest>

#ifdef Q_OS_WIN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <csignal>
#endif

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
    if (survive) {
        // PATH is the throwaway directory for this whole case, so a bare
        // `sleep` does not resolve inside this script either -- the shebang's
        // shell inherits the same scoped PATH. Use the absolute system binary,
        // exactly as the Windows branch below does with ping.exe. Without this
        // the child dies at once with `sleep: not found` and a surviving child
        // is reported as an observed ending (CI on ubuntu-latest, always).
        if (!QFile::exists(QStringLiteral("/bin/sleep")))
            return false;
        file.write("exec /bin/sleep 2\n");
    }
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

// A real process under a chosen name, without opening anything: a throwaway
// copy of a host binary. The name-based observation has to match what the
// process table carries, so the copy is what gives the case its name -- a
// wrapper script would be reported under its interpreter's name, which is one
// of the shapes this observation cannot see.
struct FixtureProgram {
    QString path;
    QStringList arguments;
};

constexpr int kFixtureLifetimeSeconds = 3;

FixtureProgram installFixtureProgram(const QString &directory,
                                     const QString &name, bool survive)
{
    FixtureProgram program;
#ifdef Q_OS_WIN
    QString systemRoot = qEnvironmentVariable("SystemRoot");
    if (systemRoot.isEmpty())
        systemRoot = QStringLiteral("C:/Windows");
    const QString source = systemRoot + QStringLiteral("/System32/ping.exe");
    program.path = directory + QLatin1Char('/') + name + QStringLiteral(".exe");
    program.arguments << QStringLiteral("-n")
                      << QString::number(survive ? kFixtureLifetimeSeconds : 1)
                      << QStringLiteral("127.0.0.1");
#else
    const QString source = QStringLiteral("/bin/sleep");
    program.path = directory + QLatin1Char('/') + name;
    program.arguments << QString::number(survive ? kFixtureLifetimeSeconds : 0);
#endif
    QFile::remove(program.path);
    if (!QFile::copy(source, program.path)) {
        program.path.clear();
        return program;
    }
    QFile::setPermissions(program.path,
                          QFileDevice::ReadOwner | QFileDevice::WriteOwner
                          | QFileDevice::ExeOwner | QFileDevice::ReadGroup
                          | QFileDevice::ExeGroup | QFileDevice::ReadOther
                          | QFileDevice::ExeOther);
    return program;
}

// A detached child outlives the case that started it; its own three seconds of
// life are only a fallback for a crashed test run. Waiting for the exit lets the
// throwaway directory be removed on Windows, where a running image holds a lock.
void terminateFixture(qint64 pid)
{
    if (pid <= 0)
        return;
#ifdef Q_OS_WIN
    HANDLE handle = OpenProcess(SYNCHRONIZE | PROCESS_TERMINATE, FALSE,
                                static_cast<DWORD>(pid));
    if (handle) {
        TerminateProcess(handle, 0);
        WaitForSingleObject(handle, 2000);
        CloseHandle(handle);
    }
#else
    ::kill(static_cast<pid_t>(pid), SIGKILL);
#endif
}

bool startFixture(const FixtureProgram &program, qint64 *pid)
{
    return QProcess::startDetached(program.path, program.arguments, QString(), pid)
            && pid != nullptr && *pid > 0;
}

}  // namespace

class TerminalBackendTest : public QObject {
    Q_OBJECT

private slots:
    void orderedProbeIsExplicitAndStartsWithKonsole();
    void unavailableWhenNoTerminalExists();
    void disabledBackendRefusesWithoutSpawning();
    void spawnedChildThatExitsImmediatelyIsAnObservedEndNotAStart();
    void anAcceptedLaunchThatMatchedNothingIsUnconfirmedNotAFailure();
    void survivingChildIsStartedWithItsPid();
    void observationWindowIsBounded();
    void processAliveRejectsImpossiblePids();
    void processAliveTurnsFalseOnceTheChildHasExited();
    void programNameIsResolvedFromTheEntryNotGuessed();
    void anUnobservableEntryIsARequestNeitherAStartNorAFailure();
    void fixtureProcessNamedLikeTheLaunchIsAnObservedStart();
    void fixtureProcessThatExitsImmediatelyIsNotAnObservedStart();
    void aProcessThatStartedBeforeTheRequestIsNotMatched();
    void startObservationWindowIsBounded();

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

void TerminalBackendTest::spawnedChildThatExitsImmediatelyIsAnObservedEndNotAStart()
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
    // state the guest logged as `launched`; it must not be Started. It is not
    // merely "unconfirmed" either: a pid this process was handed existed and
    // then did not, which is an observation, and it is the only shape that may
    // raise the unverified card.
    QVERIFY2(outcome.accepted(), "the spawn itself was accepted");
    QVERIFY2(!outcome.started(), "a child that already exited is not a start");
    QVERIFY2(outcome.ended(), "a pid that existed and then did not is an ending");
    QVERIFY2(!outcome.unconfirmed(),
             "an observed ending is not the same answer as \"nothing seen\"");
    QVERIFY2(outcome.pid > 0, "the ended observation carries the pid it saw");
    QVERIFY(!outcome.refused());
    // The request was made and then found unverified, in that order.
    QVERIFY(saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_REQUESTED")));
    QVERIFY(saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_UNVERIFIED")));
    QVERIFY(!saw(messages, QStringLiteral("CANOPY_TERMINAL_LAUNCH_OBSERVED")));
}

void TerminalBackendTest::anAcceptedLaunchThatMatchedNothingIsUnconfirmedNotAFailure()
{
    // The GIO shape: the OS took the request, a program name was resolved, one
    // bounded scan found no live process with that name. Nothing here may be
    // called a failure -- the application can well be on screen, because the
    // hand-off ran outside this process -- and nothing here may be called a
    // start either. It is the "cannot say" state, and the dock shows no card.
    const LaunchOutcome outcome = LaunchOutcome::acceptedUnverified();
    QVERIFY(outcome.unmatched());
    QVERIFY2(outcome.unconfirmed(), "a miss is neither a start nor a failure");
    QVERIFY2(outcome.accepted(), "the request did leave this process");
    QVERIFY2(!outcome.started(), "no process was observed");
    QVERIFY2(!outcome.ended(), "nothing was watched, so nothing ended");
    QVERIFY2(!outcome.refused(), "a miss is not a refusal");
    QCOMPARE(outcome.pid, qint64(0));
    // And the observed ending is a different answer with a different token.
    const LaunchOutcome ended = LaunchOutcome::observedEnd(4242);
    QVERIFY(ended.ended());
    QVERIFY(!ended.unconfirmed());
    QCOMPARE(ended.pid, qint64(4242));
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

// ---- The GIO route: observed by process name, never by pid -----------------
// g_app_info_launch() returns TRUE for an accepted hand-off and reports no pid
// at all, so the only handle this route has is the program name it resolved
// from the same desktop entry. These cases prove what that name can and cannot
// support, using a real process under that name -- and never open an
// application, a desktop session or a display.

void TerminalBackendTest::programNameIsResolvedFromTheEntryNotGuessed()
{
    // The executable of the entry is the process name the kernel will carry,
    // whatever directory GIO resolved it in.
    QCOMPARE(LaunchObservation::processNameFor(
                 QStringLiteral("/usr/lib/firefox/firefox"),
                 QStringLiteral("firefox.desktop")),
             QStringLiteral("firefox"));
    QCOMPARE(LaunchObservation::processNameFor(QStringLiteral("konsole"),
                                               QString()),
             QStringLiteral("konsole"));
    // No Exec: the entry's own id is the last name it identifies itself by.
    QCOMPARE(LaunchObservation::processNameFor(
                 QString(), QStringLiteral("nemo.desktop")),
             QStringLiteral("nemo"));
    QCOMPARE(LaunchObservation::processNameFor(
                 QString(), QStringLiteral("org.gnome.Calendar.desktop")),
             QStringLiteral("org.gnome.Calendar"));
    // Neither: nothing to watch, and nothing invented either.
    QCOMPARE(LaunchObservation::processNameFor(QString(), QString()), QString());
    QCOMPARE(LaunchObservation::processNameFor(QStringLiteral("/usr/bin/"),
                                               QString()),
             QString());
}

void TerminalBackendTest::anUnobservableEntryIsARequestNeitherAStartNorAFailure()
{
    // The state an entry with no Exec and no id earns. It must not be read as
    // a failure: the application may well have opened. And it must not be read
    // as a start: nothing was observed.
    const LaunchOutcome outcome = LaunchOutcome::requestOnly();
    QVERIFY(outcome.unobservable());
    QVERIFY2(outcome.accepted(), "the request did leave this process");
    QVERIFY2(!outcome.started(), "no process was observed");
    QVERIFY2(!outcome.refused(), "an unobservable request is not a refusal");
    QCOMPARE(outcome.pid, qint64(0));
    // The observation refuses to guess as well: no name, no start.
    QCOMPARE(LaunchObservation::observeStart(QString(),
                                             LaunchObservation::startClockNow()),
             qint64(0));
}

void TerminalBackendTest::fixtureProcessNamedLikeTheLaunchIsAnObservedStart()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    const QString name = QStringLiteral("canopyfixture");
    const FixtureProgram program = installFixtureProgram(directory.path(), name,
                                                         true);
    QVERIFY(!program.path.isEmpty());
    // Read the clock the way a launcher does: immediately before the request.
    const qint64 requestClock = LaunchObservation::startClockNow();
    QVERIFY(requestClock > 0);
    qint64 pid = 0;
    QVERIFY(startFixture(program, &pid));
    const qint64 observed = LaunchObservation::observeStart(name, requestClock);
    terminateFixture(pid);
    QVERIFY2(observed == pid,
             "a process named like the launch that outlived the window is a start");
    // The same name, but a request that has not happened yet, is not a start.
    QCOMPARE(LaunchObservation::observeStart(name,
                                             LaunchObservation::startClockNow()
                                                 + 60 * 60 * 1000),
             qint64(0));
}

void TerminalBackendTest::fixtureProcessThatExitsImmediatelyIsNotAnObservedStart()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    const QString name = QStringLiteral("canopygone");
    const FixtureProgram program = installFixtureProgram(directory.path(), name,
                                                         false);
    QVERIFY(!program.path.isEmpty());
    const qint64 requestClock = LaunchObservation::startClockNow();
    QVERIFY(requestClock > 0);
    qint64 pid = 0;
    QVERIFY(startFixture(program, &pid));
    // The OS started it; it is gone before the window closes. A launch that
    // cannot be seen to survive is unverified, never started.
    const qint64 observed = LaunchObservation::observeStart(name, requestClock);
    terminateFixture(pid);
    QCOMPARE(observed, qint64(0));
}

void TerminalBackendTest::aProcessThatStartedBeforeTheRequestIsNotMatched()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    const QString name = QStringLiteral("canopyearly");
    const FixtureProgram program = installFixtureProgram(directory.path(), name,
                                                         true);
    QVERIFY(!program.path.isEmpty());
    qint64 pid = 0;
    QVERIFY(startFixture(program, &pid));
    // Let it settle well past one clock tick, then take the request clock as a
    // launcher would. A single-instance app that hands the request to an
    // instance that was already running looks exactly like this: a live
    // process, of the right name, that this launch did not start.
    QTest::qWait(200);
    const qint64 requestClock = LaunchObservation::startClockNow();
    const qint64 observed = LaunchObservation::observeStart(name, requestClock);
    terminateFixture(pid);
    QCOMPARE(observed, qint64(0));
}

void TerminalBackendTest::startObservationWindowIsBounded()
{
    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    const qint64 requestClock = LaunchObservation::startClockNow();
    QVERIFY(requestClock > 0);
    QElapsedTimer clock;
    clock.start();
    // A name nothing on this host carries: nothing to find, so the window is
    // waited out exactly once and one scan is made.
    const qint64 observed = LaunchObservation::observeStart(
        QStringLiteral("canopyabsenti"), requestClock);
    const qint64 elapsed = clock.elapsed();
    QCOMPARE(observed, qint64(0));
    QVERIFY2(elapsed >= LaunchObservation::kStartWindowMs,
             qPrintable(QStringLiteral("window not waited out: %1 ms")
                                .arg(elapsed)));
    QVERIFY2(elapsed < 5000,
             qPrintable(QStringLiteral("unbounded observation: %1 ms").arg(elapsed)));
}

QTEST_GUILESS_MAIN(TerminalBackendTest)
#include "TerminalBackendTest.moc"
