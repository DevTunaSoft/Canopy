#!/usr/bin/env python3
import csv, statistics, sys, collections
rows=list(csv.DictReader(open(sys.argv[1]),delimiter="\t"))
by=collections.defaultdict(list)
for r in rows: by[r["label"]].append(r)
for label,rs in sorted(by.items()):
    rss=[int(r["rss_kb"]) for r in rs]
    cpu=[float(r["cpu_pct_interval"]) for r in rs]
    vsz=[int(r["vsz_kb"]) for r in rs]
    th=[int(r["threads"]) for r in rs]
    pids=sorted(set(r["pid"] for r in rs))
    print(f"{label}\tsamples={len(rs)}\tpids={','.join(pids)}\trss_mean_kib={statistics.mean(rss):.1f}\trss_peak_kib={max(rss)}\tvsz_peak_kib={max(vsz)}\tcpu_mean_pct_of_one_core={statistics.mean(cpu):.2f}\tcpu_peak_pct={max(cpu):.2f}\tthreads_peak={max(th)}")
