// The smallest honest C++ caller for the opt-in Rust staticlib: it asks the
// table about one label and prints the decision and its refusal token. It is a
// probe, not the click path — the shipped launcher reads the same table through
// canopy_launch_candidates() from SystemAppLauncher.cpp, but no product code
// calls the decide or plan entries; see tests/export_callers.rs in
// rust/canopy-launch for the audited list and each entry's named unblock.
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
int checks = 0;

void check(const Case &c) {
    ++checks;
    canopy_launch_refusal out{};
    char id[128] = {0};
    const int rc = canopy_launch_decide_with_hidden(
        c.label, c.enabled, c.supported, c.installed, c.hidden, &out, id,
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

// The plan entry: one presence sheet in, one decision, id and sentence out.
// The sentence is part of the answer because the tile already needs one; a
// second composer on this side would be a second place for it to drift.
void checkPlan(const char *name, int enabled, int supported,
               const char *presence, int want_rc, int want_refusal,
               const char *want_token, const char *want_id,
               const char *want_sentence) {
    ++checks;
    canopy_launch_refusal out{};
    char id[128] = {0};
    char sentence[256] = {0};
    const int rc = canopy_launch_plan(name, enabled, supported, presence, &out,
                                      id, sizeof id, sentence, sizeof sentence);
    const char *reason = canopy_launch_last_error();
    const bool ok = rc == want_rc && out.refusal == want_refusal &&
                    std::strcmp(out.token, want_token) == 0 &&
                    std::strcmp(id, want_id) == 0 &&
                    std::strcmp(sentence, want_sentence) == 0 &&
                    reason == nullptr;
    std::printf("%s PLAN %-8s rc=%d refusal=%d token=%-13s id=%-24s "
                "sentence=%s\n",
                ok ? "PASS" : "FAIL", name ? name : "(null)", rc, out.refusal,
                out.token, id[0] ? id : "-", sentence[0] ? sentence : "-");
    if (!ok) {
        std::printf("     want rc=%d refusal=%d token=%s id=%s sentence=%s\n",
                    want_rc, want_refusal, want_token,
                    want_id[0] ? want_id : "-",
                    want_sentence[0] ? want_sentence : "-");
        if (reason != nullptr) {
            std::printf("     last_error=%s\n", reason);
        }
        ++failures;
    }
}

// The activation entry: one fact sheet in, one intent, one token, the window it
// named, the exact line, the refusal sentence and the companion log out. The
// whole point of the move is that the shell does not recompose any of those
// strings, so the probe compares every one of them.
void checkActivation(const char *tile, const char *facts, int want_rc,
                     int want_intent, int want_refused, unsigned want_window,
                     int want_verification, const char *want_token,
                     const char *want_line, const char *want_sentence,
                     const char *want_focus_log) {
    ++checks;
    canopy_activation_outcome out{};
    char line[256] = {0};
    char sentence[256] = {0};
    char focus_log[256] = {0};
    const int rc = canopy_launch_activation_plan(
        tile, facts, &out, line, sizeof line, sentence, sizeof sentence,
        focus_log, sizeof focus_log);
    const char *reason = canopy_launch_last_error();
    const bool ok = rc == want_rc && out.intent == want_intent &&
                    out.refused == want_refused &&
                    out.window_id == want_window &&
                    out.verification == want_verification &&
                    std::strcmp(out.token, want_token) == 0 &&
                    std::strcmp(line, want_line) == 0 &&
                    std::strcmp(sentence, want_sentence) == 0 &&
                    std::strcmp(focus_log, want_focus_log) == 0 &&
                    reason == nullptr;
    std::printf("%s ACT %-8s rc=%d intent=%d refused=%d window=%u token=%-24s "
                "line=%s\n",
                ok ? "PASS" : "FAIL", tile ? tile : "(null)", rc, out.intent,
                out.refused, out.window_id, out.token,
                line[0] ? line : "-");
    if (!ok) {
        std::printf("     want rc=%d intent=%d refused=%d window=%u "
                    "verification=%d token=%s line=%s sentence=%s focus=%s\n",
                    want_rc, want_intent, want_refused, want_window,
                    want_verification, want_token, want_line, want_sentence,
                    want_focus_log);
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

    // The plan entry, on the same machine. `+` states a shown entry, `-` a
    // present-but-hidden one; naming one id both ways is an argument failure,
    // not a "visibility wins" answer.
    checkPlan("Browser", 1, 1, "+firefox_firefox.desktop\n", 0,
              CANOPY_LAUNCH_AVAILABLE, "available", "firefox_firefox.desktop",
              "Browser could not be launched");
    checkPlan("Photos", 1, 1, "-pix.desktop\n", 0, CANOPY_LAUNCH_HIDDEN,
              "hidden", "", "Photos is present but hidden from this session");
    checkPlan("Browser", 1, 1,
              "+firefox.desktop\n-firefox.desktop\n", -1,
              CANOPY_LAUNCH_INVALID, "invalid", "", "");
    checkPlan("Browser", 1, 1, "firefox.desktop\n", -1,
              CANOPY_LAUNCH_INVALID, "invalid", "", "");
    checkPlan("Browser", 1, 1, "+nemo.desktop\n", -1,
              CANOPY_LAUNCH_INVALID, "invalid", "", "");
    checkPlan("Browser", 1, 1, nullptr, -1, CANOPY_LAUNCH_INVALID, "invalid",
              "", "");
    checkPlan("Music", 0, 1, "+org.kde.elisa.desktop\n", 0,
              CANOPY_LAUNCH_DISABLED, "disabled", "",
              "Music cannot be launched: system app launching is off in this "
              "session");
    checkPlan("Music", 1, 0, "+org.kde.elisa.desktop\n", 0,
              CANOPY_LAUNCH_UNSUPPORTED, "unsupported", "",
              "Music cannot be launched: this build has no desktop entry "
              "support");
    // The capability channel: an entry the desktop registry offers for the
    // tile's kind and that no table row names. The sheet states the role type
    // and the categories the entry itself declares, so the plan decides whether
    // it is this tile's program.
    checkPlan("Calendar", 1, 1,
              "@+text/calendar;Calendar;out;org.kde.korganizer.desktop\n", 0,
              CANOPY_LAUNCH_AVAILABLE, "available",
              "org.kde.korganizer.desktop", "Calendar could not be launched");
    // A mail client that registers text/calendar but declares Network and Email
    // is not a calendar, and a hidden one is not presence: both answer the
    // refusal the row-shaped answer gives when the row is empty.
    checkPlan("Calendar", 1, 1,
              "@+text/calendar;Network,Email;out;thunderbird.desktop\n", 0,
              CANOPY_LAUNCH_NOT_INSTALLED, "not-installed", "",
              "Calendar is not installed on this system");
    checkPlan("Calendar", 1, 1,
              "@-text/calendar;Calendar;out;org.kde.kalendar.desktop\n", 0,
              CANOPY_LAUNCH_NOT_INSTALLED, "not-installed", "",
              "Calendar is not installed on this system");
    // A capability clause is not a second way to state a row id, and a label
    // that declares no capability cannot be asked about a kind of program.
    checkPlan("Calendar", 1, 1,
              "@+text/calendar;Calendar;out;org.gnome.Calendar.desktop\n", -1,
              CANOPY_LAUNCH_INVALID, "invalid", "", "");
    checkPlan("Browser", 1, 1,
              "@+text/calendar;Calendar;out;org.kde.korganizer.desktop\n", -1,
              CANOPY_LAUNCH_INVALID, "invalid", "", "");

    // The activation entry, on the same machine. The states are the ones the
    // Python table documents; each row's line, sentence and companion log are
    // compared exactly, because none of them may be recomposed on this side.
    checkActivation("Photos", "presence=absent\n", 0, CANOPY_ACTIVATION_REJECT,
                    1, 0, CANOPY_ACTIVATION_UNVERIFIED, "refused:unavailable",
                    "CANOPY_DOCK_ACTIVATED \"Photos\" refused:unavailable",
                    "Photos is not installed on this system", "");
    checkActivation("Photos", "presence=hidden\n", 0, CANOPY_ACTIVATION_REJECT,
                    1, 0, CANOPY_ACTIVATION_UNVERIFIED, "refused:hidden",
                    "CANOPY_DOCK_ACTIVATED \"Photos\" refused:hidden",
                    "Photos is present but hidden from this session", "");
    checkActivation("Browser", "presence=visible\nlaunch=accepted\n"
                    "launch_observation=started\n", 0,
                    CANOPY_ACTIVATION_LAUNCH, 0, 0,
                    CANOPY_ACTIVATION_UNVERIFIED, "launched",
                    "CANOPY_DOCK_ACTIVATED \"Browser\" launched", "", "");
    // An accepted request nobody watched is neither a start nor a failure.
    checkActivation("Browser", "presence=visible\nlaunch=accepted\n"
                    "launch_observation=unobserved\n", 0,
                    CANOPY_ACTIVATION_LAUNCH, 0, 0,
                    CANOPY_ACTIVATION_UNVERIFIED, "requested",
                    "CANOPY_DOCK_ACTIVATED \"Browser\" requested", "", "");
    // A watched spawn that died inside the wait is the one unverified card.
    checkActivation("Mail", "presence=visible\nlaunch=accepted\n"
                    "launch_observation=ended\n", 0,
                    CANOPY_ACTIVATION_LAUNCH, 1, 0,
                    CANOPY_ACTIVATION_UNVERIFIED, "refused:launch_unverified",
                    "CANOPY_DOCK_ACTIVATED \"Mail\" refused:launch_unverified",
                    "Mail \xE2\x80\x94 the launch could not be verified", "");
    checkActivation("Browser",
                    "presence=visible\nrunning=yes\nauthorised=yes\n"
                    "window=7:Browser\nraise=accepted\nread_back=matched\n",
                    0, CANOPY_ACTIVATION_FOCUS, 0, 7, CANOPY_ACTIVATION_READ_BACK,
                    "focused",
                    "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 "
                    "observed=7 active=active", "",
                    "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7");
    // No read-back: the accepted raise keeps the request basis and the line
    // names the absence of an observation.
    checkActivation("Browser",
                    "presence=visible\nrunning=yes\nauthorised=yes\n"
                    "window=7:Browser\nraise=accepted\nread_back=unobserved\n",
                    0, CANOPY_ACTIVATION_FOCUS, 0, 7, CANOPY_ACTIVATION_REQUEST,
                    "focused",
                    "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 "
                    "observed=0 active=not_observed", "",
                    "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7");
    // A disagreeing read-back is reported, not acted on: still `focused`, no
    // card, and the read-back on the same line.
    checkActivation("Browser",
                    "presence=visible\nrunning=yes\nauthorised=yes\n"
                    "window=7:Browser\nraise=accepted\nread_back=mismatched\n",
                    0, CANOPY_ACTIVATION_FOCUS, 0, 7, CANOPY_ACTIVATION_READ_BACK,
                    "focused",
                    "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 "
                    "observed=0 active=other_active", "",
                    "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7");
    checkActivation("Terminal",
                    "presence=visible\nrunning=yes\nauthorised=yes\n"
                    "backend=wayland\nraise=accepted\nwindow=9:Terminal\n",
                    0, CANOPY_ACTIVATION_FOCUS, 1, 0,
                    CANOPY_ACTIVATION_UNVERIFIED, "refused:unsupported",
                    "CANOPY_DOCK_ACTIVATED \"Terminal\" refused:unsupported",
                    "Terminal is running; focus is unavailable",
                    "CANOPY_DOCK_FOCUS_RAISE_FAILED \"Terminal\" "
                    "unsupported-backend");
    checkActivation("Files", "preview=opened\n", 0, CANOPY_ACTIVATION_PREVIEW,
                    0, 0, CANOPY_ACTIVATION_UNVERIFIED, "preview",
                    "CANOPY_DOCK_ACTIVATED \"Files\" preview opened", "", "");
    checkActivation("Settings", "", 0, CANOPY_ACTIVATION_PANEL, 0, 0,
                    CANOPY_ACTIVATION_UNVERIFIED, "panel",
                    "CANOPY_DOCK_ACTIVATED \"Settings\" panel", "", "");
    // A rejected sheet is not an outcome: an unknown key, a required fact the
    // caller never stated, and a buffer that cannot hold the answer.
    checkActivation("Browser", "installed=yes\n", -1, CANOPY_ACTIVATION_INVALID,
                    -1, 0, CANOPY_ACTIVATION_UNVERIFIED, "invalid", "", "",
                    "");
    checkActivation("Browser", "presence=visible\n", -1,
                    CANOPY_ACTIVATION_INVALID, -1, 0,
                    CANOPY_ACTIVATION_UNVERIFIED, "invalid", "", "", "");
    checkActivation("Browser", nullptr, -1, CANOPY_ACTIVATION_INVALID, -1, 0,
                    CANOPY_ACTIVATION_UNVERIFIED, "invalid", "", "", "");

    if (failures != 0) {
        std::printf("SELF_TEST_FAIL: %d case(s)\n", failures);
        return 1;
    }
    std::printf("SELF_TEST_PASS: %d checks\n", checks);
    return 0;
}
