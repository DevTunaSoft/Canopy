// Offline tests for SingleInstanceGuard. No display or Qt Quick is needed;
// run with QT_QPA_PLATFORM=offscreen for consistency with the Classic host.
//
// The two-instance tests start a real child process of this same binary in
// "--holder LOCK" mode. The child acquires the guard exactly as main() does,
// then holds it until its stdin closes (graceful exit, lock released) or it
// is killed (crash, lock left behind and recovered as stale).
//
// The "--probe LOCK" child runs one acquire() and prints its decision and
// duration. The bounded-wait and FIFO regressions run it under a timeout, so a
// blocking implementation fails the test instead of hanging the suite.

#include "SingleInstanceGuard.h"

#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QProcess>
#include <QStandardPaths>
#include <QTemporaryDir>
#include <QTest>

#include <chrono>
#include <cstdio>
#include <iostream>
#include <stdexcept>
#include <string>

#if defined(Q_OS_WIN)
#  ifndef NOMINMAX
#    define NOMINMAX
#  endif
#  include <windows.h>
#  include <fcntl.h>
#  include <io.h>
#  include <share.h>
#  include <sys/locking.h>
#  include <sys/stat.h>
#else
#  include <fcntl.h>
#  include <sys/file.h>
#  include <sys/stat.h>
#  include <unistd.h>
#endif

using namespace canopy_single_instance;

namespace {

constexpr const char *kHoldingLine = "HOLDING";

// Child entry point: take the lock like main() does, then wait for EOF.
int runHolder(const QString &lockPath) {
    SingleInstanceGuard guard(lockPath);
    const Decision decision = guard.acquire(-1, QStringLiteral("holder"));
    if (!decision.granted()) {
        std::cout << "REJECTED " << decision.name() << std::endl;
        return 3;
    }
    std::cout << kHoldingLine << ' ' << decision.pid << std::endl;
    ScopedInstanceLock lock(guard, decision.pid);
    std::string ignored;
    std::getline(std::cin, ignored);  // returns at EOF or when the parent kills us
    return 0;
}

// Child entry point for the bounded-wait and FIFO regressions: one acquire(),
// then "DECISION <name> <ms>" on stdout.
int runProbe(const QString &lockPath) {
    SingleInstanceGuard guard(lockPath);
    const auto start = std::chrono::steady_clock::now();
    const Decision decision = guard.acquire(-1, QStringLiteral("probe"));
    const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                        std::chrono::steady_clock::now() - start).count();
    std::cout << "DECISION " << decision.name() << ' ' << ms << std::endl;
    if (decision.granted())
        guard.release(decision.pid);
    return 0;
}

struct ProbeResult {
    bool finished = false;
    std::string name;
    long long ms = -1;
};

// Runs one probe child with a hard wall-clock limit. A child that blocks is
// killed and reported as not finished.
ProbeResult runProbeChild(const QString &lockPath) {
    ProbeResult result;
    QProcess child;
    child.setProcessChannelMode(QProcess::ForwardedErrorChannel);
    child.start(QCoreApplication::applicationFilePath(),
                {QStringLiteral("--probe"), lockPath});
    if (!child.waitForStarted(10000))
        return result;
    result.finished = child.waitForFinished(15000);
    if (!result.finished) {
        child.kill();
        child.waitForFinished(5000);
        return result;
    }
    const QStringList parts = QString::fromLocal8Bit(child.readAllStandardOutput())
                                  .simplified().split(QLatin1Char(' '));
    if (parts.size() == 3 && parts.at(0) == QStringLiteral("DECISION")) {
        result.name = parts.at(1).toStdString();
        result.ms = parts.at(2).toLongLong();
    }
    return result;
}

// Holds the "<lock>.guard" mutex from this process, the way a live instance
// does. Returns a descriptor, or -1 when the lock could not be taken.
#if defined(Q_OS_WIN)
int holdGuardFile(const QString &guardPath) {
    const std::wstring wide = guardPath.toStdWString();
    int fd = -1;
    if (_wsopen_s(&fd, wide.c_str(), _O_RDWR | _O_CREAT, _SH_DENYNO,
                  _S_IREAD | _S_IWRITE) != 0)
        return -1;
    _lseek(fd, 0, SEEK_SET);
    if (_locking(fd, _LK_NBLCK, 1) != 0) {
        _close(fd);
        return -1;
    }
    return fd;
}

void releaseGuardFile(int fd) {
    _lseek(fd, 0, SEEK_SET);
    _locking(fd, _LK_UNLCK, 1);
    _close(fd);
}
#else
int holdGuardFile(const QString &guardPath) {
    const int fd = ::open(guardPath.toLocal8Bit().constData(), O_RDWR | O_CREAT, 0600);
    if (fd < 0)
        return -1;
    if (::flock(fd, LOCK_EX | LOCK_NB) != 0) {
        ::close(fd);
        return -1;
    }
    return fd;
}

void releaseGuardFile(int fd) {
    ::close(fd);
}
#endif

}  // namespace

class SingleInstanceGuardTest : public QObject {
    Q_OBJECT

private:
    QString lockPath() const { return m_dir.filePath(QStringLiteral("shell.lock")); }

    QByteArray rawLock() const {
        QFile file(lockPath());
        if (!file.open(QIODevice::ReadOnly))
            return QByteArray();
        return file.readAll();
    }

    void seed(const QByteArray &text) const {
        QFile file(lockPath());
        QVERIFY(file.open(QIODevice::WriteOnly | QIODevice::Truncate));
        file.write(text);
    }

    // Starts a holder child and waits until it reports it owns the lock.
    QProcess *startHolder() {
        auto *child = new QProcess(this);
        child->setProcessChannelMode(QProcess::ForwardedErrorChannel);
        child->start(QCoreApplication::applicationFilePath(),
                     {QStringLiteral("--holder"), lockPath()});
        if (!child->waitForStarted(10000)) {
            delete child;
            return nullptr;
        }
        QByteArray line;
        while (!line.contains('\n')) {
            if (!child->waitForReadyRead(10000)) {
                child->kill();
                child->waitForFinished(5000);
                delete child;
                return nullptr;
            }
            line += child->readAllStandardOutput();
        }
        if (!line.startsWith(kHoldingLine)) {
            child->kill();
            child->waitForFinished(5000);
            delete child;
            return nullptr;
        }
        return child;
    }

private slots:
    void initTestCase() {
        QVERIFY(m_dir.isValid());
    }

    void init() {
        QFile::remove(lockPath());
        QFile::remove(lockPath() + QStringLiteral(".guard"));
    }

    // Core scenario: a live first instance blocks a second one; a graceful
    // first-instance exit removes the lock so the next start is granted.
    void secondInstanceRejectedWhileFirstLives_thenRecoveredAfterExit() {
        QProcess *first = startHolder();
        QVERIFY2(first, "first instance failed to acquire the lock");
        const qint64 firstPid = first->processId();
        const QByteArray firstRecord = rawLock();
        QVERIFY(!firstRecord.isEmpty());

        SingleInstanceGuard guard(lockPath());
        const Decision second = guard.acquire(QCoreApplication::applicationPid(),
                                              QStringLiteral("second"));
        QCOMPARE(QString::fromLatin1(second.name()), QStringLiteral("COMPETING_INSTANCE"));
        QVERIFY(!second.granted());
        QCOMPARE(second.previousPid, firstPid);
        QCOMPARE(rawLock(), firstRecord);  // rejected start must not touch the lock

        // First instance exits normally: its stdin closes and it releases.
        first->closeWriteChannel();
        QVERIFY(first->waitForFinished(10000));
        QCOMPARE(first->exitStatus(), QProcess::NormalExit);
        QCOMPARE(first->exitCode(), 0);
        QVERIFY2(!QFile::exists(lockPath()), "lock not released on graceful exit");
        delete first;

        const Decision retry = guard.acquire(QCoreApplication::applicationPid(),
                                             QStringLiteral("second"));
        QCOMPARE(QString::fromLatin1(retry.name()), QStringLiteral("ACQUIRED"));
        QVERIFY(retry.granted());
        QVERIFY(guard.release());
    }

    // Crash path: the first instance is killed while holding the lock. The
    // lock survives with a dead PID and the next instance recovers it.
    void staleLockFromKilledInstanceIsRecovered() {
        QProcess *first = startHolder();
        QVERIFY2(first, "first instance failed to acquire the lock");
        const qint64 firstPid = first->processId();
        first->kill();
        QVERIFY(first->waitForFinished(10000));
        delete first;
        QVERIFY2(QFile::exists(lockPath()), "killed owner should leave its lock behind");

        SingleInstanceGuard guard(lockPath());
        const Decision decision = guard.acquire(QCoreApplication::applicationPid(),
                                                QStringLiteral("second"));
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("STALE_TAKEN_OVER"));
        QVERIFY(decision.granted());
        QCOMPARE(decision.previousPid, firstPid);
        QVERIFY(guard.release());
        QVERIFY(!QFile::exists(lockPath()));
    }

    void acquireWritesVersionedRecordAndReleasesOnlyOwn() {
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(4242, QStringLiteral("classic-shell"));
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("ACQUIRED"));
        QVERIFY(QString::fromUtf8(rawLock()).contains(QStringLiteral("\"pid\": 4242")) ||
                QString::fromUtf8(rawLock()).contains(QStringLiteral("\"pid\":4242")));
        QVERIFY(!guard.release(9999));
        QVERIFY(QFile::exists(lockPath()));
        QVERIFY(guard.release(4242));
        QVERIFY(!QFile::exists(lockPath()));
        QVERIFY(!guard.release(4242));
    }

    void alreadyOwnedWhenSamePidRecorded() {
        seed("{\"owner\":\"old\",\"pid\":2002,\"version\":1}\n");
        SingleInstanceGuard guard(lockPath(), [](qint64) { return true; });
        const Decision decision = guard.acquire(2002);
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("ALREADY_OWNED"));
        QVERIFY(decision.granted());
    }

    void neverPolicyKeepsDeadOwnersLock() {
        seed("{\"owner\":\"old\",\"pid\":5002,\"version\":1}\n");
        const QByteArray before = rawLock();
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(6002, QStringLiteral("x"), Policy::Never);
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("STALE_LOCK_BLOCKED"));
        QVERIFY(!decision.granted());
        QCOMPARE(rawLock(), before);
    }

    void alwaysPolicyTakesOverLiveOwner() {
        seed("{\"owner\":\"old\",\"pid\":3003,\"version\":1}\n");
        SingleInstanceGuard guard(lockPath(), [](qint64) { return true; });
        const Decision decision = guard.acquire(4003, QStringLiteral("x"), Policy::Always);
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("LIVE_TAKEN_OVER"));
        QVERIFY(decision.granted());
        QCOMPARE(decision.previousPid, 3003);
    }

    void malformedLockRefusedWithoutOverwrite() {
        seed("{not json");
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7001);
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("INVALID_LOCK"));
        QVERIFY(!decision.granted());
        QCOMPARE(rawLock(), QByteArray("{not json"));
    }

    void wrongVersionAndBadPidAreInvalid() {
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const char *bad[] = {
            "{\"owner\":\"o\",\"pid\":12,\"version\":2}",
            "{\"owner\":\"o\",\"pid\":0,\"version\":1}",
            "{\"owner\":\"o\",\"pid\":\"12\",\"version\":1}",
            "{\"owner\":\"o\",\"pid\":true,\"version\":1}",
            "{\"owner\":\"\",\"pid\":12,\"version\":1}",
            "[]",
        };
        for (const char *text : bad) {
            seed(text);
            QCOMPARE(QString::fromLatin1(guard.acquire(7100).name()),
                     QStringLiteral("INVALID_LOCK"));
        }
    }

    void oversizedLockRefused() {
        seed(QByteArray(4097, 'x'));
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        QCOMPARE(QString::fromLatin1(guard.acquire(7002).name()),
                 QStringLiteral("INVALID_LOCK"));
        QCOMPARE(rawLock().size(), 4097);
    }

    void alwaysReplacesMalformedLock() {
        seed("garbage");
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7003, QStringLiteral("x"), Policy::Always);
        QVERIFY(decision.granted());
        QVERIFY(QString::fromUtf8(rawLock()).contains(QStringLiteral("7003")));
    }

    void invalidArgumentsThrow() {
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        QVERIFY_EXCEPTION_THROWN(guard.acquire(0), std::invalid_argument);
        QVERIFY_EXCEPTION_THROWN(guard.acquire(5, QString()), std::invalid_argument);
        QVERIFY_EXCEPTION_THROWN(guard.release(0), std::invalid_argument);
    }

    void defaultProbeSeesCurrentProcessOnly() {
        QVERIFY(pidIsAlive(QCoreApplication::applicationPid()));
        QVERIFY(!pidIsAlive(0));
        QVERIFY(!pidIsAlive(-5));
    }

    void defaultLockPathHonoursEnvironmentOverride() {
        qputenv("CANOPY_SINGLE_INSTANCE_LOCK", lockPath().toLocal8Bit());
        QCOMPARE(defaultLockPath(), lockPath());
        qunsetenv("CANOPY_SINGLE_INSTANCE_LOCK");
        QVERIFY(defaultLockPath().endsWith(QStringLiteral("canopy-classic-spike.lock")));
    }

    // Finding 9: no shared temp-dir fallback. With no runtime dir the default
    // path is empty (fail closed); it must never resolve inside the temp dir.
    void lockPathNeverFallsBackToTempDir() {
        qunsetenv("CANOPY_SINGLE_INSTANCE_LOCK");
        qunsetenv("XDG_RUNTIME_DIR");
        const QString path = defaultLockPath();
        if (path.isEmpty())
            return;  // fail closed: acceptable
        const QString temp = QDir(QStandardPaths::writableLocation(QStandardPaths::TempLocation))
                                 .canonicalPath();
        const QString dir = QFileInfo(path).absoluteDir().canonicalPath();
        QVERIFY2(!temp.isEmpty() && dir != temp && !dir.startsWith(temp + QLatin1Char('/')),
                 qPrintable(QStringLiteral("default lock path is inside the temp dir: ") + path));
    }

    // Finding 9: an empty lock path refuses with a clear code and touches nothing.
    void emptyLockPathFailsClosed() {
        SingleInstanceGuard guard{QString()};
        const Decision decision = guard.acquire(7400, QStringLiteral("x"));
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("NO_SECURE_LOCK_DIR"));
        QVERIFY(!decision.granted());
        QVERIFY(!guard.release(7400));
    }

    // Finding 10: a forged pid 1 is malformed, not a live owner.
    void forgedPidOneIsMalformedNotAlive() {
        QVERIFY(!pidIsAlive(1));
        seed("{\"owner\":\"x\",\"pid\":1,\"version\":1}\n");
        const QByteArray before = rawLock();
        SingleInstanceGuard guard(lockPath(), [](qint64) { return true; });
        const Decision decision = guard.acquire(7500, QStringLiteral("x"));
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("INVALID_LOCK"));
        QVERIFY(!decision.granted());
        QCOMPARE(rawLock(), before);
    }

    // Finding 13: pids above the pid_t/DWORD range are malformed and must not
    // alias onto an unrelated process when narrowed. Low valid pids still count.
    void outOfRangePidIsMalformedAndDoesNotAlias() {
        const qint64 self = QCoreApplication::applicationPid();
        QVERIFY(!pidIsAlive((qint64(1) << 32) + self));
        seed("{\"owner\":\"x\",\"pid\":4294967296,\"version\":1}\n");
        SingleInstanceGuard guard(lockPath(), [](qint64) { return true; });
        QCOMPARE(QString::fromLatin1(guard.acquire(7600).name()), QStringLiteral("INVALID_LOCK"));
        seed("{\"owner\":\"x\",\"pid\":2,\"version\":1}\n");
        QCOMPARE(QString::fromLatin1(guard.acquire(7601).name()),
                 QStringLiteral("COMPETING_INSTANCE"));
    }

    // Finding 12 (Windows): ERROR_ACCESS_DENIED on OpenProcess means the process
    // exists but is not openable by this user. PID 4 (System) is such a process
    // for a non-elevated user, so it must count as alive, not be taken over.
    void systemProcessIsAliveWhenOpenIsDenied() {
#if defined(Q_OS_WIN)
        QVERIFY(pidIsAlive(4));
#else
        QSKIP("Windows-only: ERROR_ACCESS_DENIED classification");
#endif
    }

    // Finding 14: another holder of the guard mutex must not block acquire()
    // for minutes. The child has to return INVALID_LOCK within the 5 s budget.
    void guardMutexWaitIsBoundedAndFailsClosed() {
        const int held = holdGuardFile(lockPath() + QStringLiteral(".guard"));
        QVERIFY2(held >= 0, "could not hold the guard mutex");
        const ProbeResult result = runProbeChild(lockPath());
        releaseGuardFile(held);
        QVERIFY2(result.finished, "acquire() blocked on the guard mutex without a bound");
        QCOMPARE(QString::fromStdString(result.name), QStringLiteral("INVALID_LOCK"));
        QVERIFY2(result.ms >= 0 && result.ms < 5000, "guard wait exceeded the 5 s budget");
        QVERIFY(!QFile::exists(lockPath()));
    }

    // Finding 11 (POSIX): a FIFO at the lock path must be rejected, never opened
    // blocking. Windows has no FIFOs, so this check is POSIX-only.
    void fifoLockPathRejectedWithoutBlocking() {
#if defined(Q_OS_WIN)
        QSKIP("FIFO lock paths are POSIX-only");
#else
        QVERIFY(::mkfifo(lockPath().toLocal8Bit().constData(), 0600) == 0);
        const ProbeResult result = runProbeChild(lockPath());
        QVERIFY2(result.finished, "acquire() blocked opening a FIFO lock path");
        QCOMPARE(QString::fromStdString(result.name), QStringLiteral("INVALID_LOCK"));
        QVERIFY2(result.ms >= 0 && result.ms < 5000, "FIFO rejection exceeded the 5 s budget");
#endif
    }

    // Finding 16 (POSIX): the guard file must not be created through a symlink.
    // The victim path must stay absent after a refused acquire.
    void guardFileSymlinkIsNotFollowed() {
#if defined(Q_OS_WIN)
        QSKIP("Symlink guard path is POSIX-only in this test");
#else
        const QString victim = m_dir.filePath(QStringLiteral("victim-created-by-follow.txt"));
        QVERIFY(::symlink(victim.toLocal8Bit().constData(),
                          (lockPath() + QStringLiteral(".guard")).toLocal8Bit().constData()) == 0);
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7700, QStringLiteral("x"));
        QVERIFY(!decision.granted());
        QVERIFY2(!QFile::exists(victim), "guard open followed a symlink and created its target");
        QVERIFY(!QFile::exists(lockPath()));
#endif
    }

private:
    QTemporaryDir m_dir;
};

int main(int argc, char *argv[]) {
    QCoreApplication app(argc, argv);
    const QStringList args = QCoreApplication::arguments();
    if (args.size() == 3 && args.at(1) == QStringLiteral("--holder"))
        return runHolder(args.at(2));
    if (args.size() == 3 && args.at(1) == QStringLiteral("--probe"))
        return runProbe(args.at(2));
    SingleInstanceGuardTest test;
    return QTest::qExec(&test, argc, argv);
}

#include "SingleInstanceGuardTest.moc"
