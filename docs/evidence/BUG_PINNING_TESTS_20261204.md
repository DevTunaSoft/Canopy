# Bug-pinning tests: detector and inventory (2026-12-04)

Base: `integration/canopy-plasma6-20261127` at `4ebc6eb6`.
Branch: `audit/bug-pinning-tests-20261204`.
Tool: `tools/qa/bug_pinning_tests.py` (read-only, dependency-free).
Contract tests: `tests/test_c100_bug_pinning_audit.py`.

A test that certifies a defect is worse than no test. It reports green while
the product is wrong, and it blocks the fix. Tonight four such tests surfaced:

| case | shape | concrete example |
|---|---|---|
| #1012 / #1013 | an older test asserted the line the fix removed | `assertIn("return disclosureFor(domain)", sentenceFor)` |
| #1023 | a test required the literal rank that was the second authority | `assertIn("quick.opened === true && 3 < bestPriority", topmostOverlay)` |
| #982 | a test pinned a sentence that belongs on a control, not on the row | exact disclosure text asserted in the row's function body |

This audit finds the rest of that shape across the live test tree. It does not
edit any test it finds.

## What the detector classifies

The tool parses `tests/test_*.py`, traces which names and helper calls hold
live source text (`read_text()`, `getsource()`, `function_block()`,
`qml_function()`, `body()`, `code_only()` and local equivalents), and
classifies every assertion whose subject is that text.

| class | meaning |
|---|---|
| `source-shape` | requires a code expression or statement to be written a particular way (`return disclosureFor(domain)`, `3 < bestPriority`, `if (state === stateUnavailable) {`) |
| `literal-presence` | requires an exact literal token (copy, `objectName`, property binding, constant) to occur in source |
| `mirror-of-mirror` | the only subject is another test's expectation: it reads `tests/test_*.py` and asserts that test's table/line is present |
| `legitimate` | a pin on a frozen artifact: digest/checksum, frozen asset bytes, FIXME/known-debt ledger, or a *forbidden* string |

### The exclusion rule, stated once

A pin is legitimate when the pinned value **is the thing under contract**
(exact bytes, a digest, a known-debt record), or when the assertion **forbids**
text rather than requiring it.

- A digest pin cannot block a correct fix: fixing behaviour does not change
  the frozen bytes the digest covers.
- A forbidden-string assertion (`assertNotIn`, `assertNotRegex`,
  `assertFalse("bad" in source)`) cannot block a fix: removing the bad token
  keeps it green.
- Data reads (JSON/TOML/YAML/text fixtures) are not source shape and are
  excluded; they pin parsed data, not an implementation.
- A required implementation-shaped string in live source is **not** a pin on
  an artifact, and stays in scope.

### Ranking: would a correct fix fail it?

`blocking_score` 0-100 estimates exactly that. Frozen pins score 0. Every
score is printed with its reasons so a reviewer can disagree. It is a
heuristic, not a gate; the tool always exits 0 in report mode.

## Inventory at `4ebc6eb6`

```
python tools/qa/bug_pinning_tests.py summary
```

- 499 test files parsed; 181 contain a classified assertion
- 1,598 assertions classified
- 445 `source-shape`
- 754 `literal-presence`
- 2 `mirror-of-mirror`
- 397 `legitimate`
- 1,201 non-legitimate assertions across 93 files

The single mirror-of-mirror test is
`tests/test_classic_settings_reachability.py::test_the_launch_site_inventory_still_covers_the_new_spawn`,
which asserts two literal tuple lines inside
`tests/test_safe_uri_open_gate_matrix.py`:

```python
self.assertIn('("TerminalBackend.cpp", "QProcess"): 2', matrix)
self.assertIn('("TerminalBackend.cpp", "startDetached("): 1', matrix)
```

Its source of truth is another test's inventory, so a correct change to the
spawn-site inventory must be made twice, and the copy can certify the stale
value.

### Ten highest-risk assertions

Scores and quotes are from the tool's output at the base commit. "Defect it
would protect" is the wrong behaviour that stays green while the assertion is
satisfied, or the correct change the assertion would reject.

| # | score | assertion | defect it would protect |
|---|---|---|---|
| 1 | 85 | `tests/test_classic_quick_controls_state.py:727` — `assertIn("if (view.observed === true)\n                return observedSentence(domain, view)", sentence)` | Pins the #1012 fix as literal text **including its eight-space continuation**. Extracting the state→sentence mapping, reordering the power/unavailable branches, or reformatting the function keeps behaviour identical and turns this red. |
| 2 | 82 | `tests/test_classic_overlay_focus.py:285` — `assertIn("quick.opened === true && %d < bestPriority" % rank, top)` | The second stacking authority from #1023: `LauncherOverlay.qml` and `NotificationCenter.qml` repeat quick controls' rank `3`. The correct fix reads `quick.escapePrecedence`; the numeric literal disappears, the assertion fails, and the duplicated rank survives only as long as the test does. |
| 3 | 80 | `tests/test_classic_overlay_focus.py:324` — `assertIn("return focusCycle(1)", self.body(name, "focusCycleNext"))` | Pins focus traversal to a one-line wrapper call. Inlining the direction into `focusCycleNext()`, passing the direction from the key handler, or renaming the helper is correct and fails here. |
| 4 | 80 | `tests/test_classic_overlay_focus.py:325` — `assertIn("return focusCycle(-1)", self.body(name, "focusCyclePrevious"))` | Same defect on the reverse direction; the pair forces both wrappers to exist with that exact spelling. |
| 5 | 80 | `tests/test_classic_quick_controls_state.py:722` — `assertIn("return sentenceFor(stateFor(domain), domain)", status)` | Pins `statusFor()` to evaluate `stateFor(domain)` inline inside the call. Computing the state once (`var s = stateFor(domain); return sentenceFor(s, domain)`) is a correct de-duplication and fails; the test protects the double evaluation it claims only to observe. |
| 6 | 80 | `tests/test_classic_quick_controls_state.py:730` — `assertIn("return disclosureFor(domain)", sentence)` | The #1012 line: a row with a live observation returned the **denied-control disclosure** and read `UNAVAILABLE` next to `Connected · enp0s3`. The fix removes the fallback inside the `stateUnavailable` branch; this assertion requires the removed line to stay. |
| 7 | 70 | `tests/test_c100_guest_launch_script.py:230` — `assertIn('0|1) return "$rc"', body)` | Pins the probe's shell `case` arm by exact syntax. A fix that classifies ssh exit `255` (dropped connection) separately, or restructures the `case`, fails — while the test claims to guard "a dropped connection is not read as gone". |
| 8 | 70 | `tests/test_c100_notification_center_model_wiring.py:377` — `assertIn("return panelStatusLine", function_body(QML, "function emptyMessage() {"))` | Requires the degraded-store message to be the bare identifier. Prefixing or wrapping it ("Degraded: …"), or returning it later in the reason ladder, is a correct clarity fix and fails. |
| 9 | 70 | `tests/test_classic_overlay_focus.py:208` — `assertIn("return localOverlayFocusStack", stack)` | Pins the focus stack to one singleton name inside `overlayStack()`, although the preceding assertion already allows discovery through `focusStackCarrier`. Renaming or resolving the carrier dynamically is correct and fails. |
| 10 | 70 | `tests/test_classic_quick_controls_state.py:731` — `assertIn('return "Pending — waiting for the host to report a status"', sentence)` | The #982 sentence-pin class: exact user-visible copy embedded in a function body. Moving the sentence to the vocabulary table, or changing a word, is a legitimate copy fix and fails. |

Duplicated pins outside the top ten: `return preview.feedback(status)` is
required in three separate modules —
`tests/test_agent55_visual_defect_regression.py:88`,
`tests/test_classic_error_feedback_consistency.py:104` and
`tests/test_classic_file_manager_intent.py:211`. A correct change to the
`feedback(status)` signature fails all three, and each fix must be made three
times.

### Inventory by file (files with the most non-legitimate pins)

| pins | file |
|---:|---|
| 129 | `tests/test_classic_source.py` |
| 61 | `tests/test_classic_quick_controls_state.py` |
| 61 | `tests/test_classic_files_browser.py` |
| 57 | `tests/test_c100_guest_launch_script.py` |
| 50 | `tests/test_classic_notification_center.py` |
| 46 | `tests/test_classic_shared_icon_framing.py` |
| 45 | `tests/test_classic_overlay_focus.py` |
| 38 | `tests/test_classic_settings_reachability.py` |
| 33 | `tests/test_c100_notification_center_model_wiring.py` |
| 30 | `tests/test_classic_shell_menus.py` |
| 28 | `tests/test_classic_shell_menu_polish.py` |
| 27 | `tests/test_c100_menu_model.py` |
| 26 | `tests/test_classic_default_owner_icons_optin_128c973.py` |
| 25 | `tests/test_c100_quick_controls_power_row.py` |
| 24 | `tests/test_classic_files_file_manager_launch.py` |

Every count in this inventory, including the 27 entries for
`tests/test_c100_menu_model.py`, is a 2026-12-04 detector snapshot taken at the
base `4ebc6eb6` recorded above. It is not a current property of the integration
head: that module now has 72 test methods, 108 assert calls and 389 code lines.
Re-run `tools/qa/bug_pinning_tests.py` at the exact head before citing any of
these figures as present-day facts.

The full list is reproducible; nothing is summarised away:

```
python tools/qa/bug_pinning_tests.py report --top 50
python tools/qa/bug_pinning_tests.py json > /tmp/bugpin.json
python tools/qa/bug_pinning_tests.py report --class source-shape --top 100
```

## Method and limits

- AST only. The tool never imports a test, executes a helper, builds Qt or
  reads a screen reader. A locally defined reader is recognised by its body
  (`index`/`slice` on a source parameter) or by a small name table; a helper
  that builds source text through `getattr`, `eval` or a template engine is
  not followed.
- Names are scoped per test method. A local `text = render_report()` shadows a
  module-level `text = read_text()` and is not treated as source.
- Digest detection covers literal 32-128 hex values, `hexdigest()`/`sha*()`
  calls and `^[0-9a-f]{32,64}$` regexes; it does not attempt to recompute a
  digest. That is the job of the existing `tools/qa/pin_audit.py` and
  `tests/test_c100_pin_kind_contract.py`.
- The score is a ranking heuristic. Two reviewers can disagree about whether
  an exact `objectName` is a contract or a text pin; the class and reason are
  printed for that reason.

## Reproduce

```
python tools/qa/bug_pinning_tests.py summary
python tools/qa/bug_pinning_tests.py report --top 10
python -m unittest tests.test_c100_bug_pinning_audit -v
python tools/check_foundation.py
```
