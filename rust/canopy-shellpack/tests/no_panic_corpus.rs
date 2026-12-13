//! A hostile-input corpus: 2,048 generated manifest mutants must not panic.
//!
//! The corpus is generated from a fixed seed, so a failure is reproducible and
//! CI needs no fixtures. The assertions are deliberately stronger than "did not
//! panic": every refusal must carry a known code and a bounded printable
//! sentence, and every accepted mutant must survive all four phases with
//! invariants intact, so a generator that only replays harmless input cannot
//! make this test vacuous.

use canopy_shellpack::{
    apply, parse_manifest, prepare, rollback, verify, EntryFact, EntryKind, Manifest,
    OperationKind, Refusal, RefusalReason, MAX_MESSAGE_CHARS,
};

/// Number of manifest mutants. The task floor is 1,000; this doubles it.
const MUTANTS: usize = 2_048;

const DIGEST: &str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
const OTHER_DIGEST: &str = "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210";
const INSTALL_ROOT: &str = "/state/demo";
const PACK_ROOT: &str = "/packs/demo";

/// xorshift64*: small, deterministic, and enough to shuffle an alphabet.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.0 = x;
        x.wrapping_mul(0x2545_f491_4f6c_dd1d)
    }

    fn below(&mut self, bound: usize) -> usize {
        if bound == 0 {
            return 0;
        }
        usize::try_from(self.next() % u64::try_from(bound).unwrap_or(1)).unwrap_or(0)
    }
}

fn base_manifest() -> String {
    format!(
        concat!(
            r#"{{"id":"org.example.shell.demo","version":"1.0.0","api_minimum":1,"#,
            r#""trust":"third-party","files":["#,
            r#"{{"path":"ui/Main.qml","sha256":"{DIGEST}","mode":"0644"}},"#,
            r#"{{"path":"ui/widgets/Card.qml","sha256":"{OTHER_DIGEST}","mode":"0600"}}"#,
            r#"]}}"#
        ),
        DIGEST = DIGEST,
        OTHER_DIGEST = OTHER_DIGEST
    )
}

const ALPHABET: &[u8] =
    b"{}[],:\"0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.-_ \\/\n\t\x00\xff";

fn mutate(base: &[u8], rng: &mut Rng) -> Vec<u8> {
    let mut data = base.to_vec();
    let edits = 1 + rng.below(5);
    for _ in 0..edits {
        if data.is_empty() {
            break;
        }
        match rng.below(5) {
            0 => {
                let at = rng.below(data.len());
                data[at] = ALPHABET[rng.below(ALPHABET.len())];
            }
            1 => {
                let at = rng.below(data.len());
                data.remove(at);
            }
            2 => {
                let at = rng.below(data.len());
                data.insert(at, ALPHABET[rng.below(ALPHABET.len())]);
            }
            3 => {
                let start = rng.below(data.len());
                let end = rng.below(data.len());
                let (start, end) = if start <= end {
                    (start, end)
                } else {
                    (end, start)
                };
                let chunk = data[start..end].to_vec();
                let at = rng.below(data.len());
                data.splice(at..at, chunk);
            }
            _ => {
                let length = rng.below(96);
                data = (0..length)
                    .map(|_| ALPHABET[rng.below(ALPHABET.len())])
                    .collect();
            }
        }
    }
    data
}

fn assert_refusal(refusal: &Refusal) {
    let code = refusal.code();
    assert!(
        RefusalReason::ALL
            .iter()
            .any(|known| known.as_str() == code),
        "unknown refusal code {code:?}"
    );
    assert!(!code.is_empty());
    let message = refusal.message();
    assert!(!message.is_empty(), "refusal {code} has no message");
    assert!(
        message.chars().count() <= MAX_MESSAGE_CHARS,
        "refusal {code} message is {} characters",
        message.chars().count()
    );
    assert!(
        message.chars().all(|ch| (' '..='~').contains(&ch)),
        "refusal {code} message is not printable ASCII: {message:?}"
    );
}

fn entries_for(manifest: &Manifest) -> Vec<EntryFact> {
    manifest
        .files
        .iter()
        .enumerate()
        .map(|(index, declared)| EntryFact {
            path: declared.path.clone(),
            kind: EntryKind::File,
            size: u64::try_from(index).unwrap_or(0) * 37 % 4_096,
            sha256: Some(declared.sha256.clone()),
            mode: Some(declared.mode | 0o100_000),
        })
        .collect()
}

fn exercise(raw: &[u8], manifest: &Manifest) {
    let entries = entries_for(manifest);
    let prepared = match prepare(raw, 2, PACK_ROOT, INSTALL_ROOT, &entries) {
        Ok(prepared) => prepared,
        Err(refusal) => {
            assert_refusal(&refusal);
            return;
        }
    };

    let operations = match apply(&prepared) {
        Ok(operations) => operations,
        Err(refusal) => {
            assert_refusal(&refusal);
            return;
        }
    };
    for operation in &operations {
        assert!(operation.path.starts_with(&format!("{INSTALL_ROOT}/")));
        match operation.kind {
            OperationKind::CreateDirectory => {
                assert!(operation.source.is_none());
                assert!(operation.sha256.is_none());
            }
            OperationKind::WriteFile => {
                let source = operation.source.as_deref().unwrap_or_default();
                assert!(source.starts_with(&format!("{PACK_ROOT}/")));
                assert_eq!(operation.sha256.as_deref().map(str::len), Some(64));
                assert!(operation.mode.unwrap_or(1) <= 0o777);
            }
            OperationKind::RemoveFile | OperationKind::RemoveDirectory => {
                assert!(operation.source.is_none());
            }
        }
    }

    match verify(&prepared, &entries) {
        Ok(()) => {}
        Err(refusal) => assert_refusal(&refusal),
    }
    match verify(&prepared, &[]) {
        Ok(()) => panic!("verify accepted an empty tree"),
        Err(refusal) => assert_eq!(refusal.code(), "INSTALL_VERIFY_MISSING"),
    }

    let journal: Vec<String> = manifest
        .files
        .iter()
        .map(|declared| declared.path.clone())
        .collect();
    match rollback(&prepared, &journal, &entries) {
        Ok(operations) => {
            for operation in &operations {
                assert!(matches!(
                    operation.kind,
                    OperationKind::RemoveFile | OperationKind::RemoveDirectory
                ));
                assert!(operation.path.starts_with(&format!("{INSTALL_ROOT}/")));
            }
        }
        Err(refusal) => assert_refusal(&refusal),
    }
    match rollback(&prepared, &["unowned/extra.txt".to_string()], &[]) {
        Ok(_) => panic!("rollback accepted an unowned path"),
        Err(refusal) => assert_eq!(refusal.code(), "ROLLBACK_UNOWNED_PATH"),
    }
}

#[test]
fn mutated_manifests_never_panic_and_keep_the_invariants() {
    let base = base_manifest();
    let mut rng = Rng(0x005e_ed0f_ca11_ab1e);
    let mut refused: usize = 0;
    let mut accepted: usize = 0;

    for _ in 0..MUTANTS {
        let mutant = mutate(base.as_bytes(), &mut rng);
        match parse_manifest(&mutant) {
            Ok(manifest) => {
                accepted += 1;
                exercise(&mutant, &manifest);
            }
            Err(refusal) => {
                refused += 1;
                assert_refusal(&refusal);
            }
        }
    }
    assert!(
        refused + accepted == MUTANTS,
        "corpus did not run to completion"
    );
    const { assert!(MUTANTS >= 1_000) };
    assert!(
        refused > 0,
        "no mutant was refused; the corpus is too gentle"
    );
}

#[test]
fn mutated_roots_and_inventories_never_panic() {
    let raw = base_manifest();
    let manifest = parse_manifest(raw.as_bytes()).expect("base manifest parses");
    let entries = entries_for(&manifest);
    let mut rng = Rng(0xdead_beef_0bad_cafe);
    let roots = [PACK_ROOT, INSTALL_ROOT, "C:/packs/demo", "/"];

    for _ in 0..1_024 {
        let choice = rng.below(roots.len());
        let root = roots.get(choice).copied().unwrap_or(PACK_ROOT).to_string();
        let mutant = mutate(root.as_bytes(), &mut rng);
        let root = String::from_utf8_lossy(&mutant).into_owned();
        let install = if rng.below(2) == 0 {
            INSTALL_ROOT
        } else {
            root.as_str()
        };
        match prepare(raw.as_bytes(), 2, &root, install, &entries) {
            Ok(_) => {}
            Err(refusal) => assert_refusal(&refusal),
        }
    }

    for _ in 0..1_024 {
        let mut entries = entries.clone();
        let index = rng.below(entries.len());
        if let Some(fact) = entries.get_mut(index) {
            let path = mutate(fact.path.as_bytes(), &mut rng);
            fact.path = String::from_utf8_lossy(&path).into_owned();
            if rng.below(3) == 0 {
                fact.sha256 = Some("not-a-digest".to_string());
            }
            if rng.below(3) == 0 {
                fact.mode = Some(u32::try_from(rng.next() % 0x1_0000).unwrap_or(0));
            }
        }
        match prepare(raw.as_bytes(), 2, PACK_ROOT, INSTALL_ROOT, &entries) {
            Ok(_) => {}
            Err(refusal) => assert_refusal(&refusal),
        }
    }
}

#[test]
fn every_refusal_code_is_unique_and_stable_in_shape() {
    let mut codes: Vec<&str> = RefusalReason::ALL
        .iter()
        .map(|reason| reason.as_str())
        .collect();
    assert_eq!(codes.len(), 36);
    codes.sort_unstable();
    codes.dedup();
    assert_eq!(codes.len(), 36, "refusal codes are not unique");
    for code in codes {
        assert!(
            !code.is_empty()
                && code
                    .chars()
                    .all(|ch| ch.is_ascii_uppercase() || ch.is_ascii_digit() || ch == '_'),
            "code {code:?} is not a stable uppercase token"
        );
    }
}

#[test]
fn refusal_messages_are_bounded_for_hostile_paths() {
    let long = "a/".repeat(200) + "x.qml";
    let refused = prepare(
        base_manifest().as_bytes(),
        2,
        PACK_ROOT,
        INSTALL_ROOT,
        &[EntryFact {
            path: long,
            kind: EntryKind::File,
            size: 1,
            sha256: Some(DIGEST.to_string()),
            mode: Some(0o644),
        }],
    )
    .expect_err("path is not contained");
    assert_eq!(refused.code(), "PATH_ESCAPE");
    assert_refusal(&refused);
}
