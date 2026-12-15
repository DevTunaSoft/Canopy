//! The caller audit, enforced.
//!
//! `include/canopy_launch.h` is the binary boundary: an entry declared there
//! and called by nothing is dead surface that looks finished. This test reads
//! the header and the shipped C++ and fails when an export is not classified in
//! exactly one of two sets below, or when a set names an entry the header no
//! longer declares (a stale allowlist is how a deletion goes unnoticed).
//!
//! The two sets are the audit's answer, kept where the compiler runs it:
//!
//! * [`PRODUCT`] — the entry must be called from a `.cpp`/`.h` under
//!   `prototype/classic/` that is not a test and not the OFF-build mirror.
//! * [`PROBE_ONLY`] — the entry must NOT be called from those files, and the
//!   reason names the caller it is waiting for. "Called only by tests" is a
//!   stated state with a named unblock, never an unmarked one.
//!
//! A new export therefore cannot arrive without a decision, and deleting the
//! last product caller breaks this test instead of leaving a silent corpse.

use std::fs;
use std::path::{Path, PathBuf};

/// The exports that must have a product caller. Each value is the file the
/// audit found the caller in; a rename there fails this test on purpose.
const PRODUCT: &[(&str, &str)] = &[
    ("canopy_launch_candidates", "SystemAppLauncher.cpp"),
    ("canopy_launch_activation_plan", "DockActivation.cpp"),
    // The launch-refusal decision: `canopy::launch::refuse()` builds the sheet
    // and hands it over, and `SystemAppLauncher::refusalFor()` reads the answer.
    // It is the one owner of the refusal; the C++ fold beside it is compiled
    // only in an OFF build and only into the probe that compares the two.
    ("canopy_launch_plan", "DockLaunchRefusal.cpp"),
    // `canopy::dock::decisions()` is the product-side shim; `decision` is what
    // the shipped dock asks, and the counter is how a probe proves the boundary
    // was crossed. The shim itself is probe-serving, which is stated here so it
    // is not mistaken for a second caller.
    ("canopy_launch_activation_reads", "DockActivation.cpp"),
    ("canopy_launch_last_error", "DockActivation.cpp"),
];

/// The exports with no product caller, and the caller each is waiting for.
///
/// These are not forgotten: each reason names the caller it waits for, so a
/// probe-only export is a stated state rather than a silent corpse.
const PROBE_ONLY: &[(&str, &str)] = &[
    (
        "canopy_launch_decide_with_hidden",
        "one label in, one code and one id out; superseded as a product shape by \
         canopy_launch_plan(), which the shipped launcher now calls. It survives \
         for the historical \"visibility wins\" fold and RustLaunchProbe.cpp is \
         its only caller.",
    ),
    (
        "canopy_launch_rank",
        "the ranking the shipped overlay computes itself in \
         LauncherOverlay.qml; no shipped C++ calls it yet because the pending \
         host bridge (the LauncherCatalogBridge in main.cpp) does not expose \
         ranking today. It mirrors filteredApps there until that bridge wires \
         the call in, and RustLaunchProbe.cpp is its only caller for now.",
    ),
    (
        "canopy_launch_rank_reads",
        "observability only, the companion of canopy_launch_candidates_reads: \
         the counter lives in Rust so a C++ answer cannot move it, which is \
         what makes \"the ON build asked Rust to rank\" a measurement. It is \
         read by the ranking probe (RustLaunchProbe.cpp) around every \
         canopy_launch_rank() call, never by shipped code.",
    ),
    (
        "canopy_launch_candidates_reads",
        "observability only, and probe-only by design: the counter lives in Rust \
         so a C++ answer cannot move it, which is what makes \"the ON build \
         asked Rust\" a measurement. RustLaunchTableProbe.cpp reads it.",
    ),
];

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(2)
        .expect("crate lives two levels under the repository root")
        .to_path_buf()
}

fn read(path: &Path) -> String {
    fs::read_to_string(path)
        .unwrap_or_else(|err| panic!("cannot read {path:?}: {err}"))
        .replace("\r\n", "\n")
}

/// Every function the header declares, in declaration order.
///
/// A declaration starts in column zero with its return type; every comment
/// line and every enum member in this header is indented, so the return-type
/// anchor is enough and keeps the parse free of a regex dependency.
fn declared_exports(header: &str) -> Vec<String> {
    let types = ["int ", "uint64_t ", "const char *", "void "];
    let mut names = Vec::new();
    for line in header.lines() {
        if !types.iter().any(|ty| line.starts_with(ty)) {
            continue;
        }
        let Some(start) = line.find("canopy_") else {
            continue;
        };
        let rest = &line[start..];
        let Some(open) = rest.find('(') else {
            continue;
        };
        let name = rest[..open].trim();
        if name.starts_with("canopy_") && !name.contains(' ') {
            names.push(name.to_string());
        }
    }
    names
}

/// The shipped C++: everything under `prototype/classic/` except the test tree
/// and the OFF-build mirrors, which are compiled only when the Rust entry is
/// absent and so cannot be callers in the default build.
fn product_sources(root: &Path) -> Vec<(PathBuf, String)> {
    const MIRRORS: [&str; 4] = [
        "DockActivationMirror.cpp",
        "DockActivationMirror.h",
        "SystemAppLauncherRefusalMirror.cpp",
        "SystemAppLauncherRefusalMirror.h",
    ];
    let mut out = Vec::new();
    let mut stack = vec![root.join("prototype/classic")];
    while let Some(dir) = stack.pop() {
        let entries = fs::read_dir(&dir).unwrap_or_else(|err| panic!("cannot list {dir:?}: {err}"));
        for entry in entries {
            let entry = entry.expect("directory entry");
            let path = entry.path();
            if path.is_dir() {
                // The test tree is the probe half of the audit, not the product.
                if path.file_name().and_then(|n| n.to_str()) != Some("tests") {
                    stack.push(path);
                }
                continue;
            }
            let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
            let shipped = name.ends_with(".cpp") || name.ends_with(".h");
            if !shipped || MIRRORS.contains(&name) {
                continue;
            }
            out.push((path.clone(), read(&path)));
        }
    }
    out
}

#[test]
fn every_export_is_classified_and_every_classification_is_real() {
    let root = repo_root();
    let header = read(&root.join("rust/canopy-launch-capi/include/canopy_launch.h"));
    let declared = declared_exports(&header);
    assert!(
        !declared.is_empty(),
        "the header parser found no exports; the parse break is the bug"
    );

    let sources = product_sources(&root);
    assert!(
        !sources.is_empty(),
        "no product sources were read; a passing audit over nothing is not an audit"
    );

    let calls = |name: &str| -> Vec<&str> {
        let needle = format!("{name}(");
        sources
            .iter()
            .filter(|(_, text)| text.contains(&needle))
            .map(|(path, _)| {
                path.file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or("<unnamed>")
            })
            .collect()
    };

    let mut problems = Vec::new();

    for (name, file) in PRODUCT {
        if !declared.iter().any(|d| d == name) {
            problems.push(format!(
                "{name} is listed PRODUCT but the header no longer declares it"
            ));
            continue;
        }
        let found = calls(name);
        if found.is_empty() {
            problems.push(format!(
                "{name} is listed PRODUCT but no shipped C++ calls it (expected {file})"
            ));
        } else if !found.iter().any(|f| f == file) {
            problems.push(format!(
                "{name} is called only from {found:?}, not the audited caller {file}"
            ));
        }
    }

    for (name, _) in PROBE_ONLY {
        if !declared.iter().any(|d| d == name) {
            problems.push(format!(
                "{name} is listed PROBE_ONLY but the header no longer declares it"
            ));
            continue;
        }
        let found = calls(name);
        if !found.is_empty() {
            problems.push(format!(
                "{name} is listed PROBE_ONLY but shipped C++ calls it ({found:?}); \
                 move it to PRODUCT"
            ));
        }
    }

    for name in &declared {
        let classified =
            PRODUCT.iter().any(|(n, _)| n == name) || PROBE_ONLY.iter().any(|(n, _)| n == name);
        if !classified {
            problems.push(format!(
                "{name} is declared by the header and classified by nothing; \
                 give it a product caller or a PROBE_ONLY reason"
            ));
        }
    }

    assert!(
        problems.is_empty(),
        "the export audit is out of date:\n  {}",
        problems.join("\n  ")
    );
}

#[test]
fn a_probe_only_reason_names_a_caller_and_an_unblock() {
    for (name, reason) in PROBE_ONLY {
        assert!(
            reason.len() > 60,
            "{name}: a PROBE_ONLY reason must say who will call it and when, not just note the gap"
        );
        let names_a_file = reason.contains(".cpp") || reason.contains(".rs");
        assert!(
            names_a_file,
            "{name}: the reason must name the caller (a .cpp or .rs file)"
        );
    }
}
