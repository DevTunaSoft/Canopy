//! The acceptance-manifest schema, as data.
//!
//! The shape is the one `tools/qa/capture_classic_acceptance.sh` writes:
//! a schema tag, a UTC timestamp, a completeness flag and exit code, a `build`
//! object (commit, binary path, binary SHA-256, workdir), an optional `guest`
//! object, optional `artifacts`, a declared `state_count`, and a `states` array
//! whose entries each carry a name, the operator trigger, the screenshot name
//! and the captured window list.
//!
//! # The image digest is optional, because the writer does not emit one
//!
//! `capture_classic_acceptance.sh` writes `"screenshot": "<name>.png"` and no
//! digest of the file. `image_sha256` is therefore **optional** here: when a
//! manifest carries it, [`crate::verify`] compares it to the SHA-256 of the
//! bytes; when it is absent, the verifier still checks that the file exists and
//! is a structurally complete PNG (chunk lengths and CRCs), but it cannot and
//! does not claim byte identity to a declared digest. The verdict reports how
//! many states carried a digest, so a caller can see which kind of check it got.
//!
//! Requiring the field would refuse every manifest the real script produces,
//! which would make the verifier useless on real evidence; inventing a field
//! and then "checking" it would be worse. The name `image_sha256` matches the
//! digest naming the writer already uses for the binary (`binary_sha256`).
//!
//! # Strictness
//!
//! Every object is closed: an unknown member is [`ManifestError::UnknownField`],
//! not ignored. A verifier that ignored unknown members could be handed
//! `"owner_visual_approval": true` inside `build` and would have no opinion
//! about it; here it is at least a refusal, and [`crate::verify`] names the
//! approval case explicitly before schema checking even starts.
//!
//! Required members are required. Optional members (`guest`, `artifacts`,
//! `states[].captured_utc`, `states[].window_list`) may be absent but not
//! mistyped.
//!
//! Types are exact: a number for a string field is a refusal, not a coercion.
//! The declared `state_count` is *not* cross-checked here — that is a verify
//! rule, so a manifest can be parsed and then refused with a named verdict.

use std::collections::BTreeMap;

use crate::json::Value;

/// The only accepted `schema` value.
pub const SCHEMA: &str = "canopy.classic.acceptance/1";

/// Maximum number of states accepted in one manifest.
///
/// The real capture set is eight states. The bound keeps a hostile manifest from
/// making the verifier stat and hash an unbounded number of files.
pub const MAX_STATES: usize = 512;

/// Why a JSON document is not a well-formed acceptance manifest.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ManifestError {
    /// The top-level value was not an object.
    RootNotObject,
    /// The `schema` member was a string but not [`SCHEMA`].
    SchemaMismatch {
        /// The value that was found.
        found: String,
    },
    /// A required member was absent.
    MissingField {
        /// Dotted path of the member, for example `build.git_sha`.
        field: String,
    },
    /// An object carried a member this schema does not define.
    UnknownField {
        /// Dotted path of the member.
        field: String,
    },
    /// A member had the wrong JSON type.
    WrongType {
        /// Dotted path of the member.
        field: String,
        /// The type the schema requires.
        expected: &'static str,
    },
    /// A numeric member was not an integer that fits the target type.
    IntegerOutOfRange {
        /// Dotted path of the member.
        field: String,
    },
    /// A numeric member was negative where only a count is meaningful.
    NegativeInteger {
        /// Dotted path of the member.
        field: String,
    },
    /// The manifest declared more than [`MAX_STATES`] entries.
    TooManyStates {
        /// The applied limit.
        limit: usize,
    },
}

impl ManifestError {
    /// A stable, lower-case reason code for logs and tests.
    #[must_use]
    pub const fn code(&self) -> &'static str {
        match self {
            Self::RootNotObject => "manifest_root_not_object",
            Self::SchemaMismatch { .. } => "manifest_schema_mismatch",
            Self::MissingField { .. } => "manifest_missing_field",
            Self::UnknownField { .. } => "manifest_unknown_field",
            Self::WrongType { .. } => "manifest_wrong_type",
            Self::IntegerOutOfRange { .. } => "manifest_integer_out_of_range",
            Self::NegativeInteger { .. } => "manifest_negative_integer",
            Self::TooManyStates { .. } => "manifest_too_many_states",
        }
    }
}

impl core::fmt::Display for ManifestError {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        match self {
            Self::RootNotObject => f.write_str("manifest root is not a JSON object"),
            Self::SchemaMismatch { found } => {
                write!(f, "manifest schema {found:?} is not {SCHEMA:?}")
            }
            Self::MissingField { field } => write!(f, "manifest is missing field {field:?}"),
            Self::UnknownField { field } => write!(f, "manifest carries unknown field {field:?}"),
            Self::WrongType { field, expected } => {
                write!(f, "manifest field {field:?} must be a {expected}")
            }
            Self::IntegerOutOfRange { field } => {
                write!(f, "manifest field {field:?} is not an integer that fits")
            }
            Self::NegativeInteger { field } => {
                write!(f, "manifest field {field:?} must not be negative")
            }
            Self::TooManyStates { limit } => {
                write!(f, "manifest declares more than {limit} states")
            }
        }
    }
}

impl std::error::Error for ManifestError {}

/// The `build` object: which commit and binary produced the screenshots.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Build {
    /// The guest checkout's `git rev-parse HEAD`.
    pub git_sha: String,
    /// The guest binary path, as the guest saw it. Informational: the file is
    /// not on the verifier's host.
    pub binary: String,
    /// The SHA-256 of the guest binary's bytes.
    pub binary_sha256: String,
    /// The guest workdir the binary ran from. Informational, like `binary`.
    pub workdir: String,
    /// Whether the app ran with `--enable-system-apps`.
    pub enable_system_apps: bool,
}

/// The optional `artifacts` object.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Artifacts {
    /// A run-log path relative to the manifest directory.
    pub run_log: Option<String>,
}

/// One captured acceptance state.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct State {
    /// The state name, for example `06-quick-controls`.
    pub name: String,
    /// The operator-visible trigger that produced the state.
    pub trigger: String,
    /// When the frame was captured, as the capture host wrote it.
    pub captured_utc: Option<String>,
    /// The screenshot path relative to the manifest directory.
    pub screenshot: String,
    /// Lower-case hex SHA-256 of the screenshot file's bytes, when the writer
    /// declared one. The capture script does not, so this is normally `None`.
    pub image_sha256: Option<String>,
    /// The window list the guest reported at capture time.
    pub window_list: Vec<String>,
}

/// A parsed acceptance manifest.
///
/// Parsing proves shape and types only. Every semantic rule (commit shape,
/// digest shape, paths, files, duplicates, counts) is applied by
/// [`crate::verify`], so each refusal has its own name.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Manifest {
    /// The schema tag; always [`SCHEMA`] when parsing succeeded.
    pub schema: String,
    /// When the capture host wrote the manifest.
    pub generated_utc: String,
    /// Whether the capture run finished every state.
    pub complete: bool,
    /// The capture script's exit code.
    pub exit_code: i64,
    /// The build the screenshots came from.
    pub build: Build,
    /// Optional guest metadata; retained only where the verifier needs it.
    pub guest: Option<Guest>,
    /// Optional artifacts (the run log).
    pub artifacts: Option<Artifacts>,
    /// The declared number of states.
    pub state_count: usize,
    /// The captured states, in capture order.
    pub states: Vec<State>,
}

/// Optional `guest` metadata. Nothing here is used to decide a verdict; it is
/// parsed so an unknown or mistyped member is still refused.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Guest {
    /// The VirtualBox VM name.
    pub vm: Option<String>,
    /// The SSH host the capture drove.
    pub ssh_host: Option<String>,
    /// The SSH port.
    pub ssh_port: Option<u16>,
    /// The guest virtual terminal.
    pub vt: Option<u16>,
    /// The X display.
    pub display: Option<String>,
    /// `loginctl`'s `LockedHint` at capture time.
    pub locked_hint: Option<String>,
    /// Whether an idle inhibitor was active.
    pub idle_inhibitor: Option<bool>,
}

const MANIFEST_FIELDS: &[&str] = &[
    "schema",
    "generated_utc",
    "complete",
    "exit_code",
    "build",
    "guest",
    "artifacts",
    "state_count",
    "states",
];
const BUILD_FIELDS: &[&str] = &[
    "git_sha",
    "binary",
    "binary_sha256",
    "workdir",
    "enable_system_apps",
];
const GUEST_FIELDS: &[&str] = &[
    "vm",
    "ssh_host",
    "ssh_port",
    "vt",
    "display",
    "locked_hint",
    "idle_inhibitor",
];
const ARTIFACT_FIELDS: &[&str] = &["run_log"];
const STATE_FIELDS: &[&str] = &[
    "name",
    "trigger",
    "captured_utc",
    "screenshot",
    "image_sha256",
    "window_list",
];

/// Parses a manifest from an already-parsed JSON value.
///
/// # Errors
///
/// Any [`ManifestError`]: wrong root type, wrong or missing schema, missing
/// member, unknown member, wrong member type, an out-of-range count, or more
/// than [`MAX_STATES`] states.
///
/// # Examples
///
/// ```
/// use canopy_evidence::json::parse_str;
/// use canopy_evidence::manifest::{from_value, ManifestError};
///
/// let value = parse_str("{}").unwrap();
/// assert_eq!(
///     from_value(&value).unwrap_err(),
///     ManifestError::MissingField { field: "schema".to_string() }
/// );
/// ```
pub fn from_value(value: &Value) -> Result<Manifest, ManifestError> {
    let object = value.as_object().ok_or(ManifestError::RootNotObject)?;

    let schema = string_member(object, "schema", "schema")?;
    if schema != SCHEMA {
        return Err(ManifestError::SchemaMismatch { found: schema });
    }
    let generated_utc = string_member(object, "generated_utc", "generated_utc")?;
    let complete = bool_member(object, "complete", "complete")?;
    let exit_code = integer_member(object, "exit_code", "exit_code")?;
    let build = build_from(object_member(object, "build", "build")?)?;
    let guest = match object.get("guest") {
        None => None,
        Some(value) => Some(guest_from(value)?),
    };
    let artifacts = match object.get("artifacts") {
        None => None,
        Some(value) => Some(artifacts_from(value)?),
    };
    let state_count = count_member(object, "state_count")?;
    let states_value = array_member(object, "states", "states")?;
    if states_value.len() > MAX_STATES {
        return Err(ManifestError::TooManyStates { limit: MAX_STATES });
    }
    let mut states = Vec::with_capacity(states_value.len());
    for (index, state) in states_value.iter().enumerate() {
        states.push(state_from(state, index)?);
    }

    reject_unknown(object, MANIFEST_FIELDS, "")?;

    Ok(Manifest {
        schema,
        generated_utc,
        complete,
        exit_code,
        build,
        guest,
        artifacts,
        state_count,
        states,
    })
}

fn build_from(value: &Value) -> Result<Build, ManifestError> {
    let object = value
        .as_object()
        .ok_or_else(|| wrong_type("build", "object"))?;
    let build = Build {
        git_sha: string_member(object, "git_sha", "build.git_sha")?,
        binary: string_member(object, "binary", "build.binary")?,
        binary_sha256: string_member(object, "binary_sha256", "build.binary_sha256")?,
        workdir: string_member(object, "workdir", "build.workdir")?,
        enable_system_apps: bool_member(object, "enable_system_apps", "build.enable_system_apps")?,
    };
    reject_unknown(object, BUILD_FIELDS, "build.")?;
    Ok(build)
}

fn guest_from(value: &Value) -> Result<Guest, ManifestError> {
    let object = value
        .as_object()
        .ok_or_else(|| wrong_type("guest", "object"))?;
    let guest = Guest {
        vm: optional_string(object, "vm", "guest.vm")?,
        ssh_host: optional_string(object, "ssh_host", "guest.ssh_host")?,
        ssh_port: optional_port(object, "ssh_port", "guest.ssh_port")?,
        vt: optional_port(object, "vt", "guest.vt")?,
        display: optional_string(object, "display", "guest.display")?,
        locked_hint: optional_string(object, "locked_hint", "guest.locked_hint")?,
        idle_inhibitor: optional_bool(object, "idle_inhibitor", "guest.idle_inhibitor")?,
    };
    reject_unknown(object, GUEST_FIELDS, "guest.")?;
    Ok(guest)
}

fn artifacts_from(value: &Value) -> Result<Artifacts, ManifestError> {
    let object = value
        .as_object()
        .ok_or_else(|| wrong_type("artifacts", "object"))?;
    let artifacts = Artifacts {
        run_log: optional_string(object, "run_log", "artifacts.run_log")?,
    };
    reject_unknown(object, ARTIFACT_FIELDS, "artifacts.")?;
    Ok(artifacts)
}

fn state_from(value: &Value, index: usize) -> Result<State, ManifestError> {
    let path = format!("states[{index}]");
    let object = value
        .as_object()
        .ok_or_else(|| wrong_type(&path, "object"))?;
    let name = string_member(object, "name", &format!("{path}.name"))?;
    let trigger = string_member(object, "trigger", &format!("{path}.trigger"))?;
    let captured_utc = optional_string(object, "captured_utc", &format!("{path}.captured_utc"))?;
    let screenshot = string_member(object, "screenshot", &format!("{path}.screenshot"))?;
    let image_sha256 = optional_string(object, "image_sha256", &format!("{path}.image_sha256"))?;
    let window_list = match object.get("window_list") {
        None => Vec::new(),
        Some(value) => {
            let items = value
                .as_array()
                .ok_or_else(|| wrong_type(&format!("{path}.window_list"), "array"))?;
            let mut windows = Vec::with_capacity(items.len());
            for (item_index, item) in items.iter().enumerate() {
                let Some(text) = item.as_str() else {
                    return Err(wrong_type(
                        &format!("{path}.window_list[{item_index}]"),
                        "string",
                    ));
                };
                windows.push(text.to_string());
            }
            windows
        }
    };
    reject_unknown(object, STATE_FIELDS, &format!("{path}."))?;
    Ok(State {
        name,
        trigger,
        captured_utc,
        screenshot,
        image_sha256,
        window_list,
    })
}

fn member<'a>(
    object: &'a BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<&'a Value, ManifestError> {
    object.get(name).ok_or_else(|| ManifestError::MissingField {
        field: path.to_string(),
    })
}

fn string_member(
    object: &BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<String, ManifestError> {
    match member(object, name, path)? {
        Value::String(text) => Ok(text.clone()),
        _ => Err(wrong_type(path, "string")),
    }
}

fn optional_string(
    object: &BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<Option<String>, ManifestError> {
    match object.get(name) {
        None => Ok(None),
        Some(Value::String(text)) => Ok(Some(text.clone())),
        Some(_) => Err(wrong_type(path, "string")),
    }
}

fn bool_member(
    object: &BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<bool, ManifestError> {
    match member(object, name, path)? {
        Value::Bool(value) => Ok(*value),
        _ => Err(wrong_type(path, "boolean")),
    }
}

fn optional_bool(
    object: &BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<Option<bool>, ManifestError> {
    match object.get(name) {
        None => Ok(None),
        Some(Value::Bool(value)) => Ok(Some(*value)),
        Some(_) => Err(wrong_type(path, "boolean")),
    }
}

fn integer_member(
    object: &BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<i64, ManifestError> {
    match member(object, name, path)? {
        Value::Number(raw) => raw
            .parse::<i64>()
            .map_err(|_| ManifestError::IntegerOutOfRange {
                field: path.to_string(),
            }),
        _ => Err(wrong_type(path, "integer")),
    }
}

fn optional_port(
    object: &BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<Option<u16>, ManifestError> {
    match object.get(name) {
        None => Ok(None),
        Some(value) => {
            let Some(raw) = value.as_u64() else {
                return Err(wrong_type(path, "integer"));
            };
            u16::try_from(raw)
                .map(Some)
                .map_err(|_| ManifestError::IntegerOutOfRange {
                    field: path.to_string(),
                })
        }
    }
}

fn count_member(object: &BTreeMap<String, Value>, name: &str) -> Result<usize, ManifestError> {
    let value = integer_member(object, name, name)?;
    usize::try_from(value).map_err(|_| ManifestError::NegativeInteger {
        field: name.to_string(),
    })
}

fn object_member<'a>(
    object: &'a BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<&'a Value, ManifestError> {
    let value = member(object, name, path)?;
    if value.as_object().is_none() {
        return Err(wrong_type(path, "object"));
    }
    Ok(value)
}

fn array_member<'a>(
    object: &'a BTreeMap<String, Value>,
    name: &str,
    path: &str,
) -> Result<&'a [Value], ManifestError> {
    member(object, name, path)?
        .as_array()
        .ok_or_else(|| wrong_type(path, "array"))
}

fn reject_unknown(
    object: &BTreeMap<String, Value>,
    allowed: &[&str],
    prefix: &str,
) -> Result<(), ManifestError> {
    for key in object.keys() {
        if !allowed.contains(&key.as_str()) {
            return Err(ManifestError::UnknownField {
                field: format!("{prefix}{key}"),
            });
        }
    }
    Ok(())
}

fn wrong_type(field: &str, expected: &'static str) -> ManifestError {
    ManifestError::WrongType {
        field: field.to_string(),
        expected,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::json::parse_str;

    pub(super) const MINIMAL: &str = r#"{
        "schema": "canopy.classic.acceptance/1",
        "generated_utc": "2026-12-03T12:00:00Z",
        "complete": true,
        "exit_code": 0,
        "build": {
            "git_sha": "0123456789abcdef0123456789abcdef01234567",
            "binary": "/home/canopy/canopy/build/canopy-classic-spike",
            "binary_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "workdir": "/home/canopy/canopy",
            "enable_system_apps": false
        },
        "state_count": 1,
        "states": [
            {
                "name": "01-default-desktop",
                "trigger": "window activated",
                "captured_utc": "2026-12-03T12:00:01Z",
                "screenshot": "01-default-desktop.png",
                "image_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                "window_list": ["0x1 0 0 800 600 Canopy Classic"]
            }
        ]
    }"#;

    #[test]
    fn minimal_manifest_parses() {
        let manifest = from_value(&parse_str(MINIMAL).unwrap()).unwrap();
        assert_eq!(manifest.schema, SCHEMA);
        assert!(manifest.complete);
        assert_eq!(manifest.states.len(), 1);
        assert_eq!(manifest.states[0].window_list.len(), 1);
        assert_eq!(manifest.states[0].screenshot, "01-default-desktop.png");
        assert!(manifest.guest.is_none());
        assert!(manifest.artifacts.is_none());
    }

    #[test]
    fn wrong_schema_is_named() {
        let text = MINIMAL.replace(SCHEMA, "canopy.classic.acceptance/2");
        assert_eq!(
            from_value(&parse_str(&text).unwrap()).unwrap_err(),
            ManifestError::SchemaMismatch {
                found: "canopy.classic.acceptance/2".to_string()
            }
        );
    }

    #[test]
    fn missing_and_unknown_members_are_named() {
        let value = parse_str(r#"{"schema": "canopy.classic.acceptance/1"}"#).unwrap();
        assert_eq!(
            from_value(&value).unwrap_err(),
            ManifestError::MissingField {
                field: "generated_utc".to_string()
            }
        );

        let text = MINIMAL.replace(
            r#""complete": true,"#,
            r#""complete": true, "owner_visual_approval": true,"#,
        );
        assert_eq!(
            from_value(&parse_str(&text).unwrap()).unwrap_err(),
            ManifestError::UnknownField {
                field: "owner_visual_approval".to_string()
            }
        );
    }

    #[test]
    fn types_are_exact() {
        let text = MINIMAL.replace(r#""complete": true"#, r#""complete": "yes""#);
        assert_eq!(
            from_value(&parse_str(&text).unwrap()).unwrap_err(),
            ManifestError::WrongType {
                field: "complete".to_string(),
                expected: "boolean"
            }
        );

        let text = MINIMAL.replace(r#""state_count": 1"#, r#""state_count": "1""#);
        assert_eq!(
            from_value(&parse_str(&text).unwrap()).unwrap_err(),
            ManifestError::WrongType {
                field: "state_count".to_string(),
                expected: "integer"
            }
        );
    }

    #[test]
    fn negative_counts_are_refused() {
        let text = MINIMAL.replace(r#""state_count": 1"#, r#""state_count": -1"#);
        assert_eq!(
            from_value(&parse_str(&text).unwrap()).unwrap_err(),
            ManifestError::NegativeInteger {
                field: "state_count".to_string()
            }
        );
    }

    #[test]
    fn window_list_must_be_strings() {
        let text = MINIMAL.replace(r#"["0x1 0 0 800 600 Canopy Classic"]"#, r#"[1]"#);
        assert_eq!(
            from_value(&parse_str(&text).unwrap()).unwrap_err(),
            ManifestError::WrongType {
                field: "states[0].window_list[0]".to_string(),
                expected: "string"
            }
        );
    }

    #[test]
    fn guest_and_artifacts_are_checked_when_present() {
        let text = MINIMAL.replace(
            r#""state_count": 1,"#,
            r#""guest": {"vm": "canopy", "ssh_port": 2222, "idle_inhibitor": true},
        "artifacts": {"run_log": "run.log"},
        "state_count": 1,"#,
        );
        let manifest = from_value(&parse_str(&text).unwrap()).unwrap();
        assert_eq!(manifest.guest.unwrap().ssh_port, Some(2222));
        assert_eq!(
            manifest.artifacts.unwrap().run_log.as_deref(),
            Some("run.log")
        );

        let bad_port = MINIMAL.replace(
            r#""state_count": 1,"#,
            r#""guest": {"ssh_port": 70000}, "state_count": 1,"#,
        );
        assert_eq!(
            from_value(&parse_str(&bad_port).unwrap()).unwrap_err(),
            ManifestError::IntegerOutOfRange {
                field: "guest.ssh_port".to_string()
            }
        );
    }

    #[test]
    fn too_many_states_are_refused() {
        let mut states = String::new();
        for index in 0..=MAX_STATES {
            if index > 0 {
                states.push(',');
            }
            states.push_str(&format!(
                r#"{{"name": "s{index}", "trigger": "t", "screenshot": "s{index}.png", "image_sha256": "{}"}}"#,
                "a".repeat(64)
            ));
        }
        let text = format!(
            r#"{{"schema": "{SCHEMA}", "generated_utc": "x", "complete": true, "exit_code": 0,
                "build": {{"git_sha": "{}", "binary": "b", "binary_sha256": "{}", "workdir": "w", "enable_system_apps": false}},
                "state_count": {MAX_STATES}, "states": [{states}]}}"#,
            "0".repeat(40),
            "0".repeat(64)
        );
        assert_eq!(
            from_value(&parse_str(&text).unwrap()).unwrap_err(),
            ManifestError::TooManyStates { limit: MAX_STATES }
        );
    }
}
