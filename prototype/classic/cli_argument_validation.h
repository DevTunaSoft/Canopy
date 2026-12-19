#ifndef CANOPY_CLASSIC_CLI_ARGUMENT_VALIDATION_H
#define CANOPY_CLASSIC_CLI_ARGUMENT_VALIDATION_H

// Pure C++17 CLI guard for Canopy Classic. It has no Qt dependency so the
// exact production rules can be executed by a small harness in regression
// tests. main() calls it on QCoreApplication::arguments(), i.e. after Qt has
// removed its own options (-platform, -style, ...), before any GUI work.
//
// Unknown, malformed, duplicate, positional and value-less options are
// rejected here so an invalid launch cannot reach the QML event loop and
// appear to hang. Deep, option-specific validation (hashes, image content,
// snapshot schema) stays where it already lives in main.cpp.

#include <array>
#include <set>
#include <string>
#include <string_view>
#include <vector>

namespace canopy_classic_cli {

inline constexpr std::array<std::string_view, 11> kValueOptions = {
    "--approved-art-dir",
    "--owner-icons-preview",
    "--landscape-wallpaper",
    "--terminal-refinement",
    "--export-five-production-icons",
    "--window-activation-snapshot",
    "--launcher-catalog",
    "--self-test-size",
    "--self-test-screenshot",
    "--self-test-launcher-screenshot",
    "--self-test-settings-entrypoint",
};

// The extent is the count of listed flags: the two terminal-dock self-test
// flags below join the trunk set, and std::array enforces the match at compile
// time. Keep this number equal to the entry count.
inline constexpr std::array<std::string_view, 52> kFlagOptions = {
    "--native-host-events",
    "--native-host-event-json",
    "--self-test-native-host-events",
    "--self-test-host-event-bridge",
    "--native-display-host",
    "--self-test-native-display-host",
    "--native-display-json",
    "--enable-system-apps",
    "--self-test-launcher-catalog-model",
    "--self-test-launcher-launch-fixture",
    "--self-test-system-apps-capability",
    "--self-test-system-apps-fixture",
    "--self-test-system-apps",
    "--icon-framing-review",
    "--dock-original-fit",
    "--dock-inner-framing-review",
    "--dock-balanced-fit-review",
    "--dock-optical-balance-review",
    "--dock-clean-edges-review",
    "--dock-five-center-review",
    "--self-test-approved",
    "--require-five-production-icons",
    "--self-test-window-activation-fixture",
    "--self-test-window-observer-fixture",
    "--self-test-launch-window-fixture",
    "--self-test-quick-controls",
    "--self-test-quick-controls-host",
    "--self-test-quick-controls-power-matrix",
    "--self-test-overlays",
    "--self-test-menus",
    "--self-test-notification-center",
    "--self-test-settings",
    "--self-test-settings-open",
    "--self-test-files-dock-status",
    "--self-test-files-dock-fixture",
    "--self-test-files-escape-at-home",
    "--self-test-browser-dock-status",
    "--self-test-browser-dock-fixture",
    "--self-test-mail-dock-status",
    "--self-test-mail-dock-fixture",
    "--self-test-calendar-dock-status",
    "--self-test-calendar-dock-fixture",
    "--self-test-photos-dock-status",
    "--self-test-photos-dock-fixture",
    "--self-test-terminal-dock-status",
    "--self-test-terminal-dock-fixture",
    "--self-test-terminal-dock-exit",
    "--self-test-terminal-dock-survive",
    "--self-test-dock-activation",
    "--self-test-dock-disclosure-queue",
    "--self-test-files-trash-row",
    "--self-test-launcher-lifecycle",
};

struct ValidationResult {
    bool ok = true;
    bool help = false;
    std::string error;
};

namespace detail {

template <std::size_t N>
inline bool contains(const std::array<std::string_view, N> &options,
                     const std::string &token) {
    for (std::string_view option : options) {
        if (option == std::string_view(token))
            return true;
    }
    return false;
}

}  // namespace detail

inline bool isValueOption(const std::string &token) {
    return detail::contains(kValueOptions, token);
}

inline bool isFlagOption(const std::string &token) {
    return detail::contains(kFlagOptions, token);
}

inline ValidationResult validateArguments(const std::vector<std::string> &args) {
    ValidationResult result;
    for (const std::string &token : args) {
        if (token == "--help" || token == "-h") {
            result.help = true;
            return result;  // --help is a bounded control, never a GUI launch.
        }
    }

    std::set<std::string> seen;
    for (std::size_t i = 0; i < args.size(); ++i) {
        const std::string &token = args.at(i);
        if (token.empty() || token.front() != '-') {
            result.ok = false;
            result.error = "CANOPY_CLI_UNEXPECTED_POSITIONAL_ARGUMENT: " + token;
            return result;
        }
        if (!isFlagOption(token) && !isValueOption(token)) {
            result.ok = false;
            result.error = "CANOPY_CLI_UNKNOWN_OPTION: " + token;
            return result;
        }
        if (!seen.insert(token).second) {
            result.ok = false;
            result.error = "CANOPY_CLI_DUPLICATE_OPTION: " + token;
            return result;
        }
        if (isValueOption(token)) {
            if (i + 1 >= args.size() || args.at(i + 1).empty()
                || args.at(i + 1).front() == '-') {
                result.ok = false;
                result.error = "CANOPY_CLI_MISSING_VALUE: " + token;
                return result;
            }
            ++i;  // The option's own domain validation remains in main().
        }
    }
    return result;
}

inline std::string usage() {
    return "Usage: canopy-classic-spike [options]\n"
           "Run without options to launch Canopy Classic.\n"
           "Use --help (or -h) to show this message.\n"
           "Options taking a value: --approved-art-dir, --owner-icons-preview, "
           "--landscape-wallpaper, --terminal-refinement, "
           "--export-five-production-icons, --window-activation-snapshot, "
           "--launcher-catalog, --self-test-size, --self-test-screenshot, "
           "--self-test-launcher-screenshot, --self-test-settings-entrypoint.\n";
}

}  // namespace canopy_classic_cli

#endif  // CANOPY_CLASSIC_CLI_ARGUMENT_VALIDATION_H
