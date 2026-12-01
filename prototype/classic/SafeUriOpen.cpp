#include "SafeUriOpen.h"

#include <QByteArray>
#include <QChar>
#include <QRegularExpression>
#include <QStringList>

namespace {

const QStringList kScriptSchemes = {QStringLiteral("javascript"),
                                    QStringLiteral("vbscript"),
                                    QStringLiteral("data")};
const QRegularExpression kSchemePattern(QStringLiteral("\\A[A-Za-z][A-Za-z0-9+.-]*\\z"));
const QRegularExpression kBadPercent(QStringLiteral("%(?![0-9A-Fa-f]{2})"));

SafeUriOpen::Decision deny(const QString &scheme, const char *reason) {
    SafeUriOpen::Decision d;
    d.allowed = false;
    d.scheme = scheme;
    d.reason = QString::fromLatin1(reason);
    return d;
}

bool hasLoneSurrogate(const QString &s) {
    for (qsizetype i = 0; i < s.size(); ++i) {
        const QChar ch = s.at(i);
        if (ch.isHighSurrogate()) {
            if (i + 1 < s.size() && s.at(i + 1).isLowSurrogate()) {
                ++i;
                continue;
            }
            return true;
        }
        if (ch.isLowSurrogate())
            return true;
    }
    return false;
}

bool hasControlCharacter(const QString &s) {
    for (const QChar ch : s) {
        const ushort u = ch.unicode();
        if (u < 0x20 || u == 0x7F)
            return true;
    }
    return false;
}

bool hasWhitespace(const QString &s) {
    for (const QChar ch : s) {
        if (ch.isSpace())
            return true;
    }
    return false;
}

// Index of the first '/', '?' or '#' in s, or -1.
qsizetype firstDelimiter(const QString &s) {
    for (qsizetype i = 0; i < s.size(); ++i) {
        const QChar ch = s.at(i);
        if (ch == u'/' || ch == u'?' || ch == u'#')
            return i;
    }
    return -1;
}

bool segmentsContainParent(const QString &candidate) {
    QString normalized = candidate;
    normalized.replace(u'\\', u'/');
    return normalized.split(u'/').contains(QStringLiteral(".."));
}

// Parent segments are refused after 0, 1 and 2 rounds of percent decoding.
bool hasTraversal(const QString &path) {
    const QString once = QString::fromUtf8(QByteArray::fromPercentEncoding(path.toUtf8()));
    const QString twice = QString::fromUtf8(QByteArray::fromPercentEncoding(once.toUtf8()));
    return segmentsContainParent(path) || segmentsContainParent(once) ||
           segmentsContainParent(twice);
}

// Mirrors Python's port check: empty is allowed, otherwise digits in 0..65535.
bool validPort(const QString &text) {
    if (text.isEmpty())
        return true;
    for (const QChar ch : text) {
        if (!ch.isDigit() || ch.unicode() > 0x7F)
            return false;
    }
    bool ok = false;
    const int port = text.toInt(&ok, 10);
    return ok && port >= 0 && port <= 65535;
}

// The reference (urllib.parse.urlsplit) allows brackets only as one "[...]" literal at the
// start of the authority. Any other '[' or ']' is malformed.
bool hasStrayBracket(const QString &authority) {
    if (!authority.startsWith(u'['))
        return authority.contains(u'[') || authority.contains(u']');
    const qsizetype close = authority.indexOf(u']');
    return close < 0 || authority.mid(1, close - 1).contains(u'[');
}

// urlsplit refuses a netloc whose NFKC form gains one of "/?#@:" once the ASCII "@:#?" are
// ignored, e.g. fullwidth U+FF20 or U+2100 in a host. Refuse the same set.
bool nfkcCreatesDelimiter(const QString &authority) {
    QString stripped;
    for (const QChar ch : authority) {
        if (ch != u'@' && ch != u':' && ch != u'#' && ch != u'?')
            stripped.append(ch);
    }
    const QString folded = stripped.normalized(QString::NormalizationForm_KC);
    if (folded == stripped)
        return false;
    for (const QChar ch : folded) {
        if (ch == u'/' || ch == u'?' || ch == u'#' || ch == u'@' || ch == u':')
            return true;
    }
    return false;
}

}  // namespace

QSet<QString> SafeUriOpen::defaultAllowedSchemes() {
    return {QStringLiteral("http"), QStringLiteral("https"), QStringLiteral("mailto")};
}

SafeUriOpen::Decision SafeUriOpen::validate(const QString &uri,
                                            const QSet<QString> &allowedSchemes) {
    if (allowedSchemes.isEmpty() || allowedSchemes.size() > kMaxSchemes)
        return deny(QString(), "invalid_policy");
    QSet<QString> allowed;
    for (const QString &scheme : allowedSchemes) {
        if (!kSchemePattern.match(scheme).hasMatch())
            return deny(QString(), "invalid_policy");
        allowed.insert(scheme.toLower());
    }

    if (uri.isEmpty())
        return deny(QString(), "empty");
    if (hasLoneSurrogate(uri))
        return deny(QString(), "invalid_encoding");
    if (uri.toUtf8().size() > kMaxUriBytes)
        return deny(QString(), "too_long");
    if (hasControlCharacter(uri))
        return deny(QString(), "control_character");
    if (hasWhitespace(uri))
        return deny(QString(), "whitespace");
    if (uri.contains(u'\\'))
        return deny(QString(), "backslash");
    if (uri.contains(kBadPercent))
        return deny(QString(), "invalid_percent_encoding");

    const qsizetype colon = uri.indexOf(u':');
    if (colon < 0)
        return deny(QString(), "missing_scheme");
    const QString rawScheme = uri.left(colon);
    if (!kSchemePattern.match(rawScheme).hasMatch())
        return deny(QString(), "missing_scheme");

    const QString scheme = rawScheme.toLower();
    if (kScriptSchemes.contains(scheme) || !allowed.contains(scheme))
        return deny(scheme, "scheme_not_allowed");

    // Split "scheme:[//authority]path[?query][#fragment]".
    const QString rest = uri.mid(colon + 1);
    const bool hasAuthority = rest.startsWith(QStringLiteral("//"));
    QString afterSlashes = hasAuthority ? rest.mid(2) : rest;
    QString authority;
    QString path;
    if (hasAuthority) {
        const qsizetype end = firstDelimiter(afterSlashes);
        authority = end < 0 ? afterSlashes : afterSlashes.left(end);
        path = end < 0 ? QString() : afterSlashes.mid(end);
    } else {
        path = afterSlashes;
    }
    const qsizetype queryStart = path.indexOf(QRegularExpression(QStringLiteral("[?#]")));
    if (queryStart >= 0)
        path = path.left(queryStart);

    // Checked before userinfo, as the reference's urlsplit() does.
    if (hasStrayBracket(authority) || nfkcCreatesDelimiter(authority))
        return deny(scheme, "malformed");
    if (authority.contains(u'@'))
        return deny(scheme, "credentials");

    // Host and port. Bracketed IPv6 literals keep their colons inside brackets.
    QString host = authority;
    QString portText;
    if (host.startsWith(u'[')) {
        const qsizetype close = host.indexOf(u']');
        if (close < 0)
            return deny(scheme, "malformed");
        const QString tail = host.mid(close + 1);
        host = host.mid(1, close - 1);
        if (!tail.isEmpty()) {
            if (!tail.startsWith(u':'))
                return deny(scheme, "malformed");
            portText = tail.mid(1);
        }
    } else {
        // The port starts at the first colon. A second colon leaves port text that validPort
        // refuses, as the reference's urlsplit().port does.
        const qsizetype c = host.indexOf(u':');
        if (c >= 0) {
            portText = host.mid(c + 1);
            host = host.left(c);
        }
    }

    if ((scheme == QStringLiteral("http") || scheme == QStringLiteral("https")) &&
        (authority.isEmpty() || host.isEmpty()))
        return deny(scheme, "invalid_authority");
    if (!validPort(portText))
        return deny(scheme, "invalid_port");
    if (hasTraversal(path))
        return deny(scheme, "path_traversal");

    SafeUriOpen::Decision d;
    d.allowed = true;
    d.scheme = scheme;
    d.normalized = scheme + uri.mid(colon);
    d.reason.clear();
    return d;
}
