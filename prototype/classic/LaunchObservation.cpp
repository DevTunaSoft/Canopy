#include "LaunchObservation.h"

#include <QByteArray>
#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QFileInfo>
#include <QList>
#include <QStringList>
#include <QThread>

#ifdef Q_OS_UNIX
#include <cerrno>
#include <csignal>
#endif

#ifdef Q_OS_LINUX
#include <unistd.h>
#endif

#ifdef Q_OS_WIN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <tlhelp32.h>
#endif

namespace LaunchObservation {
namespace {

#ifdef Q_OS_LINUX
// /proc/uptime's first field is seconds since boot, on the same monotonic clock
// the kernel stamps each process's start time with. A negative answer means the
// file is missing or unreadable (no procfs): no start can then be claimed.
double procUptimeSeconds()
{
    QFile uptime(QStringLiteral("/proc/uptime"));
    if (!uptime.open(QIODevice::ReadOnly))
        return -1.0;
    const QByteArray row = uptime.read(128);
    const int space = row.indexOf(' ');
    bool ok = false;
    const double seconds = (space > 0 ? row.left(space) : row).toDouble(&ok);
    return ok && seconds >= 0.0 ? seconds : -1.0;
}

qint64 clockTicksPerSecond()
{
    const long ticks = ::sysconf(_SC_CLK_TCK);
    return ticks > 0 ? static_cast<qint64>(ticks) : 100;
}

// Fields 3 and 22 of /proc/<pid>/stat: the state letter and the start time in
// clock ticks since boot. The command name is parenthesised and may itself
// contain spaces and parentheses, so the fields are counted from the LAST ')'.
// 0 means "could not be read", which is never treated as a match.
qint64 procStartTicks(qint64 pid, bool *dead)
{
    QFile stat(QStringLiteral("/proc/%1/stat").arg(pid));
    if (!stat.open(QIODevice::ReadOnly))
        return 0;
    const QByteArray row = stat.read(1024);
    const int close = row.lastIndexOf(')');
    if (close < 0 || close + 2 >= row.size())
        return 0;
    // After the command name: state, ppid, ... starttime is field 22, i.e.
    // index 19 of this slice.
    const QList<QByteArray> fields = row.mid(close + 2).split(' ');
    if (fields.size() <= 19)
        return 0;
    const char state = fields.at(0).isEmpty() ? '?' : fields.at(0).at(0);
    if (dead)
        *dead = state == 'Z' || state == 'X' || state == 'x';
    bool ok = false;
    const qint64 ticks = fields.at(19).toLongLong(&ok);
    return ok && ticks > 0 ? ticks : 0;
}

// One directory scan of /proc. /proc/<pid>/comm is TASK_COMM_LEN-1 bytes, so a
// longer program name is truncated by the kernel and compared truncated here.
qint64 matchingStart(const QString &name, qint64 requestTicks)
{
    const QByteArray wanted = name.left(15).toUtf8();
    if (wanted.isEmpty())
        return 0;
    const QStringList entries = QDir(QStringLiteral("/proc")).entryList(
        QDir::Dirs | QDir::NoDotAndDotDot);
    qint64 best = 0;
    for (const QString &entry : entries) {
        bool numeric = false;
        const qint64 pid = entry.toLongLong(&numeric);
        if (!numeric || pid <= 0)
            continue;
        QFile comm(QStringLiteral("/proc/%1/comm").arg(pid));
        if (!comm.open(QIODevice::ReadOnly))
            continue;
        QByteArray actual = comm.read(64);
        while (actual.endsWith('\n') || actual.endsWith('\r'))
            actual.chop(1);
        if (actual != wanted)
            continue;
        bool dead = false;
        const qint64 started = procStartTicks(pid, &dead);
        if (dead || started <= 0)
            continue;
        // One clock tick of slack: starttime and /proc/uptime are truncated to
        // the same 10 ms grid, so a process spawned inside the tick that also
        // holds the request must not be missed. A process that was already
        // running is many ticks older and is excluded.
        if (started + 1 < requestTicks)
            continue;
        if (best == 0 || pid < best)
            best = pid;
    }
    return best;
}
#endif  // Q_OS_LINUX

#ifdef Q_OS_WIN
qint64 fileTimeStamp(const FILETIME &value)
{
    ULARGE_INTEGER joined;
    joined.LowPart = value.dwLowDateTime;
    joined.HighPart = value.dwHighDateTime;
    return static_cast<qint64>(joined.QuadPart);
}

// One Toolhelp snapshot: image name from the process entry, creation time from
// the process handle. The image name is the file name the program was started
// from, with this host's ".exe" suffix.
qint64 matchingStart(const QString &name, qint64 requestClock)
{
    const QString wanted = QFileInfo(name).fileName().toLower();
    if (wanted.isEmpty())
        return 0;
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE)
        return 0;
    PROCESSENTRY32W entry;
    entry.dwSize = sizeof entry;
    qint64 best = 0;
    for (BOOL more = Process32FirstW(snapshot, &entry); more;
         more = Process32NextW(snapshot, &entry)) {
        const QString image = QString::fromWCharArray(entry.szExeFile).toLower();
        if (image != wanted && image != wanted + QStringLiteral(".exe"))
            continue;
        HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE,
                                     entry.th32ProcessID);
        if (!process)
            continue;
        FILETIME created, exited, kernel, user;
        const bool read = GetProcessTimes(process, &created, &exited, &kernel,
                                          &user) != 0;
        CloseHandle(process);
        if (!read || fileTimeStamp(created) < requestClock)
            continue;
        const qint64 pid = entry.th32ProcessID;
        if (best == 0 || pid < best)
            best = pid;
    }
    CloseHandle(snapshot);
    return best;
}
#endif  // Q_OS_WIN

// /proc/<pid>/stat has the state letter as its first field after the
// parenthesised command name. 'Z' (zombie) and 'X' (dead) mean the process has
// exited even though kill(pid, 0) still succeeds until it is reaped.
#ifdef Q_OS_LINUX
bool procStateIsDead(qint64 pid)
{
    bool dead = false;
    procStartTicks(pid, &dead);
    return dead;
}
#endif

}  // namespace

bool processAlive(qint64 pid)
{
    if (pid <= 0)
        return false;
#if defined(Q_OS_WIN)
    HANDLE handle = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION,
                                FALSE, static_cast<DWORD>(pid));
    if (handle == nullptr)
        return GetLastError() == ERROR_ACCESS_DENIED;  // exists, not ours
    const DWORD waited = WaitForSingleObject(handle, 0);
    CloseHandle(handle);
    return waited == WAIT_TIMEOUT;  // still running, not signalled
#elif defined(Q_OS_UNIX)
    if (::kill(static_cast<pid_t>(pid), 0) != 0 && errno != EPERM)
        return false;
#ifdef Q_OS_LINUX
    if (procStateIsDead(pid))
        return false;
#endif
    return true;
#else
    Q_UNUSED(pid);
    // No portable liveness probe on this host: never claim a start that was
    // not observed.
    return false;
#endif
}

bool observeSurvival(qint64 pid, int windowMs)
{
    if (!processAlive(pid))
        return false;
    if (windowMs <= 0)
        return true;
    QElapsedTimer clock;
    clock.start();
    while (clock.elapsed() < windowMs) {
        QThread::msleep(kPollIntervalMs);
        if (!processAlive(pid))
            return false;
    }
    return processAlive(pid);
}

qint64 startClockNow()
{
#if defined(Q_OS_LINUX)
    const double seconds = procUptimeSeconds();
    if (seconds < 0.0)
        return 0;  // no procfs: nothing to compare a start time against
    return static_cast<qint64>(seconds * static_cast<double>(clockTicksPerSecond()));
#elif defined(Q_OS_WIN)
    FILETIME now;
    GetSystemTimeAsFileTime(&now);
    return fileTimeStamp(now);
#else
    return 0;
#endif
}

qint64 observeStart(const QString &programName, qint64 requestClock, int windowMs)
{
    if (programName.isEmpty() || requestClock <= 0)
        return 0;
#if defined(Q_OS_LINUX) || defined(Q_OS_WIN)
    // One held breath, then exactly one scan. Waiting first is what makes
    // "still there" mean something: a desktop entry's wrapper that exits at
    // once is gone by now, so it cannot be mistaken for the application.
    if (windowMs > 0)
        QThread::msleep(static_cast<unsigned long>(windowMs));
    return matchingStart(programName, requestClock);
#else
    Q_UNUSED(windowMs);
    // No process table to read on this host: never claim a start.
    return 0;
#endif
}

QString processNameFor(const QString &executablePath, const QString &desktopId)
{
    // The executable is the exact program GIO was asked to start, so its
    // basename is what the process table will carry. g_app_info_get_executable()
    // may return an absolute path or a bare program name; both reduce to the
    // last path segment.
    const QString executable = executablePath.trimmed();
    if (!executable.isEmpty()) {
        const QString base = executable.section(QLatin1Char('/'), -1).trimmed();
        if (!base.isEmpty())
            return base;
    }
    // No Exec: the desktop id's own basename is the entry's last identified
    // name (firefox.desktop -> firefox). It is a fallback, not a guess: when it
    // does not match, the launch is reported unverified rather than failed.
    QString id = desktopId.trimmed();
    if (id.endsWith(QStringLiteral(".desktop")))
        id.chop(8);
    id = id.section(QLatin1Char('/'), -1).trimmed();
    return id;
}

}  // namespace LaunchObservation
