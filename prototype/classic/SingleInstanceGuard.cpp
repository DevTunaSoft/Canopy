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

#include <chrono>
#include <cmath>
#include <stdexcept>
#include <thread>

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
#  include <sys/stat.h>
#  include <unistd.h>
#endif

namespace canopy_single_instance {
namespace {

constexpr int kLockVersion = 1;
constexpr qint64 kMaxLockBytes = 4096;

// Guard-mutex acquisition: one immediate attempt, then kGuardWaitAttempts
// retries kGuardRetryMs apart. Worst case is about 2 s, well under the 5 s
// budget. The blocking msvcrt/flock forms are never used: they can stall for
// minutes when another process holds the guard.
constexpr int kGuardWaitAttempts = 20;
constexpr int kGuardRetryMs = 100;

// Largest pid that narrows losslessly to the platform type. Anything above is
// malformed; narrowing would alias it onto an unrelated process.
#if defined(Q_OS_WIN)
constexpr qint64 kMaxPid = 4294967295LL;  // DWORD
#else
constexpr qint64 kMaxPid = 2147483647LL;  // pid_t (int32 on Linux and macOS)
#endif

bool grantedStatus(Status status) {
    return status == Status::Acquired || status == Status::StaleTakenOver
           || status == Status::LiveTakenOver || status == Status::AlreadyOwned;
}

#if defined(Q_OS_WIN)
// Test seam for review G5, see SingleInstanceGuard.h. Empty unless a test sets it.
PreOpenHook g_preOpenHook;

void runPreOpenHook(const QString &path) {
    if (g_preOpenHook)
        g_preOpenHook(path);
}

// Opens the guard file read/write, creating it if absent, and refuses it when
// the handle itself is a reparse point (review G5). FILE_FLAG_OPEN_REPARSE_POINT
// opens a symlink or junction at the final path component instead of following
// it, so the handle check can see it. A reparse point in an intermediate
// directory is still followed by the OS; the header lists that limit.
// Returns a CRT descriptor, or -1.
int openGuardFileNoFollow(const std::wstring &wide) {
    const HANDLE handle = CreateFileW(wide.c_str(), GENERIC_READ | GENERIC_WRITE,
                                      FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_ALWAYS,
                                      FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT,
                                      nullptr);
    if (handle == INVALID_HANDLE_VALUE)
        return -1;
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(handle, &info)
        || (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) {
        CloseHandle(handle);
        return -1;
    }
    const int fd = _open_osfhandle(reinterpret_cast<std::intptr_t>(handle), _O_BINARY);
    if (fd < 0)
        CloseHandle(handle);
    return fd;
}
#endif

// Exclusive advisory lock on "<lock>.guard" so that two processes cannot
// interleave their read-decide-write sequences. The kernel releases it if the
// holder dies, so there is no stale mutex to recover.
//
// The guard file is opened without following symlinks and must be a regular
// file. O_EXCL cannot be used: the file persists across runs by design, so
// create-if-absent with O_NOFOLLOW is the applicable form.
class GuardFileLock {
public:
    explicit GuardFileLock(const QString &path) {
#if defined(Q_OS_WIN)
        const std::wstring wide = path.toStdWString();
        // No O_NOFOLLOW on msvcrt. Refuse a reparse point at the path first; the
        // handle check in openGuardFileNoFollow covers a swap after this check.
        const DWORD attrs = GetFileAttributesW(wide.c_str());
        if (attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT))
            return;
        runPreOpenHook(path);
        m_fd = openGuardFileNoFollow(wide);
        if (m_fd < 0)
            return;
        struct _stat64 st{};
        if (_fstat64(m_fd, &st) != 0 || (st.st_mode & _S_IFMT) != _S_IFREG) {
            _close(m_fd);
            m_fd = -1;
            return;
        }
        for (int attempt = 0; attempt <= kGuardWaitAttempts && !m_locked; ++attempt) {
            if (attempt > 0)
                std::this_thread::sleep_for(std::chrono::milliseconds(kGuardRetryMs));
            _lseek(m_fd, 0, SEEK_SET);
            if (_locking(m_fd, _LK_NBLCK, 1) == 0)
                m_locked = true;
        }
#else
        // O_NONBLOCK: a FIFO at the guard path cannot block the open; the S_ISREG
        // check below refuses it (review G6). Not verified on POSIX in this review.
        m_fd = ::open(path.toLocal8Bit().constData(),
                      O_RDWR | O_CREAT | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
        if (m_fd < 0)
            return;
        struct stat st{};
        if (::fstat(m_fd, &st) != 0 || !S_ISREG(st.st_mode)) {
            ::close(m_fd);
            m_fd = -1;
            return;
        }
        for (int attempt = 0; attempt <= kGuardWaitAttempts && !m_locked; ++attempt) {
            if (attempt > 0)
                std::this_thread::sleep_for(std::chrono::milliseconds(kGuardRetryMs));
            if (::flock(m_fd, LOCK_EX | LOCK_NB) == 0)
                m_locked = true;
            else if (errno != EWOULDBLOCK && errno != EINTR)
                break;
        }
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

enum class Fetch { Absent, Ok, Failed };

// Reads at most kMaxLockBytes + 1 bytes. Never blocks: POSIX opens with
// O_NONBLOCK, O_NOFOLLOW and checks S_ISREG before any read, so a FIFO, device,
// directory or symlink is rejected without hanging the instance.
Fetch fetchLockBytes(const QString &path, QByteArray &out) {
#if defined(Q_OS_WIN)
    const std::wstring wide = path.toStdWString();
    runPreOpenHook(path);
    // One no-follow open, then every check on the handle. FILE_FLAG_OPEN_REPARSE_POINT
    // opens a symlink or junction at the final path component instead of following
    // it, so GetFileInformationByHandle sees the link itself. The earlier code checked
    // GetFileAttributesW and then opened with _wsopen_s, which follows links, so a
    // symlink swapped in between was read as the lock (review G5).
    const HANDLE handle = CreateFileW(wide.c_str(), GENERIC_READ,
                                      FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
                                      FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (handle == INVALID_HANDLE_VALUE) {
        const DWORD err = GetLastError();
        return (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) ? Fetch::Absent
                                                                           : Fetch::Failed;
    }
    BY_HANDLE_FILE_INFORMATION info{};
    const bool regular = GetFileType(handle) == FILE_TYPE_DISK
                         && GetFileInformationByHandle(handle, &info)
                         && !(info.dwFileAttributes
                              & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY));
    if (!regular) {
        CloseHandle(handle);
        return Fetch::Failed;
    }
    out.resize(kMaxLockBytes + 1);
    qsizetype total = 0;
    while (total < out.size()) {
        DWORD got = 0;
        if (!ReadFile(handle, out.data() + total, static_cast<DWORD>(out.size() - total), &got,
                      nullptr)) {
            CloseHandle(handle);
            return Fetch::Failed;
        }
        if (got == 0)
            break;
        total += static_cast<qsizetype>(got);
    }
    CloseHandle(handle);
    out.truncate(total);
    return Fetch::Ok;
#else
    const int fd = ::open(path.toLocal8Bit().constData(),
                          O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return errno == ENOENT ? Fetch::Absent : Fetch::Failed;
    struct stat st{};
    if (::fstat(fd, &st) != 0 || !S_ISREG(st.st_mode)) {
        ::close(fd);
        return Fetch::Failed;
    }
    out.resize(kMaxLockBytes + 1);
    qsizetype total = 0;
    while (total < out.size()) {
        const ssize_t n = ::read(fd, out.data() + total,
                                 static_cast<size_t>(out.size() - total));
        if (n < 0) {
            if (errno == EINTR)
                continue;
            ::close(fd);
            return Fetch::Failed;
        }
        if (n == 0)
            break;
        total += n;
    }
    ::close(fd);
    out.truncate(total);
    return Fetch::Ok;
#endif
}

QString lockText(qint64 pid, const QString &owner) {
    QJsonObject object;
    object.insert(QStringLiteral("version"), kLockVersion);
    object.insert(QStringLiteral("pid"), static_cast<double>(pid));
    object.insert(QStringLiteral("owner"), owner);
    // QJsonObject keeps keys sorted, matching the Python sort_keys=True output.
    return QString::fromUtf8(QJsonDocument(object).toJson(QJsonDocument::Compact))
           + QLatin1Char('\n');
}

// True only for an existing directory that is not the shared temp dir or
// inside it. The temp dir is never a valid home for the lock: its name is
// predictable and, on sticky /tmp, another user can pre-create the file.
bool isUsableRuntimeDir(const QString &runtime) {
    if (runtime.isEmpty() || !QFileInfo(runtime).isDir())
        return false;
    const QString temp = QStandardPaths::writableLocation(QStandardPaths::TempLocation);
    if (temp.isEmpty())
        return true;
    const QString dir = QDir(runtime).canonicalPath();
    const QString tmp = QDir(temp).canonicalPath();
    return !(dir == tmp || dir.startsWith(tmp + QLatin1Char('/')));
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
    case Status::NoSecureDir: return "NO_SECURE_LOCK_DIR";
    }
    return "UNKNOWN";
}

#if defined(Q_OS_WIN)
bool pidAliveAfterOpenError(unsigned long lastError) {
    // pidLiveness calls OpenProcess only after validating the PID range and uses
    // a fixed, documented access mask. ERROR_INVALID_PARAMETER is therefore the
    // invalid-process-ID result (the API explicitly documents it for PID 0,
    // already rejected above); every other failure is indeterminate and must
    // fail closed as AliveUnverified.
    return lastError != ERROR_INVALID_PARAMETER;
}
#endif

PidLiveness pidLiveness(qint64 pid) {
    // Pids 0 and 1 are never a valid owner record, and values above the
    // platform range would alias onto another process when narrowed.
    if (pid < 2 || pid > kMaxPid)
        return PidLiveness::Dead;
#if defined(Q_OS_WIN)
    // SYNCHRONIZE is required by WaitForSingleObject below.
    HANDLE handle = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, FALSE,
                                static_cast<DWORD>(pid));
    if (handle == nullptr)
        return pidAliveAfterOpenError(GetLastError()) ? PidLiveness::AliveUnverified
                                                      : PidLiveness::Dead;
    // The handle is signalled once the process has exited, whatever its exit code.
    // GetExitCodeProcess cannot make that call: STILL_ACTIVE (259) is also a valid
    // exit code, so an exited process would read as running. OpenProcess can still
    // succeed after exit while a handle to the process object survives (e.g. a
    // QProcess handle that has not been destroyed), which is why the signalled
    // state is the test. WAIT_TIMEOUT means still running. Any other result is not
    // proof of exit, so the owner stays alive (fail closed).
    const DWORD waitResult = WaitForSingleObject(handle, 0);
    CloseHandle(handle);
    return waitResult == WAIT_OBJECT_0 ? PidLiveness::Dead : PidLiveness::Alive;
#else
    if (::kill(static_cast<pid_t>(pid), 0) == 0)
        return PidLiveness::Alive;
    // EPERM: the process exists but this user cannot signal it (another user,
    // elevated or protected), so it could not be verified (review G1).
    return errno == EPERM ? PidLiveness::AliveUnverified : PidLiveness::Dead;
#endif
}

bool pidIsAlive(qint64 pid) {
    return pidLiveness(pid) != PidLiveness::Dead;
}

QString defaultLockPath() {
    const QString override = qEnvironmentVariable("CANOPY_SINGLE_INSTANCE_LOCK");
    if (!override.isEmpty())
        return override;
    // No TempLocation fallback. An empty result makes acquire() fail closed.
    const QString dir = QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation);
    if (!isUsableRuntimeDir(dir))
        return QString();
    return QDir(dir).filePath(QStringLiteral("canopy-classic-spike.lock"));
}

#if defined(Q_OS_WIN)
void setPreOpenHookForTesting(PreOpenHook hook) {
    g_preOpenHook = std::move(hook);
}
#endif

SingleInstanceGuard::SingleInstanceGuard(QString lockPath, Probe probe)
    : m_lockPath(std::move(lockPath)), m_probe(std::move(probe)) {}

PidLiveness SingleInstanceGuard::holderLiveness(qint64 pid) const {
    if (!m_probe)
        return pidLiveness(pid);
    return m_probe(pid) ? PidLiveness::Alive : PidLiveness::Dead;
}

QString SingleInstanceGuard::guardPath() const {
    return m_lockPath + QStringLiteral(".guard");
}

SingleInstanceGuard::ReadState SingleInstanceGuard::read(Record &out) const {
    QByteArray data;
    switch (fetchLockBytes(m_lockPath, data)) {
    case Fetch::Absent: return ReadState::Absent;
    case Fetch::Failed: return ReadState::Invalid;
    case Fetch::Ok: break;
    }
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
    if (!(pidDouble >= 2.0) || pidDouble != std::floor(pidDouble)
        || pidDouble > static_cast<double>(kMaxPid))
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
    // Finding 19: read() rejects pids below 2 as malformed, so a lock written
    // with one could never be removed. Refuse them before any file is touched.
    if (pid < 2)
        throw std::invalid_argument("pid must be at least 2");
    if (owner.isEmpty())
        throw std::invalid_argument("owner must be a non-empty string");

    if (m_lockPath.isEmpty())
#if defined(Q_OS_WIN)
        return Decision{Status::NoSecureDir, pid, -1,
                        QStringLiteral("no usable per-user lock directory; set "
                                       "CANOPY_SINGLE_INSTANCE_LOCK to a per-user path")};
#else
        return Decision{Status::NoSecureDir, pid, -1,
                        QStringLiteral("no per-user runtime directory: XDG_RUNTIME_DIR is unset "
                                       "or unusable, so the lock is not placed in a shared temp "
                                       "location. Set XDG_RUNTIME_DIR, or set "
                                       "CANOPY_SINGLE_INSTANCE_LOCK to a per-user path")};
#endif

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
                        QStringLiteral("lock file is unreadable, malformed or not a regular file")};
    }

    if (existing.pid == pid)
        return Decision{Status::AlreadyOwned, pid, existing.pid,
                        QStringLiteral("lock already records this PID")};

    const PidLiveness holder = holderLiveness(existing.pid);
    if (holder != PidLiveness::Dead) {
        if (policy == Policy::Always) {
            if (!write(mine))
                return Decision{Status::InvalidLock, pid, existing.pid,
                                QStringLiteral("could not replace the lock file")};
            return Decision{Status::LiveTakenOver, pid, existing.pid,
                            QStringLiteral("live owner replaced by explicit policy")};
        }
        if (holder == PidLiveness::AliveUnverified)
            return Decision{Status::CompetingInstance, pid, existing.pid,
                            QStringLiteral("holder PID %1 could not be verified: the process open "
                                           "failed for an indeterminate reason. To recover, delete "
                                           "the lock file %2, or set "
                                           "CANOPY_SINGLE_INSTANCE_LOCK to another path.")
                                .arg(existing.pid)
                                .arg(m_lockPath)};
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
    if (m_lockPath.isEmpty())
        return false;

    GuardFileLock guardLock(guardPath());
    if (!guardLock.locked())
        return false;
    Record existing;
    if (read(existing) != ReadState::Valid || existing.pid != pid)
        return false;
    return QFile::remove(m_lockPath);
}

}  // namespace canopy_single_instance
