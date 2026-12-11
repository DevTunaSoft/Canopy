//! The gate that pins this crate's tables to the C++ source.
//!
//! Every assertion here reads the C++ source and compares it to this crate's
//! tables. Nothing is compared to a restated copy of the C++: the C++ is parsed,
//! so adding an app to `SystemAppLauncher.cpp` and forgetting this crate is a
//! red test, not a silent divergence.
//!
//! Since the launch-refusal decision moved here, the C++ that remains is of two
//! kinds and both are pinned below:
//!
//! * the *gatherers* - the candidate table and the capability table the shipped
//!   launcher reads its facts through, which stay authoritative because they
//!   hold machine-specific knowledge (which vendor ids ship in this image, which
//!   category names a calendar entry);
//! * the *mirrors* - the refusal sentence composer and the OFF build's fold,
//!   compiled only where this crate is absent. They are pinned here so a tree
//!   without Rust cannot drift from the tree with it.

use std::fs;
use std::path::{Path, PathBuf};

fn repo_root() -> PathBuf {
    // CARGO_MANIFEST_DIR is <repo>/rust/canopy-launch
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(2)
        .expect("crate lives two levels under the repository root")
        .to_path_buf()
}

fn read(relative: &str) -> String {
    let path = repo_root().join(relative);
    let text =
        fs::read_to_string(&path).unwrap_or_else(|err| panic!("cannot read {path:?}: {err}"));
    // Normalise the checkout's line endings so the function slicing below does
    // not depend on core.autocrlf.
    text.replace("\r\n", "\n")
}

/// Drop `//` line comments and `/* */` block comments.
///
/// The C++ table is dense with prose that names desktop ids in backticks, so a
/// scanner that did not strip comments could read a comment as an entry. This is
/// the only parsing subtlety in the file, and it is done explicitly rather than
/// with a regex.
fn strip_comments(source: &str) -> String {
    let mut out = String::with_capacity(source.len());
    let mut chars = source.chars().peekable();
    while let Some(c) = chars.next() {
        if c != '/' {
            out.push(c);
            continue;
        }
        match chars.peek() {
            Some('/') => {
                // Line comment: consume to (not including) the newline.
                while let Some(&n) = chars.peek() {
                    if n == '\n' {
                        break;
                    }
                    chars.next();
                }
            }
            Some('*') => {
                chars.next();
                let mut previous = '\0';
                for n in chars.by_ref() {
                    if previous == '*' && n == '/' {
                        break;
                    }
                    previous = n;
                }
            }
            _ => out.push(c),
        }
    }
    out
}

/// Pull the ordered `(label, ids)` table out of `candidatesFor()`.
///
/// Each top-level entry is `{QStringLiteral("Label"), { QStringLiteral("id"),
/// ... }}`. The inner list has no braces of its own, so the first `}` after it
/// opens closes it.
fn cpp_candidates(source: &str) -> Vec<(String, Vec<String>)> {
    let stripped = strip_comments(source);
    let start = stripped
        .find("candidates = {")
        .expect("candidatesFor() still declares a `candidates` table");
    let mut cursor = &stripped[start..];

    let mut table: Vec<(String, Vec<String>)> = Vec::new();
    while let Some(pos) = cursor.find("{QStringLiteral(\"") {
        let group = &cursor[pos + "{QStringLiteral(\"".len()..];
        let label_end = group.find('"').expect("the label literal closes");
        let label = group[..label_end].to_string();

        let after_label = &group[label_end..];
        let ids_open = after_label
            .find('{')
            .expect("the entry opens an id list right after its label");
        let ids_body = &after_label[ids_open + 1..];
        let ids_end = ids_body.find('}').expect("the id list closes");
        let ids_text = &ids_body[..ids_end];

        let mut ids: Vec<String> = Vec::new();
        let mut scan = ids_text;
        while let Some(p) = scan.find("QStringLiteral(\"") {
            let tail = &scan[p + "QStringLiteral(\"".len()..];
            let id_end = tail.find('"').expect("an id literal closes");
            ids.push(tail[..id_end].to_string());
            scan = &tail[id_end + 1..];
        }

        table.push((label, ids));
        cursor = &ids_body[ids_end..];
    }
    table
}

/// Pull the `{"label", "mime", "category"}` triples out of a
/// `kCapabilityIntents[] = { ... }` table.
///
/// Three quoted literals per entry, in that order, is the whole shape; the
/// parser reads the quotes rather than the braces so a comment or a nested
/// aggregate cannot shift an entry.
fn cpp_capabilities(source: &str) -> Vec<(String, String, String)> {
    let stripped = strip_comments(source);
    let start = stripped
        .find("kCapabilityIntents[] = {")
        .unwrap_or_else(|| panic!("the capability table is gone from the C++ source"));
    let body = &stripped[start..];
    let end = body.find("\n};").expect("the capability table closes");
    let mut literals: Vec<String> = Vec::new();
    let mut scan = &body[..end];
    while let Some(pos) = scan.find('"') {
        let tail = &scan[pos + 1..];
        let close = tail.find('"').expect("a capability literal closes");
        literals.push(tail[..close].to_string());
        scan = &tail[close + 1..];
    }
    assert_eq!(
        literals.len() % 3,
        0,
        "the capability table is not made of label/mime/category triples: {literals:?}"
    );
    literals
        .chunks(3)
        .map(|t| (t[0].clone(), t[1].clone(), t[2].clone()))
        .collect()
}

/// The body of the last `QString <name>(` definition in the C++ source.
///
/// Each such function ends with an unindented `}`. The launch and activation
/// sentences live in `DockRefusalText.cpp` (they moved out of `main.cpp` when
/// the refusal text was given one composer), so the caller names the file.
fn function_body<'a>(source: &'a str, signature: &str) -> &'a str {
    let start = source
        .rfind(signature)
        .unwrap_or_else(|| panic!("the C++ source no longer defines {signature}"));
    let end = source[start..]
        .find("\n}\n")
        .map(|offset| start + offset)
        .unwrap_or_else(|| panic!("{signature} has no closing brace at column 0"));
    &source[start..end]
}

#[test]
fn the_rust_table_is_the_cpp_table_in_order() {
    let cpp = read("prototype/classic/SystemAppLauncher.cpp");
    let parsed = cpp_candidates(&cpp);
    assert_eq!(
        parsed.len(),
        8,
        "the C++ table should name eight tiles, parsed {parsed:?}"
    );

    let rust: Vec<(String, Vec<String>)> = canopy_launch::CANDIDATE_IDS
        .iter()
        .map(|(label, ids)| {
            (
                (*label).to_string(),
                ids.iter().map(|id| (*id).to_string()).collect(),
            )
        })
        .collect();

    assert_eq!(
        rust, parsed,
        "canopy-launch disagrees with SystemAppLauncher.cpp; the C++ file is \
         authoritative until a migration deletes it, so fix this crate"
    );
}

#[test]
fn the_rust_tile_list_is_the_cpp_tile_list() {
    let cpp = read("prototype/classic/SystemAppLauncher.cpp");
    let parsed: Vec<String> = cpp_candidates(&cpp)
        .into_iter()
        .map(|(label, _)| label)
        .collect();
    let rust: Vec<String> = canopy_launch::dock_tiles()
        .iter()
        .map(|label| (*label).to_string())
        .collect();
    assert_eq!(rust, parsed);
}

#[test]
fn every_launch_sentence_is_the_text_in_dock_refusal_text() {
    let cpp = read("prototype/classic/DockRefusalText.cpp");
    let composer = function_body(&cpp, "QString launchRefusal(");

    for refusal in [
        canopy_launch::Refusal::NotInstalled,
        canopy_launch::Refusal::HiddenEntry,
        canopy_launch::Refusal::Disabled,
        canopy_launch::Refusal::Unsupported,
        canopy_launch::Refusal::None,
    ] {
        let sentence = canopy_launch::launch_sentence("Photos", refusal);
        let tail = sentence
            .strip_prefix("Photos")
            .expect("the sentence names the tile");
        assert!(
            composer.contains(tail),
            "DockRefusalText.cpp's launchRefusal does not contain {tail:?}; the \
             Rust sentence is no longer a port of it"
        );
    }
}

#[test]
fn every_focus_sentence_is_the_text_in_dock_refusal_text() {
    let cpp = read("prototype/classic/DockRefusalText.cpp");
    let composer = function_body(&cpp, "QString activationRefusal(");
    let launch = function_body(&cpp, "QString launchRefusal(");

    for refusal in [
        canopy_launch::FocusRefusal::StateUnavailable,
        canopy_launch::FocusRefusal::FocusUnavailable,
        canopy_launch::FocusRefusal::LauncherDisabled,
        canopy_launch::FocusRefusal::CouldNotLaunch,
    ] {
        let sentence = canopy_launch::focus_sentence("Browser", refusal);
        let tail = sentence
            .strip_prefix("Browser")
            .expect("the sentence names the tile");
        // "Could not be launched" is not composed here: the C++ activation
        // composer delegates that one case to launchRefusal(), so the literal
        // lives in the other function. Accept exactly that delegation, not a
        // sentence that merely appears somewhere in the file.
        let delegated = refusal == canopy_launch::FocusRefusal::CouldNotLaunch
            && composer.contains("return launchRefusal(name, refusal);")
            && launch.contains(tail);
        assert!(
            composer.contains(tail) || delegated,
            "DockRefusalText.cpp's activationRefusal does not contain {tail:?}"
        );
    }
}

#[test]
fn the_hidden_fact_reaches_the_c_face_as_code_four() {
    // `Presence::Hidden` -> `Refusal::HiddenEntry` -> code 4 is one claim that
    // crosses two files and an enum boundary, so it is pinned at each seam
    // instead of being assumed. A "reserved" code that nothing can produce is
    // the same hollow promise as an unreachable branch; the capi's own test
    // executes the pair, and this test fails if the wiring it executes is
    // broken on either side.
    let decide = read("rust/canopy-launch/src/decide.rs");
    assert!(
        decide.contains("Presence::Hidden => saw_entry = true"),
        "decide() no longer records a hidden entry as presence"
    );

    let refusal = read("rust/canopy-launch/src/refusal.rs");
    assert!(
        refusal.contains("Refusal::HiddenEntry => \"hidden\""),
        "the hidden refusal lost its stable token"
    );

    let capi = read("rust/canopy-launch-capi/src/capi.rs");
    assert!(
        capi.contains("Presence::Hidden"),
        "the C face cannot construct the hidden fact, so code 4 is unreachable"
    );
    assert!(
        capi.contains("Refusal::HiddenEntry => (4, HIDDEN)"),
        "the C face no longer maps a hidden entry to code 4"
    );

    let header = read("rust/canopy-launch-capi/include/canopy_launch.h");
    assert!(
        header.contains("CANOPY_LAUNCH_HIDDEN = 4"),
        "the published C code for a hidden entry is not 4"
    );
    assert!(
        !header.contains("Reserved for a caller that can report"),
        "the header still calls code 4 reserved: the caller can now report it"
    );
}

#[test]
fn the_refusal_tokens_are_the_cpp_switch_arms() {
    let cpp = read("prototype/classic/SystemAppLauncher.cpp");
    let switch = function_body(&cpp, "QString SystemAppLauncher::refusalToken(");

    for refusal in [
        canopy_launch::Refusal::None,
        canopy_launch::Refusal::NotInstalled,
        canopy_launch::Refusal::HiddenEntry,
        canopy_launch::Refusal::Disabled,
        canopy_launch::Refusal::Unsupported,
    ] {
        let token = canopy_launch::token(refusal);
        assert!(
            switch.contains(&format!("QStringLiteral(\"{token}\")")),
            "token {token:?} is not in the C++ switch"
        );
    }
}

#[test]
fn the_rust_capabilities_are_the_cpp_capability_tables() {
    let rust: Vec<(String, String, String)> = canopy_launch::CAPABILITIES
        .iter()
        .map(|(label, capability)| {
            (
                (*label).to_string(),
                capability.mime.to_string(),
                capability.category.to_string(),
            )
        })
        .collect();
    assert_eq!(
        rust.len(),
        1,
        "one capability is declared today (Calendar); parsed {rust:?}"
    );

    // The shipped launcher's gatherer. This table is the one fact the C++ keeps:
    // which category names this kind of program in this image's registry. The
    // decision that reads it is this crate's.
    let launcher = cpp_capabilities(&read("prototype/classic/SystemAppLauncher.cpp"));
    assert_eq!(
        launcher, rust,
        "canopy-launch's capability table disagrees with SystemAppLauncher.cpp; \
         the shipped launcher states the fact from its own copy, so a drift here \
         changes which entries a click can reach"
    );

    // The OFF build's fold, which must answer from the same table as the plan it
    // replaces. If these diverge, a tree built without Rust refuses a Calendar
    // click the Rust build would offer.
    let mirror = cpp_capabilities(&read(
        "prototype/classic/SystemAppLauncherRefusalMirror.cpp",
    ));
    assert_eq!(
        mirror, rust,
        "the OFF build's mirror declares a different capability table than this \
         crate; a tree without Rust would answer differently from a tree with it"
    );
}
