// Offline tests for SingleInstanceGuard. No display or Qt Quick is needed;
// run with QT_QPA_PLATFORM=offscreen for consistency with the Classic host.
//
// The two-instance tests start a real child process of this same binary in
// "--holder LOCK" mode. The child acquires the guard exactly as main() does,
// then holds it until its stdin closes (graceful exit, lock released) or it
// is killed (crash, lock left behind and recovered as stale).

#include "SingleInstanceGuard.h"

#include <QCoreApplication>
#include <QFile>
#include <QProcess>
#include <QTemporaryDir>
#include <QTest>

#include <cstdio>
#include <iostream>
#include <stdexcept>
#include <string>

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

private:
    QTemporaryDir m_dir;
};

int main(int argc, char *argv[]) {
    QCoreApplication app(argc, argv);
    const QStringList args = QCoreApplication::arguments();
    if (args.size() == 3 && args.at(1) == QStringLiteral("--holder"))
        return runHolder(args.at(2));
    SingleInstanceGuardTest test;
    return QTest::qExec(&test, argc, argv);
}

#include "SingleInstanceGuardTest.moc"
