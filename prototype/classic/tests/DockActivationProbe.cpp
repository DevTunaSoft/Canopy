// The dock path's one-owner proof.
//
// `canopy::dock::decide()` is what the shipped dock calls for every click. This
// probe drives that entry and the OFF build's C++ mirror over one matrix of
// fact sheets - the same 19,512 worlds rust/canopy-launch's differential test
// runs against the Python oracle - and fails unless every field of every
// answer is identical: intent, refused flag, address, verification basis,
// token, rendered CANOPY_DOCK_ACTIVATED line, refusal sentence and companion
// CANOPY_DOCK_FOCUS_* line.
//
// It also reads Rust's own read counter around the calls, so "the product path
// asked Rust" is measured rather than inferred from two answers that happen to
// agree: the counter lives in the archive, and no C++ composition can move it.
//
// Built only when CANOPY_RUST_LAUNCH is ON (CMake target
// canopy-dock-activation-probe); with the option OFF there is no boundary to
// cross and nothing to compare it to.
#include "DockActivation.h"
#include "DockActivationMirror.h"

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

namespace {

using canopy::dock::Decision;
using canopy::dock::Facts;
using canopy::dock::Intent;
using canopy::dock::Sheet;

int failures = 0;
int worlds = 0;

// -- the product path's source contract -----------------------------------
//
// The probe is the only test that runs without Qt and without the guest, so the
// two properties that make the swap an ownership swap rather than a second copy
// are checked here, against the bytes the Qt build compiles:
//
//   * the two functions main.cpp decides a FOCUS-family click and a running
//     tile's refusal in contain no token, no sentence and no companion line --
//     they state facts and ask the fold;
//   * the OFF build's mirror is not in the shipped target's sources.
//
// A body that started composing its own `refused:no_grant` again would fail
// here on the first character, which is the point.

std::string readText(const char *path)
{
    std::FILE *file = std::fopen(path, "rb");
    if (file == nullptr) {
        std::printf("FAIL cannot read %s: the source contract is unverified\n",
                    path);
        ++failures;
        return std::string();
    }
    std::string text;
    char buffer[4096];
    std::size_t read = 0;
    while ((read = std::fread(buffer, 1, sizeof buffer, file)) > 0)
        text.append(buffer, read);
    std::fclose(file);
    // The tree is checked out with CRLF on Windows; the body scan looks for the
    // bare newline, so the endings are normalised here and not in each search.
    std::string normalised;
    normalised.reserve(text.size());
    for (char c : text) {
        if (c != '\r')
            normalised += c;
    }
    return normalised;
}

// The body of one function, from its signature to the first closing brace in
// the first column. `signature` must be unique in the file.
std::string bodyOf(const std::string &text, const char *signature)
{
    const std::size_t start = text.find(signature);
    if (start == std::string::npos) {
        std::printf("FAIL %s is gone: the decision has no product entry\n",
                    signature);
        ++failures;
        return std::string();
    }
    const std::size_t end = text.find("\n}\n", start);
    return text.substr(start, end == std::string::npos ? std::string::npos
                                                       : end - start);
}

void productPath()
{
#ifdef CANOPY_CLASSIC_MAIN_CPP
    const std::string main = readText(CANOPY_CLASSIC_MAIN_CPP);
    if (main.empty())
        return;
    // The tokens, the rendered line and the companion line are the fold's; a
    // body that spells any of them is the second owner this PR exists to end.
    const char *banned[] = {"\"refused:", "QStringLiteral(\"focused\")",
                            "CANOPY_DOCK_FOCUS_RAISE_",
                            "CANOPY_DOCK_ACTIVATED"};
    const char *functions[] = {
        "static bool reportDockFocus(WindowActivationState &state,",
        "static void reportRunningDockRefusal(WindowActivationState &state,",
    };
    for (const char *function : functions) {
        const std::string body = bodyOf(main, function);
        if (body.empty())
            continue;
        if (body.find("dock::decide(") == std::string::npos) {
            std::printf("FAIL %s does not ask the fold\n", function);
            ++failures;
        }
        for (const char *token : banned) {
            if (body.find(token) != std::string::npos) {
                std::printf("FAIL %s still spells %s\n", function, token);
                ++failures;
            }
        }
    }
#endif
#ifdef CANOPY_CLASSIC_CMAKE
    const std::string cmake = readText(CANOPY_CLASSIC_CMAKE);
    // The shipped target's own source list must not name the mirror, and the
    // only block that adds it to that target is the OFF branch.
    const std::size_t shipped = cmake.find("qt_add_executable(canopy-classic-spike ");
    const std::size_t shippedEnd = cmake.find('\n', shipped);
    const std::size_t off = cmake.find("if(NOT CANOPY_RUST_LAUNCH)");
    const bool shippedNamesMirror = shipped != std::string::npos
            && cmake.substr(shipped, shippedEnd - shipped).find(
                   "DockActivationMirror") != std::string::npos;
    const bool offBranchHasMirror = off != std::string::npos
            && cmake.substr(off, 320).find("DockActivationMirror.cpp")
                   != std::string::npos;
    if (shippedNamesMirror || !offBranchHasMirror) {
        std::printf("FAIL the C++ mirror is not confined to the OFF build\n");
        ++failures;
    }
#endif
}

// Every field a caller can read, in one comparable line. Two decisions with the
// same rendering are the same decision.
std::string render(const Decision &decision)
{
    char buffer[1024];
    std::snprintf(buffer, sizeof buffer, "produced=%d intent=%d refused=%d window=%u "
                  "verification=%d token=%s detail=%s line=%s sentence=%s focus=%s",
                  decision.produced ? 1 : 0, static_cast<int>(decision.intent),
                  decision.refused ? 1 : 0, decision.windowId,
                  static_cast<int>(decision.verification),
                  decision.token.c_str(), decision.detail.c_str(),
                  decision.line.c_str(), decision.sentence.c_str(),
                  decision.focusLog.c_str());
    return buffer;
}

void compare(const std::string &tile, const Sheet &sheet)
{
    const std::uint64_t before = canopy::dock::decisions();
    const Decision rust = canopy::dock::decide(tile, sheet);
    const std::uint64_t after = canopy::dock::decisions();
    const Decision mirror = canopy::dock::mirrorDecide(tile, sheet.facts());
    ++worlds;
    if (after != before + 1) {
        std::printf("FAIL %-8s the deciding entry was not entered exactly once "
                    "(%llu -> %llu)\n", tile.c_str(),
                    static_cast<unsigned long long>(before),
                    static_cast<unsigned long long>(after));
        ++failures;
    }
    const std::string left = render(rust);
    const std::string right = render(mirror);
    if (left == right)
        return;
    ++failures;
    std::printf("FAIL %-8s the Rust answer and the C++ mirror disagree\n"
                "     rust:   %s\n     mirror: %s\n     sheet:  %s",
                tile.c_str(), left.c_str(), right.c_str(),
                sheet.text().c_str());
    const char *reason = canopy::dock::lastError();
    if (reason != nullptr)
        std::printf("     last_error=%s\n", reason);
}

// The eleven rows the Python table documents, driven through the product entry.
// Each is (tile, facts, expected token, expected sentence, expected companion
// line). A wrong answer here is a wrong answer in the shipped dock.
struct Row {
    const char *tile;
    Facts::Presence presence;
    bool running;
    bool authorised;
    bool launcher;
    Facts::Backend backend;
    Facts::Raise raise;
    Facts::Launch launch;
    // The window world: an owned id, an unattributed row that carries evidence,
    // or none (0).
    std::uint32_t window;
    const char *owner;
    const char *token;
    const char *sentence;
    const char *focusLog;
    // The exact CANOPY_DOCK_ACTIVATED line, including the observation fields a
    // focused click writes beside its token. Compared byte for byte: a line is
    // the product's visible claim, not a string a caller may recompose.
    const char *line;
    // An accepted launch is only a hand-off until something was observed.
    Facts::LaunchObservation observation = Facts::LaunchObservation::Unobserved;
};

void documentedRows()
{
    const Row rows[] = {
        // not installed
        {"Photos", Facts::Presence::Absent, false, false, true,
         Facts::Backend::Xcb, Facts::Raise::Unattempted,
         Facts::Launch::Unattempted, 0, "",
         "refused:unavailable", "Photos is not installed on this system", "",
         "CANOPY_DOCK_ACTIVATED \"Photos\" refused:unavailable"},
        // present but hidden
        {"Photos", Facts::Presence::Hidden, false, false, true,
         Facts::Backend::Xcb, Facts::Raise::Unattempted,
         Facts::Launch::Unattempted, 0, "",
         "refused:hidden", "Photos is present but hidden from this session", "",
         "CANOPY_DOCK_ACTIVATED \"Photos\" refused:hidden"},
        // stopped, the start was accepted
        {"Mail", Facts::Presence::Visible, false, false, true,
         Facts::Backend::Xcb, Facts::Raise::Unattempted,
         Facts::Launch::Accepted, 0, "", "launched", "", "",
         "CANOPY_DOCK_ACTIVATED \"Mail\" launched",
         Facts::LaunchObservation::Started},
        // stopped, the start was accepted but nobody watched it: a request,
        // not a start and not a failure.
        {"Browser", Facts::Presence::Visible, false, false, true,
         Facts::Backend::Xcb, Facts::Raise::Unattempted,
         Facts::Launch::Accepted, 0, "", "requested", "", "",
         "CANOPY_DOCK_ACTIVATED \"Browser\" requested"},
        // stopped, a watched spawn was alive and then gone.
        {"Mail", Facts::Presence::Visible, false, false, true,
         Facts::Backend::Xcb, Facts::Raise::Unattempted,
         Facts::Launch::Accepted, 0, "", "refused:launch_unverified",
         "Mail \xE2\x80\x94 the launch could not be verified", "",
         "CANOPY_DOCK_ACTIVATED \"Mail\" refused:launch_unverified",
         Facts::LaunchObservation::Ended},
        // stopped, the start was refused
        {"Mail", Facts::Presence::Visible, false, false, true,
         Facts::Backend::Xcb, Facts::Raise::Unattempted,
         Facts::Launch::Refused, 0, "",
         "refused:unavailable", "Mail could not be launched", "",
         "CANOPY_DOCK_ACTIVATED \"Mail\" refused:unavailable"},
        // running, attributed live window, raise accepted
        {"Browser", Facts::Presence::Visible, true, true, true,
         Facts::Backend::Xcb, Facts::Raise::Accepted,
         Facts::Launch::Unattempted, 7, "Browser", "focused", "",
         "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7",
         "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 observed=0 active=not_observed"},
        // running, no addressable window
        {"Browser", Facts::Presence::Visible, true, true, true,
         Facts::Backend::Xcb, Facts::Raise::Accepted,
         Facts::Launch::Unattempted, 0, "",
         "refused:no_window", "Browser is running; focus is unavailable",
         "CANOPY_DOCK_FOCUS_RAISE_FAILED \"Browser\" no-live-window",
         "CANOPY_DOCK_ACTIVATED \"Browser\" refused:no_window"},
        // running, only an unattributed window that still carries evidence
        {"Browser", Facts::Presence::Visible, true, true, true,
         Facts::Backend::Xcb, Facts::Raise::Accepted,
         Facts::Launch::Unattempted, 12, "",
         "refused:no_window", "Browser is running; focus is unavailable",
         "CANOPY_DOCK_FOCUS_RAISE_FAILED \"Browser\" no-live-window",
         "CANOPY_DOCK_ACTIVATED \"Browser\" refused:no_window"},
        // wayland
        {"Terminal", Facts::Presence::Visible, true, true, true,
         Facts::Backend::Wayland, Facts::Raise::Accepted,
         Facts::Launch::Unattempted, 7, "Terminal",
         "refused:unsupported", "Terminal is running; focus is unavailable",
         "CANOPY_DOCK_FOCUS_RAISE_FAILED \"Terminal\" unsupported-backend",
         "CANOPY_DOCK_ACTIVATED \"Terminal\" refused:unsupported"},
        // xcb but no grant
        {"Terminal", Facts::Presence::Visible, true, false, true,
         Facts::Backend::Xcb, Facts::Raise::Unattempted,
         Facts::Launch::Unattempted, 7, "Terminal",
         "refused:no_grant", "Terminal is running; focus is unavailable", "",
         "CANOPY_DOCK_ACTIVATED \"Terminal\" refused:no_grant"},
        // launcher disabled while running
        {"Browser", Facts::Presence::Visible, true, true, false,
         Facts::Backend::Xcb, Facts::Raise::Accepted,
         Facts::Launch::Unattempted, 7, "Browser",
         "refused:intent_ignore",
         "Browser activation ignored: launcher disabled", "",
         "CANOPY_DOCK_ACTIVATED \"Browser\" refused:intent_ignore"},
        // launcher disabled while stopped
        {"Music", Facts::Presence::Visible, false, false, false,
         Facts::Backend::Xcb, Facts::Raise::Unattempted,
         Facts::Launch::Unattempted, 0, "",
         "refused:intent_reject",
         "Music cannot be launched: system app launching is off in this session",
         "", "CANOPY_DOCK_ACTIVATED \"Music\" refused:intent_reject"},
    };
    int index = 0;
    for (const Row &row : rows) {
        ++index;
        Sheet sheet;
        sheet.presence(row.presence)
             .running(row.running)
             .authorised(row.authorised)
             .launcher(row.launcher)
             .backend(row.backend)
             .raise(row.raise)
             .launch(row.launch)
             .launchObservation(row.observation);
        if (row.window != 0) {
            // The unattributed row states its two evidence channels and no
            // owner, which is the observation the observer published.
            if (row.owner[0] != '\0')
                sheet.window(row.window, row.owner);
            else
                sheet.window(row.window, "", "Browser", "Mail");
        }
        const Decision decision = canopy::dock::decide(row.tile, sheet);
        const bool ok = decision.produced && decision.token == row.token
                && decision.sentence == row.sentence
                && decision.focusLog == row.focusLog
                && decision.line == row.line;
        if (!ok) {
            ++failures;
            std::printf("FAIL row %d %-8s token=%s sentence=%s focus=%s line=%s\n",
                        index, row.tile, decision.token.c_str(),
                        decision.sentence.c_str(), decision.focusLog.c_str(),
                        decision.line.c_str());
        }
    }
}

// A rejected sheet produces no decision, and the product entry says so instead
// of handing back half an outcome.
void rejectedSheets()
{
    Sheet sheet;
    sheet.presence(Facts::Presence::Visible);   // LAUNCH with no launch stated
    const Decision decision = canopy::dock::decide("Mail", sheet);
    if (decision.produced || !decision.line.empty() || !decision.token.empty()
        || decision.intent != Intent::Invalid) {
        ++failures;
        std::printf("FAIL a sheet without launch= produced %s\n",
                    render(decision).c_str());
    }
    Sheet focusSheet;
    focusSheet.presence(Facts::Presence::Visible).running(true).authorised(true);
    focusSheet.window(7, "Browser");           // FOCUS with no raise stated
    const Decision focusDecision = canopy::dock::decide("Browser", focusSheet);
    if (focusDecision.produced || focusDecision.intent != Intent::Invalid) {
        ++failures;
        std::printf("FAIL a sheet without raise= produced %s\n",
                    render(focusDecision).c_str());
    }
}

// The worlds activation_parity.rs compares to the Python oracle, in the same
// order and the same number, so one number names the whole comparison.
void corpus()
{
    const char *tiles[2] = {"Browser", "Mail"};
    const Facts::Presence presences[3] = {Facts::Presence::Absent,
                                          Facts::Presence::Hidden,
                                          Facts::Presence::Visible};
    const bool bools[2] = {true, false};
    const Facts::Backend backends[3] = {Facts::Backend::Xcb,
                                        Facts::Backend::Wayland,
                                        Facts::Backend::Headless};
    const Facts::Raise raises[3] = {Facts::Raise::Unattempted,
                                    Facts::Raise::Accepted,
                                    Facts::Raise::Refused};
    const Facts::ReadBack readBacks[3] = {Facts::ReadBack::Unobserved,
                                          Facts::ReadBack::Matched,
                                          Facts::ReadBack::Mismatched};
    const Facts::Launch launches[3] = {Facts::Launch::Unattempted,
                                       Facts::Launch::Accepted,
                                       Facts::Launch::Refused};

    for (const char *tile : tiles) {
        for (Facts::Presence presence : presences) {
            for (bool running : bools) {
                for (Facts::Backend backend : backends) {
                    for (bool authorised : bools) {
                        for (bool launcher : bools) {
                            for (Facts::Raise raise : raises) {
                                for (Facts::ReadBack readBack : readBacks) {
                                    for (Facts::Launch launch : launches) {
                                        for (int world = 0; world < 5; ++world) {
                                            Sheet sheet;
                                            sheet.presence(presence)
                                                 .running(running)
                                                 .backend(backend)
                                                 .authorised(authorised)
                                                 .launcher(launcher)
                                                 .raise(raise)
                                                 .readBack(readBack)
                                                 .launch(launch);
                                            switch (world) {
                                            case 0:
                                                break;  // no window
                                            case 1:
                                                sheet.window(7, tile);
                                                break;
                                            case 2:
                                                sheet.window(9, "Terminal");
                                                break;
                                            case 3:
                                                sheet.window(7, tile);
                                                sheet.window(9, "Terminal");
                                                break;
                                            case 4:
                                                // Unattributed, but it still
                                                // carries its evidence.
                                                sheet.window(12, "", "Browser",
                                                             "Mail");
                                                break;
                                            }
                                            compare(tile, sheet);
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    const char *surfaces[3] = {"Files", "Settings", "Trash"};
    const bool surfaceStates[2] = {true, false};
    const Facts::Preview previews[3] = {Facts::Preview::Unobserved,
                                        Facts::Preview::Opened,
                                        Facts::Preview::Closed};
    for (const char *tile : surfaces) {
        for (bool ready : surfaceStates) {
            for (Facts::Preview preview : previews) {
                for (bool running : bools) {
                    for (bool launcher : bools) {
                        Sheet sheet;
                        sheet.surface(ready)
                             .preview(preview)
                             .running(running)
                             .launcher(launcher);
                        compare(tile, sheet);
                    }
                }
            }
        }
    }
}

}  // namespace

int main()
{
    productPath();
    documentedRows();
    rejectedSheets();
    corpus();
    // 2 application tiles x 3 x 2 x 3 x 2 x 2 x 3 x 3 x 3 x 5 window worlds,
    // plus 3 surface tiles x 2 x 3 x 2 x 2. The exact number is asserted so a
    // loop that silently stops enumerating is red, not a smaller corpus.
    if (worlds != 19512) {
        ++failures;
        std::printf("FAIL the corpus is %d worlds, not the documented 19512\n",
                    worlds);
    }
    if (failures != 0) {
        std::printf("FAIL dock activation: %d disagreement(s) over %d worlds\n",
                    failures, worlds);
        return 1;
    }
    std::printf("PASS dock activation: %d worlds, Rust and the C++ mirror agree, "
                "%llu reads through canopy_launch_activation_plan\n",
                worlds, static_cast<unsigned long long>(canopy::dock::decisions()));
    return 0;
}
