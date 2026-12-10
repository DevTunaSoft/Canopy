#include "SystemAppLauncherRefusalMirror.h"

// The old rule, in the old order.
//
// Copied from SystemAppLauncher::refusalFor() as it stood before the decision
// moved to rust/canopy-launch: table row first, then the tile's capability, then
// absence or exclusion. It reads facts, never GIO, so the probe can drive it
// without a desktop session.
namespace canopy {
namespace launch {
namespace {

// One row per dock label that may resolve by capability. A copy of the launcher's
// own table, kept here because the mirror answers without the launcher; the Rust
// crate holds the same table and rust/canopy-launch/tests/parity.rs parses all
// three, so a row added to one alone is red.
struct CapabilityIntent {
    const char *label;
    const char *mime;
    const char *category;
};

const CapabilityIntent kCapabilityIntents[] = {
    {"Calendar", "text/calendar", "Calendar"},
};

const CapabilityIntent *intentFor(const std::string &dockName)
{
    for (const CapabilityIntent &intent : kCapabilityIntents) {
        if (dockName == intent.label)
            return &intent;
    }
    return nullptr;
}

// Categories is the ';'-separated value of the desktop key, written here as a
// ','-separated list. Padding both ends makes the test an exact token match, so
// "Calendar" does not match a category that merely contains the word. A missing
// or empty list is never a match.
bool declaresCategory(const std::string &categories, const char *category)
{
    if (categories.empty() || categories == "-" || category == nullptr || !*category)
        return false;
    const std::string padded = "," + categories + ",";
    return padded.find(std::string(",") + category + ",") != std::string::npos;
}

Answer verdict(Verdict code, const std::string &id = std::string())
{
    Answer answer;
    answer.produced = true;
    answer.code = static_cast<int>(code);
    switch (code) {
    case Verdict::None:
        answer.token = "available";
        answer.id = id;
        break;
    case Verdict::NotInstalled:
        answer.token = "not-installed";
        break;
    case Verdict::Disabled:
        answer.token = "disabled";
        break;
    case Verdict::Unsupported:
        answer.token = "unsupported";
        break;
    case Verdict::HiddenEntry:
        answer.token = "hidden";
        break;
    case Verdict::Invalid:
        answer.produced = false;
        answer.token = "invalid";
        break;
    }
    return answer;
}

}  // namespace

Answer mirrorAnswer(const std::string &label, const Facts &facts)
{
    // A build with no desktop-entry support must not claim the program is
    // missing: it says what it is.
    if (!facts.supported)
        return verdict(Verdict::Unsupported);
    // A label the table does not name has no entry that could ever match, and no
    // capability either: a capability row is keyed by a table label.
    if (!facts.rowNamed)
        return verdict(Verdict::NotInstalled);
    // Opt-in before the database: a disabled launcher's reason is "disabled"
    // whatever happens to be installed.
    if (!facts.enabled)
        return verdict(Verdict::Disabled);

    // A resolved entry is presence whether or not this session shows it; only a
    // shown one is a destination. The row is consulted first and in table order,
    // so a named vendor entry stays the destination wherever it exists.
    bool entryPresent = false;
    for (const RowFact &row : facts.row) {
        entryPresent = true;
        if (row.shown)
            return verdict(Verdict::None, row.id);
    }

    // Then the tile's capability: an entry the registry offers for its kind, in
    // the caller's order, that this session shows and that declares the
    // category. `capabilityCandidates()` dropped everything else before the old
    // fold saw it, which is why a hidden capability entry does not make
    // `hidden` true (see the header).
    const CapabilityIntent *intent = intentFor(label);
    if (intent != nullptr) {
        for (const CapabilityFact &entry : facts.capability) {
            if (entry.shown && declaresCategory(entry.categories, intent->category))
                return verdict(Verdict::None, entry.id);
        }
    }

    return verdict(entryPresent ? Verdict::HiddenEntry : Verdict::NotInstalled);
}

}  // namespace launch
}  // namespace canopy
