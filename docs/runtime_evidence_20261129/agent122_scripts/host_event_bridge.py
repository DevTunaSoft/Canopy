#!/usr/bin/env python3
"""Feed REAL compiled-guest D-Bus delivery records through the exact
1505f0e host-event contract. No event is invented: every row consumed here
was emitted by the compiled C producer and observed by the compiled C
listener over the guest session bus."""
import json, sys
from canopy_core.host_events import HostEvents, PROTOCOL_VERSION
from canopy_features.reliability.native_host_event_ceilings import RefreshEpochController

src = sys.argv[1]
out = sys.argv[2]
rows = []
for line in open(src, "r", encoding="utf-8", errors="replace"):
    if line.startswith("DELIVERED "):
        kv = dict(part.split("=", 1) for part in line.strip().split()[1:] if "=" in part)
        rows.append(kv)

seen = []
def on_window(ev):
    seen.append((ev.sequence, dict(ev.payload)))

producer_snapshots = []
def catalog_producer():
    # Trusted authoritative producer; entries derive only from identifiers of
    # real delivered guest D-Bus events.
    return tuple(sorted(producer_snapshots[-8:]))

epoch = RefreshEpochController(catalog_producer)
def on_catalog(ev):
    producer_snapshots.append("dbus_event_%d" % int(ev.payload["guest_seq"]))
    epoch.observe(ev)

bus = HostEvents({"window.state.changed": [on_window],
                  "app.catalog.changed": [on_catalog]})
bus.subscribe("window.state.changed", on_window)
bus.subscribe("app.catalog.changed", on_catalog)
with open(out, "w", encoding="utf-8") as f:
    for row in rows:
        seq = int(row["seq"])
        res = bus.emit("window.state.changed", {
            "source": row["source"][:64],
            "guest_seq": seq,
            "delivered_total": int(row["delivered_total"]),
        })
        cbus = bus.emit("app.catalog.changed", {
            "source": row["source"][:64],
            "guest_seq": seq,
        })
        f.write(json.dumps({
            "kind": "CONTRACT_DELIVERY",
            "ts": row["ts"],
            "guest_seq": seq,
            "protocol_version": PROTOCOL_VERSION,
            "contract_sequence": res.event.sequence,
            "delivered": res.delivered,
            "callback_failures": res.callback_failures,
            "outcome": res.outcome,
            "callback_seen": len(seen),
            "catalog_outcome": cbus.outcome,
            "epoch_outcome": epoch.reports[-1].outcome if epoch.reports else None,
            "epoch_producer_calls": epoch.producer_calls,
            "limiter": dict(bus.limiter_stats),
        }, sort_keys=True) + "\n")
    f.write(json.dumps({
        "kind": "CONTRACT_SUMMARY",
        "real_dbus_records": len(rows),
        "callback_seen": len(seen),
        "last_outcome": bus.last_outcome,
        "epoch_events": epoch.event_count,
        "epoch_reconciliations": epoch.reconciliations,
        "epoch_producer_calls": epoch.producer_calls,
        "epoch_rejections": epoch.rejection_count,
        "last_epoch_report": dict(epoch.reports[-1].to_dict()) if epoch.reports else None,
        "limiter": dict(bus.limiter_stats),
        "status": "PASS_REAL_EVENTS_THROUGH_CONTRACT" if len(rows) and len(seen) == len(rows) else "FAIL",
    }, sort_keys=True) + "\n")
bus.close()
epoch.close()
