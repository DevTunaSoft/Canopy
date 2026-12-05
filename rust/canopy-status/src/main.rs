//! `canopy-status`: one bounded status document, or a fixture self-test.

use std::path::PathBuf;
use std::process::ExitCode;

use canopy_status::{probe, Environment, HostPaths};

const USAGE: &str = "\
canopy-status - bounded host status for Canopy quick controls

USAGE:
    canopy-status [--json] [--root DIR] [--env-file FILE]
    canopy-status probe [--root DIR]
    canopy-status --self-test
    canopy-status --help | --version

OPTIONS:
    --json              Emit one JSON document on stdout (the default).
    --human             Emit one line per domain instead of JSON.
    --root DIR          Read inputs under DIR instead of /.
    --env-file FILE     Read XDG_* facts from a KEY=VALUE file instead of the
                        process environment.
    --self-test         Run the built-in fixture check; needs no /sys or /proc.
    -h, --help          Show this help.
    -V, --version       Show version and schema.

SUBCOMMANDS:
    probe               Emit the StatusSnapshot document the panels read
                        (source + audio/network/power rows), always as JSON.
                        Refused reads are named on stderr; the exit code stays
                        0 because a refusal is a valid document.

ENVIRONMENT:
    CANOPY_STATUS_ROOT       Default for --root.
    CANOPY_STATUS_ENV_FILE   Default for --env-file.

Every field is total: absent, unreadable, unrecognised and truncated inputs
produce a defined value plus a reason token. Unknown values are null; this
binary never emits an empty string.
";

/// The root of the filesystem this host actually has.
///
/// Linux is the product target and `/` is the real tree. Windows has no single
/// root, so the current drive's root is used; on a Windows development host
/// every domain then reports absent, which is the honest answer there.
fn default_root() -> PathBuf {
    #[cfg(unix)]
    {
        PathBuf::from("/")
    }
    #[cfg(windows)]
    {
        std::env::current_dir()
            .ok()
            .and_then(|dir| dir.ancestors().last().map(std::path::Path::to_path_buf))
            .unwrap_or_else(|| PathBuf::from("C:\\"))
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Mode {
    /// The v2 `canopy.quick-controls.host-status.v2` document.
    Status,
    /// The `StatusSnapshot` contract document.
    Probe,
}

struct Options {
    mode: Mode,
    json: bool,
    root: PathBuf,
    env_file: Option<PathBuf>,
    self_test: bool,
}

fn parse_args(args: &[String]) -> Result<Option<Options>, String> {
    let mut mode = Mode::Status;
    let mut index = 0usize;
    if args.first().map(String::as_str) == Some("probe") {
        mode = Mode::Probe;
        index = 1;
    }
    let mut json = true;
    let mut root = std::env::var_os("CANOPY_STATUS_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(default_root);
    let mut env_file = std::env::var_os("CANOPY_STATUS_ENV_FILE").map(PathBuf::from);
    let mut self_test = false;

    while index < args.len() {
        let argument = args[index].as_str();
        match argument {
            "--json" => json = true,
            "--human" => json = false,
            "--self-test" => self_test = true,
            "--root" => {
                index += 1;
                let value = args.get(index).ok_or("--root needs a directory")?;
                root = PathBuf::from(value);
            }
            "--env-file" => {
                index += 1;
                let value = args.get(index).ok_or("--env-file needs a path")?;
                env_file = Some(PathBuf::from(value));
            }
            "-h" | "--help" => {
                println!("{USAGE}");
                return Ok(None);
            }
            "-V" | "--version" => {
                // Two `key value` lines, nothing else on stdout. Callers parse
                // the crate version and the wire contract independently; the
                // install script refuses a binary that prints any other shape.
                println!("canopy-status {}", env!("CARGO_PKG_VERSION"));
                println!("wire-schema {}", canopy_status::SCHEMA);
                return Ok(None);
            }
            other if other.starts_with("--root=") => {
                root = PathBuf::from(&other["--root=".len()..]);
            }
            other if other.starts_with("--env-file=") => {
                env_file = Some(PathBuf::from(&other["--env-file=".len()..]));
            }
            other => return Err(format!("unknown argument: {other}")),
        }
        index += 1;
    }

    if mode == Mode::Probe {
        // `probe` emits one contract document and nothing else: a human line
        // per domain or a fixture self-test would be a second, unread shape.
        if !json {
            return Err(
                "probe emits the contract document only; --human is not accepted".to_string(),
            );
        }
        if self_test {
            return Err("probe does not run --self-test".to_string());
        }
    }

    Ok(Some(Options {
        mode,
        json,
        root,
        env_file,
        self_test,
    }))
}

fn run_probe(root: PathBuf) -> Result<ExitCode, String> {
    let paths = HostPaths::rooted(root).map_err(|error| error.to_string())?;
    let snapshot = canopy_status::snapshot::probe(&paths);
    let document = snapshot.to_json();
    if document.len() > canopy_status::snapshot::MAX_JSON_BYTES {
        return Err("probe document exceeds its byte bound".to_string());
    }
    println!("{document}");
    for line in snapshot.diagnostics() {
        eprintln!("canopy-status: {line}");
    }
    Ok(ExitCode::SUCCESS)
}

fn run() -> Result<ExitCode, String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some(options) = parse_args(&args)? else {
        return Ok(ExitCode::SUCCESS);
    };

    if options.mode == Mode::Probe {
        return run_probe(options.root);
    }

    if options.self_test {
        let checks = canopy_status::self_test()?;
        println!("self-test: PASS ({checks} checks, fixture tree only)");
        return Ok(ExitCode::SUCCESS);
    }

    let paths = HostPaths::rooted(options.root).map_err(|error| error.to_string())?;
    let environment = match options.env_file.as_deref() {
        Some(path) => Environment::from_file(path),
        None => Environment::from_process(),
    };
    let status = probe(&paths, &environment);
    let document = if options.json {
        status.to_json()
    } else {
        status.to_human()
    };
    if document.len() > canopy_status::MAX_JSON_BYTES {
        return Err("status document exceeds its byte bound".to_string());
    }
    println!("{document}");
    Ok(ExitCode::SUCCESS)
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => code,
        Err(message) => {
            eprintln!("canopy-status: {message}");
            ExitCode::from(2)
        }
    }
}
