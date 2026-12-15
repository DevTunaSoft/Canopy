#include "DockActivation.h"

#include "DockActivationMirror.h"

#ifdef CANOPY_RUST_LAUNCH
#include "canopy_launch.h"
#endif

#include <cstring>

// The one deciding entry, and the sheet it reads.
//
// With CANOPY_RUST_LAUNCH the answer is rust/canopy-launch's, byte for byte:
// the intent code, the refused flag, the window, the verification basis, the
// token, the rendered CANOPY_DOCK_ACTIVATED line, the refusal sentence and the
// companion CANOPY_DOCK_FOCUS_* line. This file composes none of those; it
// builds the sheet and copies the answer out. Without the option it folds the
// same facts through DockActivationMirror.cpp, which is the only place a
// second copy of the rule exists and is never compiled into a Rust build.
namespace canopy {
namespace dock {
namespace {

// The widest rendered answer today is a sentence: a 64-byte label plus a
// 70-byte tail. 256 is measured against the Rust entry's own probes and is
// pinned by tests/DockActivationProbe.cpp; the Rust side answers -1 rather
// than truncate, so a row that outgrew this would fail before shipping.
constexpr std::size_t kAnswerBytes = 256;

const char *presenceWord(Facts::Presence value)
{
    switch (value) {
    case Facts::Presence::Absent:
        return "absent";
    case Facts::Presence::Hidden:
        return "hidden";
    case Facts::Presence::Visible:
        return "visible";
    }
    return "absent";
}

const char *backendWord(Facts::Backend value)
{
    switch (value) {
    case Facts::Backend::Xcb:
        return "xcb";
    case Facts::Backend::Wayland:
        return "wayland";
    case Facts::Backend::Headless:
        return "headless";
    }
    return "xcb";
}

const char *raiseWord(Facts::Raise value)
{
    switch (value) {
    case Facts::Raise::Unattempted:
        return "unattempted";
    case Facts::Raise::Accepted:
        return "accepted";
    case Facts::Raise::Refused:
        return "refused";
    }
    return "unattempted";
}

const char *readBackWord(Facts::ReadBack value)
{
    switch (value) {
    case Facts::ReadBack::Unobserved:
        return "unobserved";
    case Facts::ReadBack::Matched:
        return "matched";
    case Facts::ReadBack::Mismatched:
        return "mismatched";
    }
    return "unobserved";
}

const char *launchWord(Facts::Launch value)
{
    switch (value) {
    case Facts::Launch::Unattempted:
        return "unattempted";
    case Facts::Launch::Accepted:
        return "accepted";
    case Facts::Launch::Refused:
        return "refused";
    }
    return "unattempted";
}

const char *launchObservationWord(Facts::LaunchObservation value)
{
    switch (value) {
    case Facts::LaunchObservation::Unobserved:
        return "unobserved";
    case Facts::LaunchObservation::Started:
        return "started";
    case Facts::LaunchObservation::Ended:
        return "ended";
    case Facts::LaunchObservation::Unobservable:
        return "unobservable";
    }
    return "unobserved";
}

const char *previewWord(Facts::Preview value)
{
    switch (value) {
    case Facts::Preview::Unobserved:
        return "unobserved";
    case Facts::Preview::Opened:
        return "opened";
    case Facts::Preview::Closed:
        return "closed";
    }
    return "unobserved";
}

const char *boolWord(bool value)
{
    return value ? "yes" : "no";
}

}  // namespace

void Sheet::put(const char *key, const char *value)
{
    m_text += key;
    m_text += '=';
    m_text += value;
    m_text += '\n';
}

Sheet &Sheet::presence(Facts::Presence value)
{
    m_facts.presence = value;
    put("presence", presenceWord(value));
    return *this;
}

Sheet &Sheet::running(bool value)
{
    m_facts.running = value;
    put("running", boolWord(value));
    return *this;
}

Sheet &Sheet::backend(Facts::Backend value)
{
    m_facts.backend = value;
    put("backend", backendWord(value));
    return *this;
}

Sheet &Sheet::authorised(bool value)
{
    m_facts.authorised = value;
    put("authorised", boolWord(value));
    return *this;
}

Sheet &Sheet::launcher(bool enabled)
{
    m_facts.launcherEnabled = enabled;
    put("launcher", enabled ? "on" : "off");
    return *this;
}

Sheet &Sheet::surface(bool ready)
{
    m_facts.surfaceAvailable = ready;
    put("surface", ready ? "ready" : "unavailable");
    return *this;
}

Sheet &Sheet::raise(Facts::Raise value)
{
    m_facts.raise = value;
    put("raise", raiseWord(value));
    return *this;
}

Sheet &Sheet::readBack(Facts::ReadBack value)
{
    m_facts.readBack = value;
    put("read_back", readBackWord(value));
    return *this;
}

Sheet &Sheet::launch(Facts::Launch value)
{
    m_facts.launch = value;
    put("launch", launchWord(value));
    return *this;
}

Sheet &Sheet::launchObservation(Facts::LaunchObservation value)
{
    m_facts.launchObservation = value;
    put("launch_observation", launchObservationWord(value));
    return *this;
}

Sheet &Sheet::preview(Facts::Preview value)
{
    m_facts.preview = value;
    put("preview", previewWord(value));
    return *this;
}

Sheet &Sheet::window(std::uint32_t id, const std::string &owner,
                     const std::string &pidApp, const std::string &classApp)
{
    m_facts.windows.push_back(Facts::Window{id, owner, pidApp, classApp});
    m_text += "window=";
    m_text += std::to_string(id);
    // An empty field is spelled `-`: a window row has no optional arguments,
    // and the Rust parser reads `-` as "the observer published nothing here".
    const std::string fields[3] = {owner, pidApp, classApp};
    for (const std::string &field : fields) {
        m_text += ':';
        m_text += field.empty() ? std::string("-") : field;
    }
    m_text += '\n';
    return *this;
}

#ifdef CANOPY_RUST_LAUNCH

Decision decide(const std::string &tile, const Sheet &sheet)
{
    const std::string &text = sheet.text();
    canopy_activation_outcome out{};
    char line[kAnswerBytes] = {0};
    char sentence[kAnswerBytes] = {0};
    char focusLog[kAnswerBytes] = {0};
    const int rc = canopy_launch_activation_plan(
        tile.c_str(), text.c_str(), &out, line, sizeof line, sentence,
        sizeof sentence, focusLog, sizeof focusLog);
    // -1 is "no decision was produced" - a rejected sheet, or a panic caught at
    // the boundary - and never a decision: the Rust side clears every output,
    // so the empty Decision below is the same fail-closed answer.
    if (rc != 0)
        return Decision{};
    Decision decision;
    decision.produced = true;
    decision.intent = static_cast<Intent>(out.intent);
    decision.refused = out.refused == 1;
    decision.windowId = out.window_id;
    decision.verification = static_cast<Verification>(out.verification);
    decision.token = out.token;
    decision.line = line;
    decision.sentence = sentence;
    decision.focusLog = focusLog;
    // The preview direction is the token's detail field; the line already
    // carries it, and a caller that wants the word alone reads this.
    if (decision.intent == Intent::Preview && decision.token == "preview") {
        if (sheet.facts().preview == Facts::Preview::Opened)
            decision.detail = "opened";
        else if (sheet.facts().preview == Facts::Preview::Closed)
            decision.detail = "closed";
    }
    return decision;
}

std::uint64_t decisions()
{
    return canopy_launch_activation_reads();
}

const char *lastError()
{
    return canopy_launch_last_error();
}

#else

Decision decide(const std::string &tile, const Sheet &sheet)
{
    return mirrorDecide(tile, sheet.facts());
}

std::uint64_t decisions()
{
    return 0;
}

const char *lastError()
{
    return nullptr;
}

#endif

}  // namespace dock
}  // namespace canopy
