#pragma once

#include "DockActivation.h"

// The C++ copy of the dock activation fold.
//
// This is the OFF build's implementation, and the probe's comparison arm: it
// is NOT compiled into a build that has CANOPY_RUST_LAUNCH, so the shipped
// path has one owner. It exists because `-DCANOPY_RUST_LAUNCH=OFF` configures
// a tree with no Rust at all, and that tree still has to answer a click.
//
// tests/DockActivationProbe.cpp drives this and the Rust entry over one matrix
// of fact sheets and fails unless every field of every answer agrees, so a
// one-character change on either side is red.
namespace canopy {
namespace dock {

Decision mirrorDecide(const std::string &tile, const Facts &facts);

}  // namespace dock
}  // namespace canopy
