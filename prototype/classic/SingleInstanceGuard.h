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
//
// Limits: PID-only identity, advisory, no daemon, no polling, no privileged
// operation. The lock file and "<lock>.guard" mutex file are the only state.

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

// Default liveness probe: true only if a process with this PID exists.
// POSIX: kill(pid, 0) (EPERM counts as alive). Windows: OpenProcess.
bool pidIsAlive(qint64 pid);

// Lock path used by main(): $CANOPY_SINGLE_INSTANCE_LOCK when set and
// non-empty, else <runtime-or-temp dir>/canopy-classic-spike.lock.
QString defaultLockPath();

class SingleInstanceGuard {
public:
    using Probe = std::function<bool(qint64)>;

    // Empty probe selects pidIsAlive().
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
