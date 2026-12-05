//! Shared fixture helper: every test owns a throwaway tree.
//!
//! Each integration test binary compiles this module separately, so helpers
//! used by only one of them look dead to the other.
#![allow(dead_code)]

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

use canopy_status::snapshot::{self, Snapshot};
use canopy_status::volume::MixerClient;
use canopy_status::{probe, Environment, HostPaths, HostStatus};

static COUNTER: AtomicU64 = AtomicU64::new(0);

fn temp_root(tag: &str) -> PathBuf {
    let sequence = COUNTER.fetch_add(1, Ordering::SeqCst);
    let root = std::env::temp_dir().join(format!(
        "canopy-status-test-{}-{}-{}",
        std::process::id(),
        sequence,
        tag
    ));
    let _ = fs::remove_dir_all(&root);
    fs::create_dir_all(&root).expect("create fixture root");
    root
}

pub struct Fixture {
    root: PathBuf,
}

impl Fixture {
    pub fn new(tag: &str) -> Fixture {
        Fixture {
            root: temp_root(tag),
        }
    }

    pub fn path(&self, relative: &str) -> PathBuf {
        let mut path = self.root.clone();
        for part in relative.split('/') {
            path.push(part);
        }
        path
    }

    pub fn dir(&self, relative: &str) {
        fs::create_dir_all(self.path(relative)).expect("create fixture dir");
    }

    pub fn file(&self, relative: &str, contents: &str) {
        let path = self.path(relative);
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).expect("create fixture parent");
        }
        fs::write(path, contents).expect("write fixture file");
    }

    pub fn probe(&self) -> HostStatus {
        let paths = HostPaths::rooted(&self.root).expect("root fixture");
        probe(&paths, &Environment::empty())
    }

    pub fn probe_env(&self, pairs: &[(&str, &str)]) -> HostStatus {
        let paths = HostPaths::rooted(&self.root).expect("root fixture");
        probe(&paths, &Environment::from_pairs(pairs.iter().copied()))
    }

    /// The `probe` contract document for this fixture tree, with a mixer that
    /// is not installed: an audio row here never claims a volume.
    pub fn snapshot(&self) -> Snapshot {
        self.snapshot_with_mixer(&Mixer::absent("no-mixer"))
    }

    /// The `probe` contract document for this tree, reading `mixer`.
    pub fn snapshot_with_mixer(&self, mixer: &Mixer) -> Snapshot {
        let paths = HostPaths::rooted(&self.root).expect("root fixture");
        let mut client = mixer.client();
        snapshot::probe_with(&paths, Some(&mut client))
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.root);
    }
}

/// One scripted mixer answer, written as the fixture tree
/// [`MixerClient::fixture`] reads: `launch/<nnn>/{code,stdout,stderr,…}`.
#[derive(Debug, Clone, Default)]
pub struct Answer {
    pub code: i32,
    pub stdout: Vec<u8>,
    pub stderr: Vec<u8>,
    pub timed_out: bool,
    pub oversized: bool,
}

impl Answer {
    pub fn answered(text: &str) -> Answer {
        Answer {
            code: 0,
            stdout: text.as_bytes().to_vec(),
            ..Answer::default()
        }
    }

    pub fn failed(code: i32, stderr: &str) -> Answer {
        Answer {
            code,
            stderr: stderr.as_bytes().to_vec(),
            ..Answer::default()
        }
    }

    pub fn timed_out() -> Answer {
        Answer {
            code: -1,
            timed_out: true,
            ..Answer::default()
        }
    }

    pub fn oversized(stdout: &str) -> Answer {
        Answer {
            code: 0,
            stdout: stdout.as_bytes().to_vec(),
            oversized: true,
            ..Answer::default()
        }
    }
}

/// A throwaway mixer fixture: which clients exist, and what each fork says.
pub struct Mixer {
    root: PathBuf,
}

impl Mixer {
    /// A mixer fixture with no client installed and no answer queued.
    pub fn absent(tag: &str) -> Mixer {
        let root = temp_root(&format!("mixer-{tag}"));
        fs::create_dir_all(root.join("bin")).expect("mixer bin");
        Mixer { root }
    }

    /// Declare one client installed (`bin/<name>` exists).
    pub fn install(self, name: &str) -> Mixer {
        let path = self.root.join("bin").join(executable(name));
        fs::write(path, b"").expect("write client stub");
        self
    }

    /// Queue one answer, in launch order.
    pub fn answer(self, index: usize, answer: &Answer) -> Mixer {
        let base = self.root.join("launch").join(format!("{index:03}"));
        fs::create_dir_all(&base).expect("launch dir");
        fs::write(base.join("code"), answer.code.to_string()).expect("code");
        fs::write(base.join("stdout"), &answer.stdout).expect("stdout");
        fs::write(base.join("stderr"), &answer.stderr).expect("stderr");
        fs::write(base.join("timed-out"), flag(answer.timed_out)).expect("timed-out");
        fs::write(base.join("oversized"), flag(answer.oversized)).expect("oversized");
        self
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    pub fn client(&self) -> MixerClient {
        MixerClient::fixture(&self.root).expect("fixture client")
    }
}

impl Drop for Mixer {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.root);
    }
}

fn executable(name: &str) -> String {
    #[cfg(windows)]
    {
        format!("{name}.exe")
    }
    #[cfg(not(windows))]
    {
        name.to_string()
    }
}

fn flag(value: bool) -> &'static str {
    if value {
        "1"
    } else {
        "0"
    }
}

pub const ROUTE_HEADER: &str =
    "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n";

pub fn default_route(interface: &str) -> String {
    format!("{ROUTE_HEADER}{interface}\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n")
}

pub fn no_default_route(interface: &str) -> String {
    format!("{ROUTE_HEADER}{interface}\t0002A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
}

pub const CARDS: &str =
    " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n                      HDA Intel PCH at 0xf7f10000 irq 30\n";

pub fn battery(fixture: &Fixture, device: &str, capacity: &str, status: &str) {
    fixture.file(
        &format!("sys/class/power_supply/{device}/type"),
        "Battery\n",
    );
    fixture.file(
        &format!("sys/class/power_supply/{device}/capacity"),
        capacity,
    );
    fixture.file(&format!("sys/class/power_supply/{device}/status"), status);
}
