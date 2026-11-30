#ifndef CANOPY_CLASSIC_DOCK_PIN_PERSISTENCE_H
#define CANOPY_CLASSIC_DOCK_PIN_PERSISTENCE_H

// C++ port of canopy_features/dock/dock_pin_persistence.py (+ dock_pinned_items.py)
// for the compiled Classic host. Pure Qt Core: no QML, no GUI, no process or
// network access. One store per user profile under a caller-owned root:
//
//   <root>/users/<user>/dock_pins.json
//
// Contract (mirrors the Python module):
//   * Load: absent -> empty (no write). Corrupt, oversized, duplicated,
//     unknown, non-UTF-8 or invalid state -> empty, status Corrupt, reason
//     logged, file bytes left untouched until the next successful mutation.
//   * Mutations (pin / unpin / move) persist atomically (temp file + rename)
//     and roll back the in-memory order when the write fails.
//   * Duplicate pins and missing unpins are no-ops; move clamps the target.
//   * Bounded: at most kMaxPins entries, each id at most kMaxIdLength UTF-16
//     code units, and the encoded state at most kMaxStateBytes. A pin that
//     would exceed any of these returns Outcome::Unchanged (no write).
//
// Effective capacity: 64 ids of up to 60 plain-ASCII characters each. 64
// such ids encode to 4055 bytes (measured from the serializer in
// DockPinPersistenceTest), under the 4096-byte cap. Ids with characters that
// JSON escapes (quotes, backslashes, control characters) or with multi-byte
// UTF-8 take more bytes, so fewer than 64 may fit. The cap is enforced before
// any write, so reaching it never reports WriteFailed.
//
// Not wired into main.cpp or QML. The owner chooses the wiring point.

#include <QString>
#include <QStringList>

namespace canopy_dock_pins {

inline constexpr int kFormatVersion = 1;
inline constexpr int kMaxPins = 64;
inline constexpr int kMaxIdLength = 60;
inline constexpr long long kMaxStateBytes = 4096;

enum class LoadStatus {
    Absent,   // no state file; empty order
    Ok,       // state file decoded
    Corrupt,  // state file present but refused; empty order, reason kept
    Invalid,  // store construction failed (bad root or user); nothing touches disk
};

enum class Outcome {
    Changed,       // order changed and was persisted
    Unchanged,     // duplicate pin, missing unpin, or cap reached: no write
    InvalidInput,  // bad identifier, bad target, or invalid store
    WriteFailed,   // persist failed; in-memory order rolled back
};

class DockPinStore {
public:
    // Binds one isolated store to `user` under `root`. Never creates or writes
    // anything; loading an absent file writes nothing.
    DockPinStore(const QString &root, const QString &user);

    bool isValid() const { return valid_; }
    QString configError() const { return configError_; }
    QString statePath() const { return path_; }

    LoadStatus status() const { return status_; }
    QString corruptReason() const { return corruptReason_; }
    QString lastError() const { return lastError_; }

    // Pinned identifiers in display order.
    QStringList snapshot() const { return items_; }
    int size() const { return items_.size(); }
    bool contains(const QString &appId) const;
    int indexOf(const QString &appId) const;

    Outcome pin(const QString &appId);
    Outcome unpin(const QString &appId);
    Outcome move(const QString &appId, int targetIndex);

    // Re-reads from disk, modelling a host restart.
    void reload();

    static bool isValidId(const QString &appId);

private:
    void loadFromDisk();
    Outcome commit(const QStringList &updated);

    bool valid_ = false;
    QString configError_;
    QString path_;
    LoadStatus status_ = LoadStatus::Absent;
    QString corruptReason_;
    QString lastError_;
    QStringList items_;
};

// Returns the state file path for `user` under `root`, or empty with `error`
// set. Refuses invalid profile names, missing roots and symlinked components.
QString userStatePath(const QString &root, const QString &user, QString *error);

} // namespace canopy_dock_pins

#endif // CANOPY_CLASSIC_DOCK_PIN_PERSISTENCE_H
