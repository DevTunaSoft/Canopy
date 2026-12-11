#include "DockLaunchRefusal.h"

#include "SystemAppLauncherRefusalMirror.h"

#ifdef CANOPY_RUST_LAUNCH
#include "canopy_launch.h"
#endif

// The one deciding entry, and the sheet it reads.
//
// With CANOPY_RUST_LAUNCH the answer is rust/canopy-launch's, byte for byte:
// the refusal code, the stable token, the id a launch would start and the
// sentence the refusal earns. This file composes none of them; it writes the
// sheet and copies the answer out. Without the option it folds the same facts
// through SystemAppLauncherRefusalMirror.cpp, which is the only place a second
// copy of the rule exists and is never compiled into a Rust build.
//
// The sentence is the plan's, so it is copied out on the Rust arm only; the OFF
// arm leaves it empty and its caller renders the same code with the composer it
// always used (DockRefusalText), which is why this file needs no Qt.
namespace canopy {
namespace launch {
namespace {

// A desktop id is 255 bytes at most in the plan's own vocabulary, and the plan
// refuses a sheet with more than 64 lines, so a truncated answer is impossible:
// the buffers are sized from the vocabulary, not from the input.
constexpr std::size_t kIdBytes = 256;
// The longest refusal sentence today is 96 bytes; a label is 64 at most.
constexpr std::size_t kSentenceBytes = 256;

constexpr char kMarker[2] = {'-', '+'};

}  // namespace

Sheet &Sheet::rowNamed(bool named)
{
    m_facts.rowNamed = named;
    return *this;
}

Sheet &Sheet::launcher(bool enabled)
{
    m_facts.enabled = enabled;
    return *this;
}

Sheet &Sheet::entrySupported(bool supported)
{
    m_facts.supported = supported;
    return *this;
}

Sheet &Sheet::row(const std::string &id, bool shown)
{
    m_facts.row.push_back(RowFact{id, shown});
    m_text += kMarker[shown ? 1 : 0];
    m_text += id;
    m_text += '\n';
    return *this;
}

Sheet &Sheet::capability(const std::string &id, const std::string &mime,
                         const std::string &categories, bool shown, bool inRow)
{
    m_facts.capability.push_back(CapabilityFact{id, mime, categories, shown});
    m_text += '@';
    m_text += kMarker[shown ? 1 : 0];
    m_text += mime;
    m_text += ';';
    m_text += categories;
    m_text += ';';
    m_text += inRow ? "row" : "out";
    m_text += ';';
    m_text += id;
    m_text += '\n';
    return *this;
}

#ifdef CANOPY_RUST_LAUNCH

Answer refuse(const std::string &label, const Sheet &sheet)
{
    const Facts &facts = sheet.facts();
    canopy_launch_refusal out{};
    char id[kIdBytes] = {0};
    char sentence[kSentenceBytes] = {0};
    const int rc = canopy_launch_plan(
        label.c_str(), facts.enabled ? 1 : 0, facts.supported ? 1 : 0,
        sheet.text().c_str(), &out, id, sizeof id, sentence, sizeof sentence);
    // -1 is "no plan was produced" - a rejected sheet, or a panic caught at the
    // boundary - and never a decision: the Rust side clears every output, so
    // the empty Answer below is the same fail-closed answer.
    if (rc != 0)
        return Answer{};
    Answer answer;
    answer.produced = true;
    answer.code = out.refusal;
    answer.token = out.token != nullptr ? out.token : "invalid";
    answer.id = id;
    answer.sentence = sentence;
    return answer;
}

const char *lastError()
{
    return canopy_launch_last_error();
}

#else

Answer refuse(const std::string &label, const Sheet &sheet)
{
    return mirrorAnswer(label, sheet.facts());
}

const char *lastError()
{
    return nullptr;
}

#endif

}  // namespace launch
}  // namespace canopy
