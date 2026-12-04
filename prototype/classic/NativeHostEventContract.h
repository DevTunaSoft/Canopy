#ifndef CANOPY_NATIVE_HOST_EVENT_CONTRACT_H
#define CANOPY_NATIVE_HOST_EVENT_CONTRACT_H

// Pure C++17 gate for OS-sourced host events at the compiled Classic boundary.
// It mirrors canopy_core.host_events protocol v2 and the Python wire adapter:
// four exact topics, bounded scalar fields, the same credential deny-list,
// fail-closed source checks and atomic replay/duplicate handling. It has no
// Qt, GIO, D-Bus, process, timer, thread or polling dependency; the
// Qt/GIO source supplies one already-produced Event at a time.

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <deque>
#include <iomanip>
#include <map>
#include <sstream>
#include <string>
#include <variant>

namespace canopy_native_events {

inline constexpr int PROTOCOL_VERSION = 2;
inline constexpr std::int64_t MAX_WIRE_SEQUENCE = 1000000000000LL;
inline constexpr std::size_t MAX_FIELDS = 8;
inline constexpr std::size_t MAX_KEY_CHARS = 48;
inline constexpr std::size_t MAX_VALUE_BYTES = 512;
inline constexpr std::size_t MAX_RECORDS = 12;
inline constexpr std::size_t MAX_SIGNATURES = 16;
inline constexpr double MAX_NUMBER = 1000000000000.0;

inline constexpr const char *APP_CATALOG_TOPIC = "app.catalog.changed";
inline constexpr const char *WINDOW_TOPIC = "window.state.changed";
inline constexpr const char *SESSION_TOPIC = "session.state.changed";
inline constexpr const char *CAPABILITIES_TOPIC = "capabilities.report";

inline constexpr const char *SOURCE_QT_XCB = "qt.xcb";
inline constexpr const char *SOURCE_QT_WAYLAND = "qt.wayland";
inline constexpr const char *SOURCE_GIO_APPINFO = "gio.appinfo";
inline constexpr const char *SOURCE_GDBUS_SESSION = "gdbus.session";
inline constexpr const char *SOURCE_QT_DIRECT = "qt.direct";

inline constexpr const char *OUTCOME_SOURCE_UNAVAILABLE = "source-unavailable";
inline constexpr const char *OUTCOME_REJECTED = "rejected";
inline constexpr const char *OUTCOME_REPLAYED = "replayed-sequence";
inline constexpr const char *OUTCOME_DUPLICATE = "duplicate";
inline constexpr const char *OUTCOME_ACCEPTED = "accepted";

using Value = std::variant<std::monostate, bool, std::int64_t, double, std::string>;
using Fields = std::map<std::string, Value>;

struct Event {
    int version = PROTOCOL_VERSION;
    std::string topic;
    std::int64_t sequence = 0;
    std::int64_t wire_sequence = 0;
    std::string source;
    Fields fields;
};

inline bool isKnownTopic(const std::string &topic) {
    return topic == APP_CATALOG_TOPIC || topic == WINDOW_TOPIC
        || topic == SESSION_TOPIC || topic == CAPABILITIES_TOPIC;
}

inline bool isKnownSource(const std::string &source) {
    return source == SOURCE_QT_XCB || source == SOURCE_QT_WAYLAND
        || source == SOURCE_GIO_APPINFO || source == SOURCE_GDBUS_SESSION
        || source == SOURCE_QT_DIRECT;
}

inline bool containsWord(const std::string &name, const char *word) {
    return name.find(word) != std::string::npos;
}

// Exact Python deny-list: strong words anywhere, short aliases only as whole
// underscore components. Keys are already constrained to lowercase ASCII.
inline bool isCredentialField(const std::string &key) {
    static const char *const strong[] = {
        "token", "secret", "password", "passwd", "credential", "apikey",
        "privatekey", "accesstoken", "refreshtoken", "passphrase",
    };
    for (const char *word : strong) {
        if (containsWord(key, word)) return true;
    }
    static const char *const aliases[] = {
        "pw", "pwd", "pass", "key", "api", "auth", "cookie", "bearer",
        "private", "signature", "cert", "certificate", "accesskey",
    };
    std::size_t start = 0;
    while (start <= key.size()) {
        const std::size_t end = key.find('_', start);
        const std::string part = key.substr(
            start, end == std::string::npos ? std::string::npos : end - start);
        for (const char *alias : aliases) {
            if (part == alias) return true;
        }
        if (end == std::string::npos) break;
        start = end + 1;
    }
    return false;
}

inline bool isForbiddenName(const std::string &key) {
    static const char *const exact[] = {
        "__proto__", "prototype", "constructor", "password", "secret",
        "token", "credential", "cookie", "authorization", "private_key",
    };
    for (const char *name : exact) {
        if (key == name) return true;
    }
    return isCredentialField(key);
}

inline bool isValidKey(const std::string &key) {
    if (key.empty() || key.size() > MAX_KEY_CHARS) return false;
    if (key[0] < 'a' || key[0] > 'z') return false;
    for (char ch : key) {
        const bool legal = (ch >= 'a' && ch <= 'z')
            || (ch >= '0' && ch <= '9') || ch == '_';
        if (!legal) return false;
    }
    return !isForbiddenName(key);
}

inline bool isValidValue(const Value &value) {
    if (std::holds_alternative<std::monostate>(value)
            || std::holds_alternative<bool>(value)) {
        return true;
    }
    if (const auto *number = std::get_if<std::int64_t>(&value)) {
        return *number >= -MAX_WIRE_SEQUENCE && *number <= MAX_WIRE_SEQUENCE;
    }
    if (const auto *number = std::get_if<double>(&value)) {
        return std::isfinite(*number) && std::fabs(*number) <= MAX_NUMBER;
    }
    if (const auto *text = std::get_if<std::string>(&value)) {
        return text->size() <= MAX_VALUE_BYTES;
    }
    return false;
}

inline void appendValue(std::ostringstream &out, const Value &value) {
    if (std::holds_alternative<std::monostate>(value)) {
        out << "n;";
    } else if (const auto *flag = std::get_if<bool>(&value)) {
        out << "b:" << (*flag ? 1 : 0) << ';';
    } else if (const auto *number = std::get_if<std::int64_t>(&value)) {
        out << "i:" << *number << ';';
    } else if (const auto *number = std::get_if<double>(&value)) {
        out << "d:" << std::setprecision(17) << *number << ';';
    } else if (const auto *text = std::get_if<std::string>(&value)) {
        out << "s:" << text->size() << ':' << *text << ';';
    }
}

// Canonical, unambiguous signature used for duplicate suppression. No raw
// field value is logged; this string stays inside the gate.
inline std::string canonicalFields(const Fields &fields) {
    std::ostringstream out;
    for (const auto &entry : fields) {
        out << entry.first << '=';
        appendValue(out, entry.second);
    }
    return out.str();
}

inline bool validateFields(const Fields &fields, std::string *canonical = nullptr) {
    if (fields.size() > MAX_FIELDS) return false;
    for (const auto &entry : fields) {
        if (!isValidKey(entry.first) || !isValidValue(entry.second)) return false;
    }
    if (canonical != nullptr) *canonical = canonicalFields(fields);
    return true;
}

inline bool validateEnvelope(const Event &event, std::string *canonical = nullptr) {
    if (event.version != PROTOCOL_VERSION || !isKnownTopic(event.topic)) return false;
    if (event.sequence < 1 || event.sequence > MAX_WIRE_SEQUENCE) return false;
    if (!isKnownSource(event.source)) return false;
    return validateFields(event.fields, canonical);
}

class Gate {
public:
    explicit Gate(bool source_ready = true, std::size_t max_records = MAX_RECORDS)
        : m_sourceReady(source_ready),
          m_maxRecords(std::min(max_records, MAX_RECORDS)) {}

    void setSourceReady(bool ready) { m_sourceReady = ready; }

    bool apply(const Event &event, std::string *outcome = nullptr) {
        auto refuse = [outcome](const char *token) {
            if (outcome != nullptr) *outcome = token;
            return false;
        };
        if (!m_sourceReady || !isKnownSource(event.source)) {
            return refuse(OUTCOME_SOURCE_UNAVAILABLE);
        }
        if (event.sequence <= m_lastSequence) {
            ++m_rejected;
            return refuse(OUTCOME_REPLAYED);
        }
        std::string signature;
        if (!validateEnvelope(event, &signature)) {
            ++m_rejected;
            return refuse(OUTCOME_REJECTED);
        }
        signature.insert(0, event.topic + '|');
        if (std::find(m_signatures.begin(), m_signatures.end(), signature)
                != m_signatures.end()) {
            ++m_rejected;
            return refuse(OUTCOME_DUPLICATE);
        }
        if (m_signatures.size() == MAX_SIGNATURES) m_signatures.pop_front();
        m_signatures.push_back(signature);
        m_lastSequence = event.sequence;
        if (m_records.size() == m_maxRecords) m_records.pop_front();
        m_records.push_back(event);
        ++m_accepted;
        if (outcome != nullptr) *outcome = OUTCOME_ACCEPTED;
        return true;
    }

    bool connected() const { return m_sourceReady && !m_records.empty(); }
    const std::deque<Event> &records() const { return m_records; }
    std::size_t signatureCount() const { return m_signatures.size(); }
    std::int64_t accepted() const { return m_accepted; }
    std::int64_t rejected() const { return m_rejected; }

private:
    bool m_sourceReady;
    std::size_t m_maxRecords;
    std::int64_t m_lastSequence = 0;
    std::deque<std::string> m_signatures;
    std::deque<Event> m_records;
    std::int64_t m_accepted = 0;
    std::int64_t m_rejected = 0;
};

}  // namespace canopy_native_events

#endif  // CANOPY_NATIVE_HOST_EVENT_CONTRACT_H
