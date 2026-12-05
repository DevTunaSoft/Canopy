#include "LaunchObservation.h"

#include <QElapsedTimer>
#include <QFile>
#include <QThread>

#ifdef Q_OS_UNIX
#include <cerrno>
#include <csignal>
#endif

#ifdef Q_OS_WIN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace LaunchObservation {
namespace {

#ifdef Q_OS_LINUX
// /proc/<pid>/stat has the state letter as its first field after the
// parenthesised command name. 'Z' (zombie) and 'X' (dead) mean the process has
// exited even though kill(pid, 0) still succeeds until it is reaped.
bool procStateIsDead(qint64 pid)
{
    QFile stat(QStringLiteral("/proc/%1/stat").arg(pid));
    if (!stat.open(QIODevice::ReadOnly))
        return false;  // no /proc row to trust: let the syscall answer
    const QByteArray row = stat.read(512);
    // The command name may contain spaces and parentheses, so anchor on the
    // LAST ')' in the row rather than the first one.
    const int close = row.lastIndexOf(')');
    if (close < 0 || close + 2 >= row.size())
        return false;
    const char state = row.at(close + 2);
    return state == 'Z' || state == 'X' || state == 'x';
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

}  // namespace LaunchObservation
