#pragma once

// Bounded, read-only reader for org.freedesktop.Notifications "Notify" calls.
//
// Honest boundary: a session-bus client cannot subscribe to method calls
// between two other peers. The bus routes a method call to the unique name that
// owns the destination service; every other connection sees nothing. Only the
// owner of org.freedesktop.Notifications (on Plasma: plasmashell, per
// canopy_features.notifications.daemon_owner) receives Notify. Canopy must not
// take that name, so this host installs the closest thing a client can install:
// a QtDBus message filter whose handler parses the call and returns false so a
// delivery to the real recipient is never suppressed. Where the platform has no
// message-filter entry point (Qt 6 removed
// QDBusConnection::installEventFilter), install() reports that plainly and the
// panel keeps its honest empty state with the reason.
//
// Trust model: every field of a Notify call is attacker-controlled. Each string
// is stripped of C0/C1/DEL, bidi and zero-width controls, then cut to 512
// characters. A payload that is not well-formed Unicode, contains a NUL, or
// exceeds 64 KiB per field / 128 KiB across the text fields is refused whole.
// Nothing named in a message is resolved, opened, stat'ed or executed, and a
// timestamp is never taken from the message: rows carry the local clock value
// at receipt.
//
// Link boundary: all behaviour here needs QtCore only, plus the header-only
// QtQmlIntegration macros that make the class a QML singleton. QtDBus appears
// in the .cpp and only under CANOPY_HAVE_QTDBUS.

#include <QByteArray>
#include <QList>
#include <QMetaType>
#include <QObject>
#include <QString>
#include <QStringDecoder>
#include <QVariantList>
#include <QVariantMap>
#include <QtQmlIntegration/qqmlintegration.h>

class QDBusMessage;
class QJSEngine;
class QQmlEngine;

namespace canopy::notifications {

inline constexpr int kMaxFieldChars = 512;
inline constexpr qsizetype kMaxRawFieldBytes = 64 * 1024;
// A payload over 64 KiB in one field, or over 128 KiB across the three text
// fields, is refused whole instead of being silently trimmed to a short row.
inline constexpr qsizetype kMaxTotalRawBytes = 128 * 1024;
inline constexpr int kMaxItems = 50;
inline constexpr int kUrgencyLow = 0;
inline constexpr int kUrgencyNormal = 1;
inline constexpr int kUrgencyCritical = 2;

// Fixed refusal tokens. Message text never becomes a token, a path or a status.
enum class Refusal {
    None,
    InvalidUtf8,
    NulByte,
    OversizedField,
    OversizedPayload,
    EmptyContent,
};

inline QString refusalToken(Refusal refusal)
{
    switch (refusal) {
    case Refusal::None:
        return QString();
    case Refusal::InvalidUtf8:
        return QStringLiteral("invalid-utf8");
    case Refusal::NulByte:
        return QStringLiteral("nul-byte");
    case Refusal::OversizedField:
        return QStringLiteral("oversized-field");
    case Refusal::OversizedPayload:
        return QStringLiteral("oversized-payload");
    case Refusal::EmptyContent:
        return QStringLiteral("empty-content");
    }
    return QStringLiteral("refused");
}

// Strict UTF-8 decode. D-Bus strings are UTF-8 by protocol; anything that does
// not decode cleanly is refused instead of being repaired with replacement
// characters, which would let an invalid byte sequence reach a label.
inline bool decodeUtf8Strict(const QByteArray &raw, QString *decoded = nullptr)
{
    QStringDecoder decoder(QStringDecoder::Utf8);
    const QString text = decoder.decode(raw);
    if (decoder.hasError())
        return false;
    if (decoded)
        *decoded = text;
    return true;
}

// A QString can carry unpaired surrogates. Such a string cannot round-trip
// through UTF-8, so it is not valid Unicode and is refused.
inline bool isWellFormedUnicode(const QString &text)
{
    if (text.isEmpty())
        return true;
    QString roundTrip;
    return decodeUtf8Strict(text.toUtf8(), &roundTrip) && roundTrip == text;
}

inline bool isStrippedControl(char16_t unit)
{
    if (unit <= 0x1f)          // C0 controls, including NUL, CR, LF and TAB
        return true;
    if (unit == 0x7f)          // DEL
        return true;
    if (unit >= 0x80 && unit <= 0x9f)   // C1 controls
        return true;
    switch (unit) {
    case 0x200b:               // zero-width space
    case 0x200e:               // left-to-right mark
    case 0x200f:               // right-to-left mark
    case 0x202a:               // bidi embeddings and overrides
    case 0x202b:
    case 0x202c:
    case 0x202d:
    case 0x202e:
    case 0x2066:               // bidi isolates
    case 0x2067:
    case 0x2068:
    case 0x2069:
    case 0xfeff:               // byte-order mark
        return true;
    default:
        return false;
    }
}

// Strip control characters, then bound to kMaxFieldChars. A truncation that
// would split a surrogate pair drops the dangling half instead of emitting an
// unpaired surrogate.
inline QString boundedText(const QString &text, bool *truncated = nullptr)
{
    QString out;
    out.reserve(qMin(text.size(), qsizetype(kMaxFieldChars)));
    for (const QChar unit : text) {
        if (isStrippedControl(unit.unicode()))
            continue;
        out.append(unit);
    }
    if (truncated)
        *truncated = out.size() > kMaxFieldChars;
    if (out.size() > kMaxFieldChars) {
        out.truncate(kMaxFieldChars);
        if (!out.isEmpty() && out.at(out.size() - 1).isHighSurrogate())
            out.chop(1);
    }
    return out;
}

struct RawNotification
{
    QString appName;
    QString summary;
    QString body;
    quint32 replacesId = 0;
    QVariantMap hints;
};

struct NotificationEntry
{
    quint64 id = 0;            // local monotonic id, never taken from the call
    QString appName;
    QString summary;
    QString body;
    int urgency = kUrgencyNormal;
    quint32 replacesId = 0;
    qint64 receivedAtMs = 0;   // local clock at receipt, never from the call
};

struct NotificationParse
{
    bool accepted = false;
    bool truncated = false;
    NotificationEntry entry;
    Refusal refusal = Refusal::None;
};

inline bool containsNul(const QString &text)
{
    return text.contains(QChar(0));
}

inline int boundedUrgency(const QVariantMap &hints)
{
    const QVariant raw = hints.value(QStringLiteral("urgency"));
    if (!raw.isValid())
        return kUrgencyNormal;
    bool ok = false;
    const int value = raw.toInt(&ok);
    if (!ok)
        return kUrgencyNormal;
    if (value < kUrgencyLow)
        return kUrgencyLow;
    if (value > kUrgencyCritical)
        return kUrgencyCritical;
    return value;
}

// Pure, allocation-bounded parse of one Notify argument set. It performs no I/O,
// resolves no string, and never runs anything: the only work is validation,
// truncation and copying into a fixed-shape row.
inline NotificationParse parseNotification(const RawNotification &raw,
                                           qint64 receivedAtMs,
                                           quint64 localId)
{
    NotificationParse result;

    if (containsNul(raw.appName) || containsNul(raw.summary) || containsNul(raw.body)) {
        result.refusal = Refusal::NulByte;
        return result;
    }
    if (!isWellFormedUnicode(raw.appName) || !isWellFormedUnicode(raw.summary)
            || !isWellFormedUnicode(raw.body)) {
        result.refusal = Refusal::InvalidUtf8;
        return result;
    }

    const qsizetype sizes[3] = { raw.appName.toUtf8().size(),
                                 raw.summary.toUtf8().size(),
                                 raw.body.toUtf8().size() };
    for (const qsizetype size : sizes) {
        if (size > kMaxRawFieldBytes) {
            result.refusal = Refusal::OversizedField;
            return result;
        }
    }
    if (sizes[0] + sizes[1] + sizes[2] > kMaxTotalRawBytes) {
        result.refusal = Refusal::OversizedPayload;
        return result;
    }

    bool truncated = false;
    bool fieldTruncated = false;
    NotificationEntry entry;
    entry.appName = boundedText(raw.appName, &fieldTruncated);
    truncated = truncated || fieldTruncated;
    entry.summary = boundedText(raw.summary, &fieldTruncated);
    truncated = truncated || fieldTruncated;
    entry.body = boundedText(raw.body, &fieldTruncated);
    truncated = truncated || fieldTruncated;

    if (entry.summary.isEmpty() && entry.body.isEmpty() && entry.appName.isEmpty()) {
        result.refusal = Refusal::EmptyContent;
        return result;
    }

    entry.id = localId;
    entry.replacesId = raw.replacesId;
    entry.urgency = boundedUrgency(raw.hints);
    entry.receivedAtMs = receivedAtMs;

    result.accepted = true;
    result.truncated = truncated;
    result.entry = entry;
    return result;
}

// Fixed-capacity row store. A replacesId from the call may replace the matching
// row; otherwise the newest row is appended and the oldest is dropped once the
// list is longer than kMaxItems.
class BoundedNotificationList
{
public:
    void clear()
    {
        if (m_entries.isEmpty())
            return;
        m_entries.clear();
    }

    void append(const NotificationEntry &entry)
    {
        if (entry.replacesId != 0) {
            for (int i = 0; i < m_entries.size(); ++i) {
                if (m_entries.at(i).replacesId == entry.replacesId) {
                    m_entries[i] = entry;
                    return;
                }
            }
        }
        m_entries.append(entry);
        while (m_entries.size() > kMaxItems)
            m_entries.removeFirst();
    }

    int size() const { return int(m_entries.size()); }
    bool isEmpty() const { return m_entries.isEmpty(); }
    const QList<NotificationEntry> &entries() const { return m_entries; }

    QVariantList toVariantList() const
    {
        QVariantList rows;
        rows.reserve(m_entries.size());
        for (const NotificationEntry &entry : m_entries) {
            QVariantMap row;
            row.insert(QStringLiteral("id"), QVariant::fromValue(entry.id));
            row.insert(QStringLiteral("appName"), entry.appName);
            row.insert(QStringLiteral("summary"), entry.summary);
            row.insert(QStringLiteral("body"), entry.body);
            row.insert(QStringLiteral("urgency"), entry.urgency);
            row.insert(QStringLiteral("receivedAtMs"), QVariant::fromValue(entry.receivedAtMs));
            rows.append(row);
        }
        return rows;
    }

private:
    QList<NotificationEntry> m_entries;
};

// QML singleton face. It owns no display, no widget and no process; it holds
// the bounded row list and reports why it can or cannot receive anything.
class NotificationBackend final : public QObject
{
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON

    Q_PROPERTY(bool connected READ connected NOTIFY stateChanged)
    Q_PROPERTY(QString reason READ reason NOTIFY stateChanged)
    Q_PROPERTY(QString detail READ detail NOTIFY stateChanged)
    Q_PROPERTY(int itemCount READ itemCount NOTIFY notificationsChanged)
    Q_PROPERTY(int maxItems READ maxItems CONSTANT)
    Q_PROPERTY(QVariantList notifications READ notifications NOTIFY notificationsChanged)
    Q_PROPERTY(int rejectedCount READ rejectedCount NOTIFY rejectedCountChanged)

public:
    explicit NotificationBackend(QObject *parent = nullptr);
    ~NotificationBackend() override;

    // Engine-scoped factory. Qt 6.4's registrar looks for exactly this
    // signature and a default-constructed instance is equivalent here, so
    // declaring it keeps both registration paths agreeing on how the singleton
    // is built.
    static NotificationBackend *create(QQmlEngine *engine, QJSEngine *scriptEngine);

    bool connected() const { return m_connected; }
    QString reason() const { return m_reason; }
    QString detail() const { return m_detail; }
    int itemCount() const { return m_rows.size(); }
    int maxItems() const { return kMaxItems; }
    int rejectedCount() const { return m_rejected; }
    QVariantList notifications() const { return m_rows.toVariantList(); }

    // Re-checks the session bus and the filter. Never blocks on a service call.
    Q_INVOKABLE bool install();
    Q_INVOKABLE void clear();

    // Parses one candidate call. Public so a filter, a test seam or a future
    // owner of the service name feeds exactly the same bounded path.
    bool observeMessage(const QDBusMessage &message);

signals:
    void stateChanged();
    void notificationsChanged();
    void rejectedCountChanged();

private:
    void setState(bool connected, const QString &reason, const QString &detail);
    friend class NotifyCallFilter;

    BoundedNotificationList m_rows;
    bool m_connected = false;
    QString m_reason = QStringLiteral("dbus-session-missing");
    QString m_detail;
    quint64 m_nextId = 1;
    int m_rejected = 0;
    QObject *m_filter = nullptr;   // NotifyCallFilter, QtDBus build only
};

}   // namespace canopy::notifications
