//! Contract tests for the notification panel render join.
//!
//! The provider side (Python `NotificationPanelModel.render`) is not a
//! caller here; these tests pin the Rust join against literal expectations
//! restated from `canopy_features/notifications/panel_model.py` and its
//! suite `tests/test_c100_notification_panel_model.py`, including the
//! published identity digests as frozen literals. The external parity
//! probe replays the same worlds through both implementations and counts
//! disagreements; this file pins the public surface without Python.

use canopy_contracts::panel_model::{
    is_valid_identity, panel_identity, render_panel, Reason, RenderContext, RowKind, SnapshotRow,
    StoreFacts, StoreStatus, MAX_ARRIVAL,
};

const IDENTITY_A: &str = "f149257f04f9170376948bdb0d2a2df03c91e3bc0ed991fdfb7078b6ca0e3236";
const IDENTITY_B: &str = "ad8bdf1c01243985f7d21564ec04621275fbd81808338f3a88b244ef800efa2f";
const IDENTITY_C: &str = "5dda971d9224cc6af379c90cd070b94705cd593d260526894f9d7318d9ea9c06";
const IDENTITY_D: &str = "0ee83673cc6ce0c177ce336d329321a13f536b7286a5d96b3a52f2db5e21eefb";

fn row(id: Option<&str>) -> SnapshotRow<'_> {
    SnapshotRow {
        kind: RowKind::Structured,
        id,
        app: None,
        source: Some("host-events"),
        title: Some("Application catalogue updated"),
        body: Some("Three applications changed"),
        topic: Some("app.catalog.changed"),
        arrival: None,
    }
}

#[test]
fn public_surface_pins_the_published_identities() {
    assert_eq!(panel_identity("a").as_deref(), Some(IDENTITY_A));
    assert_eq!(panel_identity("b").as_deref(), Some(IDENTITY_B));
    assert_eq!(panel_identity("c").as_deref(), Some(IDENTITY_C));
    assert_eq!(panel_identity("d").as_deref(), Some(IDENTITY_D));
    assert!(is_valid_identity(IDENTITY_A));
}

#[test]
fn healthy_store_renders_every_row_dismissable() {
    let rows = [row(Some("a")), row(Some("b")), row(Some("c"))];
    let view = render_panel(
        &rows,
        &StoreFacts::usable("ok"),
        &RenderContext::new(vec![]),
    );
    let identities: Vec<Option<&str>> = view.rows.iter().map(|r| r.identity.as_deref()).collect();
    assert_eq!(
        identities,
        vec![Some(IDENTITY_A), Some(IDENTITY_B), Some(IDENTITY_C)]
    );
    assert_eq!(view.status, StoreStatus::Ok);
    assert_eq!(view.status_line, "");
    assert!(!view.degraded);
    assert!(!view.truncated);
    assert!(view.rows.iter().all(|r| r.dismiss_available));
    assert_eq!(view.rows[0].app, "host-events");
    assert_eq!(view.rows[0].summary, "Application catalogue updated");
}

#[test]
fn dismissed_rows_are_excluded_in_order() {
    let rows = [
        row(Some("a")),
        row(Some("b")),
        row(Some("c")),
        row(Some("d")),
    ];
    let ctx = RenderContext::new(vec![IDENTITY_B.to_owned()]);
    let view = render_panel(&rows, &StoreFacts::usable("ok"), &ctx);
    let identities: Vec<Option<&str>> = view.rows.iter().map(|r| r.identity.as_deref()).collect();
    assert_eq!(
        identities,
        vec![Some(IDENTITY_A), Some(IDENTITY_C), Some(IDENTITY_D)]
    );
    assert_eq!(view.status, StoreStatus::Ok);
}

#[test]
fn degraded_store_renders_every_row_without_dismissal() {
    let rows = [row(Some("a")), row(Some("b"))];
    let ctx = RenderContext::new(vec![IDENTITY_A.to_owned()]);
    let view = render_panel(&rows, &StoreFacts::usable("corrupt"), &ctx);
    assert_eq!(view.rows.len(), 2);
    assert_eq!(view.status, StoreStatus::Corrupt);
    assert!(view.degraded);
    assert!(view.status_line.contains("corrupt"));
    assert!(view.rows.iter().all(|r| !r.dismiss_available));
    assert!(view
        .rows
        .iter()
        .all(|r| r.reason.as_str() == "store-degraded"));
}

#[test]
fn malformed_rows_render_empty_and_identity_less_rows_keep_their_text() {
    let mut no_id = row(None);
    no_id.title = Some("kept");
    let rows = [SnapshotRow::malformed(), no_id];
    let view = render_panel(
        &rows,
        &StoreFacts::usable("ok"),
        &RenderContext::new(vec![]),
    );
    assert_eq!(view.rows.len(), 2);
    assert_eq!(view.rows[0].app, "");
    assert_eq!(view.rows[0].identity, None);
    assert_eq!(view.rows[0].reason.as_str(), "malformed-row");
    assert_eq!(view.rows[1].summary, "kept");
    assert_eq!(view.rows[1].reason.as_str(), "identity-unavailable");
}

#[test]
fn malformed_records_still_render_their_stated_app_and_arrival() {
    // A record holding only `app`/`arrival` is malformed (neither is a row
    // field, `panel_model.py:195`, `:353-364`), yet the reference still
    // reads both fields unconditionally (`panel_model.py:343-350`,
    // `:496-504`); only the reason token differs (`panel_model.py:487-488`).
    let only_app = SnapshotRow {
        kind: RowKind::Malformed,
        id: None,
        app: Some("OnlyApp"),
        source: Some("ignored-source"),
        title: None,
        body: None,
        topic: None,
        arrival: Some(7),
    };
    let control_app = SnapshotRow {
        kind: RowKind::Malformed,
        id: None,
        app: Some("x\u{0}y"),
        source: None,
        title: None,
        body: None,
        topic: None,
        arrival: Some(MAX_ARRIVAL),
    };
    let bad_arrival = SnapshotRow {
        kind: RowKind::Malformed,
        id: None,
        app: Some(&"A".repeat(200)),
        source: None,
        title: None,
        body: None,
        topic: None,
        arrival: Some(-1),
    };
    let empty_app = SnapshotRow {
        kind: RowKind::Malformed,
        id: None,
        app: Some(""),
        source: Some("never-fallback"),
        title: None,
        body: None,
        topic: None,
        arrival: None,
    };
    let rows = [only_app, control_app, bad_arrival, empty_app];
    let view = render_panel(
        &rows,
        &StoreFacts::usable("ok"),
        &RenderContext::new(vec![]),
    );
    assert_eq!(view.rows.len(), 4);
    assert_eq!(view.rows[0].app, "OnlyApp");
    assert_eq!(view.rows[0].arrival, Some(7));
    assert_eq!(view.rows[0].reason, Reason::MalformedRow);
    assert_eq!(view.rows[0].identity, None);
    assert!(!view.rows[0].dismiss_available);
    assert_eq!(view.rows[1].app, "xy");
    assert_eq!(view.rows[1].arrival, Some(MAX_ARRIVAL));
    assert_eq!(view.rows[1].reason, Reason::MalformedRow);
    assert_eq!(view.rows[2].app, "A".repeat(64));
    assert_eq!(view.rows[2].arrival, None);
    assert_eq!(view.rows[2].reason, Reason::MalformedRow);
    assert_eq!(view.rows[3].app, "");
    assert_eq!(view.rows[3].reason, Reason::MalformedRow);
}

#[test]
fn malformed_row_with_a_valid_identity_still_dedupes_and_dismisses() {
    // The reference computes the identity and dedupes/dismisses before the
    // malformed token matters (`panel_model.py:479-484`, `:522`): a
    // malformed row stating a valid id renders with that identity, a second
    // row with the same id is dropped, and a dismissed identity excludes it.
    let first = SnapshotRow {
        kind: RowKind::Malformed,
        id: Some("a"),
        app: Some("First"),
        source: None,
        title: None,
        body: None,
        topic: None,
        arrival: Some(1),
    };
    let second = SnapshotRow {
        kind: RowKind::Structured,
        id: Some("a"),
        app: Some("Second"),
        source: None,
        title: None,
        body: None,
        topic: None,
        arrival: Some(2),
    };
    let rows = [first, second];
    let view = render_panel(
        &rows,
        &StoreFacts::usable("ok"),
        &RenderContext::new(vec![]),
    );
    assert_eq!(view.rows.len(), 1);
    assert_eq!(view.rows[0].app, "First");
    assert_eq!(view.rows[0].arrival, Some(1));
    assert_eq!(view.rows[0].identity.as_deref(), Some(IDENTITY_A));
    assert!(view.rows[0].dismiss_available);
    assert_eq!(view.rows[0].reason, Reason::Available);

    let view = render_panel(
        &rows,
        &StoreFacts::usable("ok"),
        &RenderContext::new(vec![IDENTITY_A.to_owned()]),
    );
    assert!(view.rows.is_empty());
}
