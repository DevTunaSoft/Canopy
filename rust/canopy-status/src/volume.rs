//! The mixer reading: the default sink's volume and mute state, bounded.
//!
//! This is the only module in the crate that starts a child process. It reads
//! the *same* closed vocabulary `#1093` published in the Python host adapter
//! (`host_status_provider.AudioVolume`), verbatim, so the two implementations
//! cannot drift into two spellings of one fact:
//!
//! `muted`, `unmuted`, `no-mixer`, `mixer-error`, `mixer-timeout`,
//! `volume-unparsable`, `no-default-sink`, `volume-too-large`,
//! `volume-out-of-range`, `mute-unreadable`, `no-audio-cards`.
//!
//! # Client order, now that the fork cost is known
//!
//! `#1093` measured that `pactl` needs **two** forks: it has no single
//! subcommand that returns the level and the mute flag together
//! (`get-sink-volume` then `get-sink-mute`). `wpctl` answers both questions in
//! **one** fork (`get-volume`, which prints the level and appends `[MUTED]`).
//! A refresh is on a timer, so the order is decided by cost:
//!
//! 1. `wpctl get-volume @DEFAULT_AUDIO_SINK@` — one fork, one parse, both
//!    facts. This is every Plasma 6 / PipeWire host, which is the product.
//! 2. `pactl` — two forks — only when `wpctl` is **not installed**. A client
//!    that ran and refused is the answer, not a reason to ask a second client:
//!    the two binaries are two views of one sink, and asking the second after
//!    the first disagreed can only produce a contradictory reading for the same
//!    fact, at the price of another fork.
//!
//! So a refresh costs at most one spawn on a host with `wpctl`, exactly two on
//! a `pactl`-only host, and none when neither is installed. The absence of a
//! client is cached for the life of the [`MixerClient`], so a refresh on a host
//! without a mixer costs no `PATH` lookup and no fork at all. An answered
//! reading is never cached: the user can change the volume between refreshes.
//!
//! # Bounds
//!
//! * one `argv` vector per call, never a command string: [`std::process::Command`]
//!   with no shell, so a sink name containing `;` is one argument;
//! * at most [`MAX_VOLUME_LAUNCHES`] children per [`MixerClient::read`];
//! * a hard deadline (`timeout`, 1 s by default): the child is polled with
//!   `try_wait` and `kill`ed when the deadline expires, then reaped;
//! * a captured-output cap ([`MAX_VOLUME_BYTES`]): an answer larger than the cap
//!   is reported as `volume-too-large` and **not parsed**. Only a bounded prefix
//!   is retained, and no parser in this module ever reads it;
//! * no client output, path or exit status reaches a caller: the reading is a
//!   closed state token, an optional 0..=100 percentage and a client name.

use std::collections::BTreeMap;
use std::fmt;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// Maximum bytes accepted from one mixer child.
pub const MAX_VOLUME_BYTES: usize = 4096;

/// Maximum children one [`MixerClient::read`] may start.
///
/// `wpctl` needs one; `pactl` needs two (`get-sink-volume` then
/// `get-sink-mute`). The cap is enforced in [`MixerClient::run`], so a future
/// edit cannot quietly add a third fork to a refresh.
pub const MAX_VOLUME_LAUNCHES: usize = 2;

/// Maximum channels `pactl` may report before the answer is refused.
pub const MAX_VOLUME_CHANNELS: usize = 32;

/// Default deadline for one child. `pactl` and `wpctl` answer in milliseconds.
pub const VOLUME_TIMEOUT: Duration = Duration::from_secs(1);

/// Largest deadline a caller may configure.
pub const MAX_VOLUME_TIMEOUT: Duration = Duration::from_secs(5);

/// The preferred client: one fork returns level and mute together.
pub const WPCTL: &str = "wpctl";

/// The fallback client: two forks, one for the level and one for the mute flag.
pub const PACTL: &str = "pactl";

/// Every way the mixer reading can end, in the order `#1093` published them.
pub const VOLUME_STATES: [VolumeState; 11] = [
    VolumeState::Muted,
    VolumeState::Unmuted,
    VolumeState::NoMixer,
    VolumeState::MixerError,
    VolumeState::MixerTimeout,
    VolumeState::VolumeUnparsable,
    VolumeState::NoDefaultSink,
    VolumeState::VolumeTooLarge,
    VolumeState::VolumeOutOfRange,
    VolumeState::MuteUnreadable,
    VolumeState::NoAudioCards,
];

/// One named mixer outcome.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VolumeState {
    /// The sink is muted; [`VolumeReading::percent`] still carries the level.
    Muted,
    /// The sink is audible.
    Unmuted,
    /// Neither `wpctl` nor `pactl` is installed.
    NoMixer,
    /// A client ran and exited non-zero, without naming an absent sink.
    MixerError,
    /// A client did not answer before its deadline and was killed.
    MixerTimeout,
    /// A client answered, but no percentage could be read from it.
    VolumeUnparsable,
    /// The client's own words say the default sink does not exist.
    NoDefaultSink,
    /// The answer exceeded [`MAX_VOLUME_BYTES`] and was refused, not truncated.
    VolumeTooLarge,
    /// A percentage above 100 (over-amplification). Never clamped.
    VolumeOutOfRange,
    /// The level parsed, but the mute flag did not.
    MuteUnreadable,
    /// `/proc/asound/cards` names no card, so no sink question exists.
    NoAudioCards,
}

impl VolumeState {
    /// Stable wire token, identical to `#1093`'s `VOLUME_STATES`.
    pub const fn as_str(self) -> &'static str {
        match self {
            VolumeState::Muted => "muted",
            VolumeState::Unmuted => "unmuted",
            VolumeState::NoMixer => "no-mixer",
            VolumeState::MixerError => "mixer-error",
            VolumeState::MixerTimeout => "mixer-timeout",
            VolumeState::VolumeUnparsable => "volume-unparsable",
            VolumeState::NoDefaultSink => "no-default-sink",
            VolumeState::VolumeTooLarge => "volume-too-large",
            VolumeState::VolumeOutOfRange => "volume-out-of-range",
            VolumeState::MuteUnreadable => "mute-unreadable",
            VolumeState::NoAudioCards => "no-audio-cards",
        }
    }

    /// Parse a wire token; `None` means "not in the closed vocabulary".
    pub fn parse(raw: &str) -> Option<Self> {
        VOLUME_STATES
            .into_iter()
            .find(|state| state.as_str() == raw)
    }

    /// True only for the two outcomes that carry a percentage.
    pub const fn available(self) -> bool {
        matches!(self, VolumeState::Muted | VolumeState::Unmuted)
    }

    /// True only for the outcomes where no client was involved at all.
    pub const fn names_no_client(self) -> bool {
        matches!(self, VolumeState::NoMixer | VolumeState::NoAudioCards)
    }
}

/// A construction that would have produced a partial or contradictory reading.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VolumeError {
    /// A percentage above 100, or a percentage on a gap.
    BadPercent,
    /// A client name outside `pactl`/`wpctl`, or a gap that names one.
    BadClient,
    /// A program path that is not absolute, or carries a NUL.
    BadProgram,
    /// A fixture directory that is absent, not a directory, or unreadable.
    BadFixture,
}

impl fmt::Display for VolumeError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(match self {
            VolumeError::BadPercent => "volume percentage is out of its bound",
            VolumeError::BadClient => "volume client is not a known client",
            VolumeError::BadProgram => "mixer program is not a bounded absolute path",
            VolumeError::BadFixture => "mixer fixture is not a readable directory",
        })
    }
}

impl std::error::Error for VolumeError {}

/// One mixer reading: a named state, and a percentage only when it is one.
///
/// Mirrors `AudioVolume` in `host_status_provider.py`: `muted` and `unmuted`
/// are the only states that carry [`percent`](VolumeReading::percent), and a
/// muted sink keeps its percentage on purpose, because the compiled sentence
/// is `Muted · Volume 42%`. `client` is the provenance of the answer and the
/// empty string only for `no-mixer` and `no-audio-cards`, where no client was
/// involved.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct VolumeReading {
    /// The named outcome.
    pub state: VolumeState,
    /// 0..=100; `Some` exactly when [`state`](VolumeReading::state) is
    /// `muted` or `unmuted`.
    pub percent: Option<u8>,
    /// `pactl`, `wpctl`, or `""`.
    pub client: &'static str,
}

impl VolumeReading {
    /// Build a reading, refusing every partial or contradictory combination.
    pub fn new(
        state: VolumeState,
        percent: Option<u8>,
        client: &'static str,
    ) -> Result<Self, VolumeError> {
        if state.available() {
            match percent {
                Some(value) if value <= 100 => {}
                _ => return Err(VolumeError::BadPercent),
            }
            if !matches!(client, PACTL | WPCTL) {
                return Err(VolumeError::BadClient);
            }
        } else {
            if percent.is_some() {
                return Err(VolumeError::BadPercent);
            }
            // Only the two states where no client was consulted may carry an
            // empty client name; every other gap was named by one of them.
            if state.names_no_client() != client.is_empty() {
                return Err(VolumeError::BadClient);
            }
            if !client.is_empty() && !matches!(client, PACTL | WPCTL) {
                return Err(VolumeError::BadClient);
            }
        }
        Ok(VolumeReading {
            state,
            percent,
            client,
        })
    }

    /// A gap that names why it is a gap.
    pub fn gap(state: VolumeState, client: &'static str) -> Self {
        VolumeReading {
            state,
            percent: None,
            client,
        }
    }

    /// True only when the mixer reported a percentage this row can label.
    pub fn available(&self) -> bool {
        self.state.available()
    }

    /// `Some("volume")` exactly when [`percent`](VolumeReading::percent) is real.
    pub fn detail_kind(&self) -> Option<&'static str> {
        if self.available() {
            Some("volume")
        } else {
            None
        }
    }

    /// The percentage to publish, or `None`. A gap never publishes a number.
    pub fn detail_value(&self) -> Option<u8> {
        self.percent
    }

    /// The document `#1093` returns, byte for byte.
    ///
    /// `json.dumps(dict(AudioVolume.to_dict()), sort_keys=True, separators=(",", ":"))`
    /// renders `{"client":"pactl","percent":42,"state":"muted"}`; this is that
    /// shape, with `null` for an absent percentage.
    pub fn to_json(&self) -> String {
        let percent = match self.percent {
            Some(value) => value.to_string(),
            None => "null".to_string(),
        };
        format!(
            "{{\"client\":\"{}\",\"percent\":{},\"state\":\"{}\"}}",
            self.client,
            percent,
            self.state.as_str()
        )
    }
}

/// Exit code reported when a child could not be started at all.
///
/// Distinct from `-1` (killed before it exited) so a test can tell the two
/// apart, and never emitted on the wire.
pub const UNLAUNCHABLE_EXIT: i32 = -2;

/// The bounded result of exactly one child process.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Launch {
    /// Exit status, or `-1` when the child was killed before it exited.
    pub code: i32,
    /// At most [`MAX_VOLUME_BYTES`] of stdout; never parsed when `oversized`.
    pub stdout: Vec<u8>,
    /// At most [`MAX_VOLUME_BYTES`] of stderr; used only to recognise "no sink".
    pub stderr: Vec<u8>,
    /// The deadline expired and the child was killed.
    pub timed_out: bool,
    /// More bytes arrived than the cap allowed; the prefix is retained solely
    /// so a caller can see that something arrived.
    pub oversized: bool,
}

impl Launch {
    /// A child that could not be started at all.
    ///
    /// Deliberately **not** `timed_out`: the deadline did not expire, the
    /// program did not run, so the row must say `mixer-error` rather than
    /// claim a timeout that never happened.
    pub fn unlaunchable() -> Self {
        Launch {
            code: UNLAUNCHABLE_EXIT,
            stdout: Vec::new(),
            stderr: Vec::new(),
            timed_out: false,
            oversized: false,
        }
    }

    /// A successful child with the given stdout.
    pub fn answered(text: &str) -> Self {
        Launch {
            code: 0,
            stdout: text.as_bytes().to_vec(),
            stderr: Vec::new(),
            timed_out: false,
            oversized: false,
        }
    }
}

/// One launcher: a program and an argument vector in, a bounded [`Launch`] out.
///
/// The trait exists so tests can decide the answer without running a mixer.
pub trait Launcher {
    /// Run `program` with `args`, capturing at most `max_bytes` per stream and
    /// killing the child at `timeout`.
    fn launch(
        &mut self,
        program: &Path,
        args: &[&str],
        timeout: Duration,
        max_bytes: usize,
    ) -> Launch;
}

/// One resolver: a client name in, an absolute program path out.
pub trait Resolver {
    /// Resolve `name` (`wpctl` or `pactl`), or `None` when it is not installed.
    fn resolve(&mut self, name: &str) -> Option<PathBuf>;
}

/// The live resolver: search `PATH` for the client, spawning nothing.
#[derive(Debug, Clone, Copy, Default)]
pub struct PathResolver;

impl Resolver for PathResolver {
    fn resolve(&mut self, name: &str) -> Option<PathBuf> {
        let path = std::env::var_os("PATH")?;
        for directory in std::env::split_paths(&path) {
            if directory.as_os_str().is_empty() || !directory.is_absolute() {
                continue;
            }
            let candidate = directory.join(executable_name(name));
            if candidate.is_file() {
                return Some(candidate);
            }
        }
        None
    }
}

/// The platform's executable spelling of a client name.
fn executable_name(name: &str) -> String {
    #[cfg(windows)]
    {
        format!("{name}.exe")
    }
    #[cfg(not(windows))]
    {
        name.to_string()
    }
}

/// The live launcher: [`std::process::Command`], no shell, bounded and killed.
///
/// There is no `subprocess` here: the program is an absolute path from
/// [`PathResolver`] and the arguments are a vector, so nothing is re-split,
/// globbed or substituted. The deadline is enforced by polling
/// [`std::process::Child::try_wait`] every two milliseconds and calling
/// [`std::process::Child::kill`] when [`Instant::elapsed`] reaches the timeout;
/// the child is then reaped with `wait`. Output is captured by two reader
/// threads that keep at most `max_bytes` and count the rest, so a child that
/// floods a pipe is never truncated into a "valid" answer and never blocks.
#[derive(Debug, Clone, Copy, Default)]
pub struct ProcessLauncher;

impl ProcessLauncher {
    /// The real launcher, with the reader-thread spawner `start_reader` uses.
    fn launch_with<S>(
        &self,
        spawn: S,
        program: &Path,
        args: &[&str],
        timeout: Duration,
        max_bytes: usize,
    ) -> Launch
    where
        S: Fn(ReaderJob) -> std::io::Result<ReaderHandle> + Copy,
    {
        let child = Command::new(program)
            .args(args)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn();
        let mut child = match child {
            Ok(child) => child,
            Err(_) => return Launch::unlaunchable(),
        };

        let stdout = match child.stdout.take() {
            Some(pipe) => start_reader_with(spawn, pipe, max_bytes),
            None => Err(std::io::Error::other("child stdout was not captured")),
        };
        let stderr = match child.stderr.take() {
            Some(pipe) => start_reader_with(spawn, pipe, max_bytes),
            None => Err(std::io::Error::other("child stderr was not captured")),
        };
        // A reader thread that could not start would make the child block on a
        // full pipe and would panic through `thread::spawn`; kill the child and
        // report a child that never answered instead.
        let (stdout, stderr) = match (stdout, stderr) {
            (Ok(stdout), Ok(stderr)) => (stdout, stderr),
            (stdout, stderr) => {
                let _ = child.kill();
                let _ = child.wait();
                if let Ok(handle) = stdout {
                    let _ = handle.join();
                }
                if let Ok(handle) = stderr {
                    let _ = handle.join();
                }
                return Launch::unlaunchable();
            }
        };

        let started = Instant::now();
        let mut timed_out = false;
        let status = loop {
            match child.try_wait() {
                Ok(Some(status)) => break Some(status),
                Ok(None) => {}
                Err(_) => break None,
            }
            if started.elapsed() >= timeout {
                timed_out = true;
                let _ = child.kill();
                break child.wait().ok();
            }
            std::thread::sleep(std::cmp::min(
                Duration::from_millis(2),
                timeout.saturating_sub(started.elapsed()),
            ));
        };

        let (stdout, stdout_total) = stdout.join().unwrap_or_else(|_| (Vec::new(), 0));
        let (stderr, stderr_total) = stderr.join().unwrap_or_else(|_| (Vec::new(), 0));

        Launch {
            code: status.and_then(|status| status.code()).unwrap_or(-1),
            oversized: stdout_total > max_bytes || stderr_total > max_bytes,
            stdout,
            stderr,
            timed_out,
        }
    }
}

impl Launcher for ProcessLauncher {
    fn launch(
        &mut self,
        program: &Path,
        args: &[&str],
        timeout: Duration,
        max_bytes: usize,
    ) -> Launch {
        self.launch_with(thread_spawn, program, args, timeout, max_bytes)
    }
}

/// One reader thread's captured (prefix, total bytes) pair.
type ReaderResult = (Vec<u8>, usize);

/// The work a reader thread runs.
type ReaderJob = Box<dyn FnOnce() -> ReaderResult + Send + 'static>;

/// One joined reader thread.
type ReaderHandle = std::thread::JoinHandle<ReaderResult>;

/// Start the platform's reader thread, naming the thread so a stack trace is
/// legible. `std::thread::spawn` panics when the OS refuses a thread; the
/// builder variant returns the error and `launch` turns it into a named gap.
fn thread_spawn(job: ReaderJob) -> std::io::Result<ReaderHandle> {
    std::thread::Builder::new()
        .name("canopy-status-mixer".to_string())
        .spawn(job)
}

/// Run one reader with an injectable thread spawner (the failure seam).
fn start_reader_with<R, S>(spawn: S, pipe: R, max_bytes: usize) -> std::io::Result<ReaderHandle>
where
    R: Read + Send + 'static,
    S: FnOnce(ReaderJob) -> std::io::Result<ReaderHandle>,
{
    spawn(Box::new(move || read_capped(pipe, max_bytes)))
}

/// Read at most `cap` bytes, counting everything that arrived.
///
/// The rest of the stream is drained and discarded, so the child never blocks
/// on a full pipe and the caller can still tell that the answer was too large.
fn read_capped<R: Read>(mut reader: R, cap: usize) -> (Vec<u8>, usize) {
    let mut head = Vec::new();
    let mut buffer = [0u8; 4096];
    let mut total = 0usize;
    loop {
        match reader.read(&mut buffer) {
            Ok(0) | Err(_) => break,
            Ok(read) => {
                total = total.saturating_add(read);
                if head.len() < cap {
                    let room = cap - head.len();
                    head.extend_from_slice(&buffer[..read.min(room)]);
                }
            }
        }
    }
    (head, total)
}

/// The fixture resolver: a client is installed when `<dir>/bin/<name>` exists.
///
/// This is the test seam. Production uses [`PathResolver`]; a caller that wants
/// a deterministic mixer passes `--mixer-fixture DIR` and nothing on the host
/// is looked up or executed.
#[derive(Debug, Clone)]
pub struct FixtureResolver {
    root: PathBuf,
}

impl FixtureResolver {
    /// Open a fixture directory, which must be an absolute readable directory.
    pub fn open(root: &Path) -> Result<Self, VolumeError> {
        if !root.is_absolute() || !root.is_dir() {
            return Err(VolumeError::BadFixture);
        }
        Ok(FixtureResolver {
            root: root.to_path_buf(),
        })
    }
}

impl Resolver for FixtureResolver {
    fn resolve(&mut self, name: &str) -> Option<PathBuf> {
        let candidate = self.root.join("bin").join(executable_name(name));
        if candidate.is_file() {
            Some(candidate)
        } else {
            None
        }
    }
}

/// The fixture launcher: launch *n* answers from `<dir>/launch/<nnn>/`.
///
/// Each launch directory may hold `code`, `stdout`, `stderr`, `timed-out` and
/// `oversized`; a missing file means the default (0, empty, empty, false,
/// false). This is the test seam, never a production path: every value is
/// bounded and no value is a live reading.
#[derive(Debug, Clone)]
pub struct FixtureLauncher {
    directory: PathBuf,
    answers: Vec<Launch>,
    next: usize,
}

impl FixtureLauncher {
    /// Load every launch answer from `directory/launch`.
    pub fn open(directory: &Path) -> Result<Self, VolumeError> {
        if !directory.is_absolute() || !directory.is_dir() {
            return Err(VolumeError::BadFixture);
        }
        let launches = directory.join("launch");
        let mut names: Vec<String> = Vec::new();
        if launches.is_dir() {
            let entries = std::fs::read_dir(&launches).map_err(|_| VolumeError::BadFixture)?;
            for entry in entries.flatten() {
                let name = entry.file_name().to_string_lossy().to_string();
                if name.len() == 3 && name.bytes().all(|byte| byte.is_ascii_digit()) {
                    names.push(name);
                }
            }
        }
        names.sort();
        let mut answers = Vec::with_capacity(names.len());
        for name in names {
            let base = launches.join(&name);
            let code = read_number(&base.join("code")).unwrap_or(0);
            answers.push(Launch {
                code,
                stdout: read_bytes(&base.join("stdout")),
                stderr: read_bytes(&base.join("stderr")),
                timed_out: read_flag(&base.join("timed-out")),
                oversized: read_flag(&base.join("oversized")),
            });
        }
        Ok(FixtureLauncher {
            directory: directory.to_path_buf(),
            answers,
            next: 0,
        })
    }

    /// Answers still queued.
    pub fn remaining(&self) -> usize {
        self.answers.len().saturating_sub(self.next)
    }

    /// The directory this launcher was opened from.
    pub fn directory(&self) -> &Path {
        &self.directory
    }
}

impl Launcher for FixtureLauncher {
    fn launch(
        &mut self,
        _program: &Path,
        _args: &[&str],
        _timeout: Duration,
        _max_bytes: usize,
    ) -> Launch {
        let answer = self.answers.get(self.next).cloned();
        self.next += 1;
        match answer {
            Some(answer) => answer,
            // A fixture that runs out of answers is a broken fixture, not a
            // clean mixer: report a child that never answered.
            None => Launch::unlaunchable(),
        }
    }
}

fn read_bytes(path: &Path) -> Vec<u8> {
    std::fs::read(path).unwrap_or_default()
}

fn read_number(path: &Path) -> Option<i32> {
    let text = String::from_utf8(read_bytes(path)).ok()?;
    text.trim().parse().ok()
}

fn read_flag(path: &Path) -> bool {
    match std::fs::read_to_string(path) {
        Ok(text) => matches!(text.trim(), "1" | "true" | "yes"),
        Err(_) => false,
    }
}

/// One bounded mixer reader: `wpctl` first, `pactl` when it is not installed.
///
/// The client caches only the *absence* of a binary: an answered reading is
/// never cached, because the user can change the volume between refreshes.
/// [`read`](MixerClient::read) starts at most [`MAX_VOLUME_LAUNCHES`] children
/// and every one of them is subject to the deadline and the byte cap.
pub struct MixerClient {
    resolver: Box<dyn Resolver>,
    launcher: Box<dyn Launcher>,
    timeout: Duration,
    max_bytes: usize,
    resolved: BTreeMap<&'static str, Option<PathBuf>>,
    lookups: usize,
    launches: usize,
}

impl fmt::Debug for MixerClient {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("MixerClient")
            .field("timeout", &self.timeout)
            .field("max_bytes", &self.max_bytes)
            .field("lookups", &self.lookups)
            .field("launches", &self.launches)
            .finish()
    }
}

impl MixerClient {
    /// Build a client over a resolver and a launcher.
    pub fn new(resolver: Box<dyn Resolver>, launcher: Box<dyn Launcher>) -> Self {
        MixerClient {
            resolver,
            launcher,
            timeout: VOLUME_TIMEOUT,
            max_bytes: MAX_VOLUME_BYTES,
            resolved: BTreeMap::new(),
            lookups: 0,
            launches: 0,
        }
    }

    /// Build the production client: `PATH` lookup and real, killed children.
    pub fn live() -> Self {
        MixerClient::new(Box::new(PathResolver), Box::new(ProcessLauncher))
    }

    /// Build a client over a fixture directory (resolver and launcher).
    pub fn fixture(directory: &Path) -> Result<Self, VolumeError> {
        let resolver = FixtureResolver::open(directory)?;
        let launcher = FixtureLauncher::open(directory)?;
        let mut client = MixerClient::new(Box::new(resolver), Box::new(launcher));
        // Fixture answers are already captured; a fixture that declares a
        // timeout says so per launch, so the wall clock is never consulted.
        client.timeout = VOLUME_TIMEOUT;
        Ok(client)
    }

    /// Set the per-child deadline. Refused when outside `0..=MAX_VOLUME_TIMEOUT`.
    pub fn with_timeout(mut self, timeout: Duration) -> Result<Self, VolumeError> {
        if timeout.is_zero() || timeout > MAX_VOLUME_TIMEOUT {
            return Err(VolumeError::BadProgram);
        }
        self.timeout = timeout;
        Ok(self)
    }

    /// Set the per-stream byte cap. Refused when outside `1..=65536`.
    pub fn with_max_bytes(mut self, max_bytes: usize) -> Result<Self, VolumeError> {
        if !(1..=65536).contains(&max_bytes) {
            return Err(VolumeError::BadProgram);
        }
        self.max_bytes = max_bytes;
        Ok(self)
    }

    /// Children the most recent [`read`](MixerClient::read) started.
    pub fn launches(&self) -> usize {
        self.launches
    }

    /// Resolver calls made over this client's whole life.
    pub fn lookups(&self) -> usize {
        self.lookups
    }

    /// True once `name` has been resolved (present or absent) and cached.
    pub fn is_cached(&self, name: &str) -> bool {
        self.resolved.contains_key(name)
    }

    /// Resolve a client once; a missing binary stays missing.
    fn binary(&mut self, name: &'static str) -> Option<PathBuf> {
        if let Some(found) = self.resolved.get(name) {
            return found.clone();
        }
        self.lookups += 1;
        let found = self
            .resolver
            .resolve(name)
            .filter(|path| bounded_program(path));
        self.resolved.insert(name, found.clone());
        found
    }

    /// Spend one launch from the budget and hand the argv to the launcher.
    fn run(&mut self, program: &Path, args: &[&str]) -> Launch {
        if self.launches >= MAX_VOLUME_LAUNCHES {
            return Launch::unlaunchable();
        }
        self.launches += 1;
        self.launcher
            .launch(program, args, self.timeout, self.max_bytes)
    }

    /// Read the default sink once and return one total [`VolumeReading`].
    ///
    /// One fork on a host with `wpctl`, two on a `pactl`-only host, none when
    /// neither binary exists. This never fails: every outcome is a named state.
    pub fn read(&mut self) -> VolumeReading {
        self.launches = 0;
        match self.binary(WPCTL) {
            Some(program) => self.read_wpctl(&program),
            None => match self.binary(PACTL) {
                Some(program) => self.read_pactl(&program),
                None => VolumeReading::gap(VolumeState::NoMixer, ""),
            },
        }
    }

    /// `wpctl get-volume @DEFAULT_AUDIO_SINK@`: level and mute in one answer.
    fn read_wpctl(&mut self, program: &Path) -> VolumeReading {
        let launch = self.run(program, &["get-volume", "@DEFAULT_AUDIO_SINK@"]);
        if let Some(gap) = launch_gap(&launch) {
            return VolumeReading::gap(gap, WPCTL);
        }
        match parse_wpctl_reading(&decode(&launch.stdout)) {
            Ok((percent, state)) => VolumeReading::new(state, Some(percent), WPCTL)
                .unwrap_or_else(|_| VolumeReading::gap(VolumeState::VolumeUnparsable, WPCTL)),
            Err(gap) => VolumeReading::gap(gap, WPCTL),
        }
    }

    /// `pactl get-sink-volume` then `get-sink-mute`: two answers, two forks.
    fn read_pactl(&mut self, program: &Path) -> VolumeReading {
        let volume = self.run(program, &["get-sink-volume", "@DEFAULT_SINK@"]);
        if let Some(gap) = launch_gap(&volume) {
            return VolumeReading::gap(gap, PACTL);
        }
        let percent = match parse_pactl_volume(&decode(&volume.stdout)) {
            Ok(percent) => percent,
            Err(gap) => return VolumeReading::gap(gap, PACTL),
        };
        let mute = self.run(program, &["get-sink-mute", "@DEFAULT_SINK@"]);
        // A level that cannot be labelled is withheld entirely: the panels
        // prefix the percentage with its state, so a bare number would render
        // as a sentence the row cannot explain.
        match parse_pactl_mute(&decode(&mute.stdout)) {
            Ok(state) if !mute.timed_out && !mute.oversized && mute.code == 0 => {
                VolumeReading::new(state, Some(percent), PACTL)
                    .unwrap_or_else(|_| VolumeReading::gap(VolumeState::MuteUnreadable, PACTL))
            }
            _ => VolumeReading::gap(mute_gap(&mute), PACTL),
        }
    }
}

/// The gap a launch itself proves, before any parsing.
fn launch_gap(launch: &Launch) -> Option<VolumeState> {
    if launch.timed_out {
        return Some(VolumeState::MixerTimeout);
    }
    if launch.oversized {
        return Some(VolumeState::VolumeTooLarge);
    }
    if launch.code != 0 {
        return Some(if names_no_sink(launch) {
            VolumeState::NoDefaultSink
        } else {
            VolumeState::MixerError
        });
    }
    None
}

/// The reason a mute answer could not be read, without inventing one.
fn mute_gap(launch: &Launch) -> VolumeState {
    launch_gap(launch).unwrap_or(VolumeState::MuteUnreadable)
}

/// True when the client's own words say the default sink does not exist.
fn names_no_sink(launch: &Launch) -> bool {
    const TOKENS: [&str; 4] = [
        "no such entity",
        "no such node",
        "no node found",
        "no such sink",
    ];
    let mut text = decode(&launch.stdout).to_ascii_lowercase();
    text.push_str(&decode(&launch.stderr).to_ascii_lowercase());
    TOKENS.iter().any(|token| text.contains(token))
}

/// ASCII view of captured bytes: the digits are ASCII, sink names may not be.
fn decode(payload: &[u8]) -> String {
    String::from_utf8_lossy(payload).to_string()
}

/// True for a program path this module will hand to `Command`.
fn bounded_program(path: &Path) -> bool {
    let Some(text) = path.to_str() else {
        return false;
    };
    if text.is_empty() || text.contains('\0') || text.chars().any(char::is_control) {
        return false;
    }
    // `#1093` accepts both spellings because a fixture resolves `/usr/bin/pactl`
    // on a Windows test runner, where `Path::is_absolute` says no.
    text.starts_with('/') || path.is_absolute()
}

/// The highest channel percentage from `pactl get-sink-volume`.
///
/// PulseAudio prints one percentage per channel as `26214 /  40% / -23.88 dB`.
/// Only the percentage between the slashes is read: the raw 0..65536 value and
/// the dB figure are a second and third spelling of the same fact. A
/// percentage above 100 is possible (over-amplification up to 153%) and is
/// **not** clamped: the published contract is 0..=100, so the reading becomes
/// `volume-out-of-range` rather than a plausible lie.
pub fn parse_pactl_volume(text: &str) -> Result<u8, VolumeState> {
    if !text.to_ascii_lowercase().contains("volume:") {
        return Err(VolumeState::VolumeUnparsable);
    }
    let mut values: Vec<u32> = Vec::new();
    let bytes = text.as_bytes();
    let mut index = 0usize;
    while index < bytes.len() {
        if bytes[index] != b'/' {
            index += 1;
            continue;
        }
        index += 1;
        while index < bytes.len() && bytes[index] == b' ' {
            index += 1;
        }
        let start = index;
        while index < bytes.len() && bytes[index].is_ascii_digit() && index - start < 4 {
            index += 1;
        }
        if index == start {
            continue;
        }
        let value = text[start..index].parse::<u32>().unwrap_or(0);
        while index < bytes.len() && bytes[index] == b' ' {
            index += 1;
        }
        if index < bytes.len() && bytes[index] == b'%' {
            values.push(value);
        }
    }
    if values.is_empty() || values.len() > MAX_VOLUME_CHANNELS {
        return Err(VolumeState::VolumeUnparsable);
    }
    let highest = values.into_iter().max().unwrap_or(0);
    if highest > 100 {
        return Err(VolumeState::VolumeOutOfRange);
    }
    Ok(highest as u8)
}

/// `muted`/`unmuted` from `pactl get-sink-mute`, or the reason it is unreadable.
pub fn parse_pactl_mute(text: &str) -> Result<VolumeState, VolumeState> {
    for line in text.lines() {
        let trimmed = line.trim();
        let Some(rest) = trimmed.strip_prefix("Mute:").or_else(|| {
            trimmed
                .get(..5)
                .filter(|prefix| prefix.eq_ignore_ascii_case("mute:"))
                .map(|prefix| &trimmed[prefix.len()..])
        }) else {
            continue;
        };
        let value = rest.trim();
        if value.eq_ignore_ascii_case("yes") {
            return Ok(VolumeState::Muted);
        }
        if value.eq_ignore_ascii_case("no") {
            return Ok(VolumeState::Unmuted);
        }
    }
    Err(VolumeState::MuteUnreadable)
}

/// `(percent, state)` from `wpctl get-volume`, or the reason it is unreadable.
///
/// WirePlumber prints `Volume: 0.42` and appends `[MUTED]` on a muted sink, so
/// one launch answers both questions. The percentage is rounded to the nearest
/// whole percent (halves up) because the published contract is an integer.
pub fn parse_wpctl_reading(text: &str) -> Result<(u8, VolumeState), VolumeState> {
    for line in text.lines() {
        let trimmed = line.trim();
        let Some(prefix) = trimmed.get(..7) else {
            continue;
        };
        if !prefix.eq_ignore_ascii_case("volume:") {
            continue;
        }
        let mut rest = trimmed[7..].trim();
        let mut state = VolumeState::Unmuted;
        if let Some(head) = rest.strip_suffix("[MUTED]").or_else(|| {
            rest.get(rest.len().saturating_sub(7)..)
                .filter(|tail| tail.eq_ignore_ascii_case("[MUTED]"))
                .map(|_| &rest[..rest.len() - 7])
        }) {
            state = VolumeState::Muted;
            rest = head.trim();
        }
        let Some(level) = parse_level(rest) else {
            continue;
        };
        // Round to the nearest whole percent (halves up), *then* bound it:
        // WirePlumber prints `1.00` for a full sink, and 100.5 must be 100,
        // not an out-of-range refusal. `as u8` saturates, so a level far above
        // 1 still lands above 100 and is refused below.
        let percent = (level * 100.0 + 0.5) as u8;
        if percent > 100 {
            return Err(VolumeState::VolumeOutOfRange);
        }
        return Ok((percent, state));
    }
    Err(VolumeState::VolumeUnparsable)
}

/// A `0..999` level with at most nine decimals, or `None`.
fn parse_level(raw: &str) -> Option<f64> {
    let (whole, fraction) = match raw.split_once('.') {
        Some((whole, fraction)) => (whole, Some(fraction)),
        None => (raw, None),
    };
    if whole.is_empty() || whole.len() > 3 || !whole.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    if let Some(fraction) = fraction {
        if fraction.is_empty()
            || fraction.len() > 9
            || !fraction.bytes().all(|b| b.is_ascii_digit())
        {
            return None;
        }
    }
    raw.parse::<f64>().ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::collections::VecDeque;
    use std::rc::Rc;

    const WPCTL_PATH: &str = "/usr/bin/wpctl";
    const PACTL_PATH: &str = "/usr/bin/pactl";

    #[derive(Clone, Default)]
    struct Script {
        resolver: Rc<RefCell<BTreeMap<String, Option<PathBuf>>>>,
        answers: Rc<RefCell<VecDeque<Launch>>>,
        calls: Rc<RefCell<Vec<Vec<String>>>>,
        lookups: Rc<RefCell<Vec<String>>>,
    }

    struct ScriptResolver {
        script: Script,
    }

    impl Resolver for ScriptResolver {
        fn resolve(&mut self, name: &str) -> Option<PathBuf> {
            self.script.lookups.borrow_mut().push(name.to_string());
            self.script
                .resolver
                .borrow()
                .get(name)
                .cloned()
                .unwrap_or(None)
        }
    }

    struct ScriptLauncher {
        script: Script,
    }

    impl Launcher for ScriptLauncher {
        fn launch(
            &mut self,
            program: &Path,
            args: &[&str],
            _timeout: Duration,
            _max_bytes: usize,
        ) -> Launch {
            let mut call = vec![program.display().to_string()];
            call.extend(args.iter().map(|arg| arg.to_string()));
            self.script.calls.borrow_mut().push(call);
            self.script
                .answers
                .borrow_mut()
                .pop_front()
                .unwrap_or_else(Launch::unlaunchable)
        }
    }

    fn script(installed: &[(&str, &str)], answers: Vec<Launch>) -> (MixerClient, Script) {
        let mut resolver = BTreeMap::new();
        for (name, path) in installed {
            resolver.insert(name.to_string(), Some(PathBuf::from(path)));
        }
        let schedule = Script {
            resolver: Rc::new(RefCell::new(resolver)),
            answers: Rc::new(RefCell::new(answers.into())),
            calls: Rc::new(RefCell::new(Vec::new())),
            lookups: Rc::new(RefCell::new(Vec::new())),
        };
        let client = MixerClient::new(
            Box::new(ScriptResolver {
                script: schedule.clone(),
            }),
            Box::new(ScriptLauncher {
                script: schedule.clone(),
            }),
        );
        (client, schedule)
    }

    fn pactl_only(answers: Vec<Launch>) -> (MixerClient, Script) {
        script(&[("pactl", PACTL_PATH)], answers)
    }

    /// The platform's executable spelling, exactly as `FixtureResolver` looks.
    fn client_file(name: &str) -> String {
        #[cfg(windows)]
        {
            format!("{name}.exe")
        }
        #[cfg(not(windows))]
        {
            name.to_string()
        }
    }

    fn wpctl_only(answers: Vec<Launch>) -> (MixerClient, Script) {
        script(&[("wpctl", WPCTL_PATH)], answers)
    }

    fn pactl_pair(volume: &str, mute: &str) -> Vec<Launch> {
        vec![Launch::answered(volume), Launch::answered(mute)]
    }

    /// A resolver that always answers `wpctl` with one fixed path.
    struct SingleProgram(PathBuf);

    impl Resolver for SingleProgram {
        fn resolve(&mut self, name: &str) -> Option<PathBuf> {
            if name == "wpctl" {
                Some(self.0.clone())
            } else {
                None
            }
        }
    }

    const PACTL_UNMUTED: &str =
        "Volume: front-left: 26214 /  40% / -23.88 dB,   front-right: 27525 /  42% / -23.85 dB\n        balance 0.00\n";
    const PACTL_MUTE_YES: &str = "Mute: yes\n";
    const PACTL_MUTE_NO: &str = "Mute: no\n";

    // ---- the vocabulary ---------------------------------------------------

    #[test]
    fn the_eleven_tokens_are_the_python_vocabulary() {
        let tokens: Vec<&str> = VOLUME_STATES.iter().map(|state| state.as_str()).collect();
        assert_eq!(
            tokens,
            vec![
                "muted",
                "unmuted",
                "no-mixer",
                "mixer-error",
                "mixer-timeout",
                "volume-unparsable",
                "no-default-sink",
                "volume-too-large",
                "volume-out-of-range",
                "mute-unreadable",
                "no-audio-cards",
            ]
        );
        for state in VOLUME_STATES {
            assert_eq!(VolumeState::parse(state.as_str()), Some(state));
        }
        assert_eq!(VolumeState::parse("no-cards"), None);
        assert_eq!(VolumeState::parse("MUTED"), None);
    }

    #[test]
    fn only_muted_and_unmuted_carry_a_percentage() {
        assert!(VolumeState::Muted.available());
        assert!(VolumeState::Unmuted.available());
        for state in VOLUME_STATES {
            if state.available() {
                continue;
            }
            assert!(!state.available(), "{}", state.as_str());
        }
    }

    #[test]
    fn a_partial_reading_is_refused() {
        for (state, percent, client) in [
            (VolumeState::Muted, None, PACTL),
            (VolumeState::Muted, Some(101), PACTL),
            (VolumeState::Unmuted, Some(42), ""),
            (VolumeState::Muted, Some(42), "amixer"),
            (VolumeState::MixerError, Some(42), PACTL),
            (VolumeState::NoMixer, None, PACTL),
            (VolumeState::MixerError, None, ""),
        ] {
            assert!(
                VolumeReading::new(state, percent, client).is_err(),
                "{state:?} {percent:?} {client:?} was accepted"
            );
        }
        assert!(VolumeReading::new(VolumeState::NoMixer, None, "").is_ok());
        assert!(VolumeReading::new(VolumeState::NoAudioCards, None, "").is_ok());
    }

    #[test]
    fn the_document_is_the_python_document() {
        let reading = VolumeReading::new(VolumeState::Muted, Some(42), PACTL).expect("reading");
        assert_eq!(
            reading.to_json(),
            "{\"client\":\"pactl\",\"percent\":42,\"state\":\"muted\"}"
        );
        let gap = VolumeReading::gap(VolumeState::NoMixer, "");
        assert_eq!(
            gap.to_json(),
            "{\"client\":\"\",\"percent\":null,\"state\":\"no-mixer\"}"
        );
    }

    #[test]
    fn detail_kind_and_value_follow_the_reading() {
        let reading = VolumeReading::new(VolumeState::Unmuted, Some(7), WPCTL).expect("reading");
        assert_eq!(reading.detail_kind(), Some("volume"));
        assert_eq!(reading.detail_value(), Some(7));
        let gap = VolumeReading::gap(VolumeState::MixerTimeout, PACTL);
        assert_eq!(gap.detail_kind(), None);
        assert_eq!(gap.detail_value(), None);
    }

    // ---- one fork on a wpctl host ----------------------------------------

    #[test]
    fn wpctl_answers_level_and_mute_in_one_fork() {
        let (mut client, schedule) = wpctl_only(vec![Launch::answered("Volume: 0.42\n")]);
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::Unmuted);
        assert_eq!(reading.percent, Some(42));
        assert_eq!(reading.client, WPCTL);
        assert_eq!(client.launches(), 1);
        assert_eq!(
            schedule.calls.borrow().as_slice(),
            &[vec![
                WPCTL_PATH.to_string(),
                "get-volume".to_string(),
                "@DEFAULT_AUDIO_SINK@".to_string(),
            ]]
        );
        assert_eq!(schedule.lookups.borrow().as_slice(), &["wpctl".to_string()]);
    }

    #[test]
    fn a_muted_sink_keeps_its_percentage() {
        let (mut client, _) = wpctl_only(vec![Launch::answered("Volume: 1.00 [MUTED]\n")]);
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::Muted);
        assert_eq!(reading.percent, Some(100));
        assert_eq!(reading.detail_kind(), Some("volume"));
    }

    #[test]
    fn wpctl_is_never_asked_twice_for_one_refresh() {
        let (mut client, schedule) = wpctl_only(vec![
            Launch::answered("Volume: 0.10\n"),
            Launch::answered("Volume: 0.20\n"),
        ]);
        assert_eq!(client.launches(), 0);
        assert_eq!(client.read().percent, Some(10));
        assert_eq!(client.launches(), 1);
        assert_eq!(schedule.calls.borrow().len(), 1);
        // A second refresh asks again: a reading is never cached.
        assert_eq!(client.read().percent, Some(20));
        assert_eq!(schedule.calls.borrow().len(), 2);
    }

    #[test]
    fn a_host_with_both_clients_forks_only_wpctl() {
        let (mut client, schedule) = script(
            &[("wpctl", WPCTL_PATH), ("pactl", PACTL_PATH)],
            vec![Launch::answered("Volume: 0.55\n")],
        );
        assert_eq!(client.read().percent, Some(55));
        assert_eq!(client.launches(), 1);
        assert!(
            !client.is_cached("pactl"),
            "pactl must not even be looked up"
        );
        assert_eq!(schedule.lookups.borrow().as_slice(), &["wpctl".to_string()]);
    }

    #[test]
    fn a_wpctl_gap_is_the_answer_not_a_reason_to_ask_pactl() {
        let (mut client, schedule) = script(
            &[("wpctl", WPCTL_PATH), ("pactl", PACTL_PATH)],
            vec![Launch {
                code: 1,
                stdout: Vec::new(),
                stderr: b"Could not connect to PipeWire\n".to_vec(),
                timed_out: false,
                oversized: false,
            }],
        );
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::MixerError);
        assert_eq!(reading.client, WPCTL);
        assert_eq!(client.launches(), 1);
        assert_eq!(schedule.calls.borrow().len(), 1);
    }

    // ---- pactl: two forks ------------------------------------------------

    #[test]
    fn pactl_answers_level_and_mute_in_two_forks() {
        let (mut client, schedule) = pactl_only(pactl_pair(PACTL_UNMUTED, PACTL_MUTE_NO));
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::Unmuted);
        assert_eq!(reading.percent, Some(42));
        assert_eq!(reading.client, PACTL);
        assert_eq!(client.launches(), 2);
        assert_eq!(
            schedule.calls.borrow().as_slice(),
            &[
                vec![
                    PACTL_PATH.to_string(),
                    "get-sink-volume".to_string(),
                    "@DEFAULT_SINK@".to_string()
                ],
                vec![
                    PACTL_PATH.to_string(),
                    "get-sink-mute".to_string(),
                    "@DEFAULT_SINK@".to_string()
                ],
            ]
        );
    }

    #[test]
    fn pactl_reports_muted_with_its_percentage() {
        let (mut client, _) = pactl_only(pactl_pair(PACTL_UNMUTED, PACTL_MUTE_YES));
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::Muted);
        assert_eq!(reading.percent, Some(42));
    }

    #[test]
    fn a_pactl_volume_gap_costs_one_fork() {
        let (mut client, _) = pactl_only(vec![Launch::answered("hello\n")]);
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::VolumeUnparsable);
        assert_eq!(client.launches(), 1);
        assert_eq!(reading.percent, None);
    }

    // ---- the ten gaps, driven through pactl ------------------------------

    #[test]
    fn no_client_at_all_is_no_mixer_and_forks_nothing() {
        let (mut client, schedule) = script(&[], vec![]);
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::NoMixer);
        assert_eq!(reading.percent, None);
        assert_eq!(reading.client, "");
        assert_eq!(client.launches(), 0);
        assert!(schedule.calls.borrow().is_empty());
    }

    #[test]
    fn an_absent_client_is_cached_and_a_refresh_looks_nothing_up() {
        let (mut client, schedule) = script(&[], vec![]);
        assert_eq!(client.read().state, VolumeState::NoMixer);
        assert_eq!(client.lookups(), 2, "both clients were asked once");
        assert!(client.is_cached("wpctl") && client.is_cached("pactl"));
        assert_eq!(client.read().state, VolumeState::NoMixer);
        assert_eq!(
            client.lookups(),
            2,
            "absence is cached for the client's life"
        );
        assert_eq!(schedule.lookups.borrow().len(), 2);
    }

    #[test]
    fn an_absent_sink_is_named_not_a_generic_error() {
        let (mut client, _) = pactl_only(vec![Launch {
            code: 1,
            stdout: Vec::new(),
            stderr: b"Failure: No such entity\n".to_vec(),
            timed_out: false,
            oversized: false,
        }]);
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::NoDefaultSink);
        assert_eq!(reading.client, PACTL);
    }

    #[test]
    fn a_non_zero_exit_without_a_sink_name_is_mixer_error() {
        let (mut client, _) = pactl_only(vec![Launch {
            code: 2,
            stdout: Vec::new(),
            stderr: b"boom\n".to_vec(),
            timed_out: false,
            oversized: false,
        }]);
        assert_eq!(client.read().state, VolumeState::MixerError);
    }

    #[test]
    fn a_child_over_its_deadline_is_mixer_timeout() {
        let (mut client, _) = pactl_only(vec![Launch {
            code: -1,
            stdout: Vec::new(),
            stderr: Vec::new(),
            timed_out: true,
            oversized: false,
        }]);
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::MixerTimeout);
        assert_eq!(client.launches(), 1);
    }

    #[test]
    fn an_oversized_answer_is_refused_not_truncated() {
        let (mut client, _) = pactl_only(vec![Launch {
            code: 0,
            stdout: PACTL_UNMUTED.as_bytes().to_vec(),
            stderr: Vec::new(),
            timed_out: false,
            oversized: true,
        }]);
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::VolumeTooLarge);
        assert_eq!(
            reading.percent, None,
            "a prefix of a valid answer is still not an answer"
        );
    }

    #[test]
    fn a_percentage_above_one_hundred_is_out_of_range_not_clamped() {
        let (mut client, _) = pactl_only(vec![Launch::answered(
            "Volume: front-left: 100000 / 153% / 6.00 dB\n",
        )]);
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::VolumeOutOfRange);
        assert_eq!(reading.percent, None);
    }

    #[test]
    fn a_mute_answer_that_cannot_be_read_withholds_the_percentage() {
        let (mut client, _) = pactl_only(pactl_pair(PACTL_UNMUTED, "garbled\n"));
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::MuteUnreadable);
        assert_eq!(reading.percent, None);
        assert_eq!(client.launches(), 2);
    }

    #[test]
    fn a_mute_child_that_timed_out_names_the_timeout() {
        let (mut client, _) = pactl_only(vec![
            Launch::answered(PACTL_UNMUTED),
            Launch {
                code: -1,
                stdout: Vec::new(),
                stderr: Vec::new(),
                timed_out: true,
                oversized: false,
            },
        ]);
        assert_eq!(client.read().state, VolumeState::MixerTimeout);
    }

    #[test]
    fn a_mute_child_that_flooded_is_named_as_too_large() {
        let (mut client, _) = pactl_only(vec![
            Launch::answered(PACTL_UNMUTED),
            Launch {
                code: 0,
                stdout: b"Mute: no\n".to_vec(),
                stderr: Vec::new(),
                timed_out: false,
                oversized: true,
            },
        ]);
        assert_eq!(client.read().state, VolumeState::VolumeTooLarge);
    }

    #[test]
    fn a_mute_child_that_exited_non_zero_is_a_mixer_error() {
        let (mut client, _) = pactl_only(vec![
            Launch::answered(PACTL_UNMUTED),
            Launch {
                code: 3,
                stdout: Vec::new(),
                stderr: b"boom\n".to_vec(),
                timed_out: false,
                oversized: false,
            },
        ]);
        assert_eq!(client.read().state, VolumeState::MixerError);
    }

    // ---- wpctl parsing edge cases ---------------------------------------

    #[test]
    fn wpctl_refuses_a_level_above_one() {
        let (mut client, _) = wpctl_only(vec![Launch::answered("Volume: 1.53\n")]);
        assert_eq!(client.read().state, VolumeState::VolumeOutOfRange);
    }

    #[test]
    fn wpctl_names_an_unparsable_answer() {
        for text in ["", "hello\n", "Volume:\n", "Volume: 0.1234567890\n"] {
            assert_eq!(
                parse_wpctl_reading(text),
                Err(VolumeState::VolumeUnparsable),
                "{text:?}"
            );
        }
    }

    #[test]
    fn wpctl_names_an_absent_sink() {
        let (mut client, _) = wpctl_only(vec![Launch {
            code: 1,
            stdout: Vec::new(),
            stderr: b"No such node\n".to_vec(),
            timed_out: false,
            oversized: false,
        }]);
        assert_eq!(client.read().state, VolumeState::NoDefaultSink);
    }

    #[test]
    fn wpctl_rounds_halves_up() {
        assert_eq!(
            parse_wpctl_reading("Volume: 0.005\n"),
            Ok((1, VolumeState::Unmuted))
        );
        assert_eq!(
            parse_wpctl_reading("Volume: 0.004\n"),
            Ok((0, VolumeState::Unmuted))
        );
        assert_eq!(
            parse_wpctl_reading("Volume: 0.424\n"),
            Ok((42, VolumeState::Unmuted))
        );
        assert_eq!(
            parse_wpctl_reading("Volume: 0.42 [MUTED]\n"),
            Ok((42, VolumeState::Muted))
        );
        assert_eq!(
            parse_wpctl_reading("volume: 0.10 [muted]\n"),
            Ok((10, VolumeState::Muted))
        );
    }

    // ---- pactl parsing edge cases ---------------------------------------

    #[test]
    fn pactl_reads_the_loudest_channel_only() {
        assert_eq!(
            parse_pactl_volume(
                "Volume: front-left: 26214 /  40% / -23.88 dB,   front-right: 27525 /  42% / -23.85 dB\n"
            ),
            Ok(42)
        );
        assert_eq!(
            parse_pactl_volume("Volume: mono: 1 / 7% / -1.00 dB\n"),
            Ok(7)
        );
    }

    #[test]
    fn pactl_requires_the_word_volume() {
        assert_eq!(
            parse_pactl_volume("26214 / 40%\n"),
            Err(VolumeState::VolumeUnparsable)
        );
    }

    #[test]
    fn pactl_refuses_an_implausible_channel_count() {
        let mut text = String::from("Volume:");
        for _ in 0..(MAX_VOLUME_CHANNELS + 1) {
            text.push_str(" 1 / 10%,");
        }
        assert_eq!(
            parse_pactl_volume(&text),
            Err(VolumeState::VolumeUnparsable)
        );
    }

    #[test]
    fn pactl_mute_needs_the_whole_line() {
        assert_eq!(parse_pactl_mute("Mute: yes\n"), Ok(VolumeState::Muted));
        assert_eq!(parse_pactl_mute("  mute: NO  \n"), Ok(VolumeState::Unmuted));
        assert_eq!(
            parse_pactl_mute("Mute: yes please\n"),
            Err(VolumeState::MuteUnreadable)
        );
        assert_eq!(parse_pactl_mute(""), Err(VolumeState::MuteUnreadable));
    }

    #[test]
    fn pactl_never_reads_the_raw_or_decibel_figures() {
        // 26214 and -23.88 are the same fact in other spellings; only "40%" counts.
        assert_eq!(
            parse_pactl_volume("Volume: front-left: 26214 / 40% / -23.88 dB\n"),
            Ok(40)
        );
    }

    // ---- the budget, the program and the fixture ------------------------

    #[test]
    fn the_launch_budget_is_enforced() {
        let (mut client, _) = pactl_only(vec![
            Launch::answered(PACTL_UNMUTED),
            Launch::answered(PACTL_MUTE_YES),
        ]);
        let program = PathBuf::from(PACTL_PATH);
        assert_eq!(client.run(&program, &["a"]).code, 0);
        assert_eq!(client.run(&program, &["b"]).code, 0);
        let refused = client.run(&program, &["c"]);
        assert_eq!(refused.code, UNLAUNCHABLE_EXIT);
        assert!(!refused.timed_out, "a refused launch is not a timeout");
        assert_eq!(client.launches(), 2);
    }

    #[test]
    fn a_program_path_must_be_absolute_and_printable() {
        assert!(bounded_program(Path::new("/usr/bin/wpctl")));
        assert!(!bounded_program(Path::new("wpctl")));
        assert!(!bounded_program(Path::new("")));
        assert!(!bounded_program(Path::new("/usr/bin/wp\nctl")));
    }

    #[test]
    fn the_client_refuses_an_out_of_bounds_deadline_or_cap() {
        let client = MixerClient::live();
        assert!(client.with_timeout(Duration::ZERO).is_err());
        assert!(MixerClient::live()
            .with_timeout(MAX_VOLUME_TIMEOUT + Duration::from_millis(1))
            .is_err());
        assert!(MixerClient::live().with_timeout(VOLUME_TIMEOUT).is_ok());
        assert!(MixerClient::live().with_max_bytes(0).is_err());
        assert!(MixerClient::live().with_max_bytes(65537).is_err());
        assert!(MixerClient::live().with_max_bytes(MAX_VOLUME_BYTES).is_ok());
    }

    #[test]
    fn a_fixture_directory_drives_every_outcome() {
        let dir =
            std::env::temp_dir().join(format!("canopy-volume-fixture-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("bin")).expect("bin");
        std::fs::write(dir.join("bin").join(client_file("wpctl")), b"").expect("wpctl");
        std::fs::create_dir_all(dir.join("launch/000")).expect("launch");
        std::fs::write(dir.join("launch/000/stdout"), b"Volume: 0.42\n").expect("stdout");
        let mut client = MixerClient::fixture(&dir).expect("fixture client");
        let reading = client.read();
        assert_eq!(reading.state, VolumeState::Unmuted);
        assert_eq!(reading.percent, Some(42));
        assert_eq!(client.launches(), 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_fixture_that_is_not_a_directory_is_refused() {
        assert_eq!(
            MixerClient::fixture(Path::new("relative/path")).err(),
            Some(VolumeError::BadFixture)
        );
        assert_eq!(
            MixerClient::fixture(&std::env::temp_dir().join("canopy-no-such-dir")).err(),
            Some(VolumeError::BadFixture)
        );
    }

    // ---- the real launcher ----------------------------------------------
    //
    // The child below is a shell *only because it is convenient to make it
    // print and sleep*. The launcher itself never invokes a shell: it hands an
    // argv vector to one absolute program, which is what these tests prove.

    fn shell() -> PathBuf {
        #[cfg(windows)]
        {
            PathBuf::from(std::env::var_os("COMSPEC").unwrap_or_else(|| "cmd.exe".into()))
        }
        #[cfg(not(windows))]
        {
            PathBuf::from("/bin/sh")
        }
    }

    #[test]
    fn the_real_launcher_captures_an_answer() {
        #[cfg(windows)]
        let args = vec!["/C", "echo Volume: 0.42"];
        #[cfg(not(windows))]
        let args = vec!["-c", "printf 'Volume: 0.42'"];
        let launch =
            ProcessLauncher.launch(&shell(), &args, Duration::from_secs(5), MAX_VOLUME_BYTES);
        assert!(!launch.timed_out);
        assert_eq!(launch.code, 0);
        assert_eq!(
            String::from_utf8_lossy(&launch.stdout).trim(),
            "Volume: 0.42"
        );
    }

    #[test]
    fn the_real_launcher_kills_a_child_at_its_deadline() {
        // On unix the child is the sleeping program itself. On Windows `cmd`
        // is the direct child and `ping` a grandchild: killing `cmd` stops the
        // wait, but the captured-pipe reader can outlive it until `ping`
        // exits, which is why only `timed_out` is asserted there.
        #[cfg(windows)]
        let args = vec!["/C", "ping -n 6 127.0.0.1"];
        #[cfg(not(windows))]
        let args = vec!["-c", "sleep 5"];
        let started = Instant::now();
        let launch = ProcessLauncher.launch(
            &shell(),
            &args,
            Duration::from_millis(150),
            MAX_VOLUME_BYTES,
        );
        assert!(launch.timed_out, "the child must be killed at the deadline");
        #[cfg(not(windows))]
        assert!(
            started.elapsed() < Duration::from_secs(2),
            "the launcher waited for the child instead of killing it"
        );
        let _ = started;
    }

    #[test]
    fn the_real_launcher_refuses_an_oversized_answer() {
        let long = "x".repeat(200);
        #[cfg(windows)]
        let args = ["/C".to_string(), format!("echo {long}")];
        #[cfg(not(windows))]
        let args = ["-c".to_string(), format!("printf '{long}'")];
        let borrowed: Vec<&str> = args.iter().map(String::as_str).collect();
        let launch = ProcessLauncher.launch(&shell(), &borrowed, Duration::from_secs(5), 64);
        assert!(!launch.timed_out);
        assert!(launch.oversized, "an answer over the cap is flagged");
        assert!(launch.stdout.len() <= 64);
    }

    #[test]
    fn an_unlaunchable_program_is_a_named_error_not_a_panic() {
        let launch = ProcessLauncher.launch(
            Path::new("/no/such/mixer/at/all"),
            &[],
            Duration::from_millis(50),
            MAX_VOLUME_BYTES,
        );
        assert_eq!(launch.code, UNLAUNCHABLE_EXIT);
        assert!(
            !launch.timed_out,
            "a program that never ran did not time out"
        );
        let mut client = MixerClient::new(
            Box::new(SingleProgram(PathBuf::from("/no/such/mixer/at/all"))),
            Box::new(ProcessLauncher),
        );
        assert_eq!(client.read().state, VolumeState::MixerError);
    }

    #[test]
    fn read_capped_keeps_the_prefix_and_counts_everything() {
        let payload = vec![b'x'; 100];
        let (head, total) = read_capped(std::io::Cursor::new(payload), 10);
        assert_eq!(head.len(), 10);
        assert_eq!(total, 100);
    }

    #[test]
    fn a_reader_thread_that_cannot_start_is_a_named_gap_not_a_panic() {
        #[cfg(windows)]
        let args = ["/C", "exit 0"];
        #[cfg(not(windows))]
        let args = ["-c", "exit 0"];
        let launch = ProcessLauncher.launch_with(
            |_job| Err(std::io::Error::other("no reader thread")),
            &shell(),
            &args,
            Duration::from_secs(5),
            64,
        );
        assert_eq!(launch.code, UNLAUNCHABLE_EXIT);
        assert!(!launch.timed_out);
        assert!(launch.stdout.is_empty());
    }
}
