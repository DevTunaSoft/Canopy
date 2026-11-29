#!/usr/bin/env python3
"""Sample real Linux /proc counters for named guest processes."""
import os, sys, time

out = sys.argv[1]
secs = float(sys.argv[2])
interval = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
names = sys.argv[4:]
pagesize = os.sysconf("SC_PAGE_SIZE")

def find_by_names(names):
    found = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/comm", "r") as f:
                comm = f.read().strip()
            if comm not in names:
                continue
            with open(f"/proc/{pid}/stat", "r") as f:
                data = f.read()
            rpar = data.rfind(")")
            fields = data[rpar + 2:].split()
            # after comm: state(0), ppid(1) ... utime(11), stime(12), threads(17), rss(21)
            ticks = int(fields[11]) + int(fields[12])
            threads = int(fields[17])
            rss = int(fields[21]) * pagesize // 1024
            vssize = int(fields[20]) // 1024
            found[comm] = (int(pid), comm, rss, vssize, threads, ticks)
        except (FileNotFoundError, ProcessLookupError, ValueError, IndexError, PermissionError):
            continue
    return found

prev = {}
start = time.time()
with open(out, "w") as f:
    f.write("epoch\tlabel\tpid\tcomm\trss_kb\tvsz_kb\tthreads\tcpu_ticks\tcpu_pct_interval\n")
    while time.time() - start < secs:
        snap = find_by_names(names)
        now = time.time()
        for name, (pid, comm, rss, vsz, th, ticks) in sorted(snap.items()):
            key = (name, pid)
            oldt, oldtick = prev.get(key, (now, ticks))
            dt = max(now - oldt, 1e-6)
            hz = os.sysconf("SC_CLK_TCK")
            pct = 100.0 * (ticks - oldtick) / hz / dt
            f.write(f"{now:.3f}\t{name}\t{pid}\t{comm}\t{rss}\t{vsz}\t{th}\t{ticks}\t{pct:.2f}\n")
            prev[key] = (now, ticks)
        f.flush()
        time.sleep(interval)
