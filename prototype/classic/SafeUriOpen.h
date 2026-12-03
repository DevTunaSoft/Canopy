#pragma once

#include <QSet>
#include <QString>

// C++ port of canopy_features/apps/safe_uri_open.py: a pure policy gate for one
// URI open request. No I/O, no sockets, no processes, no state between calls.
// Reason codes match the Python module. Deliberate difference: an invalid policy
// set is refused with reason "invalid_policy" instead of raising, because C++
// callers have no exception boundary at this call site.
class SafeUriOpen final {
public:
    struct Decision {
        bool allowed = false;
        QString scheme;      // casefolded scheme when it could be parsed
        QString normalized;  // empty for every refusal
        QString reason;      // empty when allowed
    };

    static constexpr int kMaxUriBytes = 4096;
    static constexpr int kMaxSchemes = 16;

    static QSet<QString> defaultAllowedSchemes();  // {http, https, mailto}
    static Decision validate(const QString &uri,
                             const QSet<QString> &allowedSchemes = defaultAllowedSchemes());
};
