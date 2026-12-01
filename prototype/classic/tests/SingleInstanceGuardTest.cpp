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
#include <optional>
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

// Sets an environment variable for the lifetime of the object and restores the
// caller's value, or its absence, on destruction, so a failed QVERIFY cannot
// leak state into later tests. std::nullopt unsets the variable.
class ScopedEnv {
public:
    ScopedEnv(const char *name, std::optional<QByteArray> value)
        : m_name(name), m_hadValue(qEnvironmentVariableIsSet(name)), m_saved(qgetenv(name)) {
        if (value)
            qputenv(name, *value);
        else
            qunsetenv(name);
    }
    ~ScopedEnv() {
        if (m_hadValue)
            qputenv(m_name, m_saved);
        else
            qunsetenv(m_name);
    }
    ScopedEnv(const ScopedEnv &) = delete;
    ScopedEnv &operator=(const ScopedEnv &) = delete;

private:
    const char *m_name;
    bool m_hadValue;
    QByteArray m_saved;
};

#if defined(Q_OS_WIN)
// True when the path itself is a reparse point (directory junction or symlink).
bool isReparsePath(const QString &path) {
    const DWORD attrs = GetFileAttributesW(path.toStdWString().c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT);
}

// Creates a directory junction with cmd /c mklink /J. No admin rights needed.
bool makeJunction(const QString &link, const QString &target) {
    QProcess mklink;
    mklink.start(QStringLiteral("cmd"),
                 {QStringLiteral("/c"), QStringLiteral("mklink"), QStringLiteral("/J"),
                  QDir::toNativeSeparators(link), QDir::toNativeSeparators(target)});
    if (!mklink.waitForStarted(10000) || !mklink.waitForFinished(20000))
        return false;
    return mklink.exitCode() == 0 && isReparsePath(link);
}

// Creates a file symlink with cmd /c mklink. Needs Developer Mode or the symlink
// privilege; the caller skips the test when this returns false.
bool makeFileSymlink(const QString &link, const QString &target) {
    QProcess mklink;
    mklink.start(QStringLiteral("cmd"),
                 {QStringLiteral("/c"), QStringLiteral("mklink"),
                  QDir::toNativeSeparators(link), QDir::toNativeSeparators(target)});
    if (!mklink.waitForStarted(10000) || !mklink.waitForFinished(20000))
        return false;
    return mklink.exitCode() == 0 && isReparsePath(link);
}

// Removes a reparse-point entry only: a junction via RemoveDirectoryW, a file
// symlink via DeleteFileW. Neither call recurses, so a junction's target is
// never touched. Plain files and real directories are left alone.
void removeLinkIfPresent(const QString &path) {
    const std::wstring wide = path.toStdWString();
    const DWORD attrs = GetFileAttributesW(wide.c_str());
    if (attrs == INVALID_FILE_ATTRIBUTES || !(attrs & FILE_ATTRIBUTE_REPARSE_POINT))
        return;
    if (attrs & FILE_ATTRIBUTE_DIRECTORY)
        RemoveDirectoryW(wide.c_str());
    else
        DeleteFileW(wide.c_str());
}

// Removes a link at scope exit, so a failed QVERIFY cannot leave it behind.
class LinkRemover {
public:
    explicit LinkRemover(QString path) : m_path(std::move(path)) {}
    ~LinkRemover() { removeLinkIfPresent(m_path); }
    LinkRemover(const LinkRemover &) = delete;
    LinkRemover &operator=(const LinkRemover &) = delete;

private:
    QString m_path;
};

// Whole-file read, used to check a victim file is untouched. Empty when unreadable.
QByteArray readWholeFile(const QString &path) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly))
        return QByteArray();
    return file.readAll();
}

// True when this user can open PID 4 (System) for limited query information.
// The access-denied tests need the denied branch, so they skip when it is open.
bool pidFourOpenable() {
    HANDLE handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, 4);
    if (handle == nullptr)
        return false;
    CloseHandle(handle);
    return true;
}

// Installs a pre-open hook for one scope and clears it on exit, so a failed
// QVERIFY cannot leave a swap hook set for later tests.
class ScopedPreOpenHook {
public:
    explicit ScopedPreOpenHook(PreOpenHook hook) {
        setPreOpenHookForTesting(std::move(hook));
    }
    ~ScopedPreOpenHook() {
        setPreOpenHookForTesting(PreOpenHook());
    }
    ScopedPreOpenHook(const ScopedPreOpenHook &) = delete;
    ScopedPreOpenHook &operator=(const ScopedPreOpenHook &) = delete;
};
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
#if defined(Q_OS_WIN)
        removeLinkIfPresent(lockPath());
        removeLinkIfPresent(lockPath() + QStringLiteral(".guard"));
#endif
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

    // Finding 19: acquire() must refuse pids 0 and 1 before any file is written.
    // read() treats a lock recording pid 1 as malformed, so a pid-1 lock would
    // never be removed by release() and would block every later start.
    void acquireRefusesPidBelowTwoWithoutWritingLock() {
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        QVERIFY_EXCEPTION_THROWN(guard.acquire(0), std::invalid_argument);
        QVERIFY(!QFile::exists(lockPath()));
        QVERIFY(!QFile::exists(lockPath() + QStringLiteral(".guard")));
        QVERIFY_EXCEPTION_THROWN(guard.acquire(1), std::invalid_argument);
        QVERIFY(!QFile::exists(lockPath()));
        QVERIFY(!QFile::exists(lockPath() + QStringLiteral(".guard")));
    }

    // Finding 19: a pid-1 attempt must not leave a lock that blocks the next real
    // start. Whether the attempt throws is pinned by the test above, so it is not
    // asserted here; this test checks the outcome the next start sees. release()
    // removes the lock file only; "<lock>.guard" persists by design and is not
    // checked.
    void pidOneLeavesNoStickyLock() {
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        try {
            guard.acquire(1);
        } catch (const std::invalid_argument &) {
            // Refused, as required.
        }
        const Decision later = guard.acquire(2000000, QStringLiteral("canopy-classic"));
        QCOMPARE(QString::fromLatin1(later.name()), QStringLiteral("ACQUIRED"));
        QVERIFY(guard.release(2000000));
        QVERIFY(!QFile::exists(lockPath()));
    }

    void defaultProbeSeesCurrentProcessOnly() {
        QVERIFY(pidIsAlive(QCoreApplication::applicationPid()));
        QVERIFY(!pidIsAlive(0));
        QVERIFY(!pidIsAlive(-5));
    }

    // Review G3: this test pins its own environment. XDG_RUNTIME_DIR points at a
    // runtime directory the test creates, and ScopedEnv restores the caller's
    // values afterwards even when a check fails. The directory sits under the
    // home directory because the guard refuses runtime dirs inside the temp dir.
    void defaultLockPathHonoursEnvironmentOverride() {
        QTemporaryDir runtime(QDir::homePath() + QStringLiteral("/.canopy-guard-runtime-XXXXXX"));
        QVERIFY(runtime.isValid());
        const QString runtimeDir = QDir(runtime.path()).canonicalPath();
        const QString temp =
            QDir(QStandardPaths::writableLocation(QStandardPaths::TempLocation)).canonicalPath();
        if (!temp.isEmpty()
            && (runtimeDir == temp || runtimeDir.startsWith(temp + QLatin1Char('/'))))
            QSKIP("home directory is inside the temp dir: no usable runtime dir for this test");

        ScopedEnv runtimeEnv("XDG_RUNTIME_DIR", runtime.path().toLocal8Bit());
        {
            ScopedEnv overrideEnv("CANOPY_SINGLE_INSTANCE_LOCK", lockPath().toLocal8Bit());
            QCOMPARE(defaultLockPath(), lockPath());
        }
        ScopedEnv noOverride("CANOPY_SINGLE_INSTANCE_LOCK", std::nullopt);
        const QString fallback = defaultLockPath();
        QVERIFY2(fallback.endsWith(QStringLiteral("canopy-classic-spike.lock")),
                 qPrintable(fallback));
#if !defined(Q_OS_WIN)
        QCOMPARE(QFileInfo(fallback).absoluteDir().canonicalPath(), runtimeDir);
#endif
        // Review G3: with no runtime dir the default path is empty and acquire()
        // refuses, which is what a headless CI runner gets. XDG_RUNTIME_DIR is
        // unset only in this nested scope.
#if !defined(Q_OS_WIN)
        {
            ScopedEnv noRuntime("XDG_RUNTIME_DIR", std::nullopt);
            const QString empty = defaultLockPath();
            QVERIFY2(empty.isEmpty(), qPrintable(empty));
            SingleInstanceGuard guard{empty};
            QCOMPARE(QString::fromLatin1(guard.acquire(7430, QStringLiteral("x")).name()),
                     QStringLiteral("NO_SECURE_LOCK_DIR"));
        }
#endif
    }

    // Review G3 (Linux): with XDG_RUNTIME_DIR unset, Qt's fallback runtime dir
    // lies under the temp dir, which the guard refuses. The default path is then
    // empty and acquire() fails closed.
    void defaultLockPathEmptyWithoutRuntimeDir() {
#if defined(Q_OS_WIN)
        QSKIP("POSIX runtime-dir rule: Windows uses the profile directory");
#elif !defined(Q_OS_LINUX)
        QSKIP("Linux-specific XDG_RUNTIME_DIR fallback rule");
#else
        ScopedEnv noOverride("CANOPY_SINGLE_INSTANCE_LOCK", std::nullopt);
        ScopedEnv noRuntime("XDG_RUNTIME_DIR", std::nullopt);
        const QString path = defaultLockPath();
        QVERIFY2(path.isEmpty(), qPrintable(path));
        SingleInstanceGuard guard{path};
        QCOMPARE(QString::fromLatin1(guard.acquire(7410, QStringLiteral("x")).name()),
                 QStringLiteral("NO_SECURE_LOCK_DIR"));
#endif
    }

    // Finding 9: no shared temp-dir fallback. With no runtime dir the default
    // path is empty (fail closed); it must never resolve inside the temp dir.
    void lockPathNeverFallsBackToTempDir() {
        ScopedEnv noOverride("CANOPY_SINGLE_INSTANCE_LOCK", std::nullopt);
        ScopedEnv noRuntime("XDG_RUNTIME_DIR", std::nullopt);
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

    // Finding 12 (Windows) and review G4: ERROR_ACCESS_DENIED on OpenProcess means
    // the process exists but is not openable by this user. PID 4 (System) is such
    // a process for a non-elevated user. The denied branch must classify it as
    // alive but unverified. The direct classification checks are the
    // pidAliveAfterOpenError* tests below. Where PID 4 can be opened, the denied
    // branch is not reached, so the test skips.
    void systemProcessIsAliveWhenOpenIsDenied() {
#if defined(Q_OS_WIN)
        HANDLE handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, 4);
        if (handle != nullptr) {
            CloseHandle(handle);
            QSKIP("PID 4 is openable by this user: the access-denied branch is not reached");
        }
        QVERIFY2(GetLastError() == static_cast<DWORD>(ERROR_ACCESS_DENIED),
                 "unexpected OpenProcess error for PID 4");
        QVERIFY(pidIsAlive(4));
        QVERIFY2(pidLiveness(4) == PidLiveness::AliveUnverified,
                 "PID 4 is access-denied but not classified as AliveUnverified");
#else
        QSKIP("Windows-only: ERROR_ACCESS_DENIED classification");
#endif
    }

    // Review G4: the denied-open classification, tested directly. ERROR_ACCESS_DENIED
    // means the process exists but this user cannot open it, so it counts as alive.
    void pidAliveAfterOpenErrorAccessDeniedIsAlive() {
#if defined(Q_OS_WIN)
        QVERIFY(pidAliveAfterOpenError(ERROR_ACCESS_DENIED));
#else
        QSKIP("Windows-only: OpenProcess error classification");
#endif
    }

    // OpenProcess documents ERROR_INVALID_PARAMETER for PID 0, and the native
    // process-open contract identifies an invalid client ID separately from
    // resource failures. PID 0 is rejected before OpenProcess here; an invalid
    // parameter result for this call therefore means the recorded PID is invalid.
    void pidAliveAfterOpenErrorInvalidParameterMeansDead() {
#if defined(Q_OS_WIN)
        QVERIFY(!pidAliveAfterOpenError(ERROR_INVALID_PARAMETER));
        QCOMPARE(pidLiveness(1), PidLiveness::Dead);  // rejected before OpenProcess
#else
        QSKIP("Windows-only: OpenProcess error classification");
#endif
    }

    // Resource and transient failures do not prove that the recorded PID exited.
    void pidAliveAfterOpenErrorResourceAndTransientAreUnverified() {
#if defined(Q_OS_WIN)
        const DWORD indeterminateErrors[] = {ERROR_NOT_ENOUGH_MEMORY, ERROR_BUSY,
                                             ERROR_TOO_MANY_OPEN_FILES};
        for (const DWORD error : indeterminateErrors)
            QVERIFY2(pidAliveAfterOpenError(error), "indeterminate OpenProcess error was dead");
#else
        QSKIP("Windows-only: OpenProcess error classification");
#endif
    }

    // Review G4: pidIsAlive(4) through the real OS call. OpenProcess is called
    // directly first, so the test records which branch the OS took: a handle
    // (then STILL_ACTIVE) or ERROR_ACCESS_DENIED. pidIsAlive(4) must be true
    // either way.
    void systemProcessIsAliveThroughRealOpenProcess() {
#if defined(Q_OS_WIN)
        HANDLE handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, 4);
        if (handle != nullptr) {
            DWORD exitCode = 0;
            const BOOL queried = GetExitCodeProcess(handle, &exitCode);
            CloseHandle(handle);
            QVERIFY(queried != FALSE);
            QCOMPARE(exitCode, static_cast<DWORD>(STILL_ACTIVE));
        } else {
            QCOMPARE(GetLastError(), static_cast<DWORD>(ERROR_ACCESS_DENIED));
        }
        QVERIFY(pidIsAlive(4));
#else
        QSKIP("Windows-only: System process (PID 4)");
#endif
    }

    // Review defect (Windows): GetExitCodeProcess reports STILL_ACTIVE (259) for a
    // process that exited with that code, so the old check read an exited owner as
    // alive and its stale lock was never reclaimed. The child is this test binary in
    // --exit-259 mode, which returns 259. The test keeps the child's handle open, so
    // OpenProcess by PID still succeeds for the exited process: the case the old
    // check got wrong.
    void exitedProcessWithStillActiveCodeIsDead() {
#if defined(Q_OS_WIN)
        std::wstring exe(32768, L'\0');
        const DWORD len = GetModuleFileNameW(nullptr, exe.data(), static_cast<DWORD>(exe.size()));
        QVERIFY(len > 0 && len < exe.size());
        exe.resize(len);
        std::wstring commandLine = L"\"" + exe + L"\" --exit-259";
        STARTUPINFOW startup{};
        startup.cb = sizeof(startup);
        PROCESS_INFORMATION child{};
        QVERIFY2(CreateProcessW(nullptr, commandLine.data(), nullptr, nullptr, FALSE, 0,
                                nullptr, nullptr, &startup, &child),
                 "could not start the --exit-259 child");
        CloseHandle(child.hThread);
        QCOMPARE(WaitForSingleObject(child.hProcess, 30000), WAIT_OBJECT_0);
        DWORD code = 0;
        QVERIFY(GetExitCodeProcess(child.hProcess, &code));
        QCOMPARE(code, DWORD(259));
        const qint64 pid = static_cast<qint64>(child.dwProcessId);
        const PidLiveness liveness = pidLiveness(pid);
        const bool alive = pidIsAlive(pid);
        CloseHandle(child.hProcess);
        QVERIFY2(liveness == PidLiveness::Dead,
                 "an exited process whose exit code is 259 (STILL_ACTIVE) was read as live");
        QVERIFY(!alive);
#else
        QSKIP("Windows-only: exit-code liveness check");
#endif
    }

    // Review G1 (Windows): a crash-left lock whose PID was reused by a process this
    // user cannot open is refused, not taken over. PID 4 (System) stands in for an
    // elevated or SYSTEM process. The refusal must say the holder could not be
    // verified, name the lock file and give both recovery steps. The lock is kept.
    void unverifiedHolderRefusalNamesLockAndRecovery() {
#if defined(Q_OS_WIN)
        if (pidFourOpenable())
            QSKIP("PID 4 is openable by this user: the access-denied refusal is not reached");
        seed("{\"owner\":\"old\",\"pid\":4,\"version\":1}\n");
        const QByteArray before = rawLock();
        SingleInstanceGuard guard(lockPath());
        const Decision decision = guard.acquire(7910, QStringLiteral("x"));
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("COMPETING_INSTANCE"));
        QVERIFY(!decision.granted());
        QCOMPARE(decision.previousPid, qint64(4));
        QCOMPARE(rawLock(), before);  // fail closed: the lock is not touched
        const QString &reason = decision.reason;
        QVERIFY2(reason.contains(QStringLiteral("holder PID 4 could not be verified")),
                 qPrintable(reason));
        QVERIFY2(reason.contains(QStringLiteral("process open failed for an indeterminate reason")),
                 qPrintable(reason));
        QVERIFY2(reason.contains(lockPath()), qPrintable(reason));
        QVERIFY2(reason.contains(QStringLiteral("delete the lock file")), qPrintable(reason));
        QVERIFY2(reason.contains(QStringLiteral("CANOPY_SINGLE_INSTANCE_LOCK")), qPrintable(reason));
#else
        QSKIP("Windows-only: OpenProcess access-denied classification");
#endif
    }

    // Review G2 (POSIX): with no usable XDG_RUNTIME_DIR the default lock path is
    // empty and acquire() refuses with NO_SECURE_LOCK_DIR. The reason must name
    // XDG_RUNTIME_DIR, the variable the user has to set. Windows never reads it.
    void noRuntimeDirRefusalNamesXdgRuntimeDir() {
#if defined(Q_OS_WIN)
        QSKIP("POSIX-only: Windows does not read XDG_RUNTIME_DIR");
#else
        ScopedEnv noOverride("CANOPY_SINGLE_INSTANCE_LOCK", std::nullopt);
        ScopedEnv noRuntime("XDG_RUNTIME_DIR", std::nullopt);
        const QString path = defaultLockPath();
        QVERIFY2(path.isEmpty(), qPrintable(path));
        SingleInstanceGuard guard{path};
        const Decision decision = guard.acquire(7420, QStringLiteral("x"));
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("NO_SECURE_LOCK_DIR"));
        QVERIFY(!decision.granted());
        QVERIFY2(decision.reason.contains(QStringLiteral("XDG_RUNTIME_DIR")),
                 qPrintable(decision.reason));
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

    // Review G6 (POSIX): a FIFO at "<lock>.guard" must not block the guard open.
    // The open uses O_NONBLOCK, and the S_ISREG check then refuses the FIFO.
    void guardFileFifoRejectedWithoutBlocking() {
#if defined(Q_OS_WIN)
        QSKIP("FIFO guard paths are POSIX-only");
#else
        const QString guardFile = lockPath() + QStringLiteral(".guard");
        QVERIFY(::mkfifo(guardFile.toLocal8Bit().constData(), 0600) == 0);
        const ProbeResult result = runProbeChild(lockPath());
        QVERIFY2(result.finished, "acquire() blocked opening a FIFO guard path");
        QCOMPARE(QString::fromStdString(result.name), QStringLiteral("INVALID_LOCK"));
        QVERIFY2(result.ms >= 0 && result.ms < 5000, "FIFO guard rejection exceeded the 5 s budget");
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

    // Review G5 (Windows): a directory junction at the lock path is refused. The
    // read path refuses a reparse point, and the OS will not open a directory as
    // a lock file. The junction target must stay empty.
    void lockPathJunctionIsRefused() {
#if defined(Q_OS_WIN)
        LinkRemover cleanup(lockPath());
        const QString target = m_dir.filePath(QStringLiteral("lock-junction-target"));
        QVERIFY(QDir().mkpath(target));
        QVERIFY2(makeJunction(lockPath(), target), "cmd /c mklink /J did not create the junction");
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7810, QStringLiteral("x"));
        QVERIFY(!decision.granted());
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("INVALID_LOCK"));
        QVERIFY2(QDir(target).entryList(QDir::NoDotAndDotDot | QDir::AllEntries | QDir::Hidden
                                        | QDir::System).isEmpty(),
                 "guard wrote into the junction target");
#else
        QSKIP("Windows directory junctions only");
#endif
    }

    // Review G5 (Windows): a directory junction at "<lock>.guard" is refused before
    // the guard file is opened. The junction target must stay empty.
    void guardFileJunctionIsRefused() {
#if defined(Q_OS_WIN)
        const QString guardFile = lockPath() + QStringLiteral(".guard");
        LinkRemover cleanup(guardFile);
        const QString target = m_dir.filePath(QStringLiteral("guard-junction-target"));
        QVERIFY(QDir().mkpath(target));
        QVERIFY2(makeJunction(guardFile, target), "cmd /c mklink /J did not create the junction");
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7820, QStringLiteral("x"));
        QVERIFY(!decision.granted());
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("INVALID_LOCK"));
        QVERIFY2(QDir(target).entryList(QDir::NoDotAndDotDot | QDir::AllEntries | QDir::Hidden
                                        | QDir::System).isEmpty(),
                 "guard wrote into the junction target");
#else
        QSKIP("Windows directory junctions only");
#endif
    }

    // Review G5 (Windows): a file symlink at "<lock>.guard" that points at an existing
    // victim file is refused, and the victim stays unlocked and unchanged. The path
    // check refuses it first; the post-open handle check is the second layer.
    void guardFileSymlinkIsRefusedOnWindows() {
#if defined(Q_OS_WIN)
        const QString guardFile = lockPath() + QStringLiteral(".guard");
        const QString victim = m_dir.filePath(QStringLiteral("symlink-victim.txt"));
        {
            QFile file(victim);
            QVERIFY(file.open(QIODevice::WriteOnly | QIODevice::Truncate));
            file.write("victim");
        }
        LinkRemover cleanup(guardFile);
        if (!makeFileSymlink(guardFile, victim))
            QSKIP("file symlinks need Developer Mode or SeCreateSymbolicLinkPrivilege");
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7830, QStringLiteral("x"));
        QVERIFY(!decision.granted());
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("INVALID_LOCK"));
        QVERIFY(!QFile::exists(lockPath()));
        QFile check(victim);
        QVERIFY(check.open(QIODevice::ReadOnly));
        QCOMPARE(check.readAll(), QByteArray("victim"));
#else
        QSKIP("Windows file symlinks: POSIX symlink coverage is guardFileSymlinkIsNotFollowed");
#endif
    }

    // Review G5 (Windows): a symlink swapped in at the lock path after the path
    // check and before the read is refused from the opened handle. The victim holds
    // a valid record for an unrelated PID, so a read that followed the link would
    // take the lock over. The victim must stay unchanged.
    void lockFileSwappedToSymlinkInOpenWindowIsRefused() {
#if defined(Q_OS_WIN)
        const QString victim = m_dir.filePath(QStringLiteral("lock-swap-victim.json"));
        const QByteArray victimText = "{\"owner\":\"victim\",\"pid\":4242,\"version\":1}\n";
        {
            QFile file(victim);
            QVERIFY(file.open(QIODevice::WriteOnly | QIODevice::Truncate));
            file.write(victimText);
        }
        // A regular file passes the path check, so the swap happens after it.
        seed("{\"owner\":\"old\",\"pid\":4000,\"version\":1}\n");
        LinkRemover cleanup(lockPath());
        bool swapped = false;
        bool linked = false;
        ScopedPreOpenHook hook([&](const QString &path) {
            if (swapped || path != lockPath())
                return;
            swapped = true;
            QFile::remove(path);  // no handle is open on the plain file here
            linked = makeFileSymlink(path, victim);
        });
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7840, QStringLiteral("x"));
        QVERIFY2(swapped, "the pre-open hook never ran for the lock path");
        if (!linked)
            QSKIP("file symlinks need Developer Mode or SeCreateSymbolicLinkPrivilege");
        QVERIFY2(!decision.granted(),
                 "a lock read through a symlink swapped in before the open was granted");
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("INVALID_LOCK"));
        QCOMPARE(readWholeFile(victim), victimText);
#else
        QSKIP("Windows-only: reparse-point swap between the path check and the open");
#endif
    }

    // Review G5 (Windows): a directory junction swapped in at the lock path in the
    // same window is refused, and nothing is written into its target.
    void lockPathJunctionSwappedInOpenWindowIsRefused() {
#if defined(Q_OS_WIN)
        seed("{\"owner\":\"old\",\"pid\":4000,\"version\":1}\n");
        LinkRemover cleanup(lockPath());
        const QString target = m_dir.filePath(QStringLiteral("lock-swap-junction-target"));
        QVERIFY(QDir().mkpath(target));
        bool swapped = false;
        bool linked = false;
        ScopedPreOpenHook hook([&](const QString &path) {
            if (swapped || path != lockPath())
                return;
            swapped = true;
            QFile::remove(path);  // plain file: no handle is open on it here
            linked = makeJunction(path, target);
        });
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7860, QStringLiteral("x"));
        QVERIFY2(swapped, "the pre-open hook never ran for the lock path");
        if (!linked)
            QSKIP("cmd /c mklink /J did not create the junction");
        QVERIFY(!decision.granted());
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("INVALID_LOCK"));
        QVERIFY2(QDir(target).entryList(QDir::NoDotAndDotDot | QDir::AllEntries | QDir::Hidden
                                        | QDir::System).isEmpty(),
                 "guard wrote into the junction target");
#else
        QSKIP("Windows directory junctions only");
#endif
    }

    // Review G5 (Windows): a symlink swapped in at the guard file after its path
    // check and before the open is opened as the link itself and refused from the
    // handle. The victim is never locked or written.
    void guardFileSwappedToSymlinkInOpenWindowIsRefused() {
#if defined(Q_OS_WIN)
        const QString guardFile = lockPath() + QStringLiteral(".guard");
        const QString victim = m_dir.filePath(QStringLiteral("guard-swap-victim.txt"));
        {
            QFile file(victim);
            QVERIFY(file.open(QIODevice::WriteOnly | QIODevice::Truncate));
            file.write("victim");
        }
        LinkRemover cleanup(guardFile);
        bool swapped = false;
        bool linked = false;
        ScopedPreOpenHook hook([&](const QString &path) {
            if (swapped || path != guardFile)
                return;
            swapped = true;
            linked = makeFileSymlink(path, victim);
        });
        SingleInstanceGuard guard(lockPath(), [](qint64) { return false; });
        const Decision decision = guard.acquire(7850, QStringLiteral("x"));
        QVERIFY2(swapped, "the pre-open hook never ran for the guard file");
        if (!linked)
            QSKIP("file symlinks need Developer Mode or SeCreateSymbolicLinkPrivilege");
        QVERIFY(!decision.granted());
        QCOMPARE(QString::fromLatin1(decision.name()), QStringLiteral("INVALID_LOCK"));
        QVERIFY2(!QFile::exists(lockPath()), "a lock was written after the guard file was refused");
        QCOMPARE(readWholeFile(victim), QByteArray("victim"));
#else
        QSKIP("Windows-only: reparse-point swap at the guard file");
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
    if (args.size() == 2 && args.at(1) == QStringLiteral("--exit-259"))
        return 259;  // exit code STILL_ACTIVE, for exitedProcessWithStillActiveCodeIsDead
    SingleInstanceGuardTest test;
    return QTest::qExec(&test, argc, argv);
}

#include "SingleInstanceGuardTest.moc"
