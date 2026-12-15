//! The gate that keeps the Rust activation table honest while Python still owns
//! the click.
//!
//! Two kinds of proof live here, and they answer different questions.
//!
//! *Source parity* reads the files that are still authoritative -
//! `canopy_features/dock/dock_activation_outcome.py` and
//! `prototype/classic/DockRefusalText.cpp` - and compares their declared
//! vocabulary and their sentences to this crate's. Nothing is compared to a
//! restated copy: the Python and the C++ are parsed, so changing either without
//! this crate is a red test.
//!
//! *Executed parity* runs the Python table itself over every world this table
//! can express and compares the intent, the token, the line, the sentence, the
//! companion log and the window it names, case by case. A sentence that reads
//! the same but is chosen on a different branch is invisible to a source scan
//! and caught here.
//!
//! The oracle is the Python module, so the test fails - loudly, not by
//! skipping - when there is no interpreter to run it with. A skipped parity
//! test is a claim nobody checked.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use canopy_launch::{
    activation_plan, surface, ActivationError, Cause, Intent, Surface, ACTIVATION_TILES,
};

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
    text.replace("\r\n", "\n")
}

/// Every double-quoted literal in `text`, in order.
fn quoted(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut rest = text;
    while let Some(open) = rest.find('"') {
        let after = &rest[open + 1..];
        let Some(close) = after.find('"') else {
            break;
        };
        out.push(after[..close].to_string());
        rest = &after[close + 1..];
    }
    out
}

/// The text between `start` and `end`, both markers included.
fn between<'a>(source: &'a str, start: &str, end: &str) -> &'a str {
    let begin = source
        .find(start)
        .unwrap_or_else(|| panic!("the source no longer contains {start:?}"));
    let tail = &source[begin..];
    let stop = tail
        .find(end)
        .unwrap_or_else(|| panic!("{start:?} no longer closes with {end:?}"));
    &tail[..stop + end.len()]
}

/// The Python module that owns the click today, with its adjacent string
/// literals joined.
///
/// The module writes long sentences as implicit concatenations split over two
/// source lines (`facts.tile + " cannot be launched: system app "` /
/// `"launching is off in this session"`). A reader sees one sentence; a naive
/// `contains` sees two fragments. Joining the literals makes the source scan
/// read the file the way Python does.
fn python_table() -> String {
    join_literals(&read("canopy_features/dock/dock_activation_outcome.py"))
}

/// Remove the whitespace between a closing quote and the next opening quote.
///
/// Python joins adjacent literals across a line break, so the shell's own
/// sentences are written as two fragments in the source. This drops the closing
/// quote, the newline and the opening quote, which is exactly the join Python
/// performs. It is a textual scan on purpose: a quote-counting state machine
/// would have to understand the module docstring, which quotes sentences too.
fn join_literals(source: &str) -> String {
    let mut out = String::with_capacity(source.len());
    let mut rest = source;
    while let Some(quote) = rest.find('"') {
        let after = &rest[quote + 1..];
        let gap = after.len() - after.trim_start().len();
        if after[..gap].contains('\n') && after[gap..].starts_with('"') {
            out.push_str(&rest[..quote]);
            rest = &after[gap + 1..];
        } else {
            out.push_str(&rest[..=quote]);
            rest = after;
        }
    }
    out.push_str(rest);
    out
}

#[test]
fn the_tile_list_and_surfaces_are_the_python_tables() {
    let python = python_table();
    let tiles = quoted(between(&python, "TILES = (", ")"));
    let rust: Vec<String> = ACTIVATION_TILES
        .iter()
        .map(|tile| (*tile).to_string())
        .collect();
    assert_eq!(rust, tiles, "the activation tile list moved in Python");

    let surfaces = between(&python, "SURFACES = MappingProxyType({", "})");
    let pairs = quoted(surfaces);
    // `{"Browser": "app", ...}` flattens to alternating name/surface literals.
    assert_eq!(
        pairs.len() % 2,
        0,
        "surfaces did not parse as pairs: {pairs:?}"
    );
    for pair in pairs.chunks(2) {
        let (tile, expected) = (&pair[0], &pair[1]);
        let rust = match surface(tile) {
            Some(Surface::App) => "app",
            Some(Surface::Preview) => "preview",
            Some(Surface::Panel) => "panel",
            Some(Surface::Location) => "location",
            None => panic!("{tile} is a Python dock tile with no Rust surface"),
        };
        assert_eq!(&rust, expected, "{tile} has a different surface in Rust");
    }
}

#[test]
fn every_refusal_reason_is_the_python_reason_vocabulary() {
    let python = python_table();
    let declared = quoted(between(&python, "REASONS = frozenset({", "})"));

    // Every cause the fold can produce must name a reason Python declares, so
    // a token this crate invents cannot pass the source gate.
    let causes = all_causes();
    for cause in causes {
        assert!(
            declared.iter().any(|reason| reason == cause.reason()),
            "cause {:?} answers {:?}, which is not in the Python REASONS set",
            cause,
            cause.reason()
        );
    }

    // And the bare outcomes are the Python tuple.
    let bare = quoted(between(&python, "BARE_OUTCOMES = (", ")"));
    for token in ["launched", "focused", "preview", "panel", "requested"] {
        assert!(
            bare.iter().any(|value| value == token),
            "{token} is not a bare outcome in the Python table"
        );
    }

    // `PREVIEW_STATES` is the two words a preview may report.
    let states = quoted(between(&python, "PREVIEW_STATES = (", ")"));
    assert_eq!(states, vec!["opened".to_string(), "closed".to_string()]);
}

#[test]
fn every_activation_sentence_is_the_text_python_and_the_composer_write() {
    let python = python_table();
    let cpp = read("prototype/classic/DockRefusalText.cpp");
    // The causes the compiled composer renders. The three in-window causes
    // (no preview, no panel target, no Trash folder) and the launch-verification
    // refusal (`launch_unverified`) are Python-only: the compiled paths answer
    // those with their own surface text and `main.cpp`'s launch card text, and
    // never reach `activationRefusal`.
    let compiled = [
        Cause::NotInstalled,
        Cause::Hidden,
        Cause::LaunchRefused,
        Cause::LauncherDisabledWhileRunning,
        Cause::LauncherDisabledWhileStopped,
        Cause::NoGrant,
        Cause::UnsupportedBackend,
        Cause::NoWindow,
        Cause::RaiseRefused,
        Cause::NotActive,
    ];
    for cause in all_causes() {
        let tail = cause.sentence_tail();
        // The Python source spells the Trash sentence's em dash as `\u2014`,
        // so accept the escape as the same sentence.
        let escaped = tail.replace('\u{2014}', "\\u2014");
        let in_python = python.contains(tail) || python.contains(&escaped);
        assert!(
            in_python,
            "cause {cause:?} answers {tail:?}, which the Python table does not render"
        );
        if compiled.contains(&cause) {
            assert!(
                cpp.contains(tail),
                "cause {cause:?} is composed by DockRefusalText.cpp, which no longer says {tail:?}"
            );
        }
    }
}

#[test]
fn no_two_causes_share_a_token_and_a_different_sentence() {
    // `unavailable` is the reason for two causes on purpose, and they must not
    // share a sentence: one is about the machine, the other about the attempt.
    for left in all_causes() {
        for right in all_causes() {
            if left == right {
                continue;
            }
            if left.token() == right.token() && left.reason() != "unavailable" {
                assert_eq!(
                    left.sentence_tail(),
                    right.sentence_tail(),
                    "{left:?} and {right:?} share the token {:?} but describe different things",
                    left.token()
                );
            }
        }
    }
}

/// Every cause the fold can produce, named once so each test covers the same
/// list.
fn all_causes() -> Vec<Cause> {
    vec![
        Cause::NotInstalled,
        Cause::Hidden,
        Cause::LaunchRefused,
        Cause::LaunchUnverified,
        Cause::LauncherDisabledWhileRunning,
        Cause::LauncherDisabledWhileStopped,
        Cause::NoGrant,
        Cause::UnsupportedBackend,
        Cause::NoWindow,
        Cause::RaiseRefused,
        Cause::NotActive,
        Cause::NoPreview,
        Cause::NoPanelTarget,
        Cause::NoTrashFolder,
    ]
}

/// The translator the oracle runs: it turns the same fact sheet this crate
/// parses into `ClickFacts` keywords, calls the Python table, and prints the
/// fields compared below.
///
/// It states every keyword explicitly, so no Python default is silently in
/// play on one side only. It does not re-implement any decision: the fold under
/// comparison is `dock_activation_outcome.decide` itself.
const ORACLE: &str = r##"
import sys

sys.path.insert(0, sys.argv[1])
from canopy_features.dock.dock_activation_outcome import (  # noqa: E402
    ClickFacts,
    WindowFact,
    decide,
)


def flag(value):
    if value == "yes":
        return True
    if value == "no":
        return False
    raise SystemExit("oracle: bad flag " + value)


for raw in sys.stdin.read().splitlines():
    tile, _, body = raw.partition("\t")
    kw = dict(
        installed=False,
        hidden=False,
        running=False,
        backend="xcb",
        authorised=False,
        launcher_enabled=True,
        surface_available=True,
        raise_accepted=None,
        read_back=None,
        launch_accepted=None,
        launch_observed=None,
        launch_ended=False,
        launch_unobservable=False,
        preview_visible=None,
    )
    windows = []
    for line in body.split("|"):
        if not line:
            continue
        key, _, value = line.partition("=")
        if key == "presence":
            kw["installed"] = value != "absent"
            kw["hidden"] = value == "hidden"
        elif key == "running":
            kw["running"] = flag(value)
        elif key == "authorised":
            kw["authorised"] = flag(value)
        elif key == "backend":
            kw["backend"] = value
        elif key == "launcher":
            kw["launcher_enabled"] = value == "on"
        elif key == "surface":
            kw["surface_available"] = value == "ready"
        elif key == "raise":
            kw["raise_accepted"] = (
                None if value == "unattempted" else value == "accepted"
            )
        elif key == "read_back":
            kw["read_back"] = (
                None if value == "unobserved" else value == "matched"
            )
        elif key == "launch":
            kw["launch_accepted"] = (
                None if value == "unattempted" else value == "accepted"
            )
        elif key == "launch_observation":
            # One closed fact for Python's three launch-observation fields.
            # `unobserved` covers both None and an explicit False in the table.
            if value == "started":
                kw["launch_observed"] = True
            elif value == "unobserved":
                kw["launch_observed"] = None
            elif value == "ended":
                kw["launch_ended"] = True
            elif value == "unobservable":
                kw["launch_unobservable"] = True
            else:
                raise SystemExit("oracle: bad launch observation " + value)
        elif key == "preview":
            kw["preview_visible"] = (
                None if value == "unobserved" else value == "opened"
            )
        elif key == "window":
            parts = value.split(":")
            parts += [""] * (4 - len(parts))
            parts = ["" if part == "-" else part for part in parts]
            windows.append(
                WindowFact(int(parts[0]), parts[1], parts[2], parts[3])
            )
        else:
            raise SystemExit("oracle: unknown key " + key)
    try:
        outcome = decide(ClickFacts(tile=tile, windows=tuple(windows), **kw))
    except Exception as err:  # noqa: BLE001 - the type is the answer
        print("ERR\t" + type(err).__name__)
        continue
    print(
        "\t".join(
            [
                "OK",
                outcome.intent,
                outcome.token,
                outcome.line,
                outcome.message,
                outcome.focus_log,
                str(outcome.window_id),
                outcome.verification or "-",
                outcome.detail or "-",
            ]
        )
    )
"##;

/// The Python interpreter that will run the oracle.
fn interpreter() -> String {
    for candidate in ["python3", "python"] {
        if Command::new(candidate)
            .arg("-c")
            .arg("import sys")
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .is_ok_and(|status| status.success())
        {
            return candidate.to_string();
        }
    }
    panic!(
        "no python3 on PATH: the differential parity test cannot run its oracle. \
         This is a failure, not a skip - a parity claim nobody checked is not a claim."
    );
}

/// One row of the corpus: a tile and the sheet stating its facts.
fn corpus() -> Vec<(String, String)> {
    const PRESENCES: [&str; 3] = ["absent", "hidden", "visible"];
    const BOOLS: [&str; 2] = ["yes", "no"];
    const BACKENDS: [&str; 3] = ["xcb", "wayland", "headless"];
    const RAISES: [&str; 3] = ["unattempted", "accepted", "refused"];
    const READ_BACKS: [&str; 3] = ["unobserved", "matched", "mismatched"];
    const LAUNCHES: [&str; 3] = ["unattempted", "accepted", "refused"];
    const OBSERVATIONS: [&str; 4] = ["unobserved", "started", "ended", "unobservable"];

    let mut cases = Vec::new();
    for tile in ["Browser", "Mail"] {
        // The window worlds: none, the tile's own, another app's, both, and an
        // unattributed row that still carries evidence.
        let windows: [String; 5] = [
            String::new(),
            format!("window=7:{tile}"),
            "window=9:Terminal".to_string(),
            format!("window=7:{tile}\nwindow=9:Terminal"),
            "window=12::Browser:Mail".to_string(),
        ];
        for presence in PRESENCES {
            for running in BOOLS {
                for backend in BACKENDS {
                    for authorised in BOOLS {
                        for launcher in ["on", "off"] {
                            for raise in RAISES {
                                for read_back in READ_BACKS {
                                    for launch in LAUNCHES {
                                        for observation in OBSERVATIONS {
                                            for window in &windows {
                                                let mut facts = vec![
                                                    format!("presence={presence}"),
                                                    format!("running={running}"),
                                                    format!("backend={backend}"),
                                                    format!("authorised={authorised}"),
                                                    format!("launcher={launcher}"),
                                                    format!("raise={raise}"),
                                                    format!("read_back={read_back}"),
                                                    format!("launch={launch}"),
                                                    format!("launch_observation={observation}"),
                                                ];
                                                if !window.is_empty() {
                                                    facts.push(window.clone());
                                                }
                                                cases.push((tile.to_string(), facts.join("\n")));
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    // The three in-window surfaces: the tiles that never reach the intent gate.
    for tile in ["Files", "Settings", "Trash"] {
        for surface in ["ready", "unavailable"] {
            for preview in ["unobserved", "opened", "closed"] {
                for running in BOOLS {
                    for launcher in ["on", "off"] {
                        let facts = format!(
                            "surface={surface}\npreview={preview}\nrunning={running}\nlauncher={launcher}"
                        );
                        cases.push((tile.to_string(), facts));
                    }
                }
            }
        }
    }
    cases
}

/// The oracle's answer for one case, in the fields compared below.
struct Answer {
    intent: String,
    token: String,
    line: String,
    message: String,
    focus_log: String,
    window_id: u32,
    verification: String,
    detail: String,
}

impl Answer {
    fn from_line(line: &str) -> Option<Self> {
        let fields: Vec<&str> = line.split('\t').collect();
        if fields.first() != Some(&"OK") || fields.len() != 9 {
            return None;
        }
        Some(Answer {
            intent: fields[1].to_string(),
            token: fields[2].to_string(),
            line: fields[3].to_string(),
            message: fields[4].to_string(),
            focus_log: fields[5].to_string(),
            window_id: fields[6].parse().expect("the oracle prints a window id"),
            verification: fields[7].to_string(),
            detail: fields[8].to_string(),
        })
    }
}

#[test]
fn the_python_table_and_this_crate_decide_every_world_the_same_way() {
    let cases = corpus();
    // 2 application tiles x 3 x 2 x 3 x 2 x 2 x 3 x 3 x 3 x 4 observation
    // worlds x 5 window worlds, plus 3 surface tiles x 2 x 3 x 2 x 2. The
    // exact number is asserted so a loop that silently stops enumerating is a
    // red test, not a smaller corpus nobody notices.
    assert_eq!(
        cases.len(),
        77_832,
        "the corpus is not the documented enumeration"
    );

    let mut input = String::with_capacity(cases.len() * 64);
    for (tile, sheet) in &cases {
        input.push_str(tile);
        input.push('\t');
        // One case per line: the sheet's own newlines travel as '|'.
        input.push_str(&sheet.replace('\n', "|"));
        input.push('\n');
    }

    let mut child = Command::new(interpreter())
        .arg("-B")
        .arg("-S")
        .arg("-c")
        .arg(ORACLE)
        .arg(repo_root())
        .env("PYTHONIOENCODING", "utf-8")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("the oracle could not be started");
    child
        .stdin
        .take()
        .expect("stdin is piped")
        .write_all(input.as_bytes())
        .expect("the corpus could not be written to the oracle");
    let output = child.wait_with_output().expect("the oracle did not finish");
    assert!(
        output.status.success(),
        "the oracle exited {:?}: {}",
        output.status.code(),
        String::from_utf8_lossy(&output.stderr)
    );
    let stdout = String::from_utf8(output.stdout).expect("the oracle prints UTF-8");
    let answers: Vec<&str> = stdout.lines().collect();
    assert_eq!(
        answers.len(),
        cases.len(),
        "the oracle answered {} of {} cases",
        answers.len(),
        cases.len()
    );

    let mut errors = 0usize;
    for ((tile, sheet), answer) in cases.iter().zip(&answers) {
        let ours = activation_plan(tile, sheet);
        let theirs = Answer::from_line(answer);
        match (ours, theirs) {
            (Ok(plan), Some(they)) => {
                assert_eq!(
                    plan.intent().name(),
                    they.intent,
                    "{tile} {sheet:?}: intent"
                );
                assert_eq!(plan.token(), they.token, "{tile} {sheet:?}: token");
                assert_eq!(plan.line(), they.line, "{tile} {sheet:?}: line");
                assert_eq!(plan.sentence(), they.message, "{tile} {sheet:?}: sentence");
                assert_eq!(
                    plan.focus_log(),
                    they.focus_log,
                    "{tile} {sheet:?}: companion log"
                );
                assert_eq!(
                    plan.window_id(),
                    they.window_id,
                    "{tile} {sheet:?}: window id"
                );
                assert_eq!(
                    plan.verification().map_or("-", |basis| basis.name()),
                    they.verification,
                    "{tile} {sheet:?}: verification"
                );
                assert_eq!(
                    plan.detail().unwrap_or("-"),
                    they.detail,
                    "{tile} {sheet:?}: preview direction"
                );
            }
            (Err(ours), None) => {
                // Both refused the input. The error vocabularies are different
                // by design; what matters is that neither invented an outcome.
                assert!(
                    answer.starts_with("ERR\t"),
                    "{tile} {sheet:?}: Rust refused with {ours:?} but the oracle answered {answer:?}"
                );
                errors += 1;
            }
            (Ok(plan), None) => panic!(
                "{tile} {sheet:?}: the Python table refused this input and Rust answered {:?}",
                plan.token()
            ),
            (Err(err), Some(they)) => panic!(
                "{tile} {sheet:?}: Rust refused with {err:?} and the Python table answered {:?}",
                they.token
            ),
        }
    }
    // The corpus must exercise the refusal side, or "both refuse" could be
    // satisfied by refusing everything.
    assert!(
        errors > 0,
        "no case in the corpus was refused by both sides; the error arm is untested"
    );
}

#[test]
fn the_error_vocabulary_covers_every_way_a_click_cannot_decide() {
    // The three required facts, one at a time, on the branch that needs them.
    let missing = [
        ("Mail", "presence=visible", ActivationError::LaunchNotStated),
        (
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser",
            ActivationError::RaiseNotStated,
        ),
        ("Files", "", ActivationError::PreviewNotStated),
    ];
    for (tile, sheet, expected) in missing {
        assert_eq!(
            activation_plan(tile, sheet).expect_err("a required fact is missing"),
            expected
        );
    }
    // The intent gate's own vocabulary, for a reader who came looking for it.
    assert_eq!(Intent::Focus.name(), "FOCUS");
    assert_eq!(Intent::Ignore.name(), "IGNORE");
}
