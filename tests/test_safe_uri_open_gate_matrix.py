"""SafeUriOpen gate matrix and URI-launch call-site contract (Classic Qt).

Scope: prototype/classic/SafeUriOpen.{h,cpp} and SystemAppLauncher.{h,cpp}.
This module adds tests only; no production file is edited.

Two layers:

* Source contract (always runs, no compiler): every URI-launch call site in
  prototype/classic production code is inventoried; SystemAppLauncher::launchUri
  calls the gate before the GIO URI launch; app launches carry no URI payload and
  are restricted to dock labels; the gate sources perform no filesystem, process
  or network I/O. Symlink resolution is therefore outside the gate's contract
  and is not tested as a behaviour.

* Behaviour (compiled harness, needs a Qt6 Core toolchain): the real
  SafeUriOpen.cpp is compiled unmodified with a small stdin/stdout driver. Inputs
  cross the process boundary as UTF-16 code units, so lone surrogates reach the
  gate intact. Without a Qt6 Core toolchain this layer is skipped (NOT RUN).

Expected values are the reason codes and outcomes of the Python source of truth,
canopy_features/apps/safe_uri_open.py (blob fa568355dac7983446089968269bf852def92e41
on origin/feat/canopy-supervisor-c100-apps-safe-uri-open), checked case by case.
Documented C++ difference: an invalid policy is refused with reason
"invalid_policy" instead of raising (SafeUriOpen.h:8-10).

Known production divergences are listed in DEFECT_ROWS. D* rows are fixed and asserted as
normal tests; every row is a normal test; none is expectedFailure. unittest reports
an unexpected success once a defect is fixed: remove that decorator then.
Divergence M4 (scheme field when urlsplit rejects the URI, e.g. "https://[::1]x/")
is not a defect: SafeUriOpen.h:15 documents the parsed scheme, so the C++ value is
pinned in REFUSED. The reference returns "" there. Decision and reason agree.

Documented shared limits, pinned as passing tests: C1 controls other than U+0085
pass through; overlong UTF-8 escapes pass through unchanged; zero-width and BOM
code points are not whitespace; Unicode lookalike dots are not parent segments.
Traversal hidden behind three or more percent-decoding rounds is accepted by both
implementations (the gate decodes at most two rounds); it is not pinned.

Residual fail-closed divergence, left unchanged by the IPvFuture case fix
(issue #826): the reference tolerates a second "[" inside the brackets, either in
a zone ID ("https://[fe80::1%25a[b]/", where urlsplit() keeps netloc
"[fe80::1%25a[b]" and ipaddress accepts scope_id "25a[b") or after the IPvFuture
dot ("https://[V1.a[b]/"), because it splits the authority at the first "]".
hasStrayBracket() refuses any second "[" there, so the gate denies those URIs as
malformed. That is an over-refusal, never a fail-open, so no refusal is relaxed
here; one test pins the current answer.
"""
import atexit
import os
import re
import shutil
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
from tests.compiled_probe_cache import cached_build

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
GATE_CPP = CLASSIC / "SafeUriOpen.cpp"
GATE_H = CLASSIC / "SafeUriOpen.h"
LAUNCHER_CPP = CLASSIC / "SystemAppLauncher.cpp"
LAUNCHER_H = CLASSIC / "SystemAppLauncher.h"

QT_PREFIX_ENV = "CANOPY_SAFE_URI_QT6_PREFIX"
MSYS_UCRT64 = Path("C:/msys64/ucrt64")
# pkg-config answers in well under a second; 30 s is a cold-start margin.  The
# compile is the expensive child (measured max for the whole module: 29.3 s,
# 3 runs, loaded host, 2026-12-04); 150 s keeps ~5x headroom over the compile.
PKG_CONFIG_TIMEOUT_SECONDS = 30
COMPILE_TIMEOUT_SECONDS = 150
RUN_TIMEOUT_SECONDS = 120

DEFAULT = "default"      # SafeUriOpen::validate(uri) with the default policy
FILE_POLICY = "file"     # explicit policy admitting only the file scheme
COMMON_POLICY = "http,https,mailto"

Decision = namedtuple("Decision", "allowed reason scheme normalized")

# ---------------------------------------------------------------------------
# Harness: stdin "<policy>\t<UTF-16BE hex>" per case; stdout one line per case
# "<allowed 0|1>\t<reason>\t<scheme UTF-16BE hex>\t<normalized UTF-16BE hex>".
# ---------------------------------------------------------------------------
HARNESS_CPP = r"""
#include "SafeUriOpen.h"

#include <QSet>
#include <QString>

#include <iostream>
#include <string>

namespace {

int hexVal(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool decodeHex(const std::string &hex, QString *out) {
    if (hex.size() % 4 != 0) return false;
    std::u16string units;
    for (size_t i = 0; i < hex.size(); i += 4) {
        int v = 0;
        for (size_t j = 0; j < 4; ++j) {
            const int h = hexVal(hex[i + j]);
            if (h < 0) return false;
            v = (v << 4) | h;
        }
        units.push_back(static_cast<char16_t>(v));
    }
    *out = QString::fromUtf16(units.data(), static_cast<qsizetype>(units.size()));
    return true;
}

std::string encodeHex(const QString &s) {
    static const char digits[] = "0123456789abcdef";
    std::string out;
    for (qsizetype i = 0; i < s.size(); ++i) {
        const unsigned u = s.at(i).unicode();
        for (int shift = 12; shift >= 0; shift -= 4) out.push_back(digits[(u >> shift) & 0xF]);
    }
    return out;
}

}  // namespace

int main() {
    std::string line;
    while (std::getline(std::cin, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        const size_t tab = line.find('\t');
        if (tab == std::string::npos) {
            std::cout << "ERR\tno-tab\n";
            continue;
        }
        const std::string policy = line.substr(0, tab);
        QString uri;
        if (!decodeHex(line.substr(tab + 1), &uri)) {
            std::cout << "ERR\tbad-hex\n";
            continue;
        }
        SafeUriOpen::Decision d;
        if (policy == "default") {
            d = SafeUriOpen::validate(uri);
        } else {
            QSet<QString> names;
            if (policy != "EMPTY") {
                std::string cur;
                for (size_t i = 0; i <= policy.size(); ++i) {
                    if (i == policy.size() || policy[i] == ',') {
                        names.insert(QString::fromStdString(cur));
                        cur.clear();
                    } else {
                        cur.push_back(policy[i]);
                    }
                }
            }
            d = SafeUriOpen::validate(uri, names);
        }
        std::cout << (d.allowed ? "1" : "0") << '\t' << d.reason.toUtf8().constData() << '\t'
                  << encodeHex(d.scheme) << '\t' << encodeHex(d.normalized) << '\n';
    }
    return 0;
}
"""


from tests.subtest_tables_support import assert_rows
from tests.launch_obs_assert_support import assert_rows3
def _qt_toolchain():
    """Return (compiler, compile_args, link_args, runtime_dirs) or None."""
    prefixes = []
    if os.environ.get(QT_PREFIX_ENV):
        prefixes.append(Path(os.environ[QT_PREFIX_ENV]))
    prefixes.append(MSYS_UCRT64)
    for prefix in prefixes:
        qt_include = prefix / "include" / "qt6"
        if (qt_include / "QtCore").is_dir() and (prefix / "lib" / "libQt6Core.dll.a").is_file():
            for name in ("g++.exe", "g++"):
                compiler = prefix / "bin" / name
                if compiler.is_file():
                    return (str(compiler),
                            ["-I" + qt_include.as_posix(),
                             "-I" + (qt_include / "QtCore").as_posix()],
                            ["-L" + (prefix / "lib").as_posix(), "-lQt6Core"],
                            [str(prefix / "bin")])
    if shutil.which("pkg-config"):
        probe = run_required(["pkg-config", "--exists", "Qt6Core"],
                             PKG_CONFIG_TIMEOUT_SECONDS,
                             label="pkg-config --exists Qt6Core")
        compiler = os.environ.get("CXX") or shutil.which("g++") or shutil.which("clang++")
        if probe.returncode == 0 and compiler:
            cflags = run_required(["pkg-config", "--cflags", "Qt6Core"],
                                  PKG_CONFIG_TIMEOUT_SECONDS,
                                  label="pkg-config --cflags Qt6Core").stdout.split()
            libs = run_required(["pkg-config", "--libs", "Qt6Core"],
                                PKG_CONFIG_TIMEOUT_SECONDS,
                                label="pkg-config --libs Qt6Core").stdout.split()
            return (compiler, cflags, libs, [])
    return None


_HARNESS = {}


def _harness():
    """Compile the harness once per process; skip when no Qt6 Core toolchain exists."""
    if "exe" not in _HARNESS:
        toolchain = _qt_toolchain()
        if toolchain is None:
            raise unittest.SkipTest(
                "NOT RUN: no Qt6 Core toolchain found (set %s or install Qt6 Core)"
                % QT_PREFIX_ENV)
        compiler, compile_args, link_args, runtime = toolchain
        env = dict(os.environ)
        if runtime:
            env["PATH"] = os.pathsep.join(runtime + [env.get("PATH", "")])
        work = Path(tempfile.mkdtemp(prefix="safe-uri-gate-matrix-"))
        atexit.register(shutil.rmtree, str(work), True)
        source = work / "gate_matrix_harness.cpp"
        source.write_text(HARNESS_CPP, encoding="utf-8")
        exe = work / ("gate_matrix_harness.exe" if os.name == "nt" else "gate_matrix_harness")
        command = ([compiler, "-std=c++17", "-O0", "-Wall", "-I" + CLASSIC.as_posix()]
                   + compile_args
                   + [source.as_posix(), GATE_CPP.as_posix(), "-o", exe.as_posix()]
                   + link_args)
        built = cached_build(
            command, cwd=str(work), env=env,
            label="Qt6 SafeUriOpen harness compile",
            run=lambda argv: run_required(
                argv, COMPILE_TIMEOUT_SECONDS,
                label="Qt6 SafeUriOpen harness compile",
                cwd=str(work), env=env))
        if built.returncode != 0 or not exe.is_file():
            raise AssertionError("SafeUriOpen harness failed to compile (rc=%s): %s"
                                 % (built.returncode, built.stderr[-1500:]))
        _HARNESS["exe"] = exe
        _HARNESS["env"] = env
    return _HARNESS["exe"], _HARNESS["env"]


def _unhex(text):
    return bytes.fromhex(text).decode("utf-16-be", "surrogatepass") if text else ""


def _decide(cases):
    """Run (policy, uri) cases through the real gate; one Decision per case."""
    exe, env = _harness()
    payload = "".join(
        "%s\t%s\n" % (policy, uri.encode("utf-16-be", "surrogatepass").hex())
        for policy, uri in cases).encode("utf-8")
    run = run_required([str(exe)], RUN_TIMEOUT_SECONDS,
                       label="SafeUriOpen harness run",
                       input=payload, env=env, text=False)
    lines = run.stdout.decode("ascii", "replace").splitlines()
    if run.returncode != 0 or len(lines) != len(cases) or any(l.startswith("ERR") for l in lines):
        raise AssertionError("harness protocol failure: rc=%s rows=%d expected=%d stderr=%r"
                             % (run.returncode, len(lines), len(cases), run.stderr[-400:]))
    decisions = []
    for line in lines:
        allowed, reason, scheme_hex, normalized_hex = line.split("\t")
        decisions.append(Decision(allowed == "1", reason,
                                  _unhex(scheme_hex), _unhex(normalized_hex)))
    return decisions


# ---------------------------------------------------------------------------
# Matrix data. ALLOWED rows: (category, id, policy, uri).
# REFUSED rows: (category, id, policy, uri, reason, scheme).
# scheme is the casefolded scheme when the gate parsed one, else "".
# Every expectation was checked against the Python reference (see module doc).
# ---------------------------------------------------------------------------
BIG_ASCII_4096 = "https://example.com/" + "a" * 4076               # exactly 4096 bytes
BIG_MULTIBYTE_4096 = "https://example.com/" + "\u00e9" * 2038      # 20 + 4076 = 4096 bytes

ALLOWED = [
    ("positive", "https-query-fragment", DEFAULT, "https://example.com/path?q=1#frag"),
    ("positive", "https-bare-host", DEFAULT, "https://example.com"),
    ("positive", "http-bare-host", DEFAULT, "http://example.com"),
    ("positive", "https-default-port", DEFAULT, "https://example.com:443/"),
    ("positive", "loopback-with-port", DEFAULT, "http://127.0.0.1:8080/status"),
    ("positive", "bracketed-ipv6-with-port", DEFAULT, "http://[::1]:8443/"),
    ("positive", "bracketed-ipv6-no-port", DEFAULT, "https://[::1]/"),
    ("positive", "bracketed-ipv4-mapped-port-max", DEFAULT,
     "http://[::ffff:127.0.0.1]:65535/"),
    # IPvFuture: RFC 3986 makes the "v" marker case-insensitive; the reference's
    # _check_bracketed_host() uses \A[vV][a-fA-F0-9]+\..+\z, so both cases are allowed.
    ("positive", "bracketed-ipvfuture-lowercase-v", DEFAULT, "https://[v1.foo]/"),
    ("positive", "bracketed-ipvfuture-uppercase-v", DEFAULT, "https://[V1.foo]/"),
    ("positive", "bracketed-ipvfuture-uppercase-v-with-port", DEFAULT,
     "https://[V1.foo]:8443/"),
    ("positive", "bracketed-ipv6-zone-escaped", DEFAULT, "https://[fe80::1%25eth0]/"),
    ("positive", "empty-port-allowed-by-reference", DEFAULT, "https://example.com:/"),
    ("positive", "port-zero", DEFAULT, "https://example.com:0/"),
    ("positive", "port-max", DEFAULT, "https://example.com:65535/"),
    ("positive", "port-leading-zero", DEFAULT, "https://example.com:08/"),
    ("positive", "port-path-query-fragment", DEFAULT, "https://example.com:8443/a?b=c#d"),
    ("positive", "idn-host-passes-unchanged", DEFAULT,
     "https://\u4f8b\u5b50.\u6d4b\u8bd5/"),
    ("positive", "encoded-at-sign-in-host-is-not-userinfo", DEFAULT,
     "https://example.com%40evil.com/"),
    ("positive", "mailto-plain", DEFAULT, "mailto:user@example.com"),
    ("positive", "mailto-escaped-query", DEFAULT,
     "mailto:user@example.com?subject=Hello%20World"),
    ("positive", "mailto-dotdot-in-query-not-path", DEFAULT, "mailto:a@b?../x"),
    ("positive", "uppercase-scheme-rest-unchanged", DEFAULT, "HTTP://Example.com/Path"),
    ("normalized-path", "uppercase-scheme-query-fragment", DEFAULT,
     "HTTPS://Example.COM/Path?Q=1#F"),
    ("normalized-path", "double-slash-kept", DEFAULT, "https://example.com//x"),
    ("normalized-path", "dot-segment-kept", DEFAULT, "https://example.com/./x"),
    ("normalized-path", "three-dots-not-parent", DEFAULT, "https://example.com/a/.../b"),
    ("normalized-path", "fullwidth-solidus-in-path-not-separator", DEFAULT,
     "https://example.com/a\uff0fb"),
    ("normalized-path", "fullwidth-dots-not-parent-in-path", DEFAULT,
     "https://example.com/\uff0e\uff0e/x"),
    ("encoded-path", "encoded-slash-kept", DEFAULT, "https://example.com/a%2Fb"),
    ("encoded-path", "encoded-single-dot", DEFAULT, "https://example.com/%2e/x"),
    ("encoded-path", "utf8-percent-escapes", DEFAULT, "https://example.com/%E9%9F%B3"),
    ("encoded-path", "encoded-percent-literal", DEFAULT, "https://example.com/%25"),
    ("encoded-path", "encoded-lf-is-escape-not-control", DEFAULT,
     "https://example.com/%0A"),
    ("encoded-path", "percent-hex-lowercase", DEFAULT, "https://example.com/%2f"),
    ("encoded-path", "dotdot-in-fragment-not-path", DEFAULT, "https://example.com/#../x"),
    ("encoded-path", "dotdot-in-query-not-path", DEFAULT, "https://example.com/?../x"),
    ("encoded-path", "overlong-utf8-escape-passes-unchanged", DEFAULT,
     "https://example.com/%C0%AE%C0%AE/x"),
    ("invalid-unicode", "astral-pair-is-valid", DEFAULT, "https://example.com/\U0001F600"),
    ("invalid-unicode", "max-code-point", DEFAULT, "https://example.com/\U0010FFFF"),
    ("whitespace-lookalike", "zero-width-space-not-space", DEFAULT,
     "https://example.com/\u200bx"),
    ("whitespace-lookalike", "bom-not-space", DEFAULT, "https://example.com/\ufeffx"),
    ("whitespace-lookalike", "mongolian-vowel-separator-not-space", DEFAULT,
     "https://example.com/\u180ex"),
    ("control", "c1-u0080-passes-unchanged", DEFAULT, "https://example.com/\u0080x"),
    ("control", "c1-u009f-passes-unchanged", DEFAULT, "https://example.com/\u009fx"),
    ("too-long", "exactly-4096-bytes-ascii", DEFAULT, BIG_ASCII_4096),
    ("too-long", "exactly-4096-bytes-multibyte", DEFAULT, BIG_MULTIBYTE_4096),
    ("local-file", "file-absolute", FILE_POLICY, "file:///safe/path/note.txt"),
    ("local-file", "file-uppercase-scheme", FILE_POLICY, "FILE:///safe/x"),
    ("local-file", "file-relative", FILE_POLICY, "file:relative/path"),
    ("local-file", "file-localhost", FILE_POLICY, "file://localhost/etc/hosts"),
    ("local-file", "file-drive-path", FILE_POLICY, "file:///C:/Users/Public/note.txt"),
    ("policy", "explicit-common-policy-equals-default", COMMON_POLICY,
     "https://example.com/a"),
    ("policy", "uppercase-policy-name-folded", "HTTPS", "https://example.com"),
    ("policy", "sixteen-entry-policy-accepted",
     ",".join(["https"] + ["s%d" % i for i in range(15)]), "https://example.com"),
    ("policy", "scheme-charset-plus-dot-dash", "x-app.v1+beta", "x-app.v1+beta:open"),
]

REFUSED = [
    # dangerous schemes: refused by default, and script schemes even when listed
    ("dangerous-scheme", "javascript-lower", DEFAULT, "javascript:alert(1)",
     "scheme_not_allowed", "javascript"),
    ("dangerous-scheme", "javascript-mixed-case", DEFAULT,
     "JaVaScRiPt:alert(document.cookie)", "scheme_not_allowed", "javascript"),
    ("dangerous-scheme", "javascript-upper-scheme", DEFAULT, "JAVASCRIPT:alert(1)",
     "scheme_not_allowed", "javascript"),
    ("dangerous-scheme", "javascript-explicitly-allowed", "javascript",
     "javascript:alert(1)", "scheme_not_allowed", "javascript"),
    ("dangerous-scheme", "data-html", DEFAULT, "data:text/html,<script>alert(1)</script>",
     "scheme_not_allowed", "data"),
    ("dangerous-scheme", "data-explicitly-allowed", "data", "data:text/plain,x",
     "scheme_not_allowed", "data"),
    ("dangerous-scheme", "vbscript", DEFAULT, "vbscript:msgbox(1)",
     "scheme_not_allowed", "vbscript"),
    ("dangerous-scheme", "vbscript-explicitly-allowed", "vbscript", "vbscript:x",
     "scheme_not_allowed", "vbscript"),
    ("dangerous-scheme", "blob-origin", DEFAULT, "blob:https://example.com/0000",
     "scheme_not_allowed", "blob"),
    ("dangerous-scheme", "view-source", DEFAULT, "view-source:https://example.com/",
     "scheme_not_allowed", "view-source"),
    ("dangerous-scheme", "chrome-internal", DEFAULT, "chrome://settings",
     "scheme_not_allowed", "chrome"),
    ("dangerous-scheme", "android-intent", DEFAULT, "intent://example.com#Intent;end",
     "scheme_not_allowed", "intent"),
    ("dangerous-scheme", "ms-msdt-handler", DEFAULT, "ms-msdt:x",
     "scheme_not_allowed", "ms-msdt"),
    ("dangerous-scheme", "about-blank", DEFAULT, "about:blank",
     "scheme_not_allowed", "about"),
    ("local-file", "file-refused-by-default", DEFAULT, "file:///etc/passwd",
     "scheme_not_allowed", "file"),
    # unsupported schemes
    ("unsupported-scheme", "ftp", DEFAULT, "ftp://example.com/", "scheme_not_allowed", "ftp"),
    ("unsupported-scheme", "gopher", DEFAULT, "gopher://example.com/", "scheme_not_allowed",
     "gopher"),
    ("unsupported-scheme", "smb-share", DEFAULT, "smb://server/share", "scheme_not_allowed",
     "smb"),
    ("unsupported-scheme", "ssh", DEFAULT, "ssh://host", "scheme_not_allowed", "ssh"),
    ("unsupported-scheme", "jar", DEFAULT, "jar:https://example.com/a.jar!/",
     "scheme_not_allowed", "jar"),
    ("unsupported-scheme", "tel", DEFAULT, "tel:+15555550100", "scheme_not_allowed", "tel"),
    ("unsupported-scheme", "sms", DEFAULT, "sms:15555550100", "scheme_not_allowed", "sms"),
    ("unsupported-scheme", "custom-app-scheme", DEFAULT, "x-custom-app:open",
     "scheme_not_allowed", "x-custom-app"),
    ("unsupported-scheme", "plus-scheme", DEFAULT, "git+ssh://example.com/r.git",
     "scheme_not_allowed", "git+ssh"),
    ("unsupported-scheme", "localhost-looks-like-scheme", DEFAULT, "localhost:8080",
     "scheme_not_allowed", "localhost"),
    ("unsupported-scheme", "drive-letter-looks-like-scheme", DEFAULT,
     "C:/Windows/System32", "scheme_not_allowed", "c"),
    ("unsupported-scheme", "https-not-in-narrow-policy", "mailto", "https://example.com",
     "scheme_not_allowed", "https"),
    # missing or unparseable scheme
    ("unsupported-scheme", "scheme-relative", DEFAULT, "//example.com/path",
     "missing_scheme", ""),
    ("unsupported-scheme", "relative-parent", DEFAULT, "../etc/passwd", "missing_scheme", ""),
    ("unsupported-scheme", "digit-leading-scheme", DEFAULT, "1http://example.com",
     "missing_scheme", ""),
    ("unsupported-scheme", "caret-in-scheme", DEFAULT, "ht^tp://example.com",
     "missing_scheme", ""),
    ("unsupported-scheme", "non-ascii-scheme", DEFAULT, "h\u00e9llo://example.com",
     "missing_scheme", ""),
    ("unsupported-scheme", "slash-before-colon", DEFAULT, "x-scheme-handler/http:open",
     "missing_scheme", ""),
    ("unsupported-scheme", "no-colon", DEFAULT, "mailto", "missing_scheme", ""),
    ("unsupported-scheme", "plus-leading-scheme", DEFAULT, "+x:y", "missing_scheme", ""),
    # malformed percent-escapes (refused before any URI parsing: scheme is empty)
    ("malformed-percent", "lone-percent-path", DEFAULT, "https://example.com/%",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "one-hex-digit", DEFAULT, "https://example.com/%2",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "non-hex-second", DEFAULT, "https://example.com/%2G",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "non-hex-first", DEFAULT, "https://example.com/%G2",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "double-percent", DEFAULT, "https://example.com/%%41",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "non-hex-letter", DEFAULT, "https://example.com/%zz",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "trailing-percent", DEFAULT, "https://example.com/%2%",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "percent-in-query", DEFAULT, "https://example.com/?q=%",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "percent-in-fragment", DEFAULT, "https://example.com/#%",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "percent-in-host", DEFAULT, "https://ex%zzmple.com/",
     "invalid_percent_encoding", ""),
    ("malformed-percent", "percent-before-non-ascii", DEFAULT,
     "https://example.com/%\u00e9", "invalid_percent_encoding", ""),
    ("malformed-percent", "short-escape-mid-path", DEFAULT, "https://example.com/a%2/b",
     "invalid_percent_encoding", ""),
    # whitespace (ASCII space and Unicode separators, including no-break space)
    ("whitespace", "space-only", DEFAULT, " ", "whitespace", ""),
    ("whitespace", "leading-space", DEFAULT, " https://example.com", "whitespace", ""),
    ("whitespace", "trailing-space", DEFAULT, "https://example.com ", "whitespace", ""),
    ("whitespace", "space-in-path", DEFAULT, "https://example.com/a b", "whitespace", ""),
    ("whitespace", "space-in-host", DEFAULT, "https://ex ample.com/", "whitespace", ""),
    ("whitespace", "space-in-scheme", DEFAULT, "ht tp://example.com", "whitespace", ""),
    ("whitespace", "no-break-space-in-host", DEFAULT, "https://ex\u00a0ample.com/",
     "whitespace", ""),
    ("whitespace", "no-break-space-in-path", DEFAULT, "https://example.com/a\u00a0b",
     "whitespace", ""),
    ("whitespace", "space-in-port", DEFAULT, "https://example.com:8 0/", "whitespace", ""),
    # control characters (checked before whitespace and every other rule)
    ("control", "crlf-header-injection", DEFAULT, "https://example.com\r\nX-Evil: 1",
     "control_character", ""),
    ("control", "nul-byte", DEFAULT, "https://example.com/\x00", "control_character", ""),
    ("control", "del-byte", DEFAULT, "https://example.com/\x7f", "control_character", ""),
    ("control", "control-in-host", DEFAULT, "https://ex\x01ample.com/",
     "control_character", ""),
    ("control", "control-before-scheme", DEFAULT, "\x01https://example.com",
     "control_character", ""),
    ("control", "bare-tab", DEFAULT, "\t", "control_character", ""),
    ("control", "bare-newline", DEFAULT, "\n", "control_character", ""),
    ("control", "trailing-newline", DEFAULT, "https://example.com\n", "control_character",
     ""),
    # invalid Unicode: a QString can carry lone surrogates; the reference cannot encode them
    ("invalid-unicode", "lone-high-surrogate", DEFAULT, "https://example.com/\ud800",
     "invalid_encoding", ""),
    ("invalid-unicode", "lone-low-surrogate", DEFAULT, "https://example.com/\udc00",
     "invalid_encoding", ""),
    ("invalid-unicode", "high-then-non-low", DEFAULT, "https://example.com/\ud800a",
     "invalid_encoding", ""),
    ("invalid-unicode", "low-then-high", DEFAULT, "https://example.com/\udc00\ud800",
     "invalid_encoding", ""),
    ("invalid-unicode", "two-high-surrogates", DEFAULT, "https://example.com/\ud800\ud800",
     "invalid_encoding", ""),
    ("invalid-unicode", "trailing-high-surrogate", DEFAULT, "https://example.com/\udbff",
     "invalid_encoding", ""),
    ("invalid-unicode", "lone-surrogate-in-host", DEFAULT, "https://exa\udc00mple.com/",
     "invalid_encoding", ""),
    ("invalid-unicode", "lone-surrogate-only", DEFAULT, "\ud800", "invalid_encoding", ""),
    ("invalid-unicode", "astral-then-lone-high", DEFAULT,
     "https://example.com/\U0001F600\ud800", "invalid_encoding", ""),
    # size and empty
    ("too-long", "ascii-4097-bytes", DEFAULT, "https://example.com/" + "a" * 4077,
     "too_long", ""),
    ("too-long", "multibyte-4098-bytes", DEFAULT,
     "https://example.com/" + "\u00e9" * 2039, "too_long", ""),
    ("too-long", "three-byte-4097-bytes", DEFAULT,
     "https://example.com/" + "\u20ac" * 1359, "too_long", ""),
    ("empty", "empty-string", DEFAULT, "", "empty", ""),
    # path traversal: literal, encoded, double-encoded, backslash-encoded
    ("traversal", "literal-dotdot", DEFAULT, "https://example.com/../x", "path_traversal",
     "https"),
    ("traversal", "dotdot-only", DEFAULT, "https://example.com/..", "path_traversal", "https"),
    ("traversal", "dotdot-after-depth", DEFAULT, "https://example.com/a/../../b",
     "path_traversal", "https"),
    ("traversal", "encoded-lower", DEFAULT, "https://example.com/%2e%2e/x",
     "path_traversal", "https"),
    ("traversal", "encoded-upper", DEFAULT, "https://example.com/%2E%2E/x",
     "path_traversal", "https"),
    ("traversal", "encoded-mixed-first", DEFAULT, "https://example.com/.%2e/x",
     "path_traversal", "https"),
    ("traversal", "encoded-mixed-second", DEFAULT, "https://example.com/%2e./x",
     "path_traversal", "https"),
    ("traversal", "encoded-trailing-segment", DEFAULT, "https://example.com/a/.%2E",
     "path_traversal", "https"),
    ("traversal", "double-encoded", DEFAULT, "https://example.com/%252e%252e/x",
     "path_traversal", "https"),
    ("traversal", "encoded-slash-separator", DEFAULT, "https://example.com/a/..%2f..%2fetc",
     "path_traversal", "https"),
    ("traversal", "upper-encoded-slash", DEFAULT, "https://example.com/a%2F..%2Fb",
     "path_traversal", "https"),
    ("traversal", "dotdot-before-query", DEFAULT, "https://example.com/a/..?x=1",
     "path_traversal", "https"),
    ("traversal", "uppercase-scheme-dotdot", DEFAULT, "HTTPS://example.com/A/../b",
     "path_traversal", "https"),
    ("traversal", "encoded-backslash-separator", DEFAULT, "https://example.com/%5c..%5c",
     "path_traversal", "https"),
    ("traversal", "encoded-backslash-mixed", DEFAULT, "https://example.com/..%5c..%5cx",
     "path_traversal", "https"),
    ("traversal", "double-encoded-backslash", DEFAULT, "https://example.com/..%255c",
     "path_traversal", "https"),
    ("traversal", "mailto-parent", DEFAULT, "mailto:../x", "path_traversal", "mailto"),
    ("local-file", "file-dotdot-with-file-policy", FILE_POLICY,
     "file:///home/user/../../etc/shadow", "path_traversal", "file"),
    ("local-file", "file-encoded-dotdot-with-file-policy", FILE_POLICY,
     "file:///etc/%2e%2e/passwd", "path_traversal", "file"),
    ("local-file", "file-double-encoded-with-file-policy", FILE_POLICY,
     "file:///etc/%252e%252e/passwd", "path_traversal", "file"),
    ("local-file", "file-authority-then-dotdot", FILE_POLICY, "file://server/share/../x",
     "path_traversal", "file"),
    ("local-file", "file-encoded-separators", FILE_POLICY,
     "file:///a/%2e%2e%2f%2e%2e%2fetc", "path_traversal", "file"),
    # raw backslash (refused before scheme parsing)
    ("traversal", "raw-backslash-traversal", DEFAULT, "https://example.com\\..\\x",
     "backslash", ""),
    ("local-file", "windows-path-with-file-policy", FILE_POLICY,
     "file:///C:\\Windows\\System32\\config", "backslash", ""),
    # credentials in the authority
    ("credentials", "userinfo-with-password", DEFAULT, "https://ops:x@example.com/",
     "credentials", "https"),
    ("credentials", "userinfo-no-password", DEFAULT, "https://user@example.com",
     "credentials", "https"),
    ("credentials", "empty-userinfo", DEFAULT, "https://@example.com", "credentials",
     "https"),
    ("credentials", "empty-user-and-password", DEFAULT, "https://:@example.com/",
     "credentials", "https"),
    ("credentials", "double-at", DEFAULT, "https://a@b@c/", "credentials", "https"),
    ("credentials", "encoded-at-userinfo", DEFAULT, "https://%40@host/", "credentials",
     "https"),
    ("credentials", "mailto-with-authority", DEFAULT, "mailto://u@h", "credentials",
     "mailto"),
    # authority structure
    ("authority", "empty-authority-with-path", DEFAULT, "https:///path",
     "invalid_authority", "https"),
    ("authority", "empty-https", DEFAULT, "https://", "invalid_authority", "https"),
    ("authority", "query-without-host", DEFAULT, "https://?q", "invalid_authority", "https"),
    ("authority", "fragment-without-host", DEFAULT, "https://#f", "invalid_authority",
     "https"),
    ("authority", "no-slashes", DEFAULT, "https:example.com", "invalid_authority", "https"),
    ("authority", "one-slash", DEFAULT, "https:/path", "invalid_authority", "https"),
    ("authority", "empty-host-with-port", DEFAULT, "https://:443/", "invalid_authority",
     "https"),
    # urlsplit-malformed: the reference returns scheme "" here; the C++ header documents
    # "casefolded scheme when it could be parsed", so the C++ value is pinned. Decision
    # and reason agree with the reference. Recorded as divergence M4 in the report.
    ("authority", "unclosed-ipv6-bracket", DEFAULT, "http://[::1/", "malformed", "http"),
    ("authority", "ipv6-trailing-garbage", DEFAULT, "https://[::1]x/", "malformed",
     "https"),
    ("authority", "ipv6-then-two-colons", DEFAULT, "https://[::1]:80:90/", "invalid_port",
     "https"),
    # ports
    ("port", "port-letters", DEFAULT, "https://example.com:notaport/", "invalid_port",
     "https"),
    ("port", "port-plus-sign", DEFAULT, "https://example.com:+80/", "invalid_port", "https"),
    ("port", "port-minus-sign", DEFAULT, "https://example.com:-1/", "invalid_port", "https"),
    ("port", "port-exponent", DEFAULT, "https://example.com:1e3/", "invalid_port", "https"),
    ("port", "port-just-above-max", DEFAULT, "https://example.com:65536/", "invalid_port",
     "https"),
    ("port", "port-far-above-max", DEFAULT, "https://example.com:70000/", "invalid_port",
     "https"),
    ("port", "port-overflow", DEFAULT, "https://example.com:99999999999999999999/",
     "invalid_port", "https"),
    ("port", "port-fullwidth-digits", DEFAULT, "https://example.com:\uff18\uff10/",
     "invalid_port", "https"),
    ("port", "file-port-letters", FILE_POLICY, "file://host:abc/x", "invalid_port", "file"),
    # invalid policy: refused (documented C++ difference; the reference raises)
    ("invalid-policy", "empty-set", "EMPTY", "https://example.com", "invalid_policy", ""),
    ("invalid-policy", "empty-name", "", "https://example.com", "invalid_policy", ""),
    ("invalid-policy", "name-with-space", "a b", "https://example.com", "invalid_policy", ""),
    ("invalid-policy", "name-leading-digit", "1x", "https://example.com", "invalid_policy",
     ""),
    ("invalid-policy", "name-underscore", "a_b", "https://example.com", "invalid_policy", ""),
    ("invalid-policy", "name-non-ascii", "\u00e9", "https://example.com", "invalid_policy",
     ""),
    ("invalid-policy", "seventeen-entries",
     ",".join(["s%d" % i for i in range(17)]), "https://example.com", "invalid_policy", ""),
    # Same families as D1-D4, found by the differential probe and closed by the same checks:
    # one [...] literal must start the authority, and NFKC must not create ':', '?' or '#'.
    ("authority", "bracket-pair-with-inner-open", DEFAULT, "https://[a[b]/", "malformed", "https"),
    ("authority", "bracket-pair-with-inner-open-file", FILE_POLICY, "file://[a[b]/x",
     "malformed", "file"),
    ("authority", "balanced-brackets-not-leading", DEFAULT, "https://ex[a]mple.com/",
     "malformed", "https"),
    ("authority", "nfkc-fullwidth-colon-in-host", DEFAULT, "https://ex\uff1ample.com/",
     "malformed", "https"),
    ("authority", "nfkc-fullwidth-question-in-host", DEFAULT, "https://ex\uff1fmple.com/",
     "malformed", "https"),
    ("authority", "nfkc-fullwidth-hash-in-host", DEFAULT, "https://ex\uff03mple.com/",
     "malformed", "https"),
    # IPvFuture malformed bodies: the uppercase "V" marker must not widen what is accepted.
    # The reference's regex needs one or more hex digits, a dot, then one or more chars.
    ("authority", "ipvfuture-uppercase-v-non-hex-version", DEFAULT, "https://[VG.host]/",
     "malformed", "https"),
    ("authority", "ipvfuture-uppercase-v-empty-rest", DEFAULT, "https://[V1.]/",
     "malformed", "https"),
    ("authority", "ipvfuture-lowercase-v-empty-rest", DEFAULT, "https://[v1.]/",
     "malformed", "https"),
    # A "[" inside a zone ID: urlsplit() hands "fe80::1%25a[b" to _check_bracketed_host(),
    # which refuses it, so the reference denies this one too.
    ("authority", "zone-id-with-bracket-pair", DEFAULT, "https://[fe80::1%25a[b]]/",
     "malformed", "https"),
]

# Known production divergences from the reference. D* rows are fixed and asserted as
# normal tests.
# Fields: id, severity, policy, uri, reference reason, production location.
# severity "security": the gate allows a URI the reference refuses (fail-open).
# severity "minor": both refuse; only the reason code differs from the reference.
DEFECT_ROWS = (
    ("D1a", "security", DEFAULT, "https://example.com:80:90/", "invalid_port",
     "SafeUriOpen.cpp:172-175"),
    ("D1b", "security", DEFAULT, "https://example.com:443:/", "invalid_port",
     "SafeUriOpen.cpp:172-175"),
    ("D1c", "security", DEFAULT, "https://a:1:2:3/", "invalid_port",
     "SafeUriOpen.cpp:172-175"),
    ("D1d", "security", FILE_POLICY, "file://a:1:2/x", "invalid_port",
     "SafeUriOpen.cpp:172-175"),
    ("D2", "security", DEFAULT, "https://::1/", "invalid_authority",
     "SafeUriOpen.cpp:172-175"),
    ("D3a", "security", DEFAULT, "https://ex[ample.com/", "malformed",
     "SafeUriOpen.cpp:171-177"),
    ("D3b", "security", DEFAULT, "https://exa]mple.com/", "malformed",
     "SafeUriOpen.cpp:171-177"),
    ("D4a", "security", DEFAULT, "https://ex\uff20mple.com/", "malformed",
     "SafeUriOpen.cpp:141-155"),
    ("D4b", "security", DEFAULT, "https://ex\uff0fmple.com/", "malformed",
     "SafeUriOpen.cpp:141-155"),
    ("D4c", "security", DEFAULT, "https://ex\u2100mple.com/", "malformed",
     "SafeUriOpen.cpp:141-155"),
    ("M1", "minor", DEFAULT, "https://[]/", "malformed",
     "SafeUriOpen.cpp:160-163,179-181"),
    ("M3", "minor", DEFAULT, "https://example.com/" + "a" * 4100 + "\ud800", "too_long",
     "SafeUriOpen.cpp:113-116"),
    ("D5a", "security", FILE_POLICY, "file://[]/x", "malformed",
     "SafeUriOpen.cpp validBracketedHost"),
    ("D5b", "security", DEFAULT, "mailto://[]/", "malformed",
     "SafeUriOpen.cpp validBracketedHost"),
    ("D5c", "security", DEFAULT, "https://[::1\uff3d]/x", "malformed",
     "SafeUriOpen.cpp validBracketedHost"),
    ("D5d", "security", DEFAULT, "https://[%41443]/a/b", "malformed",
     "SafeUriOpen.cpp validBracketedHost"),
    ("D5e", "security", DEFAULT, "mailto://[]#f", "malformed",
     "SafeUriOpen.cpp validBracketedHost"),
    ("D5f", "security", FILE_POLICY, "file://[]/\uff1f/", "malformed",
     "SafeUriOpen.cpp validBracketedHost"),
    ("D5g", "security", DEFAULT, "mailto://[1:-:]", "malformed",
     "SafeUriOpen.cpp validBracketedHost"),
)


def _defect_row(defect_id):
    for row in DEFECT_ROWS:
        if row[0] == defect_id:
            return row
    raise KeyError(defect_id)


# ---------------------------------------------------------------------------
# Source contract helpers
# ---------------------------------------------------------------------------
def _strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    kept = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("*"):
            continue
        kept.append(re.sub(r"(^|\s)//.*$", "", line))
    return "\n".join(kept)


def _function_body(path, signature):
    text = _strip_comments(path.read_text(encoding="utf-8"))
    start = text.index(signature)
    return text[start:text.index("\n}", start) + 2]


def _production_sources():
    for path in sorted(CLASSIC.rglob("*")):
        if not path.is_file() or path.suffix not in {
                ".cpp", ".h", ".hpp", ".cc", ".c", ".mm", ".qml", ".js"}:
            continue
        relative = path.relative_to(CLASSIC).as_posix()
        if relative.startswith("tests/") or path.name.endswith("Test.cpp"):
            continue
        yield path


URI_LAUNCH_PATTERNS = (
    re.compile(r"\bg_app_info_launch(?:_uris|_default_for_uri\w*)?\s*\("),
    re.compile(r"\bg_desktop_app_info_launch\w*\s*\("),
    re.compile(r"\bgtk_show_uri\w*\s*\("),
    re.compile(r"\bQDesktopServices\b|\bopenUrlExternally\b|\bopenUrl\s*\("),
    re.compile(r"\bQProcess\b|\bstartDetached\s*\("),
    re.compile(r"\bxdg-open\b|\bShellExecute\w*\s*\(|\bpopen\s*\(|\bsystem\s*\("
               r"|\bposix_spawn\w*\s*\(|\bg_spawn_\w+\s*\(|\bexec[lv]p?e?\s*\("),
)

# Reviewed inventory of launch call sites in prototype/classic production code (counts
# per file and token; line numbers are not pinned). Checked by the inventory test below.
REVIEWED_LAUNCH_SITES = {
    ("SystemAppLauncher.cpp", "g_app_info_launch("): 1,       # app launch, nullptr file list
    ("SystemAppLauncher.cpp", "g_app_info_launch_uris("): 1,  # URI launch, gated first
    # LauncherBackend.cpp (#871): the launcher's one gated spawn. "QProcess" is
    # one include plus one `QProcess::startDetached` call; the absolute program
    # and argv come from the parsed/resolved LaunchIntent, never a URI, shell,
    # command string, QML property or caller path. The tile passes a catalogue
    # row; the backend's launchEnabled gate refuses every request by default.
    ("LauncherBackend.cpp", "QProcess"): 2,
    ("LauncherBackend.cpp", "startDetached("): 1,
    # FileManagerBackend.cpp: the ordered file-manager probe. "QProcess" is one
    # include plus one detached spawn of an absolute program resolved from the
    # fixed nine-name allowlist; the argument list is empty except xdg-open's
    # own home directory. No shell, no caller string, no URI, no path from QML.
    ("FileManagerBackend.cpp", "QProcess"): 2,
    ("FileManagerBackend.cpp", "startDetached("): 1,
    # Allowlist entry only (the reason text is composed from the same table).
    ("FileManagerBackend.cpp", "xdg-open"): 1,
    # TerminalBackend.cpp: the ordered terminal probe, same shape as the
    # file-manager one. "QProcess" is one include plus one detached spawn of an
    # absolute terminal program resolved from the fixed twelve-name table; the
    # argv list is empty and no caller string, dock label, QML property or URI
    # can reach it. SystemAppLauncher.cpp keeps its two reviewed GIO sites and
    # stays free of QProcess; the launcher's own spawn is the reviewed
    # LauncherBackend.cpp site above.
    ("TerminalBackend.cpp", "QProcess"): 2,
    ("TerminalBackend.cpp", "startDetached("): 1,
    # main.cpp: the one allowlisted argv entry (SettingsTargetLaunch). It spawns
    # the fixed program `systemsettings` with at most one validated KCM module
    # through g_spawn_async over an explicit argv vector: no shell, no command
    # string, no caller path or URI, and the dock-label path still uses GIO in
    # SystemAppLauncher.cpp. A second program is a source edit to the allowlist.
    ("main.cpp", "g_spawn_async("): 1,
    # main.cpp: the host-status probe child (#1092). Six `QProcess` tokens, each
    # named in tests/test_c100_probe_consumption.py so that deleting one fails a
    # test and not just this number: the include; `QProcess probe;` (one stack
    # child with a fixed argv list, "probe"); `QProcess::SeparateChannels` (the
    # channel setup); `QProcess::nullDevice()` (child stderr discarded);
    # `QProcess::NotRunning` (the read loop's exit test); and
    # `QProcess::NormalExit` (the exit-status read). Never detached, no shell,
    # no caller string: the argument vector is a literal and the child's stdout
    # is read under one deadline and one byte cap, then parsed against the
    # document contract. This count is bookkeeping; the shape gate -- one object,
    # one `.start()`, no detach -- is tests/test_c100_probe_consumption.py.
    ("main.cpp", "QProcess"): 6,
}


class SafeUriOpenSourceContractTests(unittest.TestCase):
    """Always runs: no compiler needed."""

    def test_gate_sources_exist(self):
        for path in (GATE_CPP, GATE_H, LAUNCHER_CPP, LAUNCHER_H):
            self.assertTrue(path.is_file(), "missing " + path.relative_to(ROOT).as_posix())

    def test_gate_has_no_filesystem_process_or_network_io(self):
        forbidden = re.compile(
            r"#include\s*<Q(?:File|Dir|Process|Network|Tcp|Udp|LocalSocket)\w*>"
            r"|\bQ(?:File|Dir|FileInfo|StandardPaths|Process|TcpSocket|LocalSocket"
            r"|NetworkAccessManager)\b"
            r"|\b(?:fopen|open|stat|lstat|realpath|readlink|system|popen)\s*\(")
        for path in (GATE_CPP, GATE_H):
            code = _strip_comments(path.read_text(encoding="utf-8"))
            hits = forbidden.findall(code)
            self.assertEqual(hits, [], path.name + " performs I/O: " + repr(hits))

    def test_launch_uri_gate_precedes_gio_uri_launch(self):
        body = _function_body(LAUNCHER_CPP, "bool SystemAppLauncher::launchUri(")
        gate = body.index("SafeUriOpen::validate(uri)")
        refusal = body.index("if (!decision.allowed)")
        gio = body.index("g_app_info_launch_uris(")
        assert_rows3(self, (
            ("line 794", self.assertLess, lambda: gate, lambda: refusal, 'gate call must precede the refusal branch'),
            ("line 795", self.assertLess, lambda: refusal, lambda: gio, 'refusal branch must return before GIO is touched'),
        ))
        # GIO receives the gate's normalized string, never the raw caller text.
        assert_rows(self, (
            ("line 796", self.assertEqual, lambda: body.count('SafeUriOpen::validate('), lambda: 1),
            ("line 797", self.assertEqual, lambda: body.count('g_app_info_launch_uris('), lambda: 1),
            ("line 799", self.assertIn, lambda: 'decision.normalized.toUtf8()', lambda: body),
            ("line 800", self.assertNotIn, lambda: 'uri.toUtf8()', lambda: body),
        ))

    def test_app_launch_has_no_uri_payload_and_is_dock_label_allowlisted(self):
        body = _function_body(LAUNCHER_CPP, "LaunchOutcome SystemAppLauncher::launchOutcome(")
        self.assertLess(body.index("candidatesFor(dockName)"), body.index("g_app_info_launch("))
        pattern = re.compile(r"g_app_info_launch\(\s*G_APP_INFO\(info\),\s*nullptr,"
                             r"\s*nullptr,\s*&error\)")
        self.assertEqual(len(pattern.findall(body)), 1,
                         "non-URI app launch must pass nullptr for the file list")

    def test_uri_launch_call_site_inventory_matches_review(self):
        found = {}
        for path in _production_sources():
            code = _strip_comments(path.read_text(encoding="utf-8", errors="replace"))
            for pattern in URI_LAUNCH_PATTERNS:
                for match in pattern.finditer(code):
                    token = re.sub(r"\s+", "", match.group(0))
                    key = (path.name, token)
                    found[key] = found.get(key, 0) + 1
        self.assertEqual(found, REVIEWED_LAUNCH_SITES,
                         "unreviewed or missing launch call site in prototype/classic")

    def test_launch_uri_has_no_caller_outside_the_gated_entry(self):
        files = set()
        for path in _production_sources():
            if "launchUri" in _strip_comments(path.read_text(encoding="utf-8", errors="replace")):
                files.add(path.name)
        self.assertEqual(files, {"SystemAppLauncher.h", "SystemAppLauncher.cpp"})


class SafeUriOpenGateMatrixTests(unittest.TestCase):
    """Compiled harness over the real SafeUriOpen.cpp."""

    def test_positive_matrix_allows_with_stable_normalized_output(self):
        decisions = _decide([(policy, uri) for _, _, policy, uri in ALLOWED])
        for (category, case_id, policy, uri), got in zip(ALLOWED, decisions):
            with self.subTest(case=case_id, category=category, uri=uri[:60]):
                colon = uri.index(":")
                scheme = uri[:colon].lower()
                self.assertTrue(got.allowed, "refused with reason %r" % got.reason)
                self.assertEqual(got.reason, "")
                self.assertEqual(got.scheme, scheme)
                self.assertEqual(got.normalized, scheme + uri[colon:])

    def test_negative_matrix_refuses_with_stable_reason(self):
        decisions = _decide([(policy, uri) for _, _, policy, uri, _, _ in REFUSED])
        for (category, case_id, policy, uri, reason, scheme), got in zip(REFUSED, decisions):
            with self.subTest(case=case_id, category=category, uri=uri[:60]):
                self.assertFalse(got.allowed, "allowed: %r" % (uri[:60],))
                self.assertEqual(got.reason, reason)
                self.assertEqual(got.scheme, scheme)
                self.assertEqual(got.normalized, "", "refusal leaked normalized output")

    def test_every_control_and_whitespace_code_point_is_refused(self):
        controls = list(range(0x00, 0x20)) + [0x7F]
        spaces = [0x20, 0x85, 0xA0, 0x1680] + list(range(0x2000, 0x200B)) + [
            0x2028, 0x2029, 0x202F, 0x205F, 0x3000]
        cases = [(DEFAULT, "https://example.com/a" + chr(cp) + "b") for cp in controls]
        cases += [(DEFAULT, "https://example.com/a" + chr(cp) + "b") for cp in spaces]
        decisions = _decide(cases)
        for cp, got in zip(controls, decisions[:len(controls)]):
            with self.subTest(control=hex(cp)):
                self.assertFalse(got.allowed)
                self.assertEqual(got.reason, "control_character")
        for cp, got in zip(spaces, decisions[len(controls):]):
            with self.subTest(space=hex(cp)):
                self.assertFalse(got.allowed)
                self.assertEqual(got.reason, "whitespace")

    def test_every_lone_surrogate_position_is_refused(self):
        lone_high, lone_low = "\ud800", "\udc00"
        cases = [(DEFAULT, "https://example.com/" + lone_high),
                 (DEFAULT, "https://example.com/" + lone_low),
                 (DEFAULT, "https://example.com/" + lone_high + "a"),
                 (DEFAULT, "https://example.com/" + lone_low + lone_high),
                 (DEFAULT, "https://example.com/\U0001F600" + lone_high)]
        for index, got in enumerate(_decide(cases)):
            with self.subTest(index=index):
                self.assertFalse(got.allowed)
                self.assertEqual(got.reason, "invalid_encoding")

    def test_default_policy_equals_explicit_common_policy(self):
        uris = ["https://example.com/a", "http://example.com", "mailto:u@example.com",
                "javascript:x", "file:///etc/passwd", "ftp://example.com"]
        default = _decide([(DEFAULT, uri) for uri in uris])
        explicit = _decide([(COMMON_POLICY, uri) for uri in uris])
        self.assertEqual(default, explicit)

    def test_matrix_covers_every_required_category(self):
        required = {"dangerous-scheme", "unsupported-scheme", "malformed-percent", "whitespace",
                    "control", "invalid-unicode", "traversal", "encoded-path",
                    "normalized-path", "local-file", "too-long", "credentials", "authority",
                    "port", "invalid-policy", "positive", "policy"}
        covered = {row[0] for row in ALLOWED} | {row[0] for row in REFUSED}
        self.assertLessEqual(required, covered, "missing categories: %s"
                             % sorted(required - covered))


class SafeUriOpenKnownDivergenceTests(unittest.TestCase):
    """Every production divergence from the reference, replayed as a row table.

    Minimal repro for every row: SafeUriOpen::validate(QString(uri)).allowed ==
    true (M1 and M3 compare the reason code).  A row keeps the name the case
    reported under when it was its own method, so a failure names the case.
    setUp proves the harness works, so a harness failure is an ERROR, never a
    masked expected failure.
    """

    # One row per former method: the label it reported under, and the defect id
    # whose reference refusal and reason code this row replays.
    DIVERGENCE_ROWS = (
        ("test_D1a_second_colon_in_host_with_valid_port", "D1a"),
        ("test_D1b_empty_port_after_second_colon", "D1b"),
        ("test_D1c_several_colons_in_host", "D1c"),
        ("test_D1d_several_colons_in_file_authority", "D1d"),
        ("test_D2_unbracketed_ipv6_literal", "D2"),
        ("test_D3a_stray_open_bracket_in_host", "D3a"),
        ("test_D3b_stray_close_bracket_in_host", "D3b"),
        ("test_D4a_nfkc_fullwidth_commercial_at_in_host", "D4a"),
        ("test_D4b_nfkc_fullwidth_solidus_in_host", "D4b"),
        ("test_D4c_nfkc_letterlike_symbol_expands_to_slash_in_host", "D4c"),
        ("test_D5a_empty_brackets_file_authority", "D5a"),
        ("test_D5b_empty_brackets_mailto_path", "D5b"),
        ("test_D5c_fullwidth_right_bracket_inside_ipv6", "D5c"),
        ("test_D5d_percent_digits_in_brackets", "D5d"),
        ("test_D5e_empty_brackets_mailto_fragment", "D5e"),
        ("test_D5f_empty_brackets_file_fullwidth_path", "D5f"),
        ("test_D5g_empty_hextet_in_brackets", "D5g"),
        ("test_M1_empty_ipv6_brackets_reason_code", "M1"),
        ("test_M3_length_check_order_with_lone_surrogate", "M3"),
    )

    def setUp(self):
        (got,) = _decide([(DEFAULT, "https://example.com/")])
        self.assertTrue(got.allowed, "harness canary failed")

    def _assert_refused_as_reference(self, defect_id):
        _, _, policy, uri, ref_reason, location = _defect_row(defect_id)
        (got,) = _decide([(policy, uri)])
        self.assertFalse(got.allowed, "%s (%s): gate allowed %r; reference refuses with %s"
                         % (defect_id, location, uri, ref_reason))
        self.assertEqual(got.reason, ref_reason, "%s (%s): reason code differs"
                         % (defect_id, location))

    def test_each_divergence_is_refused_exactly_as_the_reference_refuses(self):
        for label, defect_id in self.DIVERGENCE_ROWS:
            with self.subTest(label):
                self._assert_refused_as_reference(defect_id)


class SafeUriOpenResidualOverRefusalTests(unittest.TestCase):
    """Known over-refusals: the gate denies a URI the reference allows (issue #826).

    Fail-closed, never fail-open, so these are pinned instead of relaxed. The module
    docstring records the same fact; when the refusal is fixed, invert this test.
    """

    def test_known_over_refusal_zone_id_bracket_stays_refused(self):
        uri = "https://[fe80::1%25a[b]/"
        (got,) = _decide([(DEFAULT, uri)])
        assert_rows(self, (
            ("line 960", self.assertFalse, lambda: got.allowed, lambda: 'gate changed: %r is now allowed (reference allows it too, so update the module doc and drop this pin)' % uri),
            ("line 962", self.assertEqual, lambda: got.reason, lambda: 'malformed'),
        ))


if __name__ == "__main__":
    unittest.main()
