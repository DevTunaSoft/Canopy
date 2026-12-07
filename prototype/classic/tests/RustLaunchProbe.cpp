// The smallest honest C++ caller for the opt-in Rust staticlib: it asks the
// table about one label and prints the decision and its refusal token. It is a
// probe, not the click path — SystemAppLauncher.cpp is untouched and does not
// call this.
//
// Build/run: cmake -DCANOPY_RUST_LAUNCH=ON, then `canopy-rust-launch-probe`.
// Exit 0 when every case matches the table; exit 1 otherwise.

#include <cstdio>
#include <cstring>
#include <string>

#include "canopy_launch.h"

namespace {

struct Case {
    const char *label;
    int enabled;
    int supported;
    const char *installed;
    const char *hidden;
    int want_rc;
    int want_refusal;
    const char *want_token;
    const char *want_id;
};

int failures = 0;

void check(const Case &c) {
    canopy_launch_refusal out{};
    char id[128] = {0};
    const int rc = canopy_launch_decide(c.label, c.enabled, c.supported,
                                        c.installed, c.hidden, &out, id,
                                        sizeof id);
    // The boundary's separate failure channel: a decision - including a
    // refusal, and including bad input - never leaves a reason behind, so a
    // non-null answer here would mean a panic was swallowed into a result that
    // otherwise looks normal.
    const char *reason = canopy_launch_last_error();
    const bool ok = rc == c.want_rc && out.refusal == c.want_refusal &&
                    std::strcmp(out.token, c.want_token) == 0 &&
                    std::strcmp(id, c.want_id) == 0 && reason == nullptr;
    std::printf("%s %-9s rc=%d refusal=%d token=%-13s id=%s\n",
                ok ? "PASS" : "FAIL", c.label ? c.label : "(null)", rc,
                out.refusal, out.token, id[0] ? id : "-");
    if (!ok) {
        std::printf("     want rc=%d refusal=%d token=%s id=%s\n", c.want_rc,
                    c.want_refusal, c.want_token, c.want_id[0] ? c.want_id : "-");
        if (reason != nullptr) {
            std::printf("     last_error=%s\n", reason);
        }
        ++failures;
    }
}

} // namespace

int main() {
    // The Plasma 6 click round's machine: snap Firefox and Thunderbird, Elisa.
    const char *machine =
        "firefox_firefox.desktop\nthunderbird_thunderbird.desktop\norg.kde.elisa.desktop";

    const Case cases[] = {
        // Table order decides which id a launch would use.
        {"Browser", 1, 1, machine, "", 0, CANOPY_LAUNCH_AVAILABLE, "available", "firefox_firefox.desktop"},
        {"Music", 1, 1, machine, "", 0, CANOPY_LAUNCH_AVAILABLE, "available", "org.kde.elisa.desktop"},
        // Named by the table, absent from the machine.
        {"Photos", 1, 1, machine, "", 0, CANOPY_LAUNCH_NOT_INSTALLED, "not-installed", ""},
        // Present but hidden: the file exists and this session does not show
        // it. Code 4 is a decision, and the sentence may not say "missing".
        {"Photos", 1, 1, "", "pix.desktop", 0, CANOPY_LAUNCH_HIDDEN, "hidden", ""},
        // Not opted in outranks installed: the answer must not depend on the machine.
        {"Browser", 0, 1, machine, "", 0, CANOPY_LAUNCH_DISABLED, "disabled", ""},
        // Not a dock label at all.
        {"Trash", 1, 1, machine, "", 0, CANOPY_LAUNCH_NOT_INSTALLED, "not-installed", ""},
        // A build without desktop entries must say so, not "not installed".
        {"Browser", 1, 0, machine, "", 0, CANOPY_LAUNCH_UNSUPPORTED, "unsupported", ""},
        // Bad input is refused, not guessed.
        {nullptr, 1, 1, machine, "", -1, CANOPY_LAUNCH_INVALID, "invalid", ""},
    };
    for (const Case &c : cases)
        check(c);

    if (failures != 0) {
        std::printf("SELF_TEST_FAIL: %d case(s)\n", failures);
        return 1;
    }
    std::printf("SELF_TEST_PASS: %zu cases\n", sizeof cases / sizeof cases[0]);
    return 0;
}
