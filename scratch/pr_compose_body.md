## What this composes

`#1119` buffers notifications that arrive while the centre is closed; `#1122`
splits the trusted producer identity (`source`, fixed `host-events`) from the
row content (`app`, `title`, `body`, `topic`, `arrival`). Both edit
`NotificationCenter.qml`, `Main.qml`, `panel_model.py` and the same projection
pins, and each was green on its own branch. Merged, they were not yet coherent:
the buffer's gate is `compose()`, and the merged `reload()` handed it a
seven-key record for a *five-key* host event.

Both PRs are carried here on one branch, against the current trunk.

### Merge direction

**`#1122` was merged into `#1119`'s head**, not the reverse. `#1122` is the
contract change: it defines the two record shapes, the single identity check in
the gate, and the compiled-shell panel-model registration. `#1119` is a
*consumer* of that gate. Merging the contract into the consumer means the
contract wins every conflict by construction, and the consumer is the side that
has to adapt. Only one conflict existed (the `NotificationCenter.qml` visual
projection pin) and it was resolved by refreshing from the merged bytes.

## The defect the merge exposed

`reload()` projected every record with all seven keys:

```js
accepted.push({ id, title, body, source, topic, app: record.app,
                arrival: record.arrival })
```

For a five-key host-event record `record.app` is `undefined`, and
`{app: undefined}` *has* the key `app`. The buffer's gate is the same
`compose()` the snapshot producer uses, and a seven-key record whose `app` is
not text is refused — **whole batch**. So the moment a real host injected the
buffering model, every host-event read would have been refused in full and the
buffer would have been cleared rather than filled: precisely the failure the
two PRs were each written to prevent, arriving through the seam between them.

The projection now copies the sender and the arrival only when the record
carries them, so each shape reaches the gate as itself. The two tests that
pinned the old unconditional seven-key literal now pin the shape-preserving
form (stronger, not weaker): `tests/test_c100_notification_pipeline_wiring.py`
and `tests/test_c100_notification_center_model_wiring.py`.

## The contract questions, each answered by a test

All in `tests/test_c100_notification_compose.py` (**24 tests**), which also
loads the real `NotificationCenter.qml` offscreen with `QT_QPA_PLATFORM=offscreen`
and measures the real `reload()`.

| Question | Answer | Test |
| --- | --- | --- |
| Does the badge count arrivals the buffer holds but the model has not drawn? | It counts exactly what the model rendered. The arrival path (`captureArrivals()` → `reload()` → `render()`) renders as it captures, so an arrival that came in while the centre was **closed is counted with row visibility still 0** — counted, not yet on screen. A bare `capture()` with no render leaves the badge at 0: the badge is the last rendered view, not a signal, and the shell never uses that path. | `QmlClosedArrivalTests::test_the_badge_counts_a_closed_arrival_before_anything_is_on_screen`, `BadgeAgainstTheDrawBoundTests::test_a_buffered_row_the_model_has_not_rendered_is_not_counted_yet` |
| Can it ever exceed what the panel can draw (200)? | No. `MAX_BUFFERED == panel_model.MAX_ROWS` is now an **import-time invariant** in `notification_buffer.py` (a `RuntimeError`, not a test-only claim), the panel truncates at `MAX_ROWS`, and the QML refuses a view wider than `maxBufferedRows` whole. A 201st arrival evicts the oldest, so the count is capped at 200 and the badge cannot show a count with no drawable row behind it. | `test_the_badge_cannot_exceed_the_draw_bound_at_the_buffer_maximum`, `test_the_bounds_are_tied_at_import_not_only_by_a_test`, `QmlClosedArrivalTests::test_a_view_wider_than_the_draw_bound_is_refused_whole` |
| Does `arrival` survive buffering? | Yes. `arrival` rides inside the gate's own frozen `_Record`, so a row captured at 09:00 and opened at 17:00 still says **09:00** — in the model row and in the real delegate (`Slack · 9:00 AM`), and not the open time. A re-report of the same id keeps the moment it first arrived. | `ArrivalSurvivesBufferingTests`, `QmlClosedArrivalTests::test_the_drawn_row_says_the_arrival_time_not_the_open_time` |
| Does the age horizon use arrival or capture time? | **Capture time**, and that is right when they differ. `arrival` is bounded display data the host supplies; the horizon is this process's own monotonic `capture()` stamp. Comparing an epoch second to a monotonic `now` would be a category error (nothing would ever age out); comparing it to wall time would let an old stamp evict a fresh row and a future one keep it forever. Both failure modes are tested: a record that reports 1970 is kept for the full 24 h from capture, one that reports 2100 still expires 24 h after capture. | `AgeHorizonTests` (3 tests) |
| A dismissed row the host re-reports: still out of the badge after a reload? | Yes. Identity is the id-only digest (`panel_identity`), so the sender renaming itself or the transport re-stamping `arrival` does not resurrect the row; `render()` re-admits the source and the row is still filtered, and `unread_count()` stays 0. A re-reported dismissed row also does not spend the buffer's capacity (`_drop_dismissed`), so at the bound it cannot evict a live row. A content-keyed control shows the assertion is load-bearing: key on `(app, title)` and the renamed row comes back. | `DismissalAcrossTheSplitTests` (3 tests, including `test_a_content_keyed_dismissal_would_resurrect_the_row`) |
| Does a foreign `source` still get refused, whole-batch? | Yes. The split moved the app name out of `source`; the gate's single identity check did not move. One record with `source="Slack"` refuses its whole batch — including the well-formed records *before* it — and an `app` that names `host-events` cannot impersonate the producer; rows already buffered are untouched. | `ForeignSourceTests` (4 tests) |

One further edge is pinned because it is a place the badge can be *lower* than
the buffer: a read the centre refuses (source disconnected) clears the badge to
0 while the buffer keeps its rows, which return when the source does. The badge
follows the panel; it never counts what the panel refuses to draw
(`test_a_refused_read_clears_the_badge_but_not_the_buffer`).

## Negative controls (both PRs', neither weakened)

* `#1119`'s `ReadOnOpenOnlyModel` still loses the closed arrival, and every
  closed-arrival assertion still fails against it (`ReadOnOpenOnlyNegativeControl`).
* `#1122`'s `NegativeControlTests` still restores the conflated gate and fails
  on the real translated record (`tests/test_c100_notification_pipeline_wiring.py`).
* Each new test was mutation-checked against the defect it describes: the
  merged-but-unfixed projection, a non-rendering `captureArrivals()`, an
  arrival-horizon `_expire()`, an open-time `arrival`, a `capture()` without
  `_drop_dismissed`, and a non-clearing `clearPanel()` each fail the test that
  claims to cover them.

## Product files

* `canopy_features/notifications/notification_buffer.py` — import-time bound
  invariant; the gate description now names both record shapes; the two-clock
  rule (arrival = display, capture = horizon) is documented where it is enforced.
* `prototype/classic/NotificationCenter.qml` — shape-preserving projection; the
  header no longer claims that every injected model buffers (the compiled
  preview registers a read-only bridge that holds no rows), and says the
  arrival path renders as it captures.
* `canopy_features/notifications/panel_model.py`, `host_snapshot_producer.py`,
  `Main.qml`, `main.cpp` — carried unchanged from the two PRs. The `main.cpp`
  digest stays **`0fdc3124f1831147b745f775215f8a53dd4e8d559341dfef8774eb9e20c7c50d`**.

## Pins refreshed from the merged bytes

* `tests/test_classic_status_a11y.py` — `BASE_VISUAL_PROJECTION_SHA256["NotificationCenter.qml"]`,
  with both reasons recorded: the buffer's empty-state sentence and the row's
  arrival suffix. Old pins recorded inline.
* `tests/test_c100_notification_pipeline_wiring.py`,
  `tests/test_c100_notification_center_model_wiring.py` — projection-contract
  assertions strengthened to the shape-preserving form described above.
* `tests/test_native_display_response.py` — untouched; `main.cpp` is byte-identical
  to `#1122`'s head, so its pin is already correct.

## Tests

```
python -m unittest tests.test_c100_notification_closed_buffer \
    tests.test_c100_notification_pipeline_wiring \
    tests.test_c100_notification_row_end_to_end \
    tests.test_c100_notification_compose        -> Ran 129 tests ... OK (skipped=1)
python -m unittest discover -s tests -p 'test*notification*.py'
                                                -> Ran 550 tests ... OK (skipped=2)
python -m unittest <a11y, pin audit, pin kind, display-response, conflict-marker,
                    identity-unification, bug-pinning, unfalsifiable> -> Ran 233 ... OK
python tools/check_foundation.py                -> PASS
```

The single skip in the targeted run is the guest-display test (`CANOPY_GUEST=1`
plus a compiled shell); the two in the notification surface are that plus the
D-Bus-harness guard on a host without `dbus-daemon`.

## Merge order, with the reason

**`#1122` first, then `#1119` — and `#1119` needs a rewrite of its projection
contract, not merely a rebase.**

* `#1122` should merge first because it is the contract: it fixes the gate that
  conflates producer and content, changes the record shape that every consumer
  validates, and registers the panel model the compiled shell needs. Landing it
  first keeps trunk's gate single-truth; landing `#1119` first would put a
  buffer on trunk that validates a shape the next PR then changes underneath it,
  leaving trunk briefly unable to accept a notification row at all.
* With `#1122` on trunk, `#1119` rebases textually with only the empty-state and
  pin conflicts — but a plain rebase would leave the projection bug above
  (seven keys for host events), because it is not a textual conflict: both
  sides are individually correct. `#1119` therefore needs a small **rewrite**
  of `reload()`'s projection (copy `app`/`arrival` only when present), plus its
  tests re-pointed at the seven-key notification record, before it can be
  green with the buffer injected. That is the change this branch carries.
* The reverse order is worse: `#1119`'s buffer would be re-gated by `#1122`,
  so `#1122` would have to be the side that rewrites the buffer's gate call and
  re-derives its bounds against a moving record shape.

This branch (`feat/notification-compose-20261204`) is that composition, based
on current trunk. If the two PRs are merged in the order above, this branch's
content is what `#1119`'s head should become.

Refs #1108, #1078, #1119, #1122.
