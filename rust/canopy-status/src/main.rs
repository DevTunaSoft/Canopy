//! `canopy-status`: one bounded status document, or a fixture self-test.

use std::ffi::OsString;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use canopy_status::{probe, Environment, HostPaths, MixerClient};

const USAGE: &str = "\
canopy-status - bounded host status for Canopy quick controls

USAGE:
    canopy-status [--json] [--root DIR] [--env-file FILE]
    canopy-status probe [--root DIR] [--mixer-fixture DIR]
    canopy-status volume [--mixer-fixture DIR]
    canopy-status --self-test
    canopy-status --help | --version

OPTIONS:
    --json              Emit one JSON document on stdout (the default).
    --human             Emit one line per domain instead of JSON.
    --root DIR          Read inputs under DIR instead of /.
    --env-file FILE     Read XDG_* facts from a KEY=VALUE file instead of the
                        process environment.
    --mixer-fixture DIR Read the mixer's answers from a fixture directory
                        (bin/<client> and launch/<nnn>/{code,stdout,stderr,
                        timed-out,oversized}) instead of running wpctl/pactl.
                        This is the test seam: it starts no child and looks
                        nothing up on PATH.
    --self-test         Run the built-in fixture check; needs no /sys or /proc.
    -h, --help          Show this help.
    -V, --version       Show version and schema.

SUBCOMMANDS:
    probe               Emit the StatusSnapshot document the panels read
                        (source + audio/network/power rows), always as JSON.
                        The audio row carries detail_kind \"volume\" and the
                        measured percentage when the mixer answered. Refused
                        reads are named on stderr; the exit code stays 0
                        because a refusal is a valid document.
    volume              Emit one mixer reading as JSON: {client, percent,
                        state}. Never starts more than two children, never
                        more than one when wpctl is installed. A gap is a
                        valid document, so the exit code stays 0.

ENVIRONMENT:
    CANOPY_STATUS_ROOT       Default for --root.
    CANOPY_STATUS_ENV_FILE   Default for --env-file.

Every field is total: absent, unreadable, unrecognised and truncated inputs
produce a defined value plus a reason token. Unknown values are null; this
binary never emits an empty string.
";

/// Write one line to stdout, or name the failure instead of panicking.
///
/// `println!` panics when the write fails (a closed pipe is the ordinary
/// case: the consumer exited before the document was printed), which would
/// replace a real reason with a panic message. The contract document is only
/// emitted once this returns `Ok`.
fn write_line<W: Write>(writer: &mut W, text: &str) -> Result<(), String> {
    writer
        .write_all(text.as_bytes())
        .and_then(|()| writer.write_all(b"\n"))
        .map_err(|error| format!("could not write to stdout: {error}"))
}

/// Emit `text` plus one trailing newline on stdout.
fn emit_stdout(text: &str) -> Result<(), String> {
    let stdout = std::io::stdout();
    let mut handle = stdout.lock();
    write_line(&mut handle, text)
}

/// Emit one diagnostic line on stderr, ignoring its failure.
///
/// A closed stderr must not turn a successfully produced document into a
/// panic; the document on stdout is the product.
fn emit_stderr(text: &str) {
    let stderr = std::io::stderr();
    let mut handle = stderr.lock();
    let _ = writeln!(handle, "{text}");
}

/// Decode the process arguments, refusing the undecodable ones by name.
///
/// `std::env::args()` panics when one argument is not valid Unicode; argv is
/// bytes on Unix and may be arbitrary, so that panic is reachable. The caller
/// gets a sentence it can print instead.
fn decode_arguments(arguments: impl IntoIterator<Item = OsString>) -> Result<Vec<String>, String> {
    let mut decoded = Vec::new();
    for argument in arguments {
        match argument.into_string() {
            Ok(text) => decoded.push(text),
            Err(_) => {
                return Err(
                    "an argument is not valid UTF-8; canopy-status cannot read it".to_string(),
                )
            }
        }
    }
    Ok(decoded)
}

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
    /// One mixer reading, as `{client, percent, state}`.
    Volume,
}

struct Options {
    mode: Mode,
    json: bool,
    root: PathBuf,
    env_file: Option<PathBuf>,
    mixer_fixture: Option<PathBuf>,
    self_test: bool,
}

fn parse_args(args: &[String]) -> Result<Option<Options>, String> {
    let mut mode = Mode::Status;
    let mut index = 0usize;
    if args.first().map(String::as_str) == Some("probe") {
        mode = Mode::Probe;
        index = 1;
    } else if args.first().map(String::as_str) == Some("volume") {
        mode = Mode::Volume;
        index = 1;
    }
    let mut json = true;
    let mut root = std::env::var_os("CANOPY_STATUS_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(default_root);
    let mut env_file = std::env::var_os("CANOPY_STATUS_ENV_FILE").map(PathBuf::from);
    let mut mixer_fixture = None;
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
            "--mixer-fixture" => {
                index += 1;
                let value = args.get(index).ok_or("--mixer-fixture needs a directory")?;
                mixer_fixture = Some(PathBuf::from(value));
            }
            "-h" | "--help" => {
                emit_stdout(USAGE)?;
                return Ok(None);
            }
            "-V" | "--version" => {
                // Two `key value` lines, nothing else on stdout. Callers parse
                // the crate version and the wire contract independently; the
                // install script refuses a binary that prints any other shape.
                emit_stdout(&format!(
                    "canopy-status {}\nwire-schema {}",
                    env!("CARGO_PKG_VERSION"),
                    canopy_status::SCHEMA
                ))?;
                return Ok(None);
            }
            other if other.starts_with("--root=") => {
                root = PathBuf::from(&other["--root=".len()..]);
            }
            other if other.starts_with("--env-file=") => {
                env_file = Some(PathBuf::from(&other["--env-file=".len()..]));
            }
            other if other.starts_with("--mixer-fixture=") => {
                mixer_fixture = Some(PathBuf::from(&other["--mixer-fixture=".len()..]));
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
    if mode == Mode::Volume {
        // `volume` emits one mixer reading and nothing else: it reads no file
        // tree, so a root, an environment file or a self-test would suggest
        // otherwise.
        if !json {
            return Err(
                "volume emits its mixer document only; --human is not accepted".to_string(),
            );
        }
        if self_test {
            return Err("volume does not run --self-test".to_string());
        }
    }
    if mode == Mode::Status && mixer_fixture.is_some() {
        // The v2 document is a file reader: it has no mixer reading to fake,
        // and accepting the flag would promise an effect it does not have.
        return Err("--mixer-fixture is for probe and volume, not the status document".to_string());
    }

    Ok(Some(Options {
        mode,
        json,
        root,
        env_file,
        mixer_fixture,
        self_test,
    }))
}

/// Build the mixer client a run should use: fixture when one is declared,
/// live `PATH` clients otherwise.
fn mixer(fixture: Option<&Path>) -> Result<MixerClient, String> {
    match fixture {
        Some(directory) => {
            MixerClient::fixture(directory).map_err(|error| format!("mixer fixture: {error}"))
        }
        None => Ok(MixerClient::live()),
    }
}

fn run_probe(root: PathBuf, fixture: Option<PathBuf>) -> Result<ExitCode, String> {
    let paths = HostPaths::rooted(root).map_err(|error| error.to_string())?;
    let mut mixer = mixer(fixture.as_deref())?;
    let snapshot = canopy_status::snapshot::probe_with(&paths, Some(&mut mixer));
    let document = snapshot.to_json();
    if document.len() > canopy_status::snapshot::MAX_JSON_BYTES {
        return Err("probe document exceeds its byte bound".to_string());
    }
    emit_stdout(&document)?;
    for line in snapshot.diagnostics() {
        emit_stderr(&format!("canopy-status: {line}"));
    }
    Ok(ExitCode::SUCCESS)
}

fn run_volume(fixture: Option<PathBuf>) -> Result<ExitCode, String> {
    let mut mixer = mixer(fixture.as_deref())?;
    let reading = mixer.read();
    emit_stdout(&reading.to_json())?;
    // Provenance for the parity harness: the document itself must stay the
    // three-key reading `#1093` returns, so the launch count and the client
    // are reported here rather than added as unread wire fields.
    emit_stderr(&format!(
        "canopy-status: volume state={} client={} launches={}",
        reading.state.as_str(),
        if reading.client.is_empty() {
            "-"
        } else {
            reading.client
        },
        mixer.launches()
    ));
    Ok(ExitCode::SUCCESS)
}

fn run() -> Result<ExitCode, String> {
    let args = decode_arguments(std::env::args_os().skip(1))?;
    let Some(options) = parse_args(&args)? else {
        return Ok(ExitCode::SUCCESS);
    };

    if options.mode == Mode::Probe {
        return run_probe(options.root, options.mixer_fixture);
    }
    if options.mode == Mode::Volume {
        return run_volume(options.mixer_fixture);
    }

    if options.self_test {
        let checks = canopy_status::self_test()?;
        emit_stdout(&format!(
            "self-test: PASS ({checks} checks, fixture tree only)"
        ))?;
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
    emit_stdout(&document)?;
    Ok(ExitCode::SUCCESS)
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => code,
        Err(message) => {
            emit_stderr(&format!("canopy-status: {message}"));
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct ClosedStdout;

    impl Write for ClosedStdout {
        fn write(&mut self, _buffer: &[u8]) -> std::io::Result<usize> {
            Err(std::io::Error::new(
                std::io::ErrorKind::BrokenPipe,
                "broken pipe",
            ))
        }

        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    /// An `OsString` this platform cannot decode as Unicode.
    fn undecodable() -> OsString {
        #[cfg(unix)]
        {
            use std::os::unix::ffi::OsStringExt;
            OsString::from_vec(vec![0xff, 0xfe])
        }
        #[cfg(windows)]
        {
            use std::os::windows::ffi::OsStringExt;
            // An unpaired surrogate is never valid UTF-16.
            OsString::from_wide(&[0xd800])
        }
    }

    #[test]
    fn an_undecodable_argument_is_named_not_a_panic() {
        let error = decode_arguments([OsString::from("probe"), undecodable()])
            .expect_err("the argument cannot be decoded");
        assert_eq!(
            error,
            "an argument is not valid UTF-8; canopy-status cannot read it"
        );
    }

    #[test]
    fn decodable_arguments_are_returned_in_order() {
        let args = decode_arguments([OsString::from("probe"), OsString::from("--json")])
            .expect("both arguments decode");
        assert_eq!(args, vec!["probe".to_string(), "--json".to_string()]);
    }

    #[test]
    fn a_closed_stdout_is_a_named_failure_not_a_panic() {
        let error =
            write_line(&mut ClosedStdout, "{}").expect_err("the closed stream refuses the write");
        assert_eq!(error, "could not write to stdout: broken pipe");
    }
}
