#pragma once

#include <cstddef>
#include <string>
#include <vector>

// The launch-refusal decision: one sheet in, one answer out.
//
// `SystemAppLauncher::refusalFor()` used to fold this rule itself, in C++, from
// two GIO queries. The rule now lives in rust/canopy-launch's plan entry
// (`canopy_launch_plan()`), and this file is the boundary: the caller gathers
// the facts it can observe - which row ids resolve, which the session hides,
// which registry entries declare the tile's category - writes them into a
// `Sheet`, and reads back the code, the token, the id a launch would start and
// the sentence the refusal earns. It composes none of those.
//
// Plain C++ on purpose: no Qt, no GIO, no filesystem. The sheet is a value, so
// the probe can drive this entry and the mirrored fold over one matrix of facts
// without a desktop session.
namespace canopy {
namespace launch {

// Why a tile cannot be started. The values are the C face's CANOPY_LAUNCH_*
// codes, so an answer can be compared across the boundary without a translation
// table in the middle, and `SystemAppLauncher::Refusal` maps onto them
// explicitly rather than by cast (its own order is different by design).
enum class Verdict {
    None = 0,
    NotInstalled = 1,
    Disabled = 2,
    Unsupported = 3,
    HiddenEntry = 4,
    // No answer was produced: a sheet the plan refused. Never a decision.
    Invalid = -1,
};

// One id in the label's closed row, as the resolver reported it.
struct RowFact {
    std::string id;
    // The entry resolved and this session may show it. A row id that did not
    // resolve has no fact at all: absence is the absence of a line.
    bool shown = false;
};

// One entry the desktop registry offers for the kind of program the tile names.
struct CapabilityFact {
    std::string id;
    // The role MIME type the entry was found under. The sheet states it so the
    // plan can refuse a clause about a type this tile never asks for.
    std::string mime;
    // What the entry itself declares, comma separated, or "-" for none. The
    // plan compares it per token against the category the tile requires.
    std::string categories;
    bool shown = false;
};

// Everything the answer is computed from. `rowNamed` is "this label is in the
// table at all", which is different from "the table row is empty".
struct Facts {
    bool rowNamed = false;
    bool enabled = true;
    bool supported = true;
    std::vector<RowFact> row;
    std::vector<CapabilityFact> capability;
};

// One answer. `produced` is false only when the plan refused the sheet, which
// no caller in this tree can cause: the gatherer is derived from the same table
// the plan reads, and `tests/LaunchRefusalProbe.cpp` proves that over every
// world it can hand over.
struct Answer {
    bool produced = false;
    int code = static_cast<int>(Verdict::Invalid);
    std::string token = "invalid";
    std::string id;
    std::string sentence;
};

// The sheet being built, in the C face's own grammar: it holds the text the
// plan parses and the facts the mirrored fold reads, so one gather serves both
// and the comparison cannot drift from the input.
//
//   row line         "+<id>" | "-<id>"
//   capability line  "@<+|-><mime>;<categories>;<out|row>;<id>"
class Sheet {
public:
    // Whether the label names a table row at all.
    Sheet &rowNamed(bool named);
    // Whether this process opted in to launching.
    Sheet &launcher(bool enabled);
    // Whether the build can see desktop entries at all.
    Sheet &entrySupported(bool supported);
    // One row id the resolver found: shown, or present and hidden.
    Sheet &row(const std::string &id, bool shown);
    // One registry entry for the tile's kind. `row` is `out` unless the id is
    // also in the table row, which the plan refuses: a row id is stated once.
    Sheet &capability(const std::string &id, const std::string &mime,
                      const std::string &categories, bool shown,
                      bool inRow = false);

    const std::string &text() const { return m_text; }
    const Facts &facts() const { return m_facts; }

private:
    std::string m_text;
    Facts m_facts;
};

// Decide one label from its sheet.
//
// With CANOPY_RUST_LAUNCH this calls `canopy_launch_plan()` and copies the
// answer out; without it, it folds the same facts through
// SystemAppLauncherRefusalMirror.cpp, which is the only second copy of the rule
// and is never compiled into a Rust build.
Answer refuse(const std::string &label, const Sheet &sheet);

// Why the last call on this thread produced no answer, or nullptr. Rust's text
// when the plan refused the sheet; null when it produced one.
const char *lastError();

}  // namespace launch
}  // namespace canopy
