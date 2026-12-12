# Cut19 PNG memoization — verdict: NO PR (docs-only record) — 2026-12-11

**Verdict: NO PR for PNG memoization.** No code change to
`_png_pixels` memoization is proposed or landed. This document is
the deliverable: a docs-only record on branch
`perf/cut-next2-20261211`, fast-forwarded to trunk `dad02ee9`
(short) before writing. No test, tool, or product file is changed;
suite growth is 0.

The verdict basis is settled and was not re-litigated here; only
file reality was verified (files exist, lines quoted verbatim
below). PNG memoization is **UNSAFE / unprovable**: mutated PNGs
exist in the suite, and a size-keyed global memo would silently
pass a same-size mutation. The timing baselines are load-flagged
and cannot certify a saving.

## Files verified present

- `tools/build/tests/test_classic_build_gate.py` — 232 lines; the
  single definition site for the gate tests (`GreenTests`,
  `NegativeControlTests`, `PinContractTests`, `RealEvidenceTests`).
- `tests/test_classic_build_gate.py` — 13 lines; CI-visible mirror
  exposing only `PinContractTests` (lines 11-13, quoted below), with
  sibling mirrors `test_classic_build_gate_green.py` (imports
  `GreenTests`, `RealEvidenceTests`) and
  `test_classic_build_gate_negative.py` (imports
  `NegativeControlTests`) carrying the other groups. The mirror is
  not byte-identical to the tool-scoped file by design: it imports
  one group instead of re-defining tests.
- `tools/qa/classic_build_gate.py` — the gate under test:
  `normalize_source_sha` at line 71, `_png_pixels` at line 126,
  `verify` at line 221, screenshot sizes `SIZES` at line 36
  (`((1920, 1080), (1200, 750), (760, 500))`).

## Verbatim gate lines (file:line)

`normalize_source_sha` early returns — `tools/qa/classic_build_gate.py:71`:

```text
71: def normalize_source_sha(value: object):
72:     """Canonical lowercase SHA-256 hex, or None for anything else (fail closed)."""
73:     if not isinstance(value, str) or len(value) != 40:
74:         return None
75:     if any(char not in HEX_CHARS for char in value):
76:         return None
77:     return value.lower()
```

`SOURCE_SHA` check inside `verify` —
`tools/qa/classic_build_gate.py:240`:

```text
240:         pinned = normalize_source_sha(source_sha)
241:         actual = normalize_source_sha(actual_source)
242:         check("SOURCE_SHA", pinned is not None and actual is not None
243:               and pinned == actual, "pinned=%s actual=%s"
244:               % (str(source_sha)[:40], str(actual_source)[:40]))
```

PNG decode inside `verify` —
`tools/qa/classic_build_gate.py:307`:

```text
307:             width, height, samples = _png_pixels(root / _safe_rel(rel))
308:             ok = ((width, height) == (shot.get("width"), shot.get("height"))
309:                   and len(samples) >= 8)
```

## Mutation map (settled basis, verified against the files)

### 1. Six-call malformed-pin test never reaches a load-bearing PNG decode

`tools/build/tests/test_classic_build_gate.py:95`:

```text
95:     def test_malformed_pin_fails_closed(self):
96:         root = self.fresh()
97:         for bad in ("", "xyz", "g" * 40, "f" * 39, None, 40):
98:             with self.subTest(pin=bad):
99:                 rc, first, text = self.verdict(root, pin=bad)
100:                 self.assertEqual(rc, 1, text)
101:                 self.assertEqual(first, "SOURCE_SHA", text)
```

Six bad pins (`""`, `"xyz"`, `"g" * 40`, `"f" * 39`, `None`,
`40`) are verified against one fresh root. For every one,
`normalize_source_sha` returns `None` early (gate lines 73-76),
the `SOURCE_SHA` check fails (gate lines 242-244), and the test
asserts only `FIRST == SOURCE_SHA` (test line 101). The verdict of
this test is therefore decided at the `normalize_source_sha` gate;
it contributes no memo-attributable PNG saving. File-reality note:
the screenshots loop calling `_png_pixels` sits at gate line 307,
after the `SOURCE_SHA` check at line 242 — `SOURCE_SHA` is the
first failed check recorded, so this test's verdict does not
depend on any PNG decode outcome.

### 2. One verify per fresh root elsewhere

`GateRunMixin.fresh` —
`tools/build/tests/test_classic_build_gate.py:45`:

```text
45:     def fresh(self, source_sha=None):
46:         root = Path(tempfile.mkdtemp(prefix="classic-gate-test-"))
47:         if source_sha is None:
48:             gate.make_bundle(root / "case")
49:         else:
50:             gate.make_bundle(root / "case", source_sha=source_sha)
51:         return root
```

Every other pin/green/negative test builds one fresh bundle root
and calls `verdict` (hence `gate.verify`) exactly once on it:
`test_stale_pin_fails_closed` (test line 82-83),
`test_correct_pin_passes` (test lines 89-90),
`test_synthetic_bundle_is_green` (test lines 126-127), and each
negative control via `assert_red` (test lines 156-159: one
`fresh()`, one mutation, one `verdict`). There is no repeated
verify of the same root for a memo to hit across tests — a memo
could only hit by going global across fresh roots, which is
exactly the unsafe step below. (The exception is inside
`gate.selftest()`, invoked by
`test_full_gate_selftest_covers_all_negative_controls`: 13
verifies on a sequentially rebuilt bundle — green, 10 mutations,
stale-pin, malformed-pin — see gate lines 467-496.)

### 3. Two mutated-PNG tests

`tools/build/tests/test_classic_build_gate.py:198`:

```text
198:     def test_wrong_screenshot_resolution(self):
199:         self.assert_red(lambda d: (
200:             gate._replace_png(d, "screenshots/classic-1200x750.png", 800, 500),
201:             gate.remanifest(d)), "SCREENSHOTS")
202: 
203:     def test_uniform_screenshot(self):
204:         self.assert_red(lambda d: (
205:             gate._replace_uniform(d, "screenshots/classic-760x500.png", 760, 500),
206:             gate.remanifest(d)), "SCREENSHOTS")
```

- `test_wrong_screenshot_resolution`: replaces
  `classic-1200x750.png` with an 800x500 PNG
  (`gate._replace_png`, gate line 543:
  `(root / rel).write_bytes(make_png(width, height))`), remanifests,
  expects red `SCREENSHOTS`.
- `test_uniform_screenshot`: replaces `classic-760x500.png` with a
  **same-size** 760x500 uniform PNG
  (`gate._replace_uniform`, gate line 547:
  `(root / rel).write_bytes(make_png(width, height, uniform=True))`),
  remanifests, expects red `SCREENSHOTS` because the uniform image
  has 1 sample set, failing `len(samples) >= 8` at gate line 309.

The same two mutations exist inside `gate.selftest()`
(`tools/qa/classic_build_gate.py:481`):

```text
481:             ("wrong-size", "SCREENSHOTS", lambda d: (_replace_png(d, "screenshots/classic-1200x750.png", 800, 500), remanifest(d))),
482:             ("uniform", "SCREENSHOTS", lambda d: (_replace_uniform(d, "screenshots/classic-760x500.png", 760, 500), remanifest(d))),
```

A third same-path trap: `test_png_generator_and_strict_parser`
(test lines 133-142) calls `gate._png_pixels(path)` on
`760x500` output, then overwrites the *same path* with a uniform
760x500 PNG and calls `_png_pixels(path)` again, asserting
`len(uniform_samples) == 1`. A path- or size-keyed memo returning
the first call's samples would break that assertion.

### 4. Same-size mutation risk (why size-keyed memo is unsafe)

Synthetic bundles are deterministic (`make_png` builds the same
rows per size), so the green 760x500 PNG is byte-identical across
fresh roots. A global memo keyed by size — expected `(width,
height)`, IHDR dimensions, or file size class — would return the
cached green result (correct size, `>= 8` samples) for the uniform
760x500 replacement in `test_uniform_screenshot`, silently passing
a mutation the gate exists to catch red at `SCREENSHOTS`
(gate lines 308-309). The 1200x750 -> 800x500 replacement changes
dimensions and would miss a dimension-keyed cache, but the uniform
case is same-size by construction. Proving a hit is safe would
require proving the bytes are unchanged, which removes the saving
the memo was meant to buy; no safe key was shown. Hence: **UNSAFE /
unprovable, NO PR.**

## Arithmetic upper bound IF memo hit all non-mutated (unsafe bound, not a claim)

Stated only as an upper bound under the counterfactual "every
non-mutated decode hits". This is **not** a claimed saving: the
memo is unsafe (above), and the baselines are load-flagged
(below), so no saving is certified.

Counted from the files (3 PNG decodes per `verify` reaching the
screenshots loop — sizes at gate line 36):

| Verify executions in `test_classic_build_gate.py` suite | Count |
|---|---:|
| PinContract non-malformed (stale-pin, correct-pin) | 2 |
| PinContract malformed-pin subTests (one root) | 6 |
| Green synthetic bundle | 1 |
| Negative controls (8 non-PNG + 2 PNG-mutated) | 10 |
| `gate.selftest()` internal (green + 10 mutations incl. 2 PNG + stale + malformed) | 13 |
| **Total verify executions** | **32** |

- Gross PNG decode calls: 32 x 3 = 96, plus 2 direct
  `_png_pixels` calls in `test_png_generator_and_strict_parser`.
- Excluding malformed-pin verifies (6 test subTests + 1 selftest
  internal = 7 verifies; verdict decided at `SOURCE_SHA`, see
  mutation map 1): 25 verifies remain.
- Excluding mutated-PNG verifies (2 negative controls + 2 selftest
  internal = 4 verifies whose PNGs must never be served from a
  cache): **21 verifies = 63 PNG decodes** is the largest count a
  hypothetical memo could hit. 63 / 96 = 65.6% of decode calls —
  a call-count bound only. The PNG-decode *time share* of the
  baselines below was not established, so this count converts to
  no seconds claim.

## Load-flagged baselines (no certifiable saving)

- **89.201 s** vs **199.7 s**: the prior pair differs by
  199.7 - 89.201 = **110.499 s**, a spread far larger than any
  plausible PNG-decode share, taken at **loadavg 43.88**.
- The prior pair is therefore contaminated by host load
  (loadavg 43.88): the delta measures load drift, not memoization.
  An after-run under such load cannot certify a saving, and a
  before-run at 89.201 s vs 199.7 s cannot be attributed to PNG
  decoding. Record the numbers; claim nothing from them.

## Verdict restated

**NO PR.** Size-keyed (or path-keyed) global PNG memoization is
unsafe against the two mutated-PNG tests (one of them same-size)
and the same-path parser test; the six-call malformed-pin test
gets no load-bearing PNG decode to save; all other tests verify
once per fresh root, so any hit requires a cross-root global
cache; and the only timings on record (89.201 s vs 199.7 s at
loadavg 43.88) are load-flagged and certify no saving. The
arithmetic above is an unsafe upper bound, not a claim.

## NOT RUN

- **Re-test: NOT RUN.** Docs-only change per instructions; no
  test, tool, or product file was edited or re-run. The settled
  basis was verified by reading files only.
- **Full suite: NOT RUN** (standing rule; this verdict needed none).
- **VM: NOT RUN** (standing rule: NO VM).
- **`suite_growth`: within limit 0** — this change adds one docs
  file and 0 test statements; proof is `git diff --stat` against
  the integration base showing this document as the only path.

## Scope of this change

Docs-only: `docs/cut19-png-memo-verdict-20261211.md` is the only
changed path. No code, test, ceiling, timings table, or product
source is modified. Never `main`; branch
`perf/cut-next2-20261211`, base `integration/canopy-plasma6-20261127`.
