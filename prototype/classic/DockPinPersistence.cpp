#include "DockPinPersistence.h"

#include <QDebug>
#include <QDir>
#include <QFileInfo>
#include <QIODevice>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonParseError>
#include <QRegularExpression>
#include <QSaveFile>
#include <QSet>
#include <QStringConverter>

namespace canopy_dock_pins {

namespace {

const char kStateBasename[] = "dock_pins.json";
const char kUserSegment[] = "users";

// One conservative lowercase profile component (no separator, no leading dot,
// no case alias).
const QRegularExpression &userPattern()
{
    static const QRegularExpression pattern(
        QStringLiteral(R"(\A[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?\z)"));
    return pattern;
}

// Rejects any \uD800-\uDFFF escape: lone surrogates have no UTF-8 encoding and
// valid pairs are not needed for trusted application identifiers.
bool hasSurrogateEscape(const QByteArray &raw)
{
    for (qsizetype i = 0; i + 1 < raw.size();) {
        if (raw[i] != '\\') {
            ++i;
            continue;
        }
        if (raw[i + 1] == 'u' && i + 5 < raw.size()) {
            bool ok = false;
            const uint value = raw.mid(i + 2, 4).toUInt(&ok, 16);
            if (ok && value >= 0xD800 && value <= 0xDFFF)
                return true;
        }
        i += 2;
    }
    return false;
}

// Counts top-level object keys textually. QJsonObject silently collapses
// duplicates, so the caller compares this count with obj.size().
int countTopLevelKeys(const QString &text)
{
    int keys = 0;
    int depth = 0;
    const qsizetype n = text.size();
    qsizetype i = 0;
    while (i < n) {
        const QChar c = text[i];
        if (c == u'"') {
            qsizetype j = i + 1;
            while (j < n) {
                if (text[j] == u'\\')
                    j += 2;
                else if (text[j] == u'"')
                    break;
                else
                    ++j;
            }
            if (j >= n)
                return keys;  // malformed; the parser reports it
            if (depth == 1) {
                qsizetype k = j + 1;
                while (k < n && text[k].isSpace())
                    ++k;
                if (k < n && text[k] == u':')
                    ++keys;
            }
            i = j + 1;
            continue;
        }
        if (c == u'{' || c == u'[')
            ++depth;
        else if (c == u'}' || c == u']')
            --depth;
        ++i;
    }
    return keys;
}

// Decodes canonical state bytes into an ordered pin list, or fails closed.
bool decodeState(const QByteArray &raw, QStringList *items, QString *reason)
{
    if (raw.size() > kMaxStateBytes) {
        *reason = QStringLiteral("dock pin state exceeds byte cap");
        return false;
    }
    QStringDecoder decoder(QStringDecoder::Utf8);
    const QString text = decoder(raw);
    if (decoder.hasError()) {
        *reason = QStringLiteral("dock pin state is not valid UTF-8");
        return false;
    }
    if (hasSurrogateEscape(raw)) {
        *reason = QStringLiteral("lone surrogate escape in dock pin state");
        return false;
    }
    QJsonParseError parseError;
    const QJsonDocument document = QJsonDocument::fromJson(raw, &parseError);
    if (parseError.error != QJsonParseError::NoError) {
        *reason = QStringLiteral("invalid dock pin state JSON");
        return false;
    }
    if (!document.isObject()) {
        *reason = QStringLiteral("unexpected dock pin state document");
        return false;
    }
    const QJsonObject object = document.object();
    if (object.size() != 2 || !object.contains(QStringLiteral("version"))
        || !object.contains(QStringLiteral("items"))) {
        *reason = QStringLiteral("unexpected dock pin state document");
        return false;
    }
    if (countTopLevelKeys(text) != object.size()) {
        *reason = QStringLiteral("duplicate key in dock pin state");
        return false;
    }
    const QJsonValue version = object.value(QStringLiteral("version"));
    if (!version.isDouble() || version.toDouble() != kFormatVersion) {
        *reason = QStringLiteral("unsupported dock pin state version");
        return false;
    }
    const QJsonValue itemsValue = object.value(QStringLiteral("items"));
    if (!itemsValue.isArray()) {
        *reason = QStringLiteral("invalid dock pin order");
        return false;
    }
    const QJsonArray array = itemsValue.toArray();
    if (array.size() > kMaxPins) {
        *reason = QStringLiteral("invalid dock pin order");
        return false;
    }
    QStringList decoded;
    QSet<QString> seen;
    for (const QJsonValue &entry : array) {
        if (!entry.isString()) {
            *reason = QStringLiteral("invalid dock pin identifier");
            return false;
        }
        const QString appId = entry.toString();
        if (!DockPinStore::isValidId(appId)) {
            *reason = QStringLiteral("invalid dock pin identifier");
            return false;
        }
        if (seen.contains(appId)) {
            *reason = QStringLiteral("invalid dock pin order (duplicate)");
            return false;
        }
        seen.insert(appId);
        decoded.append(appId);
    }
    *items = decoded;
    return true;
}

// Canonical bytes for an ordered pin list. Compact output with sorted keys:
// {"items":[...],"version":1}. Used by writeState and by pin() to size a
// candidate state before any write.
QByteArray encodeState(const QStringList &items)
{
    QJsonArray array;
    for (const QString &appId : items)
        array.append(appId);
    QJsonObject object;
    object.insert(QStringLiteral("version"), kFormatVersion);
    object.insert(QStringLiteral("items"), array);
    return QJsonDocument(object).toJson(QJsonDocument::Compact);
}

// Writes canonical bytes via QSaveFile (temp file in the same directory,
// flush, then rename over the target). The temp file is discarded on failure.
bool writeState(const QString &path, const QStringList &items, QString *reason)
{
    const QByteArray payload = encodeState(items);
    if (payload.size() > kMaxStateBytes) {
        *reason = QStringLiteral("dock pin state exceeds byte cap");
        return false;
    }
    const QString parent = QFileInfo(path).absolutePath();
    if (!QDir().mkpath(parent)) {
        *reason = QStringLiteral("could not create dock pin state directory");
        return false;
    }
    QSaveFile file(path);
    if (!file.open(QIODevice::WriteOnly)) {
        *reason = QStringLiteral("could not persist dock pin state");
        return false;
    }
    file.setPermissions(QFileDevice::ReadOwner | QFileDevice::WriteOwner);
    if (file.write(payload) != payload.size()) {
        *reason = QStringLiteral("could not persist dock pin state");
        return false;
    }
    if (!file.commit()) {
        *reason = QStringLiteral("could not persist dock pin state");
        return false;
    }
    return true;
}

} // namespace

QString userStatePath(const QString &root, const QString &user, QString *error)
{
    const QFileInfo rootInfo(root);
    if (root.isEmpty() || !rootInfo.exists() || !rootInfo.isDir()) {
        *error = QStringLiteral("invalid dock pin state root");
        return {};
    }
    if (!userPattern().match(user).hasMatch()) {
        *error = QStringLiteral("invalid dock pin user component");
        return {};
    }
    const QString canonicalRoot = rootInfo.canonicalFilePath();
    const QString usersDir = canonicalRoot + QLatin1Char('/') + QLatin1String(kUserSegment);
    const QString userDir = usersDir + QLatin1Char('/') + user;
    const QString statePath = userDir + QLatin1Char('/') + QLatin1String(kStateBasename);
    for (const QString &component : {usersDir, userDir, statePath}) {
        if (QFileInfo(component).isSymLink()) {
            *error = QStringLiteral("symlink in dock pin state path");
            return {};
        }
    }
    return statePath;
}

DockPinStore::DockPinStore(const QString &root, const QString &user)
{
    path_ = userStatePath(root, user, &configError_);
    valid_ = !path_.isEmpty();
    if (!valid_) {
        status_ = LoadStatus::Invalid;
        return;
    }
    loadFromDisk();
}

bool DockPinStore::isValidId(const QString &appId)
{
    return !appId.isEmpty() && appId.length() <= kMaxIdLength
        && appId == appId.trimmed();
}

bool DockPinStore::contains(const QString &appId) const
{
    return isValidId(appId) && items_.contains(appId);
}

int DockPinStore::indexOf(const QString &appId) const
{
    if (!isValidId(appId))
        return -1;
    return items_.indexOf(appId);
}

void DockPinStore::loadFromDisk()
{
    items_.clear();
    corruptReason_.clear();
    if (!valid_) {
        status_ = LoadStatus::Invalid;
        return;
    }
    const QFileInfo info(path_);
    if (info.isSymLink()) {
        corruptReason_ = QStringLiteral("symlink in dock pin state path");
    } else if (!info.exists()) {
        status_ = LoadStatus::Absent;
        return;
    } else if (info.size() > kMaxStateBytes) {
        corruptReason_ = QStringLiteral("dock pin state exceeds byte cap");
    } else {
        QFile file(path_);
        if (!file.open(QIODevice::ReadOnly)) {
            corruptReason_ = QStringLiteral("could not read dock pin state");
        } else {
            const QByteArray raw = file.readAll();
            QStringList decoded;
            if (decodeState(raw, &decoded, &corruptReason_)) {
                items_ = decoded;
                status_ = LoadStatus::Ok;
                return;
            }
        }
    }
    items_.clear();
    status_ = LoadStatus::Corrupt;
    qWarning().noquote() << "dock pin state discarded:" << corruptReason_
                         << "path:" << path_;
}

void DockPinStore::reload()
{
    loadFromDisk();
}

Outcome DockPinStore::commit(const QStringList &updated)
{
    const QStringList previous = items_;
    items_ = updated;
    QString reason;
    if (!writeState(path_, items_, &reason)) {
        items_ = previous;
        lastError_ = reason;
        return Outcome::WriteFailed;
    }
    lastError_.clear();
    status_ = LoadStatus::Ok;
    corruptReason_.clear();
    return Outcome::Changed;
}

Outcome DockPinStore::pin(const QString &appId)
{
    if (!valid_ || !isValidId(appId))
        return Outcome::InvalidInput;
    if (items_.contains(appId) || items_.size() >= kMaxPins)
        return Outcome::Unchanged;
    QStringList updated = items_;
    updated.append(appId);
    // Capacity is a no-op, not a write failure: refuse before touching disk.
    if (encodeState(updated).size() > kMaxStateBytes)
        return Outcome::Unchanged;
    return commit(updated);
}

Outcome DockPinStore::unpin(const QString &appId)
{
    if (!valid_ || !isValidId(appId))
        return Outcome::InvalidInput;
    if (!items_.contains(appId))
        return Outcome::Unchanged;
    QStringList updated = items_;
    updated.removeAll(appId);
    return commit(updated);
}

Outcome DockPinStore::move(const QString &appId, int targetIndex)
{
    if (!valid_ || !isValidId(appId))
        return Outcome::InvalidInput;
    if (!items_.contains(appId))
        return Outcome::Unchanged;
    QStringList remaining = items_;
    remaining.removeAll(appId);
    const int index = qBound(0, targetIndex, remaining.size());
    remaining.insert(index, appId);
    return commit(remaining);
}

} // namespace canopy_dock_pins
