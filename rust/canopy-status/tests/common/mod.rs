//! Shared fixture helper: every test owns a throwaway tree.
//!
//! Each integration test binary compiles this module separately, so helpers
//! used by only one of them look dead to the other.
#![allow(dead_code)]

use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};

use canopy_status::snapshot::{self, Snapshot};
use canopy_status::{probe, Environment, HostPaths, HostStatus};

static COUNTER: AtomicU64 = AtomicU64::new(0);

pub struct Fixture {
    root: PathBuf,
}

impl Fixture {
    pub fn new(tag: &str) -> Fixture {
        let sequence = COUNTER.fetch_add(1, Ordering::SeqCst);
        let root = std::env::temp_dir().join(format!(
            "canopy-status-test-{}-{}-{}",
            std::process::id(),
            sequence,
            tag
        ));
        fs::create_dir_all(&root).expect("create fixture root");
        Fixture { root }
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

    /// The `probe` contract document for this fixture tree.
    pub fn snapshot(&self) -> Snapshot {
        let paths = HostPaths::rooted(&self.root).expect("root fixture");
        snapshot::probe(&paths)
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.root);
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
