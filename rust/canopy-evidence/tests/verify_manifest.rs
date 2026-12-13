//! End-to-end verifier tests: one test per rule, plus the hostile shapes the
//! verifier must refuse without reading anything it should not.

mod support;

use canopy_evidence::json::JsonError;
use canopy_evidence::manifest::ManifestError;
use canopy_evidence::verify::{verify_bytes, verify_dir, Refusal, Verdict};
use support::{Fixture, StateFixture, TempDir, GIT_SHA, PNG};

fn refusal(verdict: Verdict) -> Refusal {
    match verdict {
        Verdict::Refused(refusal) => refusal,
        Verdict::Verified { states, .. } => panic!("expected a refusal, verified {states} states"),
    }
}

#[test]
fn a_valid_manifest_is_verified() {
    let dir = TempDir::new("valid");
    let fixture = Fixture::valid();
    fixture.write(&dir);

    let verdict = verify_dir(dir.path());
    assert_eq!(
        verdict,
        Verdict::Verified {
            states: 2,
            declared_digests: 0
        }
    );
    assert!(verdict.is_verified());
    assert_eq!(verdict.code(), "verified");
    assert!(verdict.refusal().is_none());
    assert!(
        verdict.to_string().contains("0 declared image digests"),
        "{verdict}"
    );
}

#[test]
fn a_declared_digest_that_matches_is_counted() {
    let dir = TempDir::new("declared-digest");
    let mut fixture = Fixture::valid();
    fixture.states[0].include_hash = true;
    fixture.write(&dir);

    assert_eq!(
        verify_dir(dir.path()),
        Verdict::Verified {
            states: 2,
            declared_digests: 1
        }
    );
}

#[test]
fn valid_bytes_verify_without_reading_manifest_json() {
    let dir = TempDir::new("valid-bytes");
    let fixture = Fixture::valid();
    fixture.write(&dir);

    let verdict = verify_bytes(dir.path(), fixture.render().as_bytes());
    assert_eq!(
        verdict,
        Verdict::Verified {
            states: 2,
            declared_digests: 0
        }
    );
}

#[test]
fn an_uppercase_digest_is_the_same_digest() {
    let dir = TempDir::new("uppercase");
    let mut fixture = Fixture::valid();
    fixture.states[0].include_hash = true;
    fixture.states[0].image_sha256 = support::png_digest().to_uppercase();
    fixture.write(&dir);
    assert_eq!(
        verify_dir(dir.path()),
        Verdict::Verified {
            states: 2,
            declared_digests: 1
        }
    );
}

#[test]
fn duplicate_json_keys_are_refused() {
    let dir = TempDir::new("duplicate-keys");
    let text = Fixture::valid().render().replace(
        r#""complete": true"#,
        r#""complete": true, "complete": false"#,
    );
    let verdict = verify_bytes(dir.path(), text.as_bytes());
    match refusal(verdict) {
        Refusal::MalformedJson(JsonError::DuplicateKey { key }) => assert_eq!(key, "complete"),
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn two_hundred_levels_of_nesting_are_refused() {
    let dir = TempDir::new("deep");
    let deep = format!("{}{}", "[".repeat(200), "]".repeat(200));
    match refusal(verify_bytes(dir.path(), deep.as_bytes())) {
        Refusal::MalformedJson(JsonError::DepthExceeded { limit }) => {
            assert_eq!(limit, canopy_evidence::json::MAX_DEPTH);
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_one_mib_string_is_refused() {
    let dir = TempDir::new("huge-string");
    let text = format!("{{\"schema\": \"{}\"}}", "a".repeat(1024 * 1024));
    match refusal(verify_bytes(dir.path(), text.as_bytes())) {
        Refusal::MalformedJson(JsonError::StringTooLong { limit }) => {
            assert_eq!(limit, canopy_evidence::json::MAX_STRING_BYTES);
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn trailing_data_is_refused() {
    let dir = TempDir::new("trailing");
    let mut text = Fixture::valid().render();
    text.push_str("\n{}");
    match refusal(verify_bytes(dir.path(), text.as_bytes())) {
        Refusal::MalformedJson(JsonError::TrailingData { .. }) => {}
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn non_utf8_input_is_refused() {
    let dir = TempDir::new("utf8");
    match refusal(verify_bytes(dir.path(), b"{\"schema\": \"\xff\"}")) {
        Refusal::MalformedJson(JsonError::InvalidUtf8) => {}
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_path_with_a_parent_segment_is_refused() {
    let dir = TempDir::new("escape");
    let mut fixture = Fixture::valid();
    fixture.states[0].screenshot = "../escape.png".to_string();
    fixture.write(&dir);

    match refusal(verify_dir(dir.path())) {
        Refusal::PathEscape {
            field,
            path,
            reason,
        } => {
            assert_eq!(field, "states[0].screenshot");
            assert_eq!(path, "../escape.png");
            assert_eq!(reason, "parent_segment");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn an_absolute_or_backslash_path_is_refused() {
    let dir = TempDir::new("absolute");
    let mut fixture = Fixture::valid();
    fixture.states[0].screenshot = "/etc/passwd".to_string();
    fixture.write(&dir);
    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::PathEscape {
            reason: "absolute",
            ..
        }
    ));

    let dir = TempDir::new("backslash");
    let mut fixture = Fixture::valid();
    fixture.states[0].screenshot = "..\\escape.png".to_string();
    fixture.write(&dir);
    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::PathEscape {
            reason: "backslash",
            ..
        }
    ));
}

#[test]
fn a_truncated_png_is_refused_even_when_its_hash_matches() {
    let dir = TempDir::new("truncated");
    let mut fixture = Fixture::valid();
    fixture.states.truncate(1);
    fixture.state_count = 1;
    fixture.write(&dir);

    let truncated = &PNG[..40];
    dir.write("01-default-desktop.png", truncated);
    fixture.states[0].include_hash = true;
    fixture.states[0].image_sha256 = canopy_evidence::sha256::hex_digest(truncated);
    dir.write("manifest.json", fixture.render().as_bytes());

    match refusal(verify_dir(dir.path())) {
        Refusal::ImageNotPng { state, detail } => {
            assert_eq!(state, "01-default-desktop");
            assert!(detail.contains("png_truncated_chunk"), "{detail}");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_zero_state_manifest_is_refused() {
    let dir = TempDir::new("no-states");
    let mut fixture = Fixture::valid();
    fixture.states.clear();
    fixture.state_count = 0;
    fixture.run_log = None;
    fixture.write(&dir);
    assert_eq!(refusal(verify_dir(dir.path())), Refusal::NoStates);
}

#[test]
fn one_hash_wrong_by_a_single_nibble_is_refused() {
    let dir = TempDir::new("nibble");
    let mut fixture = Fixture::valid();
    let mut digest = support::png_digest();
    let replacement = if digest.as_bytes()[10] == b'0' {
        '1'
    } else {
        '0'
    };
    digest.replace_range(10..11, &replacement.to_string());
    fixture.states[1].include_hash = true;
    fixture.states[1].image_sha256 = digest.clone();
    fixture.write(&dir);

    match refusal(verify_dir(dir.path())) {
        Refusal::ImageHashMismatch {
            state,
            expected,
            actual,
        } => {
            assert_eq!(state, "02-menu-first");
            assert_eq!(expected, digest);
            assert_eq!(actual, support::png_digest());
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_missing_screenshot_is_refused() {
    let dir = TempDir::new("missing-image");
    let fixture = Fixture::valid();
    fixture.write(&dir);
    dir.remove("02-menu-first.png");

    match refusal(verify_dir(dir.path())) {
        Refusal::MissingImage { state, path, .. } => {
            assert_eq!(state, "02-menu-first");
            assert_eq!(path, "02-menu-first.png");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_directory_named_as_a_screenshot_is_refused() {
    let dir = TempDir::new("directory-image");
    let mut fixture = Fixture::valid();
    fixture.states.truncate(1);
    fixture.state_count = 1;
    fixture.states[0].screenshot = "shots".to_string();
    fixture.write(&dir);
    dir.remove("shots");
    std::fs::create_dir(dir.path().join("shots")).unwrap();

    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::MissingImage { .. }
    ));
}

#[test]
fn a_build_sha_that_is_not_40_hex_is_refused() {
    let dir = TempDir::new("build-sha");
    let mut fixture = Fixture::valid();
    fixture.git_sha = "0123456789abcdef".to_string();
    fixture.write(&dir);
    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::InvalidBuildSha { .. }
    ));

    let mut fixture = Fixture::valid();
    fixture.git_sha = "g".repeat(40);
    dir.write("manifest.json", fixture.render().as_bytes());
    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::InvalidBuildSha { .. }
    ));
}

#[test]
fn a_binary_digest_that_is_not_64_hex_is_refused() {
    let dir = TempDir::new("binary-sha");
    let mut fixture = Fixture::valid();
    fixture.binary_sha256 = "a".repeat(63);
    fixture.write(&dir);
    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::InvalidBinarySha256 { .. }
    ));
}

#[test]
fn an_image_digest_that_is_not_64_hex_is_refused() {
    let dir = TempDir::new("image-sha");
    let mut fixture = Fixture::valid();
    fixture.states[0].include_hash = true;
    fixture.states[0].image_sha256 = "xyz".to_string();
    fixture.write(&dir);
    match refusal(verify_dir(dir.path())) {
        Refusal::InvalidImageSha256 { state, value } => {
            assert_eq!(state, "01-default-desktop");
            assert_eq!(value, "xyz");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn duplicate_state_names_are_refused() {
    let dir = TempDir::new("duplicate-state");
    let mut fixture = Fixture::valid();
    fixture.states[1].name = fixture.states[0].name.clone();
    fixture.write(&dir);
    match refusal(verify_dir(dir.path())) {
        Refusal::DuplicateState { name } => assert_eq!(name, "01-default-desktop"),
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_state_count_that_disagrees_is_refused() {
    let dir = TempDir::new("count");
    let mut fixture = Fixture::valid();
    fixture.state_count = 3;
    fixture.write(&dir);
    assert_eq!(
        refusal(verify_dir(dir.path())),
        Refusal::StateCountMismatch {
            declared: 3,
            actual: 2
        }
    );
}

#[test]
fn an_incomplete_capture_is_refused() {
    let dir = TempDir::new("incomplete");
    let mut fixture = Fixture::valid();
    fixture.complete = false;
    fixture.write(&dir);
    assert_eq!(
        refusal(verify_dir(dir.path())),
        Refusal::CaptureIncomplete {
            complete: false,
            exit_code: 0
        }
    );

    let mut fixture = Fixture::valid();
    fixture.exit_code = 2;
    dir.write("manifest.json", fixture.render().as_bytes());
    assert_eq!(
        refusal(verify_dir(dir.path())),
        Refusal::CaptureIncomplete {
            complete: true,
            exit_code: 2
        }
    );
}

#[test]
fn owner_visual_approval_is_refused_with_the_reason() {
    let dir = TempDir::new("owner-approval");
    let mut fixture = Fixture::valid();
    fixture
        .extra_top
        .push(("owner_visual_approval".to_string(), "true".to_string()));
    fixture.write(&dir);

    let verdict = verify_dir(dir.path());
    match refusal(verdict.clone()) {
        Refusal::OwnerApprovalClaimed { field } => {
            assert_eq!(field, "owner_visual_approval");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
    let text = verdict.to_string();
    assert!(text.contains("a machine cannot grant"), "{text}");
    assert!(verdict.refusal().unwrap().is_approval_claim());
}

#[test]
fn release_approval_is_refused_nested_or_not() {
    let dir = TempDir::new("release-approval");
    let mut fixture = Fixture::valid();
    fixture
        .extra_top
        .push(("release_approval".to_string(), "true".to_string()));
    fixture.write(&dir);
    match refusal(verify_dir(dir.path())) {
        Refusal::ReleaseApprovalClaimed { field } => assert_eq!(field, "release_approval"),
        other => panic!("unexpected refusal: {other:?}"),
    }

    let mut fixture = Fixture::valid();
    fixture
        .extra_build
        .push(("release_approved".to_string(), "true".to_string()));
    dir.write("manifest.json", fixture.render().as_bytes());
    match refusal(verify_dir(dir.path())) {
        Refusal::ReleaseApprovalClaimed { field } => assert_eq!(field, "build.release_approved"),
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn an_approvals_object_claiming_owner_approval_is_refused() {
    let dir = TempDir::new("approvals-object");
    let mut fixture = Fixture::valid();
    fixture
        .extra_top
        .push(("approvals".to_string(), r#"{"owner": true}"#.to_string()));
    fixture.write(&dir);
    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::OwnerApprovalClaimed { .. }
    ));
}

#[test]
fn an_unknown_or_mistyped_field_is_refused_by_the_schema() {
    let dir = TempDir::new("unknown-field");
    let mut fixture = Fixture::valid();
    fixture
        .extra_top
        .push(("approval_notes".to_string(), "\"none\"".to_string()));
    fixture.write(&dir);
    match refusal(verify_dir(dir.path())) {
        Refusal::InvalidManifest(ManifestError::UnknownField { field }) => {
            assert_eq!(field, "approval_notes");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }

    let mut fixture = Fixture::valid();
    fixture.complete = false;
    let text = fixture
        .render()
        .replace(r#""complete": false"#, r#""complete": "no""#);
    match refusal(verify_bytes(dir.path(), text.as_bytes())) {
        Refusal::InvalidManifest(ManifestError::WrongType { field, .. }) => {
            assert_eq!(field, "complete");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_manifest_without_declared_digests_still_checks_png_structure() {
    // This is what the capture script actually writes: no `image_sha256`.
    // Removing the bytes is still refused, because structure is verified even
    // when no digest is declared.
    let dir = TempDir::new("no-declared-digest");
    let fixture = Fixture::valid();
    fixture.write(&dir);
    assert_eq!(
        verify_dir(dir.path()),
        Verdict::Verified {
            states: 2,
            declared_digests: 0
        }
    );

    let truncated = &PNG[..40];
    dir.write("01-default-desktop.png", truncated);
    match refusal(verify_dir(dir.path())) {
        Refusal::ImageNotPng { state, .. } => assert_eq!(state, "01-default-desktop"),
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_single_flipped_byte_in_one_image_is_refused() {
    let dir = TempDir::new("flipped-byte");
    let mut fixture = Fixture::valid();
    let mut damaged = PNG.to_vec();
    // Flip one bit inside the IDAT payload: the chunk CRC no longer matches,
    // so the image is refused on structure even without a declared digest.
    damaged[45] ^= 0x01;
    fixture.write(&dir);
    dir.write("02-menu-first.png", &damaged);

    match refusal(verify_dir(dir.path())) {
        Refusal::ImageNotPng { state, detail } => {
            assert_eq!(state, "02-menu-first");
            assert!(detail.contains("png_crc_mismatch"), "{detail}");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }

    // With a declared digest the same file is also a hash mismatch; the
    // structural refusal is reported first because it is the stronger claim.
    fixture.states[1].include_hash = true;
    fixture.states[1].image_sha256 = support::png_digest();
    dir.write("manifest.json", fixture.render().as_bytes());
    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::ImageNotPng { .. }
    ));
}

#[test]
fn a_valid_png_swapped_for_another_is_caught_by_the_declared_digest() {
    let dir = TempDir::new("swapped-png");
    let mut fixture = Fixture::valid();
    fixture.states[1].include_hash = true;
    fixture.states[1].image_sha256 = support::png_digest();
    fixture.write(&dir);
    dir.write("02-menu-first.png", support::PNG_RED);

    match refusal(verify_dir(dir.path())) {
        Refusal::ImageHashMismatch {
            state,
            expected,
            actual,
        } => {
            assert_eq!(state, "02-menu-first");
            assert_eq!(expected, support::png_digest());
            assert_eq!(
                actual,
                canopy_evidence::sha256::hex_digest(support::PNG_RED)
            );
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn more_than_ten_thousand_array_elements_are_refused() {
    let dir = TempDir::new("array-limit");
    let mut windows = Vec::new();
    for index in 0..=canopy_evidence::json::MAX_ARRAY_ELEMENTS {
        windows.push(format!("\"w{index}\""));
    }
    let text = format!(
        r#"{{"schema": "{}", "states": [{{"name": "a", "trigger": "t", "screenshot": "a.png", "window_list": [{}]}}]}}"#,
        canopy_evidence::SCHEMA,
        windows.join(",")
    );
    match refusal(verify_bytes(dir.path(), text.as_bytes())) {
        Refusal::MalformedJson(JsonError::TooManyArrayElements { limit }) => {
            assert_eq!(limit, canopy_evidence::json::MAX_ARRAY_ELEMENTS);
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn the_manifest_shape_the_capture_script_writes_is_accepted() {
    // Field-for-field what `write_manifest` in
    // tools/qa/capture_classic_acceptance.sh emits: schema, generated_utc,
    // complete, exit_code, build, guest, artifacts, state_count and states
    // whose entries carry name, trigger, captured_utc, screenshot and
    // window_list — and no per-state digest.
    let dir = TempDir::new("writer-shape");
    let fixture = Fixture::valid();
    fixture.write(&dir);
    let text = fixture.render();
    for field in [
        "\"schema\"",
        "\"generated_utc\"",
        "\"complete\"",
        "\"exit_code\"",
        "\"build\"",
        "\"git_sha\"",
        "\"binary\"",
        "\"binary_sha256\"",
        "\"workdir\"",
        "\"enable_system_apps\"",
        "\"guest\"",
        "\"artifacts\"",
        "\"run_log\"",
        "\"state_count\"",
        "\"states\"",
        "\"name\"",
        "\"trigger\"",
        "\"captured_utc\"",
        "\"screenshot\"",
        "\"window_list\"",
    ] {
        assert!(text.contains(field), "fixture is missing {field}: {text}");
    }
    assert!(!text.contains("image_sha256"), "the writer emits no digest");
    assert!(verify_dir(dir.path()).is_verified());
}

#[test]
fn a_wrong_schema_is_refused() {
    let dir = TempDir::new("schema");
    let mut fixture = Fixture::valid();
    fixture.schema = "canopy.classic.acceptance/2".to_string();
    fixture.write(&dir);
    assert!(matches!(
        refusal(verify_dir(dir.path())),
        Refusal::InvalidManifest(ManifestError::SchemaMismatch { .. })
    ));
}

#[test]
fn a_state_name_that_is_a_path_is_refused() {
    let dir = TempDir::new("state-name");
    let mut fixture = Fixture::valid();
    fixture.states[0].name = "a/b".to_string();
    fixture.write(&dir);
    match refusal(verify_dir(dir.path())) {
        Refusal::InvalidStateName { name, reason } => {
            assert_eq!(name, "a/b");
            assert_eq!(reason, "slash");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_missing_run_log_is_refused() {
    let dir = TempDir::new("run-log");
    let fixture = Fixture::valid();
    fixture.write(&dir);
    dir.remove("run.log");
    match refusal(verify_dir(dir.path())) {
        Refusal::MissingArtifact { path, .. } => assert_eq!(path, "run.log"),
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn garbage_with_a_matching_hash_is_still_not_a_png() {
    let dir = TempDir::new("garbage");
    let mut fixture = Fixture::valid();
    fixture.states.truncate(1);
    fixture.state_count = 1;
    let garbage = b"definitely not a png".to_vec();
    fixture.states[0].include_hash = true;
    fixture.states[0].image_sha256 = canopy_evidence::sha256::hex_digest(&garbage);
    fixture.write(&dir);
    dir.write("01-default-desktop.png", &garbage);

    match refusal(verify_dir(dir.path())) {
        Refusal::ImageNotPng { detail, .. } => {
            assert!(detail.contains("png_"), "{detail}");
        }
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn a_missing_manifest_file_or_a_file_as_root_is_refused() {
    let dir = TempDir::new("no-manifest");
    match refusal(verify_dir(dir.path())) {
        Refusal::Io { path, .. } => assert!(path.ends_with("manifest.json"), "{path}"),
        other => panic!("unexpected refusal: {other:?}"),
    }

    let not_a_dir = dir.write("plain.txt", b"x");
    match refusal(verify_dir(&not_a_dir)) {
        Refusal::NotADirectory { .. } => {}
        other => panic!("unexpected refusal: {other:?}"),
    }

    // This refusal also covers a root that is not there at all; the sentence
    // must not claim an absent root is a file.
    let missing = dir.path().join("no-such-capture-dir");
    let refusal = refusal(verify_dir(&missing));
    let text = refusal.to_string();
    assert!(text.contains("does not exist"), "{text}");
}

#[test]
fn an_oversized_manifest_is_refused_before_parsing() {
    let dir = TempDir::new("oversized");
    let bytes = vec![b' '; (canopy_evidence::MAX_MANIFEST_BYTES + 1) as usize];
    assert_eq!(
        refusal(verify_bytes(dir.path(), &bytes)),
        Refusal::ManifestTooLarge {
            bytes: canopy_evidence::MAX_MANIFEST_BYTES + 1,
            limit: canopy_evidence::MAX_MANIFEST_BYTES
        }
    );
}

#[test]
fn a_symlinked_screenshot_outside_the_directory_is_refused() {
    // Creating symlinks on Windows needs a privilege the test host may lack;
    // when it is available the canonical containment check must refuse, and
    // when it is not the test is skipped rather than asserted vacuously.
    let dir = TempDir::new("symlink");
    let outside = TempDir::new("symlink-target");
    outside.write("outside.png", PNG);
    let mut fixture = Fixture::valid();
    fixture.states.truncate(1);
    fixture.state_count = 1;
    fixture.states[0].screenshot = "link.png".to_string();
    fixture.write(&dir);
    dir.remove("link.png");

    #[cfg(unix)]
    {
        std::os::unix::fs::symlink(
            outside.path().join("outside.png"),
            dir.path().join("link.png"),
        )
        .unwrap();
    }
    #[cfg(windows)]
    {
        if std::os::windows::fs::symlink_file(
            outside.path().join("outside.png"),
            dir.path().join("link.png"),
        )
        .is_err()
        {
            return;
        }
    }
    match refusal(verify_dir(dir.path())) {
        Refusal::PathEscape { reason, .. } => assert_eq!(reason, "outside_root"),
        other => panic!("unexpected refusal: {other:?}"),
    }
}

#[test]
fn every_refusal_has_a_stable_code() {
    for (refusal, code) in [
        (Refusal::NoStates, "no_states"),
        (
            Refusal::OwnerApprovalClaimed {
                field: "x".to_string(),
            },
            "owner_approval_claimed",
        ),
        (
            Refusal::StateCountMismatch {
                declared: 2,
                actual: 1,
            },
            "state_count_mismatch",
        ),
    ] {
        assert_eq!(refusal.code(), code);
        assert!(!refusal.to_string().is_empty());
    }
}

#[test]
fn build_and_state_fixtures_render_expected_values() {
    let fixture = Fixture::valid();
    let text = fixture.render();
    assert!(text.contains(GIT_SHA));
    assert!(!text.contains(&support::png_digest()));
    let mut with_digest = Fixture::valid();
    with_digest.states[0].include_hash = true;
    assert!(with_digest.render().contains(&support::png_digest()));
    let mut state = StateFixture::new("x");
    state.window_list.clear();
    assert!(state.screenshot.ends_with(".png"));
}
