#pragma once

#include <cstdint>
#include <string>
#include <vector>

// One dock click's decision, in the vocabulary the dock contract names.
//
// The decision -- which intent a click resolves to, which token the
// CANOPY_DOCK_ACTIVATED line carries, which sentence a refusal card shows and
// which companion CANOPY_DOCK_FOCUS_* line explains it -- has exactly ONE
// owner per build:
//
//   CANOPY_RUST_LAUNCH (the default)  rust/canopy-launch's activation fold,
//                                    through canopy_launch_activation_plan();
//   -DCANOPY_RUST_LAUNCH=OFF          DockActivationMirror.cpp, the C++ copy
//                                    that build has always shipped.
//
// The mirror is never compiled into a build that has the Rust entry: it exists
// for the OFF arrangement and for the probe, which drives both over one matrix
// of sheets and fails unless every field is byte-identical. That is what makes
// "the option only changes who decides, not what is decided" a measurement.
//
// Nothing here observes anything. A caller states the facts it saw and
// performs the one action the answer names; this file opens no display, no
// socket, no file and no process, and it holds no state between calls.
namespace canopy {
namespace dock {

// The intent codes. The numbers are canopy_launch.h's CANOPY_ACTIVATION_* and
// the Python table's names, so a value can cross any of the three without a
// lookup table.
enum class Intent {
    Invalid = -1,
    Focus = 0,
    Launch = 1,
    Reject = 2,
    Ignore = 3,
    Preview = 4,
    Panel = 5,
};

// How strong a `focused` claim is. Same numbers as CANOPY_ACTIVATION_*.
enum class Verification { Unverified = 0, Request = 1, ReadBack = 2 };

// The facts one click may state, with the fail-closed defaults the Rust sheet
// parser applies to a key it was not given.
//
// A fact the caller has not observed is spelled (Raise::Unattempted,
// ReadBack::Unobserved, Launch::Unattempted, Preview::Unobserved), never
// omitted: there is no null tri-state here for "I could not look".
struct Facts {
    enum class Presence { Absent, Hidden, Visible };
    enum class Backend { Xcb, Wayland, Headless };
    enum class Raise { Unattempted, Accepted, Refused };
    enum class ReadBack { Unobserved, Matched, Mismatched };
    enum class Launch { Unattempted, Accepted, Refused };
    // What the shell saw after an accepted start request. An acceptance is
    // only a hand-off: without an observed process the click claims `requested`,
    // never `launched`. Mirrors the Rust crate's LaunchObservation closed set.
    enum class LaunchObservation { Unobserved, Started, Ended, Unobservable };
    enum class Preview { Unobserved, Opened, Closed };

    // One window the observer saw, with the attribution it published. `owner`
    // empty means the row is unattributed: it still carries its evidence, so
    // the click can refuse instead of launching a second instance.
    struct Window {
        std::uint32_t id = 0;
        std::string owner;
        std::string pidApp;
        std::string classApp;
    };

    Presence presence = Presence::Absent;
    bool running = false;
    Backend backend = Backend::Xcb;
    bool authorised = false;
    bool launcherEnabled = true;
    bool surfaceAvailable = true;
    Raise raise = Raise::Unattempted;
    ReadBack readBack = ReadBack::Unobserved;
    Launch launch = Launch::Unattempted;
    LaunchObservation launchObservation = LaunchObservation::Unobserved;
    Preview preview = Preview::Unobserved;
    std::vector<Window> windows;
};

// What one click earned. An unproduced decision (a sheet a branch reached
// without the fact that branch requires) leaves `produced` false and every
// string empty, so a caller that ignores the answer shows nothing rather than
// half an outcome.
struct Decision {
    bool produced = false;
    Intent intent = Intent::Invalid;
    bool refused = false;
    std::uint32_t windowId = 0;
    Verification verification = Verification::Unverified;
    std::string token;     // "focused" | "launched" | "preview" | "panel" |
                           // "refused:<reason>"
    std::string detail;    // "opened" | "closed" for a preview click, else ""
    std::string line;      // the exact CANOPY_DOCK_ACTIVATED line
    std::string sentence;  // the refusal card's sentence, "" on success
    std::string focusLog;  // the companion CANOPY_DOCK_FOCUS_* line, or ""
};

// One fact sheet, as the C entry reads it. The builder makes a sheet the entry
// rejects unrepresentable from C++: every key has one setter, so no key can be
// stated twice, and every value is a member of the closed vocabulary.
//
// `facts` is what the OFF build's mirror folds, `text` is what the Rust entry
// parses. They are written by the same setters, so the two builds answer the
// same question and not merely similar ones.
class Sheet {
public:
    Sheet &presence(Facts::Presence value);
    Sheet &running(bool value);
    Sheet &backend(Facts::Backend value);
    Sheet &authorised(bool value);
    Sheet &launcher(bool enabled);
    Sheet &surface(bool ready);
    Sheet &raise(Facts::Raise value);
    Sheet &readBack(Facts::ReadBack value);
    Sheet &launch(Facts::Launch value);
    Sheet &launchObservation(Facts::LaunchObservation value);
    Sheet &preview(Facts::Preview value);
    Sheet &window(std::uint32_t id, const std::string &owner,
                  const std::string &pidApp = std::string(),
                  const std::string &classApp = std::string());

    const std::string &text() const { return m_text; }
    const Facts &facts() const { return m_facts; }

private:
    void put(const char *key, const char *value);
    std::string m_text;
    Facts m_facts;
};

// Decide one click.
//
// CANOPY_RUST_LAUNCH: asks rust/canopy-launch through its C face and returns
// its answer unchanged. OFF: the same fold, from DockActivationMirror.cpp.
Decision decide(const std::string &tile, const Sheet &sheet);

// How many times this thread has entered the deciding entry. Rust's counter on
// the ON build (so a C++ answer cannot move it), 0 on the OFF build, where
// there is no boundary to cross. The probe reads it around every call.
std::uint64_t decisions();

// Why the last call produced no decision, or nullptr when it produced one.
//
// On the ON build this is the Rust boundary's own message, which means the
// failure was inside the crate rather than in the sheet; on the OFF build there
// is no boundary and the mirror answers nullptr. The bytes belong to this
// thread and stay valid only until its next call - copy them if you keep them.
const char *lastError();

}  // namespace dock
}  // namespace canopy
