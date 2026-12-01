#include "SafeUriOpen.h"

#include <QByteArray>
#include <QChar>
#include <QRegularExpression>
#include <QRegularExpressionMatchIterator>
#include <QStringList>

namespace {

const QStringList kScriptSchemes = {QStringLiteral("javascript"),
                                    QStringLiteral("vbscript"),
                                    QStringLiteral("data")};
const QRegularExpression kSchemePattern(QStringLiteral("\\A[A-Za-z][A-Za-z0-9+.-]*\\z"));
const QRegularExpression kBadPercent(QStringLiteral("%(?![0-9A-Fa-f]{2})"));
const QRegularExpression kDelimiter(QStringLiteral("[?#]"));
// Schemes refused as a nested value inside a mailto request: script and data
// schemes, local-file and remote-resource schemes, and Windows shell handlers.
// Ordinary words followed by ':' ("Re:", "Agenda:", "Time:") are not listed, so
// they stay allowed.
const QStringList kNestedDeniedSchemes = {
    QStringLiteral("javascript"), QStringLiteral("vbscript"),  QStringLiteral("livescript"),
    QStringLiteral("data"),       QStringLiteral("blob"),      QStringLiteral("mhtml"),
    QStringLiteral("jar"),        QStringLiteral("file"),      QStringLiteral("filesystem"),
    QStringLiteral("shell"),      QStringLiteral("search-ms"), QStringLiteral("ms-msdt"),
    QStringLiteral("ftp"),        QStringLiteral("ftps"),      QStringLiteral("sftp"),
    QStringLiteral("smb"),        QStringLiteral("ssh"),       QStringLiteral("telnet"),
    QStringLiteral("tftp"),       QStringLiteral("gopher"),    QStringLiteral("ldap"),
    QStringLiteral("ldaps"),      QStringLiteral("nfs")};
// A scheme token followed by ':' and a non-space character, at a value boundary:
// the start of the value, or one of = & ; , < ( " ' / ? # or whitespace.
// "Re: meeting" does not match because the colon is followed by a space.
const QRegularExpression kNestedScheme(
    QStringLiteral("(?:\\A|[\\s=&;,<(\"'/?#])([A-Za-z][A-Za-z0-9+.-]*):(?=\\S)"));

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

// C0 controls, DEL and C1 controls U+0080-U+009F.
bool hasControlCharacter(const QString &s) {
    for (const QChar ch : s) {
        const ushort u = ch.unicode();
        if (u < 0x20 || (u >= 0x7F && u <= 0x9F))
            return true;
    }
    return false;
}

// Zero-width and bidi format characters that hide or reorder text: U+200B,
// U+200E-U+200F, U+202A-U+202E, U+2066-U+2069. ZWNJ U+200C and ZWJ U+200D are
// not listed: emoji sequences and Persian or Indic text need them.
bool hasBidiControl(const QString &s) {
    for (const QChar ch : s) {
        const ushort u = ch.unicode();
        if (u == 0x200B || (u >= 0x200E && u <= 0x200F) || (u >= 0x202A && u <= 0x202E) ||
            (u >= 0x2066 && u <= 0x2069))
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

// The string after one and after two rounds of percent decoding.
QStringList decodedRounds(const QString &s) {
    const QString once = QString::fromUtf8(QByteArray::fromPercentEncoding(s.toUtf8()));
    const QString twice = QString::fromUtf8(QByteArray::fromPercentEncoding(once.toUtf8()));
    return {once, twice};
}

// Decoded CR/LF/NUL/other controls anywhere in the URI, after one or two rounds.
bool hasDecodedControl(const QString &s) {
    for (const QString &round : decodedRounds(s)) {
        if (hasControlCharacter(round))
            return true;
    }
    return false;
}

// The same bidi and zero-width set, after one or two rounds of percent decoding.
bool hasDecodedBidiControl(const QString &s) {
    for (const QString &round : decodedRounds(s)) {
        if (hasBidiControl(round))
            return true;
    }
    return false;
}

// At a value boundary, after decoding: a scheme from kNestedDeniedSchemes, or a
// non-web scheme in URI form ("scheme://..."). Web schemes and plain "word:"
// text ("Re:", "Agenda:", "Time:") are not refused.
bool hasNestedDeniedScheme(const QString &s) {
    for (const QString &round : decodedRounds(s)) {
        QRegularExpressionMatchIterator it = kNestedScheme.globalMatch(round);
        while (it.hasNext()) {
            const QRegularExpressionMatch m = it.next();
            const QString scheme = m.captured(1).toLower();
            if (kNestedDeniedSchemes.contains(scheme))
                return true;
            const bool web = scheme == QStringLiteral("http") ||
                             scheme == QStringLiteral("https") ||
                             scheme == QStringLiteral("mailto");
            if (!web && round.mid(m.capturedEnd(0), 2) == QStringLiteral("//"))
                return true;
        }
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
    const QStringList rounds = decodedRounds(path);
    return segmentsContainParent(path) || segmentsContainParent(rounds.at(0)) ||
           segmentsContainParent(rounds.at(1));
}

// Registered-name host: ASCII letters, digits, '-', '_' and '.' only. Non-ASCII
// labels are refused, so no IDN homograph reaches the handler. '_' is accepted
// because browsers accept it in host labels (for example my_service.local).
bool validHostName(const QString &h) {
    for (const QChar ch : h) {
        const ushort u = ch.unicode();
        const bool alnum = (u >= 'a' && u <= 'z') || (u >= 'A' && u <= 'Z') ||
                           (u >= '0' && u <= '9');
        if (!alnum && u != '-' && u != '.' && u != '_')
            return false;
    }
    return true;
}

// Bracketed IPv6 literal content: hex digits, ':' and '.' (IPv4-mapped form).
// S6 accepted decision, fail closed. Applies to the URI's own authority only.
// An RFC 6874 zone ID ("%25eth0") and an RFC 3986 IPvFuture literal ("v1.x")
// contain a character outside this set, so both are refused as invalid_host.
// A zone ID selects a local interface, which an untrusted URI has no reason to
// choose, and the WHATWG URL standard omits zone-ID support. IPvFuture is
// reserved syntax that browsers do not resolve. Plain bracketed IPv6 stays
// allowed. This is a character-set check, not an RFC 4291 address parse.
// Do not widen the set without a new review; SafeUriOpenTest pins both sides.
bool validIpLiteral(const QString &h) {
    for (const QChar ch : h) {
        const ushort u = ch.unicode();
        const bool hex = (u >= 'a' && u <= 'f') || (u >= 'A' && u <= 'F') ||
                         (u >= '0' && u <= '9');
        if (!hex && u != ':' && u != '.')
            return false;
    }
    return true;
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
    if (hasBidiControl(uri))
        return deny(QString(), "bidi_control");
    if (hasWhitespace(uri))
        return deny(QString(), "whitespace");
    if (uri.contains(u'\\'))
        return deny(QString(), "backslash");
    if (uri.contains(kBadPercent))
        return deny(QString(), "invalid_percent_encoding");
    if (hasDecodedControl(uri))
        return deny(QString(), "decoded_control_character");
    if (hasDecodedBidiControl(uri))
        return deny(QString(), "bidi_control");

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
    const qsizetype queryStart = path.indexOf(kDelimiter);
    if (queryStart >= 0)
        path = path.left(queryStart);

    if (authority.contains(u'@'))
        return deny(scheme, "credentials");

    // mailto has no host. Its address, query and fragment must not carry a URI
    // of a denied scheme (for example attachment=file:///...).
    if (scheme == QStringLiteral("mailto") && hasNestedDeniedScheme(rest))
        return deny(scheme, "nested_scheme");

    // Host and port. Bracketed IPv6 literals keep their colons inside brackets.
    QString host = authority;
    QString portText;
    bool bracketed = false;
    if (host.startsWith(u'[')) {
        bracketed = true;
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
        // Two or more colons are ambiguous ("a:b:80"): refuse rather than guess
        // where the port starts.
        if (host.count(u':') > 1)
            return deny(scheme, "invalid_host");
        const qsizetype c = host.indexOf(u':');
        if (c >= 0) {
            portText = host.mid(c + 1);
            host = host.left(c);
        }
    }

    if ((scheme == QStringLiteral("http") || scheme == QStringLiteral("https")) &&
        (authority.isEmpty() || host.isEmpty()))
        return deny(scheme, "invalid_authority");
    if (!host.isEmpty() && !(bracketed ? validIpLiteral(host) : validHostName(host)))
        return deny(scheme, "invalid_host");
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
