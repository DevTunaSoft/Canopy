#ifndef CANOPY_CLASSIC_SINGLE_INSTANCE_GUARD_H
#define CANOPY_CLASSIC_SINGLE_INSTANCE_GUARD_H

// C++ port of canopy_features/reliability/single_instance_guard.py for the
// compiled Classic host. Same contract, same lock record format (version 1,
// pid, owner), same decision table:
//
//   no lock                         -> ACQUIRED
//   lock records this pid           -> ALREADY_OWNED
//   live owner, STALE_ONLY/NEVER    -> COMPETING_INSTANCE (refused)
//   live owner, ALWAYS              -> LIVE_TAKEN_OVER
//   dead owner, STALE_ONLY/ALWAYS   -> STALE_TAKEN_OVER (recovered)
//   dead owner, NEVER               -> STALE_LOCK_BLOCKED (refused)
//   malformed/oversized/unreadable  -> INVALID_LOCK (refused; ALWAYS replaces)
//   non-regular file (FIFO, device) -> INVALID_LOCK (never opened blocking)
//   no per-user runtime directory   -> NO_SECURE_LOCK_DIR (refused, no fallback)
//
// PIDs must be >= 2 and within the platform range (pid_t / DWORD). A forged
// pid 0, 1 or out-of-range value is malformed, not a live owner.
//
// Limits: PID-only identity, advisory, no daemon, no unbounded wait, no
// privileged operation. The lock file and "<lock>.guard" mutex file are the
// only state. Cross-implementation races (the Python guard does not take
// "<lock>.guard") are NOT covered here.
// Windows: a reparse point at the guard file or at the lock path is refused
// from the opened handle as well as before the open, so a junction or symlink
// swapped in between is refused. A junction in a parent directory is not
// detected (the OS follows it). Checking the resolved path against the lexical
// one would refuse legitimate short-name, subst and redirected-profile setups,
// so this stays a documented residual (review G5).

#include <QString>

#include <cstdint>
#include <functional>

namespace canopy_single_instance {

enum class Status {
    Acquired,
    StaleTakenOver,
    LiveTakenOver,
    AlreadyOwned,
    CompetingInstance,
    StaleLockBlocked,
    InvalidLock,
    NoSecureDir,  // no per-user runtime dir; never falls back to a shared temp dir
};

enum class Policy {
    Never,
    StaleOnly,  // default: reclaim dead owners, never replace a live one
    Always,     // explicit, dangerous opt-in for live takeover
};

struct Decision {
    Status status = Status::InvalidLock;
    qint64 pid = 0;
    qint64 previousPid = -1;  // -1 when there was no prior owner record
    QString reason;

    bool granted() const;
    const char *name() const;
};

// Liveness of the process a lock record names. Alive: the OS confirmed the
// process is running. AliveUnverified: the process exists but this user cannot
// query it (Windows ERROR_ACCESS_DENIED, POSIX EPERM), so it is treated as a
// live owner and the refusal says the holder could not be verified (review G1).
// Dead: no such process, or it has exited. Windows reads the process handle's
// signalled state, not its exit code, because 259 (STILL_ACTIVE) is also a valid
// exit code. Pids < 2 or outside the platform range are Dead without any system
// call.
enum class PidLiveness { Dead, Alive, AliveUnverified };
PidLiveness pidLiveness(qint64 pid);

// True unless pidLiveness(pid) is Dead.
bool pidIsAlive(qint64 pid);

#if defined(Q_OS_WIN)
// Windows: classifies a failed OpenProcess. ERROR_ACCESS_DENIED means the
// process exists but this user cannot open it (elevation mismatch, protected
// process), so it is alive and must not be taken over. Any other error means
// no live process.
// Accepted (review G1): a stale lock whose PID was reused by such a process
// refuses launch. The refusal says the holder PID could not be verified (access
// denied), names the lock file and gives both recovery steps: delete the lock
// file, or point CANOPY_SINGLE_INSTANCE_LOCK at another path.
bool pidAliveAfterOpenError(unsigned long lastError);
#endif

// Lock path used by main(): $CANOPY_SINGLE_INSTANCE_LOCK when set and
// non-empty, else <per-user runtime dir>/canopy-classic-spike.lock. Returns an
// empty string when no per-user runtime dir exists; the temp dir is never used.
// Accepted (review G2): an empty result refuses launch (NO_SECURE_LOCK_DIR),
// and the refusal names XDG_RUNTIME_DIR. With XDG_RUNTIME_DIR unset, Qt's POSIX
// fallback lies under the temp dir, which is refused by design.
// Recovery: set XDG_RUNTIME_DIR for the session, or set
// CANOPY_SINGLE_INSTANCE_LOCK to a per-user path. A per-user home-directory
// fallback would change the trust model: an owner decision, not made here.
QString defaultLockPath();

#if defined(Q_OS_WIN)
// Test seam for review G5 (Windows only). The guard calls the hook with each
// guard path it is about to open, after its reparse-point check and before the
// open: the window in which a junction or symlink can be swapped in. Tests use
// it to swap a file at that exact point. The guard never installs a hook; the
// default empty hook does nothing.
using PreOpenHook = std::function<void(const QString &path)>;
void setPreOpenHookForTesting(PreOpenHook hook);
#endif

class SingleInstanceGuard {
public:
    using Probe = std::function<bool(qint64)>;

    // Empty probe selects pidLiveness(), the OS check. An injected probe answers
    // alive or dead only, so it never produces the unverified-holder refusal.
    explicit SingleInstanceGuard(QString lockPath, Probe probe = Probe());

    // Throws std::invalid_argument for pid <= 0 or an empty owner.
    // pid < 0 means "use the current process id".
    Decision acquire(qint64 pid = -1, const QString &owner = QStringLiteral("canopy-classic"),
                     Policy policy = Policy::StaleOnly);

    // Removes the lock only while it still records this pid. Returns true
    // when the file was removed.
    bool release(qint64 pid = -1);

    const QString &lockPath() const { return m_lockPath; }

private:
    enum class ReadState { Absent, Valid, Invalid };
    struct Record {
        qint64 pid = 0;
        QString owner;
    };

    PidLiveness holderLiveness(qint64 pid) const;
    ReadState read(Record &out) const;
    bool write(const Record &record) const;
    QString guardPath() const;

    QString m_lockPath;
    Probe m_probe;
};

// Holds a granted lock for the lifetime of the object and releases it on
// destruction, so every early return from main() still removes the lock.
class ScopedInstanceLock {
public:
    ScopedInstanceLock(SingleInstanceGuard &guard, qint64 pid) : m_guard(guard), m_pid(pid) {}
    ~ScopedInstanceLock() { m_guard.release(m_pid); }
    ScopedInstanceLock(const ScopedInstanceLock &) = delete;
    ScopedInstanceLock &operator=(const ScopedInstanceLock &) = delete;

private:
    SingleInstanceGuard &m_guard;
    qint64 m_pid;
};

}  // namespace canopy_single_instance

#endif
