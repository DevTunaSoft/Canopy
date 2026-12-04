//! Contract tests for the lexical path jail.
//!
//! Cases are the pure (filesystem-free) half of
//! `tests/test_c100_security_path_jail_checks.py` plus the `target()` rules of
//! `canopy_features/installer/xdg_user_paths.py`. The filesystem-backed half of
//! those modules (symlink resolution, `must_exist`) is out of scope for a pure
//! function and is named in the module documentation.

use canopy_core::path_jail::{
    is_absolute, is_contained, join_within, normalize_absolute, PathJailError, MAX_PATH_BYTES,
};

const ROOT: &str = "/home/alice";

#[test]
fn joins_plain_relative_paths() {
    assert_eq!(
        join_within(ROOT, "docs/a.txt").unwrap(),
        "/home/alice/docs/a.txt"
    );
    assert_eq!(join_within(ROOT, "a/b/c").unwrap(), "/home/alice/a/b/c");
}

#[test]
fn empty_relative_path_is_the_root() {
    for relative in ["", ".", "./", "./."] {
        assert_eq!(join_within(ROOT, relative).unwrap(), ROOT, "{relative:?}");
    }
}

#[test]
fn repeated_and_dot_segments_collapse_without_climbing() {
    assert_eq!(join_within(ROOT, "a//b").unwrap(), "/home/alice/a/b");
    assert_eq!(join_within(ROOT, "./a/./b/.").unwrap(), "/home/alice/a/b");
    assert_eq!(
        join_within("//home//alice/./", "x").unwrap(),
        "/home/alice/x"
    );
    assert_eq!(
        normalize_absolute("//home//alice/./").unwrap(),
        "/home/alice"
    );
    assert_eq!(normalize_absolute("/").unwrap(), "/");
}

#[test]
fn absolute_candidate_is_refused_where_relative_is_required() {
    for candidate in ["/etc/passwd", "/", "//example.com/x"] {
        assert_eq!(
            join_within(ROOT, candidate).unwrap_err(),
            PathJailError::Absolute,
            "{candidate}"
        );
    }
}

#[test]
fn parent_segments_are_refused_at_any_position() {
    for candidate in [
        "..",
        "../outside/secret.txt",
        "sub/../../outside/secret.txt",
        "a/..",
        "a/../b",
        "caf\u{e9}-\u{65e5}\u{672c}\u{8a9e}-\u{1f4c1}/../../outside/secret.txt",
    ] {
        assert_eq!(
            join_within(ROOT, candidate).unwrap_err(),
            PathJailError::ParentSegment,
            "{candidate}"
        );
    }
}

#[test]
fn a_root_that_climbs_is_refused() {
    assert_eq!(
        normalize_absolute("/home/alice/../bob").unwrap_err(),
        PathJailError::ParentSegment
    );
    assert_eq!(
        join_within("/home/alice/..", "x").unwrap_err(),
        PathJailError::ParentSegment
    );
}

#[test]
fn relative_root_is_refused() {
    for root in ["", "home/alice", "./x", "C:/Users/alice"] {
        assert_eq!(
            normalize_absolute(root).unwrap_err(),
            PathJailError::NotAbsolute,
            "{root}"
        );
        assert_eq!(
            join_within(root, "x").unwrap_err(),
            PathJailError::NotAbsolute
        );
    }
}

#[test]
fn nul_is_refused_in_both_arguments() {
    assert_eq!(
        join_within(ROOT, "bad\0name").unwrap_err(),
        PathJailError::Nul
    );
    assert_eq!(
        join_within("/home/al\0ice", "x").unwrap_err(),
        PathJailError::Nul
    );
    assert!(!is_contained("/home/alice/a\0b", ROOT, true));
}

#[test]
fn backslash_is_refused_rather_than_guessed_at() {
    assert_eq!(
        join_within(ROOT, "a\\..\\b").unwrap_err(),
        PathJailError::Backslash
    );
    assert_eq!(
        normalize_absolute("/home/alice\\x").unwrap_err(),
        PathJailError::Backslash
    );
}

#[test]
fn length_is_bounded_on_input_and_output() {
    let long = "a".repeat(MAX_PATH_BYTES);
    assert_eq!(
        join_within(ROOT, &long).unwrap_err(),
        PathJailError::TooLong
    );

    let fits = "a".repeat(MAX_PATH_BYTES - ROOT.len() - 1);
    assert_eq!(join_within(ROOT, &fits).unwrap(), format!("{ROOT}/{fits}"));

    let one_too_many = "a".repeat(MAX_PATH_BYTES - ROOT.len());
    assert_eq!(
        join_within(ROOT, &one_too_many).unwrap_err(),
        PathJailError::TooLong
    );
}

#[test]
fn unicode_components_are_kept_literally() {
    let relative = "caf\u{e9}-\u{65e5}\u{672c}\u{8a9e}-\u{1f4c1}/\u{6587}\u{4ef6}.txt";
    let joined = join_within(ROOT, relative).unwrap();
    assert_eq!(joined, format!("{ROOT}/{relative}"));
    assert!(is_contained(&joined, ROOT, true));
}

#[test]
fn lookalike_separators_are_filename_characters() {
    // FULLWIDTH SOLIDUS and FULLWIDTH FULL STOP are not separators, so they can
    // only ever name a component inside the root.
    let relative = "\u{ff0e}\u{ff0e}\u{ff0f}outside/secret.txt";
    let joined = join_within(ROOT, relative).unwrap();
    assert!(is_contained(&joined, ROOT, true));
    assert!(joined.starts_with(ROOT));
}

#[test]
fn contains_no_dotdot_component_and_no_double_slash() {
    for relative in ["a/b", "a//b", "./a/./b", "\u{e9}t\u{e9}/x"] {
        let joined = join_within(ROOT, relative).unwrap();
        assert!(
            !joined.split('/').any(|part| part == ".."),
            "{joined} has a parent segment"
        );
        assert!(!joined.contains("//"), "{joined} has an empty segment");
    }
}

#[test]
fn containment_is_component_wise() {
    assert!(is_contained(ROOT, ROOT, true));
    assert!(is_contained("/home/alice/docs/a.txt", ROOT, true));
    assert!(
        !is_contained("/home/alice2/secret.txt", ROOT, true),
        "string prefix must not pass as containment"
    );
    assert!(is_contained(ROOT, "/home", true));
    assert!(!is_contained("/home", ROOT, true));
}

#[test]
fn containment_defaults_are_explicit_per_host_convention() {
    assert!(!is_contained("/HOME/ALICE/a.txt", ROOT, true));
    assert!(is_contained("/HOME/ALICE/a.txt", ROOT, false));
    assert!(is_contained("/home/alice/SUB/x", ROOT, false));
}

#[test]
fn unicode_components_compare_literally_not_by_normal_form() {
    let root = "/home/\u{6797}/caf\u{e9}";
    assert!(is_contained(
        "/home/\u{6797}/caf\u{e9}/\u{65e5}\u{672c}\u{8a9e}/\u{6587}\u{4ef6}.txt",
        root,
        true
    ));
    // NFD lookalike: 'e' + combining acute is a different component.
    assert!(!is_contained(
        "/home/\u{6797}/cafe\u{301}/secret.txt",
        root,
        true
    ));
}

#[test]
fn containment_refuses_non_absolute_input() {
    assert!(!is_contained("alice/a.txt", ROOT, true));
    assert!(!is_contained(ROOT, "alice", true));
    assert!(!is_contained("", ROOT, true));
}

#[test]
fn is_absolute_is_posix_only() {
    assert!(is_absolute("/home/alice"));
    assert!(!is_absolute("home/alice"));
    assert!(!is_absolute("C:/Users/alice"));
    assert!(!is_absolute(""));
}

#[test]
fn root_slash_contains_everything() {
    assert_eq!(join_within("/", "etc/hosts").unwrap(), "/etc/hosts");
    assert!(is_contained("/etc/hosts", "/", true));
    assert!(is_contained("/", "/", true));
}

#[test]
fn error_codes_are_stable() {
    assert_eq!(PathJailError::Nul.as_str(), "nul");
    assert_eq!(PathJailError::TooLong.as_str(), "too_long");
    assert_eq!(PathJailError::NotAbsolute.as_str(), "not_absolute");
    assert_eq!(PathJailError::Absolute.as_str(), "absolute");
    assert_eq!(PathJailError::ParentSegment.as_str(), "parent_segment");
    assert_eq!(PathJailError::Backslash.as_str(), "backslash");
    assert_eq!(PathJailError::OutsideRoot.as_str(), "outside_root");
}
