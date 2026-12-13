//! The closed dock-label -> desktop-id table, in launch order.
//!
//! This is a port of `SystemAppLauncher::candidatesFor()` in
//! `prototype/classic/SystemAppLauncher.cpp`. Order is load-bearing: the launcher
//! starts the *first* entry the desktop database resolves and never falls through
//! to another one after a failed start, so `firefox.desktop` before
//! `org.mozilla.firefox.desktop` is a behavioural fact, not a formatting choice.
//!
//! The table is closed on purpose. It is the vocabulary of programs a dock tile
//! may start, so a hostile or corrupted dock label can never reach GIO as an id
//! of its choosing.

/// Every approved dock label, in the order `SystemAppLauncher.cpp` declares them.
///
/// `Trash` is deliberately absent: it is a location, not an application, and it
/// never goes through the launcher.
pub const DOCK_TILES: [&str; 8] = [
    "Browser", "Mail", "Files", "Calendar", "Photos", "Music", "Terminal", "Settings",
];

/// The full table as one value: `(label, ids in launch order)`.
///
/// Exposed so a parity test can compare the whole thing in one pass, and so a
/// caller that needs to answer "is this id anywhere in the vocabulary" does not
/// re-derive it.
pub const CANDIDATE_IDS: [(&str, &[&str]); 8] = [
    (
        "Browser",
        &[
            "firefox.desktop",
            "org.mozilla.firefox.desktop",
            // Ubuntu and Kubuntu ship the browser as a snap, and snapd names its
            // desktop file <snap>_<app>.desktop.
            "firefox_firefox.desktop",
            "chromium.desktop",
            "chromium_chromium.desktop",
            "google-chrome.desktop",
            "org.gnome.Epiphany.desktop",
        ],
    ),
    (
        "Mail",
        &[
            "thunderbird.desktop",
            "thunderbird_thunderbird.desktop",
            "org.mozilla.Thunderbird.desktop",
            "org.gnome.Evolution.desktop",
        ],
    ),
    (
        "Files",
        &[
            "nemo.desktop",
            "org.gnome.Nautilus.desktop",
            "thunar.desktop",
        ],
    ),
    (
        "Calendar",
        &["org.gnome.Calendar.desktop", "org.gnome.Evolution.desktop"],
    ),
    (
        "Photos",
        &[
            "pix.desktop",
            "org.gnome.Loupe.desktop",
            "gthumb.desktop",
            "org.kde.gwenview.desktop",
            "gwenview.desktop",
        ],
    ),
    (
        "Music",
        &[
            "rhythmbox.desktop",
            "org.gnome.Rhythmbox3.desktop",
            "org.gnome.Lollypop.desktop",
            "org.kde.elisa.desktop",
            "elisa.desktop",
        ],
    ),
    (
        "Terminal",
        &[
            "gnome-terminal.desktop",
            "org.gnome.Terminal.desktop",
            "mate-terminal.desktop",
            "xfce4-terminal.desktop",
            "org.kde.konsole.desktop",
            "konsole.desktop",
        ],
    ),
    (
        "Settings",
        &[
            "cinnamon-settings.desktop",
            "org.gnome.Settings.desktop",
            "xfce4-settings-manager.desktop",
        ],
    ),
];

/// The approved labels, in table order.
///
/// No product caller: the dock asks per label through [`candidates`], and the
/// launcher never needs the list itself. `tests/parity.rs` and
/// `tests/decision_matrix.rs` enumerate the table through this, which is why it
/// stays public — it is the tests' subject, not an API promise. Delete it with
/// them if they ever stop needing the list.
#[must_use]
pub fn dock_tiles() -> &'static [&'static str] {
    &DOCK_TILES
}

/// One tile's capability: the kind of program it will accept when none of its
/// named ids is on the machine.
///
/// Both fields are literals in code, never caller input, exactly as they are in
/// `SystemAppLauncher.cpp`'s `kCapabilityIntents`: the tile asks the desktop
/// registry "which entries are this kind of program", so the vocabulary that
/// may be asked is closed at compile time.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Capability {
    /// The role MIME type the tile's destination must register.
    pub mime: &'static str,
    /// The desktop category that destination must declare. A mail client
    /// registers `text/calendar` to write `.ics` files while its Categories
    /// name Network and Email, so the type alone does not name a calendar.
    pub category: &'static str,
}

/// The tiles that accept a capability, in table order.
///
/// `Calendar` is the only such tile today: its approved ids are GNOME's, and an
/// image that ships another desktop's calendar - KDE's korganizer, kalendar or
/// merkuro - names it in the desktop registry and nowhere in the table. This
/// table is a port of `kCapabilityIntents` in `SystemAppLauncher.cpp`, held to
/// it by `tests/parity.rs` in both directions.
pub const CAPABILITIES: [(&str, Capability); 1] = [(
    "Calendar",
    Capability {
        mime: "text/calendar",
        category: "Calendar",
    },
)];

/// The capability a label declares, or `None` when it declares none.
#[must_use]
pub fn capability(label: &str) -> Option<Capability> {
    CAPABILITIES
        .iter()
        .find(|(name, _)| *name == label)
        .map(|(_, declared)| *declared)
}

/// The ids a label may start, in order; `None` when the label is not approved.
///
/// `None` and `Some(&[])` mean the same thing to every caller and the table has
/// no empty entry, but returning `Option` lets a caller distinguish "no such
/// tile" from "this tile has nothing" without inventing a sentinel.
#[must_use]
pub fn candidates(label: &str) -> Option<&'static [&'static str]> {
    CANDIDATE_IDS
        .iter()
        .find(|(name, _)| *name == label)
        .map(|(_, ids)| *ids)
}
