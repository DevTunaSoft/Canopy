#include "SingleInstanceGuard.h"

#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonValue>
#include <QSaveFile>
#include <QStandardPaths>

#include <cmath>
#include <stdexcept>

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
#  include <cerrno>
#  include <fcntl.h>
#  include <signal.h>
#  include <sys/file.h>
#  include <unistd.h>
#endif

namespace canopy_single_instance {
namespace {

constexpr int kLockVersion = 1;
constexpr qint64 kMaxLockBytes = 4096;

bool grantedStatus(Status status) {
    return status == Status::Acquired || status == Status::StaleTakenOver
           || status == Status::LiveTakenOver || status == Status::AlreadyOwned;
}

// Exclusive advisory lock on "<lock>.guard" so that two processes cannot
// interleave their read-decide-write sequences. The kernel releases it if the
// holder dies, so there is no stale mutex to recover.
class GuardFileLock {
public:
    explicit GuardFileLock(const QString &path) {
#if defined(Q_OS_WIN)
        const std::wstring wide = path.toStdWString();
        if (_wsopen_s(&m_fd, wide.c_str(), _O_RDWR | _O_CREAT, _SH_DENYNO,
                      _S_IREAD | _S_IWRITE) != 0)
            m_fd = -1;
        if (m_fd >= 0) {
            // Bounded retry, no sleep loop: msvcrt cannot block indefinitely.
            for (int attempt = 0; attempt < 50 && !m_locked; ++attempt) {
                _lseek(m_fd, 0, SEEK_SET);
                if (_locking(m_fd, _LK_LOCK, 1) == 0)
                    m_locked = true;
            }
        }
#else
        m_fd = ::open(path.toLocal8Bit().constData(), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
        if (m_fd >= 0 && ::flock(m_fd, LOCK_EX) == 0)
            m_locked = true;
#endif
    }

    ~GuardFileLock() {
        if (m_fd < 0)
            return;
#if defined(Q_OS_WIN)
        if (m_locked) {
            _lseek(m_fd, 0, SEEK_SET);
            _locking(m_fd, _LK_UNLCK, 1);
        }
        _close(m_fd);
#else
        if (m_locked)
            ::flock(m_fd, LOCK_UN);
        ::close(m_fd);
#endif
    }

    bool locked() const { return m_locked; }

    GuardFileLock(const GuardFileLock &) = delete;
    GuardFileLock &operator=(const GuardFileLock &) = delete;

private:
    int m_fd = -1;
    bool m_locked = false;
};

QString lockText(qint64 pid, const QString &owner) {
    QJsonObject object;
    object.insert(QStringLiteral("version"), kLockVersion);
    object.insert(QStringLiteral("pid"), static_cast<double>(pid));
    object.insert(QStringLiteral("owner"), owner);
    // QJsonObject keeps keys sorted, matching the Python sort_keys=True output.
    return QString::fromUtf8(QJsonDocument(object).toJson(QJsonDocument::Compact))
           + QLatin1Char('\n');
}

}  // namespace

bool Decision::granted() const {
    return grantedStatus(status);
}

const char *Decision::name() const {
    switch (status) {
    case Status::Acquired: return "ACQUIRED";
    case Status::StaleTakenOver: return "STALE_TAKEN_OVER";
    case Status::LiveTakenOver: return "LIVE_TAKEN_OVER";
    case Status::AlreadyOwned: return "ALREADY_OWNED";
    case Status::CompetingInstance: return "COMPETING_INSTANCE";
    case Status::StaleLockBlocked: return "STALE_LOCK_BLOCKED";
    case Status::InvalidLock: return "INVALID_LOCK";
    }
    return "UNKNOWN";
}

bool pidIsAlive(qint64 pid) {
    if (pid <= 0)
        return false;
#if defined(Q_OS_WIN)
    HANDLE handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE,
                                static_cast<DWORD>(pid));
    if (handle == nullptr)
        return false;
    // OpenProcess can still succeed for a terminated process while any handle
    // to it survives (e.g. a QProcess that has not been destroyed). Only
    // STILL_ACTIVE means the owner is running; the Python probe lacks this.
    DWORD exitCode = 0;
    const bool queried = GetExitCodeProcess(handle, &exitCode) != FALSE;
    CloseHandle(handle);
    return !queried || exitCode == STILL_ACTIVE;
#else
    if (::kill(static_cast<pid_t>(pid), 0) == 0)
        return true;
    // EPERM: the process exists but is not signalable, so it is alive.
    return errno == EPERM;
#endif
}

QString defaultLockPath() {
    const QString override = qEnvironmentVariable("CANOPY_SINGLE_INSTANCE_LOCK");
    if (!override.isEmpty())
        return override;
    QString dir = QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation);
    if (dir.isEmpty())
        dir = QStandardPaths::writableLocation(QStandardPaths::TempLocation);
    return QDir(dir).filePath(QStringLiteral("canopy-classic-spike.lock"));
}

SingleInstanceGuard::SingleInstanceGuard(QString lockPath, Probe probe)
    : m_lockPath(std::move(lockPath)),
      m_probe(probe ? std::move(probe) : Probe(&pidIsAlive)) {}

QString SingleInstanceGuard::guardPath() const {
    return m_lockPath + QStringLiteral(".guard");
}

SingleInstanceGuard::ReadState SingleInstanceGuard::read(Record &out) const {
    if (!QFileInfo::exists(m_lockPath))
        return ReadState::Absent;
    QFile file(m_lockPath);
    if (!file.open(QIODevice::ReadOnly))
        return ReadState::Invalid;
    const QByteArray data = file.read(kMaxLockBytes + 1);
    if (data.size() > kMaxLockBytes)
        return ReadState::Invalid;

    QJsonParseError parseError;
    const QJsonDocument document = QJsonDocument::fromJson(data, &parseError);
    if (parseError.error != QJsonParseError::NoError || !document.isObject())
        return ReadState::Invalid;
    const QJsonObject object = document.object();

    const QJsonValue version = object.value(QStringLiteral("version"));
    if (!version.isDouble() || version.toDouble() != kLockVersion)
        return ReadState::Invalid;

    const QJsonValue pidValue = object.value(QStringLiteral("pid"));
    if (!pidValue.isDouble())
        return ReadState::Invalid;
    const double pidDouble = pidValue.toDouble();
    if (!(pidDouble >= 1.0) || pidDouble != std::floor(pidDouble)
        || pidDouble > 9.0e15)
        return ReadState::Invalid;

    const QJsonValue ownerValue = object.value(QStringLiteral("owner"));
    if (!ownerValue.isString() || ownerValue.toString().isEmpty())
        return ReadState::Invalid;

    out.pid = static_cast<qint64>(pidDouble);
    out.owner = ownerValue.toString();
    return ReadState::Valid;
}

bool SingleInstanceGuard::write(const Record &record) const {
    QSaveFile file(m_lockPath);
    if (!file.open(QIODevice::WriteOnly))
        return false;
    const QByteArray text = lockText(record.pid, record.owner).toUtf8();
    if (file.write(text) != text.size())
        return false;
    // commit() renames a fully written temporary over the lock: no torn file.
    return file.commit();
}

Decision SingleInstanceGuard::acquire(qint64 pid, const QString &owner, Policy policy) {
    if (pid < 0)
        pid = QCoreApplication::applicationPid();
    if (pid <= 0)
        throw std::invalid_argument("pid must be positive");
    if (owner.isEmpty())
        throw std::invalid_argument("owner must be a non-empty string");

    const Record mine{pid, owner};
    GuardFileLock guardLock(guardPath());
    if (!guardLock.locked())
        return Decision{Status::InvalidLock, pid, -1,
                        QStringLiteral("could not take the single-instance guard lock")};

    Record existing;
    const ReadState state = read(existing);

    if (state == ReadState::Absent) {
        if (!write(mine))
            return Decision{Status::InvalidLock, pid, -1,
                            QStringLiteral("could not write the lock file")};
        return Decision{Status::Acquired, pid, -1, QString()};
    }

    if (state == ReadState::Invalid) {
        if (policy == Policy::Always) {
            if (!write(mine))
                return Decision{Status::InvalidLock, pid, -1,
                                QStringLiteral("could not replace the lock file")};
            return Decision{Status::StaleTakenOver, pid, -1,
                            QStringLiteral("malformed lock replaced by explicit policy")};
        }
        return Decision{Status::InvalidLock, pid, -1,
                        QStringLiteral("lock file is unreadable or malformed")};
    }

    if (existing.pid == pid)
        return Decision{Status::AlreadyOwned, pid, existing.pid,
                        QStringLiteral("lock already records this PID")};

    if (m_probe(existing.pid)) {
        if (policy == Policy::Always) {
            if (!write(mine))
                return Decision{Status::InvalidLock, pid, existing.pid,
                                QStringLiteral("could not replace the lock file")};
            return Decision{Status::LiveTakenOver, pid, existing.pid,
                            QStringLiteral("live owner replaced by explicit policy")};
        }
        return Decision{Status::CompetingInstance, pid, existing.pid,
                        QStringLiteral("another live process owns the lock")};
    }

    if (policy == Policy::Never)
        return Decision{Status::StaleLockBlocked, pid, existing.pid,
                        QStringLiteral("stale lock kept by NEVER policy")};
    if (!write(mine))
        return Decision{Status::InvalidLock, pid, existing.pid,
                        QStringLiteral("could not reclaim the stale lock")};
    return Decision{Status::StaleTakenOver, pid, existing.pid,
                    QStringLiteral("dead owner's lock reclaimed")};
}

bool SingleInstanceGuard::release(qint64 pid) {
    if (pid < 0)
        pid = QCoreApplication::applicationPid();
    if (pid <= 0)
        throw std::invalid_argument("pid must be positive");

    GuardFileLock guardLock(guardPath());
    if (!guardLock.locked())
        return false;
    Record existing;
    if (read(existing) != ReadState::Valid || existing.pid != pid)
        return false;
    return QFile::remove(m_lockPath);
}

}  // namespace canopy_single_instance
