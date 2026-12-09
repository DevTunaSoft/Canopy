//! Shared parsing for the differential fixtures.
//!
//! The fixtures are produced by running the Python modules over generated input
//! and are committed under `tests/vectors/`. Each line is tab-separated; fields
//! use `escape` so an identifier can never collide with a separator.
#![allow(dead_code)]

use canopy_contracts::focus_order::{Command, FocusContractError, FocusTarget, FocusView};
use canopy_contracts::pinned_items::PinOperation;
use canopy_contracts::running_indicators::{AppEvent, AppExited, AppStarted, IndicatorState};

/// Decodes one escaped field.
#[must_use]
pub fn unescape(text: &str) -> String {
    let mut out = String::new();
    let mut chars = text.chars();
    while let Some(c) = chars.next() {
        if c != '\\' {
            out.push(c);
            continue;
        }
        match chars.next() {
            Some('\\') => out.push('\\'),
            Some('p') => out.push('|'),
            Some('t') => out.push('~'),
            Some('s') => out.push(';'),
            Some('g') => out.push('>'),
            Some('c') => out.push(':'),
            Some('m') => out.push(','),
            Some('w') => out.push(' '),
            Some('T') => out.push('\t'),
            Some('n') => out.push('\n'),
            Some(other) => {
                out.push('\\');
                out.push(other);
            }
            None => out.push('\\'),
        }
    }
    out
}

/// The tab-separated fields of one fixture line.
#[must_use]
pub fn fields(line: &str) -> Vec<&str> {
    line.split('\t').collect()
}

/// The fixture lines, without blank lines.
#[must_use]
pub fn rows(text: &str) -> Vec<&str> {
    text.lines()
        .filter(|line| !line.trim().is_empty())
        .collect()
}

/// Parses a focus fixture shape: `view(|view)*`, or `-` for no views.
///
/// A view is `name~initial~wraps~modal~targets`; targets are `;`-separated
/// `name` or `name:0` (disabled); `-` means none.
pub fn parse_views(shape: &str) -> Result<Vec<FocusView>, FocusContractError> {
    if shape == "-" {
        return Ok(Vec::new());
    }
    let mut views = Vec::new();
    for chunk in shape.split('|') {
        let parts: Vec<&str> = chunk.split('~').collect();
        assert_eq!(parts.len(), 5, "view spec needs 5 fields: {chunk}");
        let name = unescape(parts[0]);
        let initial = if parts[1] == "-" {
            None
        } else {
            Some(unescape(parts[1]))
        };
        let wraps = parts[2] == "1";
        let modal = parts[3] == "1";
        let mut targets = Vec::new();
        if parts[4] != "-" {
            for spec in parts[4].split(';') {
                match spec.split_once(':') {
                    Some((target_name, "0")) => {
                        targets.push(FocusTarget::new(&unescape(target_name))?.disabled());
                    }
                    Some((_target_name, other)) => panic!("unknown target flag {other}"),
                    None => targets.push(FocusTarget::new(&unescape(spec))?),
                }
            }
        }
        views.push(FocusView::new(
            &name,
            targets,
            initial.as_deref(),
            wraps,
            modal,
        )?);
    }
    Ok(views)
}

/// Parses a command list: space-separated tokens, or `-` for none.
#[must_use]
pub fn parse_commands(text: &str) -> Vec<Command<'static>> {
    if text == "-" {
        return Vec::new();
    }
    text.split(' ')
        .map(|token| match token {
            "next" => Command::Next,
            "previous" => Command::Previous,
            "initial" => Command::Initial,
            "pop" => Command::Pop,
            other => match other.split_once(':') {
                Some(("base", name)) => {
                    Command::SetBase(Box::leak(unescape(name).into_boxed_str()))
                }
                Some(("push", name)) => Command::Push(Box::leak(unescape(name).into_boxed_str())),
                _ => panic!("unknown command {other}"),
            },
        })
        .collect()
}

/// Parses a rendered trace into the shape `deterministic_trace` returns.
#[must_use]
pub fn parse_trace(text: &str) -> Vec<Option<(String, String)>> {
    if text == "-" {
        return Vec::new();
    }
    text.split(' ')
        .map(|token| {
            if token == "none" {
                return None;
            }
            let (view, target) = token.split_once('>').expect("trace token has view>target");
            Some((unescape(view), unescape(target)))
        })
        .collect()
}

/// Parses a comma-separated identifier list, or `-` for none.
#[must_use]
pub fn parse_ids(text: &str) -> Vec<String> {
    if text == "-" {
        return Vec::new();
    }
    text.split(',').map(unescape).collect()
}

/// Parses a `;`-separated pinned-operation batch, or `-` for none.
#[must_use]
pub fn parse_pin_operations(text: &str) -> Vec<PinOperation> {
    if text == "-" {
        return Vec::new();
    }
    text.split(';')
        .map(|token| {
            let parts: Vec<&str> = token.split(':').collect();
            match parts[0] {
                "add" => PinOperation::Add {
                    app_id: unescape(parts[1]),
                },
                "remove" => PinOperation::Remove {
                    app_id: unescape(parts[1]),
                },
                "move" => PinOperation::Move {
                    app_id: unescape(parts[1]),
                    target_index: parts[2].parse().expect("move index is an integer"),
                },
                other => panic!("unknown pin operation {other}"),
            }
        })
        .collect()
}

/// Parses `pid:app` pairs, or `-` for none.
#[must_use]
pub fn parse_owners(text: &str) -> Vec<(i64, String)> {
    if text == "-" {
        return Vec::new();
    }
    text.split(',')
        .map(|token| {
            let (pid, app) = token.split_once(':').expect("owner is pid:app");
            (pid.parse().expect("pid is an integer"), unescape(app))
        })
        .collect()
}

/// Parses a `;`-separated event batch, or `-` for none.
#[must_use]
pub fn parse_events(text: &str) -> Vec<AppEvent> {
    if text == "-" {
        return Vec::new();
    }
    text.split(';')
        .map(|token| {
            let parts: Vec<&str> = token.split(':').collect();
            assert_eq!(parts.len(), 4, "event needs 4 fields: {token}");
            let sequence: i64 = parts[0].parse().expect("sequence is an integer");
            let app_id = unescape(parts[1]);
            let pid: i64 = parts[2].parse().expect("pid is an integer");
            match parts[3] {
                "start" => AppEvent::Started(
                    AppStarted::new(sequence, &app_id, pid).expect("fixture start event is valid"),
                ),
                "exit" => AppEvent::Exited(
                    AppExited::new(sequence, &app_id, pid).expect("fixture exit event is valid"),
                ),
                other => panic!("unknown event kind {other}"),
            }
        })
        .collect()
}

/// Builds a snapshot from fixture fields.
#[must_use]
pub fn state_from(sequence: i64, owners: &[(i64, String)]) -> IndicatorState {
    IndicatorState::new(sequence, owners.to_vec()).expect("fixture snapshot has unique pids")
}
