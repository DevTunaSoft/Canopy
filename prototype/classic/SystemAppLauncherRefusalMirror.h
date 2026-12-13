#pragma once

#include "DockLaunchRefusal.h"

// The C++ copy of the launch-refusal fold.
//
// This is the OFF build's implementation, and the probe's comparison arm: it is
// NOT compiled into a build that has CANOPY_RUST_LAUNCH, so the shipped path has
// one owner. It exists because `-DCANOPY_RUST_LAUNCH=OFF` configures a tree with
// no Rust at all, and that tree still has to answer a click.
//
// It is the rule exactly as SystemAppLauncher.cpp folded it before the move,
// including the one asymmetry that rule has: `capabilityCandidates()` filtered
// entries to "shown and declares the category" before the fold counted them, so
// a hidden capability entry is not presence and answers `not-installed` rather
// than `hidden`. A change to that has to change this file, the Rust fold and the
// probe's expectations together, which is what makes it a decision.
//
// tests/LaunchRefusalProbe.cpp drives this and the Rust entry over one matrix of
// sheets and fails unless every field of every answer agrees, so a one-character
// change on either side is red.
namespace canopy {
namespace launch {

// The old fold: same facts, same order, same code. No sentence, because the
// sentence is a rendering of the code and only one composer may own it.
Answer mirrorAnswer(const std::string &label, const Facts &facts);

}  // namespace launch
}  // namespace canopy
