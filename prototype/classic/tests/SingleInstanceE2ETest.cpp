// End-to-end duplicate-launch and stale-lock test against the REAL
// canopy-classic-spike executable (not the offline unit test).
//
// Sequence, all sharing one lock file via CANOPY_SINGLE_INSTANCE_LOCK:
//   1. Instance A starts (QT_QPA_PLATFORM=offscreen) and must write the lock
//      with its own PID.
//   2. Instance B starts and must exit 3 printing CANOPY_SINGLE_INSTANCE_REJECTED;
//      the lock bytes must be byte-identical before and after B.
//   3. A is killed forcibly (TerminateProcess). The lock is left behind.
//   4. Instance C starts and must take over the dead owner's lock: the lock
//      now records C's PID, and C keeps running (not rejected).
//
// Limits: main() prints nothing on a granted acquire, so STALE_TAKEN_OVER is
// inferred from the lock transition (dead A pid -> live C pid), not read from
// a log line. Graceful exit and KWin/window-manager behaviour are not covered.
//
// Required environment: CANOPY_CLASSIC_SPIKE_EXE = path to the built host.

#include <QCoreApplication>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QProcessEnvironment>
#include <QTemporaryDir>
#include <QTest>

namespace {

constexpr int kStartTimeoutMs = 20000;
constexpr int kExitTimeoutMs = 30000;
constexpr const char *kRejectedToken = "CANOPY_SINGLE_INSTANCE_REJECTED";
constexpr const char *kOwner = "canopy-classic-spike";

QString spikePath() {
    return qEnvironmentVariable("CANOPY_CLASSIC_SPIKE_EXE");
}

QByteArray readBytes(const QString &path) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly))
        return QByteArray();
    return file.readAll();
}

QJsonObject readLockObject(const QString &path) {
    const QJsonDocument doc = QJsonDocument::fromJson(readBytes(path));
    return doc.isObject() ? doc.object() : QJsonObject();
}

// PID recorded in the lock, or -1 when absent/unreadable.
qint64 lockPid(const QString &path) {
    const QJsonValue pid = readLockObject(path).value(QStringLiteral("pid"));
    return pid.isDouble() ? static_cast<qint64>(pid.toDouble()) : -1;
}

QString lockOwner(const QString &path) {
    return readLockObject(path).value(QStringLiteral("owner")).toString();
}

// One real child process of the spike executable.
class SpikeProcess {
public:
    explicit SpikeProcess(const QString &lockPath) {
        m_proc.setProgram(spikePath());
        QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
        env.insert(QStringLiteral("QT_QPA_PLATFORM"), QStringLiteral("offscreen"));
        env.insert(QStringLiteral("CANOPY_SINGLE_INSTANCE_LOCK"), lockPath);
        m_proc.setProcessEnvironment(env);
    }

    ~SpikeProcess() { killForcibly(); }

    bool start() {
        m_proc.start();
        return m_proc.waitForStarted(kStartTimeoutMs);
    }

    bool running() const { return m_proc.state() != QProcess::NotRunning; }
    qint64 pid() const { return m_proc.processId(); }

    // Waits for natural exit; returns false on timeout.
    bool waitForExit() { return m_proc.waitForFinished(kExitTimeoutMs); }

    void killForcibly() {
        if (!running())
            return;
        m_proc.kill();
        m_proc.waitForFinished(kExitTimeoutMs);
    }

    int exitCode() const { return m_proc.exitCode(); }
    bool exitedNormally() const { return m_proc.exitStatus() == QProcess::NormalExit; }

    QString stderrText() {
        return QString::fromLocal8Bit(m_proc.readAllStandardError());
    }

private:
    QProcess m_proc;
};

}  // namespace

class SingleInstanceE2ETest : public QObject {
    Q_OBJECT

private slots:
    void initTestCase() {
        QVERIFY2(!spikePath().isEmpty(),
                 "CANOPY_CLASSIC_SPIKE_EXE is not set");
        QVERIFY2(QFileInfo::exists(spikePath()),
                 qPrintable(QStringLiteral("host executable missing: %1").arg(spikePath())));
    }

    // One ordered scenario: A holds, B is rejected, A dies, C recovers.
    void duplicateLaunchAndStaleRecovery() {
        QTemporaryDir dir;
        QVERIFY(dir.isValid());
        const QString lock = dir.filePath(QStringLiteral("e2e-single-instance.lock"));

        // 1. Instance A acquires the lock.
        SpikeProcess a(lock);
        QVERIFY2(a.start(), "instance A failed to start");
        QTRY_COMPARE_WITH_TIMEOUT(lockPid(lock), a.pid(), kStartTimeoutMs);
        QVERIFY2(a.running(), "instance A exited after taking the lock");
        QCOMPARE(lockOwner(lock), QString::fromLatin1(kOwner));
        const QByteArray lockBeforeB = readBytes(lock);
        QVERIFY(!lockBeforeB.isEmpty());

        // 2. Instance B is refused with exit 3 and leaves the lock untouched.
        SpikeProcess b(lock);
        QVERIFY2(b.start(), "instance B failed to start");
        QVERIFY2(b.waitForExit(), "instance B did not exit");
        QVERIFY(b.exitedNormally());
        QCOMPARE(b.exitCode(), 3);
        const QString bErr = b.stderrText();
        QVERIFY2(bErr.contains(QString::fromLatin1(kRejectedToken)),
                 qPrintable(QStringLiteral("B stderr: %1").arg(bErr)));
        QCOMPARE(readBytes(lock), lockBeforeB);
        QVERIFY2(a.running(), "instance A died while B was rejected");

        // 3. A is killed forcibly; the lock is left behind with A's PID.
        const qint64 deadPid = a.pid();
        a.killForcibly();
        QVERIFY(!a.running());
        QCOMPARE(lockPid(lock), deadPid);

        // 4. Instance C reclaims the stale lock and keeps running.
        SpikeProcess c(lock);
        QVERIFY2(c.start(), "instance C failed to start");
        QTRY_COMPARE_WITH_TIMEOUT(lockPid(lock), c.pid(), kStartTimeoutMs);
        QVERIFY2(c.running(), "instance C exited instead of recovering the stale lock");
        QCOMPARE(lockOwner(lock), QString::fromLatin1(kOwner));
        c.killForcibly();
    }
};

QTEST_GUILESS_MAIN(SingleInstanceE2ETest)
#include "SingleInstanceE2ETest.moc"
