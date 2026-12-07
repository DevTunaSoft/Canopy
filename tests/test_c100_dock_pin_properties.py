"""Property-style invariants for durable Classic dock pin order.

A deterministic, dependency-free generator drives the real ``DockPinStore``
through pin, unpin, reorder-to-front/middle/end, restart and no-op operations.
Every step is checked against an independent list model, and the durable state
file is compared byte for byte so a refused operation cannot hide a rewrite.
The write-revision token is checked too: a committed change advances it by
exactly one, and anything else leaves both the revision and the bytes intact.

Failures print the seed, the complete operation list, the expected order and
the actual order, so any sequence reproduces exactly::

    python -m unittest tests.test_c100_dock_pin_properties

No Qt, no network, no VM, no third-party packages.
"""
from __future__ import annotations

import json
from pathlib import Path
import random
import tempfile
import unittest

from canopy_features.dock import dock_pinned_items as pins
from canopy_features.dock import dock_pin_persistence as persistence

# One master seed selects one derived seed per sequence. The derived seed both
# regenerates that sequence and appears in every failure message.
SEED = 0x20261203
SEQUENCE_COUNT = 200
MIN_OPS = 12
MAX_OPS = 16

KINDS = ("pin", "unpin", "front", "middle", "end", "restart", "noop")
WEIGHTS = (6, 3, 2, 2, 2, 2, 3)
MOVES = ("front", "middle", "end")
UNIVERSE = tuple(
    "app-" + name
    for name in ("alpha", "bravo", "charlie", "delta",
                 "echo", "foxtrot", "golf", "hotel")
)
GHOSTS = ("ghost-1", "ghost-2")
USER = "alice"


def _generate(rng, length):
    """Return a reproducible operation list of exactly ``length`` entries."""
    operations = []
    for _ in range(length):
        kind = rng.choices(KINDS, weights=WEIGHTS, k=1)[0]
        if kind in ("unpin", "front", "middle", "end"):
            pool = UNIVERSE + GHOSTS
        else:
            pool = UNIVERSE
        operations.append((kind, rng.choice(pool)))
    return tuple(operations)


def _target(kind, count):
    """Translate a reorder name into a target index for the current order."""
    if kind == "front":
        return 0
    if kind == "middle":
        return count // 2
    return max(0, count - 1)  # clamped end


class SequenceRun:
    """Execute one operation sequence and check every invariant per step."""

    def __init__(self, test, root, seed, label):
        self.test = test
        self.root = root
        self.seed = seed
        self.label = label
        self.path = persistence.state_path_for_user(root, USER)
        self.store = persistence.DockPinStore(self.path, root=root)
        self.model = []           # reference order
        self.ever = set()         # every id a pin was requested for
        self.unpinned_since = set()
        self.ops = []
        self.checks = 0

    # -- observation -----------------------------------------------------
    def snapshot(self):
        return tuple(self.store.snapshot())

    def expected(self):
        return tuple(self.model)

    def raw(self):
        return self.path.read_bytes() if self.path.exists() else None

    def context(self, kind=None, app=None):
        pending = [] if kind is None else [(kind, app)]
        return (
            "sequence=%s seed=0x%08x\nops=%r\nexpected=%r\nactual=%r\n"
            "status=%r\nfile=%r"
            % (self.label, self.seed, self.ops + pending, self.expected(),
               self.snapshot(), self.store.status, self.raw())
        )

    # -- invariants ------------------------------------------------------
    def assert_invariants(self, kind, app, before, before_raw, before_revision,
                          refused, committed):
        snapshot = self.snapshot()
        message = self.context(kind, app)
        self.test.assertLessEqual(
            len(snapshot), pins.MAX_PINS,
            "pin count exceeded the cap\n" + message)
        self.test.assertEqual(
            len(snapshot), len(set(snapshot)),
            "an id appears more than once\n" + message)
        self.test.assertTrue(
            set(snapshot) <= self.ever,
            "an id that was never pinned appeared\n" + message)
        self.test.assertTrue(
            set(snapshot).isdisjoint(self.unpinned_since),
            "an unpinned id is still present\n" + message)
        self.test.assertTrue(
            all(isinstance(item, str) and item for item in snapshot),
            "a non-identifier reached the order\n" + message)
        self.test.assertEqual(
            snapshot, self.expected(),
            "order diverged from the reference model\n" + message)
        if committed:
            self.test.assertEqual(
                self.store.revision, before_revision + 1,
                "a committed write did not advance the revision by one\n"
                + message)
        else:
            self.test.assertEqual(
                self.store.revision, before_revision,
                "an uncommitted operation changed the revision\n" + message)
        if refused or not committed:
            self.test.assertEqual(
                snapshot, before,
                "a refused operation changed the order\n" + message)
            self.test.assertEqual(
                self.raw(), before_raw,
                "a refused operation rewrote the state file\n" + message)
        self.checks += 6 + (2 if committed else 4)

    # -- operations ------------------------------------------------------
    def apply(self, operation):
        kind, app = operation
        before_model = list(self.model)
        before = self.snapshot()
        before_raw = self.raw()
        before_revision = self.store.revision
        committed = False
        refused = False

        if kind == "pin":
            self.ever.add(app)
            updated = list(before_model)
            if app not in updated and len(updated) < pins.MAX_PINS:
                updated.append(app)
            result = self.store.pin(app)
            changed = updated != before_model
            self.test.assertIs(result, changed,
                               "pin reported the wrong outcome\n"
                               + self.context(kind, app))
            if changed:
                self.unpinned_since.discard(app)
            self.model = updated
            committed = bool(result)
            refused = not changed

        elif kind == "unpin":
            updated = [item for item in before_model if item != app]
            result = self.store.unpin(app)
            changed = updated != before_model
            self.test.assertIs(result, changed,
                               "unpin reported the wrong outcome\n"
                               + self.context(kind, app))
            self.unpinned_since.add(app)
            self.model = updated
            committed = bool(result)
            refused = not changed

        elif kind in MOVES:
            target = _target(kind, len(before_model))
            updated = list(before_model)
            present = app in updated
            if present:
                updated.remove(app)
                updated.insert(max(0, min(target, len(updated))), app)
            result = self.store.move(app, target)
            changed = updated != before_model
            self.test.assertIs(result, changed,
                               "move reported the wrong outcome\n"
                               + self.context(kind, app))
            self.model = updated
            committed = bool(result)
            refused = not present

        elif kind == "restart":
            self.store = persistence.DockPinStore(self.path, root=self.root)
            self.test.assertEqual(
                self.raw(), before_raw,
                "a restart rewrote the state file\n" + self.context(kind, app))
            self.test.assertEqual(
                self.store.status, "OK" if before_raw is not None else "ABSENT",
                "a restart reported the wrong status\n"
                + self.context(kind, app))
            self.test.assertEqual(
                self.snapshot(), before,
                "a restart changed the order\n" + self.context(kind, app))
            self.test.assertEqual(
                self.store.revision, before_revision,
                "a restart changed the revision\n" + self.context(kind, app))
            self.checks += 4

        elif kind == "noop":
            if self.model:
                result = self.store.pin(self.model[0])
            else:
                result = self.store.unpin(GHOSTS[0])
            self.test.assertIs(result, False,
                               "a no-op reported a change\n"
                               + self.context(kind, app))
            refused = True

        else:  # pragma: no cover - generator only emits known kinds
            self.test.fail("unknown operation %r" % (operation,))

        self.ops.append(operation)
        self.assert_invariants(kind, app, before, before_raw, before_revision,
                               refused, committed)

    def verify_durable(self):
        """The file a fresh reader loads must equal the reported order."""
        raw = self.raw()
        if raw is None:
            self.test.assertEqual(self.snapshot(), (),
                                  "absent state is not empty\n"
                                  + self.context())
            self.checks += 1
            return
        document = json.loads(raw.decode("utf-8"))
        self.test.assertEqual(
            document,
            {"version": persistence.FORMAT_VERSION,
             "revision": self.store.revision,
             "items": list(self.snapshot())},
            "durable bytes disagree with the reported order\n"
            + self.context())
        self.test.assertEqual(
            tuple(document["items"]), self.snapshot(),
            "reloading the bytes yields another order\n" + self.context())
        self.checks += 2


class DockPinPropertyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="canopy-pinprop-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _run(self, seed, operations, label):
        # The directory stays inside ``self.root`` so it survives until the
        # test (and any post-run restart) finishes; setUp removes it wholly.
        root = Path(tempfile.mkdtemp(prefix="seq-", dir=self.root))
        run = SequenceRun(self, root, seed, label)
        for operation in operations:
            run.apply(operation)
        run.verify_durable()
        return run

    # ------------------------------------------------------------------
    def test_generator_is_deterministic_and_covers_every_kind(self):
        first = random.Random(SEED)
        second = random.Random(SEED)
        seeds_one = [first.getrandbits(32) for _ in range(SEQUENCE_COUNT)]
        seeds_two = [second.getrandbits(32) for _ in range(SEQUENCE_COUNT)]
        self.assertEqual(seeds_one, seeds_two,
                         "the seed schedule is not reproducible")

        corpus = []
        for sequence_seed in seeds_one:
            rng = random.Random(sequence_seed)
            length = rng.randint(MIN_OPS, MAX_OPS)
            corpus.append(_generate(rng, length))
        self.assertEqual(corpus, self._regenerate(seeds_one),
                         "regenerating the corpus produced other operations")

        kinds = {kind for sequence in corpus for kind, _ in sequence}
        self.assertEqual(kinds, set(KINDS),
                         "the generator never produced every operation kind")
        lengths = [len(sequence) for sequence in corpus]
        self.assertGreaterEqual(min(lengths), MIN_OPS)
        self.assertLessEqual(max(lengths), MAX_OPS)
        self.assertEqual(len({tuple(s) for s in corpus}), len(corpus),
                         "the corpus repeats a sequence verbatim")

    def _regenerate(self, sequence_seeds):
        corpus = []
        for sequence_seed in sequence_seeds:
            rng = random.Random(sequence_seed)
            length = rng.randint(MIN_OPS, MAX_OPS)
            corpus.append(_generate(rng, length))
        return corpus

    # ------------------------------------------------------------------
    def test_every_seeded_sequence_preserves_every_invariant(self):
        master = random.Random(SEED)
        total_operations = 0
        total_checks = 0
        for index in range(SEQUENCE_COUNT):
            sequence_seed = master.getrandbits(32)
            rng = random.Random(sequence_seed)
            operations = _generate(rng, rng.randint(MIN_OPS, MAX_OPS))
            self.assertGreaterEqual(len(operations), MIN_OPS)
            run = self._run(sequence_seed, operations,
                            label="seq-%03d" % index)
            self.assertGreaterEqual(len(run.ops), MIN_OPS,
                                    "a sequence ran fewer operations than required")
            self.assertEqual(run.snapshot(), run.expected(),
                             "final order diverged\n" + run.context())
            total_operations += len(run.ops)
            total_checks += run.checks
        self.assertGreaterEqual(SEQUENCE_COUNT, 200)
        self.assertGreaterEqual(total_operations, SEQUENCE_COUNT * MIN_OPS,
                                "too few operations were exercised")
        print("dock pin properties: %d sequences, %d operations, "
              "%d invariant checks, seed=0x%08x"
              % (SEQUENCE_COUNT, total_operations, total_checks, SEED))

    # ------------------------------------------------------------------
    def test_recorded_sequence_breaks_naive_reorders(self):
        operations = (
            ("pin", "a"), ("pin", "b"), ("pin", "c"), ("pin", "d"),
            ("front", "c"), ("unpin", "a"), ("pin", "a"),
            ("middle", "d"), ("restart", None), ("end", "b"),
            ("front", "d"), ("unpin", "c"), ("pin", "c"),
            ("restart", None),
        )
        run = self._run(0x5EED0001, operations, label="recorded")
        expected = ("d", "a", "b", "c")
        self.assertEqual(run.snapshot(), expected,
                         "the recorded sequence stored another order\n"
                         + run.context())
        self.assertEqual(self._reopen(run).snapshot(), expected,
                         "the recorded order did not survive the last restart")
        self.assertEqual(len(set(expected)), len(expected))
        self.assertLessEqual(len(expected), pins.MAX_PINS)

        # A naive "move to front is a swap" implementation diverges here.
        swap = ["a", "b", "c", "d"]
        index = swap.index("c")
        swap[0], swap[index] = swap[index], swap[0]
        self.assertEqual(swap, ["c", "b", "a", "d"])
        self.assertNotEqual(swap, ["c", "a", "b", "d"],
                            "the naive swap is not distinguishable")

        # A naive "insert without removing the source" duplicates the id.
        duplicated = ["c", "a", "b", "d"]
        duplicated.insert(1, "c")
        self.assertEqual(len(duplicated), 5)
        self.assertNotEqual(len(set(duplicated)), len(duplicated),
                            "a duplicate was not detected in the naive model")
        self.assertEqual(len(set(run.snapshot())), len(run.snapshot()),
                         "the real store duplicated an id")

        # Repeating a move onto the current index must not corrupt order.
        held = run.snapshot()
        held_raw = run.raw()
        for _ in range(3):
            self.assertFalse(run.store.move("a", run.snapshot().index("a")),
                             "a same-index move claimed a change")
        self.assertEqual(run.snapshot(), held,
                         "a same-index move changed the order")
        self.assertEqual(run.raw(), held_raw,
                         "a same-index move rewrote the state file")
        self.assertEqual(len(set(run.snapshot())), len(run.snapshot()),
                         "a same-index move duplicated an id")

    def _reopen(self, run):
        return persistence.DockPinStore(run.path, root=run.root)

    # ------------------------------------------------------------------
    def test_cap_is_hard_and_overflow_pin_is_refused(self):
        path = persistence.state_path_for_user(self.root, USER)
        store = persistence.DockPinStore(path, root=self.root)
        ids = tuple("cap-%02d" % number for number in range(pins.MAX_PINS))
        for position, app_id in enumerate(ids):
            self.assertTrue(store.pin(app_id),
                            "a pin below the cap was refused")
            self.assertEqual(store.snapshot(), ids[:position + 1])
        self.assertEqual(len(store.snapshot()), pins.MAX_PINS)

        before = store.snapshot()
        before_raw = path.read_bytes()
        self.assertFalse(store.pin("cap-overflow"),
                         "a pin beyond the cap reported success")
        self.assertEqual(store.snapshot(), before,
                         "an over-cap pin changed the order")
        self.assertEqual(path.read_bytes(), before_raw,
                         "an over-cap pin rewrote the state file")
        self.assertEqual(len(store.snapshot()), pins.MAX_PINS,
                         "the cap was exceeded")
        self.assertEqual(
            persistence.DockPinStore(path, root=self.root).snapshot(), before,
            "the capped order did not survive a restart")

        store.unpin(ids[3])
        self.assertTrue(store.pin("cap-overflow"),
                        "a pin below the cap was refused after one unpin")
        self.assertEqual(store.snapshot(),
                         before[:3] + before[4:] + ("cap-overflow",))
        self.assertEqual(len(store.snapshot()), pins.MAX_PINS)
        self.assertEqual(
            persistence.DockPinStore(path, root=self.root).snapshot(),
            store.snapshot())

    # ------------------------------------------------------------------
    def test_refused_operations_change_nothing(self):
        path = persistence.state_path_for_user(self.root, USER)
        store = persistence.DockPinStore(path, root=self.root)
        store.pin("nemo")
        store.pin("terminal")
        before = store.snapshot()
        before_raw = path.read_bytes()
        refusals = (
            lambda: store.pin("nemo"),
            lambda: store.pin("terminal"),
            lambda: store.unpin("ghost"),
            lambda: store.move("ghost", 0),
            lambda: store.move("ghost", 1),
        )
        for index, call in enumerate(refusals):
            with self.subTest(refusal=index):
                self.assertFalse(call(), "a refused operation claimed a change")
                self.assertEqual(store.snapshot(), before,
                                 "a refused operation changed the order")
                self.assertEqual(path.read_bytes(), before_raw,
                                 "a refused operation rewrote the state file")
        self.assertFalse(store.move("nemo", 0),
                         "a same-index move claimed a change")
        self.assertEqual(store.snapshot(), before,
                         "a same-index move changed the order")
        self.assertEqual(path.read_bytes(), before_raw,
                         "a same-index move rewrote the state file")
        self.assertTrue(store.move("nemo", 1))
        self.assertEqual(store.snapshot(), ("terminal", "nemo"))
        self.assertFalse(store.move("nemo", 99),
                         "an out-of-range move onto the same slot claimed a change")
        self.assertEqual(store.snapshot(), ("terminal", "nemo"))
        self.assertTrue(store.move("terminal", 99),
                        "a move to the clamped end was refused")
        self.assertEqual(store.snapshot(), ("nemo", "terminal"),
                         "an out-of-range move did not clamp to the end")

    # ------------------------------------------------------------------
    def test_restart_is_a_read_only_operation(self):
        path = persistence.state_path_for_user(self.root, USER)
        store = persistence.DockPinStore(path, root=self.root)
        for app_id in ("nemo", "terminal", "files"):
            store.pin(app_id)
        store.move("files", 0)
        expected = store.snapshot()
        raw = path.read_bytes()
        stamp = path.stat().st_mtime_ns
        for _ in range(5):
            restarted = persistence.DockPinStore(path, root=self.root)
            self.assertEqual(restarted.snapshot(), expected,
                             "a restart changed the order")
            self.assertEqual(restarted.status, "OK")
            self.assertEqual(path.read_bytes(), raw,
                             "a restart rewrote the state file")
            self.assertEqual(path.stat().st_mtime_ns, stamp,
                             "a restart touched the state file")
        self.assertEqual(
            raw,
            json.dumps(
                {"version": persistence.FORMAT_VERSION,
                 "revision": store.revision,
                 "items": list(expected)},
                sort_keys=True, separators=(",", ":")).encode("utf-8"),
            "the durable bytes are not the canonical document")

    # ------------------------------------------------------------------
    def test_long_churn_sequence_matches_the_model(self):
        rng = random.Random(0x0BADCAFE)
        operations = _generate(rng, 400)
        run = self._run(0x0BADCAFE, operations, label="long-churn")
        self.assertEqual(run.snapshot(), run.expected(),
                         "the long sequence diverged\n" + run.context())
        self.assertLessEqual(len(run.snapshot()), pins.MAX_PINS)
        self.assertEqual(len(set(run.snapshot())), len(run.snapshot()))
        self.assertEqual(
            self._reopen(run).snapshot(), run.snapshot(),
            "the long sequence did not survive a final restart")
        self.assertGreaterEqual(run.checks, 400 * 6,
                                "the long sequence skipped invariant checks")


if __name__ == "__main__":
    unittest.main()
