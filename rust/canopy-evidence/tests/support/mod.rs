//! Shared fixtures for the integration tests.
//!
//! The manifest is built by a small renderer rather than by string surgery, so
//! each test mutates one typed field and the JSON stays well-formed even when
//! the test is about malformed input (that is what the corpus is for).

#![allow(dead_code)]

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

/// A 1x1 RGB PNG produced independently of this crate (Python `zlib`).
pub const PNG: &[u8] = &[
    0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
    0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
    0xde, 0x00, 0x00, 0x00, 0x0c, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0x63, 0x60, 0x60, 0x60, 0x00,
    0x00, 0x00, 0x04, 0x00, 0x01, 0xf6, 0x17, 0x38, 0x55, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e,
    0x44, 0xae, 0x42, 0x60, 0x82,
];

/// A second 1x1 RGB PNG with different pixel bytes, produced independently of
/// this crate (Python `zlib`). Used to show that a valid PNG swapped for
/// another valid PNG is only caught by a declared digest.
pub const PNG_RED: &[u8] = &[
    0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
    0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
    0xde, 0x00, 0x00, 0x00, 0x0c, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0x63, 0xf8, 0xcf, 0xc0, 0x00,
    0x00, 0x03, 0x01, 0x01, 0x00, 0xc9, 0xfe, 0x92, 0xef, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e,
    0x44, 0xae, 0x42, 0x60, 0x82,
];

/// A 40-hex commit id.
pub const GIT_SHA: &str = "0123456789abcdef0123456789abcdef01234567";

/// A 64-hex digest that is not the PNG's real digest.
pub fn other_digest() -> String {
    "b".repeat(64)
}

/// The real SHA-256 of [`PNG`].
pub fn png_digest() -> String {
    canopy_evidence::sha256::hex_digest(PNG)
}

static COUNTER: AtomicU64 = AtomicU64::new(0);

/// A unique temporary directory that removes itself.
#[derive(Debug)]
pub struct TempDir {
    path: PathBuf,
}

impl TempDir {
    /// Creates a directory under the system temp dir.
    pub fn new(label: &str) -> Self {
        let sequence = COUNTER.fetch_add(1, Ordering::Relaxed);
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|duration| duration.as_nanos())
            .unwrap_or(0);
        let path = std::env::temp_dir().join(format!(
            "canopy-evidence-{}-{label}-{sequence}-{nanos}",
            std::process::id()
        ));
        fs::create_dir_all(&path).expect("create temp dir");
        Self { path }
    }

    /// The directory path.
    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Writes a file, creating parent directories.
    pub fn write(&self, relative: &str, bytes: &[u8]) -> PathBuf {
        let path = self.path.join(relative);
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).expect("create parent dir");
        }
        fs::write(&path, bytes).expect("write fixture file");
        path
    }

    /// Removes a file if it exists.
    pub fn remove(&self, relative: &str) {
        let path = self.path.join(relative);
        if path.exists() {
            fs::remove_file(&path).expect("remove fixture file");
        }
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.path);
    }
}

/// One state entry in a rendered manifest.
#[derive(Debug, Clone)]
pub struct StateFixture {
    /// State name.
    pub name: String,
    /// Operator-visible trigger.
    pub trigger: String,
    /// Screenshot path as written in the manifest.
    pub screenshot: String,
    /// Claimed image digest.
    pub image_sha256: String,
    /// Reported window list.
    pub window_list: Vec<String>,
    /// Whether to emit `image_sha256` at all.
    pub include_hash: bool,
    /// Additional raw JSON members.
    pub extra: Vec<(String, String)>,
}

impl StateFixture {
    /// A state whose screenshot has the default fixture digest.
    pub fn new(name: &str) -> Self {
        Self {
            name: name.to_string(),
            trigger: "operator trigger".to_string(),
            screenshot: format!("{name}.png"),
            image_sha256: png_digest(),
            window_list: vec!["0x1 0 0 800 600 Canopy Classic".to_string()],
            // The capture script writes no per-state digest; a fixture is
            // "real" by default and tests opt in to a declared digest.
            include_hash: false,
            extra: Vec::new(),
        }
    }
}

/// A manifest under construction.
#[derive(Debug, Clone)]
pub struct Fixture {
    /// Schema tag.
    pub schema: String,
    /// Completeness flag.
    pub complete: bool,
    /// Capture exit code.
    pub exit_code: i64,
    /// Claimed commit.
    pub git_sha: String,
    /// Claimed binary digest.
    pub binary_sha256: String,
    /// Declared state count.
    pub state_count: usize,
    /// States.
    pub states: Vec<StateFixture>,
    /// Declared run log, relative to the directory.
    pub run_log: Option<String>,
    /// Additional raw JSON members inside `build`.
    pub extra_build: Vec<(String, String)>,
    /// Additional raw JSON members at the top level.
    pub extra_top: Vec<(String, String)>,
}

impl Fixture {
    /// A valid two-state manifest in the exact shape the capture script writes:
    /// build, guest, artifacts, and state entries without an image digest. The
    /// caller must write both PNGs (or choose not to, when testing absence).
    pub fn valid() -> Self {
        Self {
            schema: canopy_evidence::SCHEMA.to_string(),
            complete: true,
            exit_code: 0,
            git_sha: GIT_SHA.to_string(),
            binary_sha256: "a".repeat(64),
            state_count: 2,
            states: vec![
                StateFixture::new("01-default-desktop"),
                StateFixture::new("02-menu-first"),
            ],
            run_log: Some("run.log".to_string()),
            extra_build: Vec::new(),
            extra_top: Vec::new(),
        }
    }

    /// Renders the manifest as JSON text.
    pub fn render(&self) -> String {
        let states: Vec<String> = self.states.iter().map(render_state).collect();
        let mut build = vec![
            format!("\"git_sha\": {}", json_string(&self.git_sha)),
            format!(
                "\"binary\": {}",
                json_string("/home/canopy/canopy/build/canopy-classic-spike")
            ),
            format!("\"binary_sha256\": {}", json_string(&self.binary_sha256)),
            format!("\"workdir\": {}", json_string("/home/canopy/canopy")),
            "\"enable_system_apps\": false".to_string(),
        ];
        for (key, value) in &self.extra_build {
            build.push(format!("{}: {}", json_string(key), value));
        }
        let mut top = vec![
            format!("\"schema\": {}", json_string(&self.schema)),
            format!("\"generated_utc\": {}", json_string("2026-12-03T12:00:00Z")),
            format!("\"complete\": {}", self.complete),
            format!("\"exit_code\": {}", self.exit_code),
            format!("\"build\": {{{}}}", build.join(", ")),
            format!(
                "\"guest\": {{\"vm\": {}, \"ssh_host\": {}, \"ssh_port\": 2222, \"vt\": 1, \
                 \"display\": {}, \"locked_hint\": {}, \"idle_inhibitor\": false}}",
                json_string("canopy-mint"),
                json_string("127.0.0.1"),
                json_string(":0"),
                json_string("unlocked")
            ),
            format!("\"state_count\": {}", self.state_count),
            format!("\"states\": [{}]", states.join(", ")),
        ];
        if let Some(run_log) = &self.run_log {
            top.push(format!(
                "\"artifacts\": {{\"run_log\": {}}}",
                json_string(run_log)
            ));
        }
        for (key, value) in &self.extra_top {
            top.push(format!("{}: {}", json_string(key), value));
        }
        format!("{{{}}}", top.join(",\n  "))
    }

    /// Writes the manifest, the PNG for every state whose screenshot is a plain
    /// relative name, and the run log when declared.
    pub fn write(&self, dir: &TempDir) {
        for state in &self.states {
            if is_plain_relative(&state.screenshot) {
                dir.write(&state.screenshot, PNG);
            }
        }
        if let Some(run_log) = &self.run_log {
            dir.write(run_log, b"guest run log\n");
        }
        dir.write("manifest.json", self.render().as_bytes());
    }
}

fn is_plain_relative(path: &str) -> bool {
    !path.is_empty()
        && !path.starts_with('/')
        && !path.contains('\\')
        && !path.contains('\0')
        && !path.contains(':')
        && path.split('/').all(|component| component != "..")
}

fn render_state(state: &StateFixture) -> String {
    let mut members = vec![
        format!("\"name\": {}", json_string(&state.name)),
        format!("\"trigger\": {}", json_string(&state.trigger)),
        format!("\"captured_utc\": {}", json_string("2026-12-03T12:00:01Z")),
        format!("\"screenshot\": {}", json_string(&state.screenshot)),
        format!(
            "\"window_list\": [{}]",
            state
                .window_list
                .iter()
                .map(|window| json_string(window))
                .collect::<Vec<_>>()
                .join(", ")
        ),
    ];
    if state.include_hash {
        members.insert(
            4,
            format!("\"image_sha256\": {}", json_string(&state.image_sha256)),
        );
    }
    for (key, value) in &state.extra {
        members.push(format!("{}: {}", json_string(key), value));
    }
    format!("{{{}}}", members.join(", "))
}

/// JSON-escapes a string for the fixture renderer.
pub fn json_string(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    out.push('"');
    for character in text.chars() {
        match character {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            character if character < ' ' => {
                out.push_str(&format!("\\u{:04x}", character as u32));
            }
            character => out.push(character),
        }
    }
    out.push('"');
    out
}

/// A small deterministic RNG for the corpus.
#[derive(Debug, Clone)]
pub struct Rng(pub u64);

impl Rng {
    /// Next value (xorshift64*).
    pub fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.0 = x;
        x.wrapping_mul(0x2545_f491_4f6c_dd1d)
    }

    /// A value below `bound`.
    pub fn below(&mut self, bound: usize) -> usize {
        if bound == 0 {
            0
        } else {
            (self.next() % bound as u64) as usize
        }
    }
}
