//! Hostile-input corpora: 2,500 generated inputs per module must not panic.
//!
//! The corpora are generated from a fixed seed, so a failure is reproducible and
//! CI needs no fixtures. The assertions are stronger than "did not panic":
//! every answer the module returns must also hold the module's invariants, so a
//! generator that only replays harmless input cannot make these tests vacuous.

use canopy_contracts::focus_order::{
    classic_focus_views, current_target, deterministic_trace, Command, FocusSession, FocusTarget,
    FocusView, MAX_TARGETS, MAX_VIEWS,
};
use canopy_contracts::pinned_items::move_to;
use canopy_contracts::pinned_items::{
    add, apply_operations, index_of, remove, PinOperation, PinnedItems, MAX_PINS,
};
use canopy_contracts::running_indicators::{
    apply_events, indicator_ids, running_pid_count, AppEvent, AppExited, AppStarted,
    IndicatorState, MAX_APPS, MAX_PIDS_PER_APP,
};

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
        (self.next() % bound as u64) as usize
    }

    fn pick<'a, T>(&mut self, choices: &'a [T]) -> &'a T {
        &choices[self.below(choices.len())]
    }

    fn chance(&mut self, percent: u64) -> bool {
        self.next() % 100 < percent
    }

    /// A short string from an alphabet of characters that have hurt a validator.
    fn text(&mut self, max_len: usize) -> String {
        const ALPHABET: &[char] = &[
            'a',
            'Z',
            '0',
            '-',
            '_',
            '.',
            ' ',
            '\t',
            '\n',
            '\0',
            '\u{7f}',
            '\u{1c}',
            '\u{a0}',
            '\u{200b}',
            '\u{202e}',
            '\u{e000}',
            '\u{0378}',
            '\u{4e2d}',
            '\u{1f600}',
            ':',
            ',',
            ';',
            '|',
            '~',
            '>',
            '\\',
            '/',
            'é',
        ];
        let len = self.below(max_len + 1);
        (0..len).map(|_| *self.pick(ALPHABET)).collect()
    }

    /// A likely-valid identifier.
    fn app_id(&mut self, pool: &[String]) -> String {
        if self.chance(20) {
            self.text(8)
        } else {
            self.pick(pool).clone()
        }
    }
}

const FOCUS_ROUNDS: usize = 2500;
const PIN_ROUNDS: usize = 2500;
const INDICATOR_ROUNDS: usize = 2500;

fn focus_pool() -> Vec<String> {
    (0..6).map(|index| format!("v{index}")).collect()
}

/// Exercises the focus contract over generated shapes and command lists.
///
/// Returns `(traces, catalogues)`: how many command traces were replayed and how
/// many launcher catalogues were built.
fn focus_corpus() -> (usize, usize) {
    let mut rng = Rng(0x5eed_0001);
    let names = focus_pool();
    let mut exercised = 0usize;
    let mut catalogues = 0usize;
    for _ in 0..FOCUS_ROUNDS {
        let view_count = 1 + rng.below(4);
        let mut views = Vec::new();
        for index in 0..view_count {
            let target_count = rng.below(6);
            let mut targets = Vec::new();
            for _ in 0..target_count {
                let name = if rng.chance(80) {
                    format!("t{}", targets.len())
                } else {
                    rng.text(6)
                };
                if let Ok(mut target) = FocusTarget::new(&name) {
                    if rng.chance(20) {
                        target = target.disabled();
                    }
                    targets.push(target);
                }
            }
            let initial = if rng.chance(70) && !targets.is_empty() {
                Some(targets[rng.below(targets.len())].name().to_owned())
            } else if rng.chance(20) {
                Some(rng.text(5))
            } else {
                None
            };
            if let Ok(view) = FocusView::new(
                &if rng.chance(85) {
                    format!("v{index}")
                } else {
                    rng.text(6)
                },
                targets,
                initial.as_deref(),
                rng.chance(70),
                rng.chance(25),
            ) {
                views.push(view);
            }
        }

        let Ok(session) = FocusSession::new(views) else {
            continue;
        };
        assert!(session.views().len() <= MAX_VIEWS);

        let view_names: Vec<String> = session
            .views()
            .iter()
            .map(|view| view.name().to_owned())
            .collect();
        let target_pool: Vec<&str> = if view_names.is_empty() {
            names.iter().map(String::as_str).collect()
        } else {
            view_names.iter().map(String::as_str).collect()
        };
        let commands: Vec<Command<'_>> = (0..rng.below(20))
            .map(|_| match rng.below(6) {
                0 => Command::Next,
                1 => Command::Previous,
                2 => Command::Initial,
                3 => Command::Pop,
                4 => Command::SetBase(rng.pick(&target_pool)),
                _ => Command::Push(rng.pick(&target_pool)),
            })
            .collect();
        if let Ok(trace) = deterministic_trace(session.views().to_vec(), &commands) {
            for (view, target) in trace.iter().flatten() {
                let declared = view_names.iter().any(|name| name == view);
                assert!(declared, "trace named an undeclared view {view:?}");
                let view = session
                    .views()
                    .iter()
                    .find(|candidate| candidate.name() == view)
                    .expect("declared above");
                assert!(
                    view.targets()
                        .iter()
                        .any(|candidate| candidate.name() == target && candidate.enabled()),
                    "trace focused a target that is not enabled: {target:?}"
                );
            }
            exercised += 1;
        }

        // The declared Classic rings must stay constructible for any catalogue.
        let labels: Vec<String> = (0..rng.below(MAX_TARGETS + 2))
            .map(|_| rng.text(10))
            .collect();
        let borrowed: Vec<&str> = labels.iter().map(String::as_str).collect();
        let _ = classic_focus_views(&borrowed);
        catalogues += 1;

        // Reading the active target is total.
        let _ = current_target(&session);
    }
    (exercised, catalogues)
}

/// Exercises the pin contract over generated batches.
fn pinned_corpus() -> usize {
    let mut rng = Rng(0x5eed_0002);
    let pool: Vec<String> = (0..5).map(|index| format!("app-{index}")).collect();
    let mut exercised = 0usize;
    for _ in 0..PIN_ROUNDS {
        let mut initial = Vec::new();
        for _ in 0..rng.below(6) {
            let id = rng.app_id(&pool);
            if !initial.contains(&id) {
                initial.push(id);
            }
        }
        let Ok(mut state) = PinnedItems::new(initial) else {
            continue;
        };
        let mut operations = Vec::new();
        for _ in 0..rng.below(15) {
            let app_id = rng.app_id(&pool);
            operations.push(match rng.below(3) {
                0 => PinOperation::Add { app_id },
                1 => PinOperation::Remove { app_id },
                _ => PinOperation::Move {
                    app_id,
                    target_index: rng.below(200) as i64 - 100,
                },
            });
        }
        if let Ok(result) = apply_operations(&state, &operations) {
            assert!(result.len() <= MAX_PINS, "pin cap exceeded");
            let mut seen = Vec::new();
            for item in result.items() {
                assert!(!seen.contains(item), "duplicate pin survived");
                seen.push(item.clone());
            }
            if let Some(first) = result.items().first() {
                let _ = index_of(&result, first);
            }
            state = result;
        }
        // Single-step operations are total for every id the generator makes.
        let probe = rng.app_id(&pool);
        let _ = add(&state, &probe);
        let _ = remove(&state, &probe);
        let _ = move_to(&state, &probe, rng.below(10) as i64);
        let _ = index_of(&state, &probe);
        exercised += 1;
    }
    exercised
}

/// Exercises the indicator contract over generated event batches.
fn indicator_corpus() -> usize {
    let mut rng = Rng(0x5eed_0003);
    let apps: Vec<String> = (0..6).map(|index| format!("app-{index}")).collect();
    let pids: [i64; 6] = [101, 102, 103, 104, 105, 777];
    let mut exercised = 0usize;
    for _ in 0..INDICATOR_ROUNDS {
        let mut owners: Vec<(i64, String)> = Vec::new();
        for _ in 0..rng.below(5) {
            let pid = *rng.pick(&pids);
            if owners.iter().any(|(earlier, _)| *earlier == pid) {
                continue;
            }
            owners.push((pid, rng.app_id(&apps)));
        }
        let Ok(state) = IndicatorState::new(rng.below(10) as i64 - 1, owners) else {
            continue;
        };
        let mut events = Vec::new();
        for _ in 0..rng.below(12) {
            let sequence = state.sequence() + rng.below(4) as i64;
            let app_id = rng.app_id(&apps);
            let pid = *rng.pick(&pids);
            if rng.chance(60) {
                if let Ok(started) = AppStarted::new(sequence, &app_id, pid) {
                    events.push(AppEvent::Started(started));
                }
            } else if let Ok(exited) = AppExited::new(sequence, &app_id, pid) {
                events.push(AppEvent::Exited(exited));
            }
        }
        if let Ok(result) = apply_events(&state, &events) {
            let mut seen = Vec::new();
            for (pid, _) in result.owners() {
                assert!(!seen.contains(pid), "duplicate pid survived");
                seen.push(*pid);
            }
            for (position, (pid, app_id)) in result.owners().iter().enumerate() {
                // A batch that advances the sequence is re-sorted; a no-op batch
                // returns the caller's snapshot unchanged (as the reference does),
                // so its order is whatever the caller supplied.
                if position > 0 && result.sequence() != state.sequence() {
                    let (previous_pid, previous_app) = &result.owners()[position - 1];
                    assert!(
                        (*previous_pid, previous_app.as_str()) <= (*pid, app_id.as_str()),
                        "owners must stay sorted"
                    );
                }
            }
            let ids = indicator_ids(&result);
            assert!(ids.len() <= MAX_APPS, "app cap exceeded");
            let mut sorted = ids.clone();
            sorted.sort_unstable();
            sorted.dedup();
            assert_eq!(ids, sorted, "indicator ids must be sorted and unique");
            for id in &ids {
                assert!(running_pid_count(&result, id) <= MAX_PIDS_PER_APP);
            }
        }
        exercised += 1;
    }
    exercised
}

#[test]
fn focus_contract_does_not_panic_on_generated_input() {
    let (traces, catalogues) = focus_corpus();
    assert!(traces >= 2000, "only {traces} traces were replayed");
    assert!(
        catalogues >= 2000,
        "only {catalogues} catalogues were built"
    );
}

#[test]
fn pin_contract_does_not_panic_on_generated_input() {
    assert!(pinned_corpus() >= PIN_ROUNDS, "corpus is not vacuous");
}

#[test]
fn indicator_contract_does_not_panic_on_generated_input() {
    assert!(
        indicator_corpus() >= INDICATOR_ROUNDS,
        "corpus is not vacuous"
    );
}
