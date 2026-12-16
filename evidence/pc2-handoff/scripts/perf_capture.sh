#!/usr/bin/env bash
# perf_capture.sh — LINUX-GUEST resource capture skeleton (CDX Classic / Plasma 6).
#
# Authoring only: NO execution, NO install, NO VM action is performed by writing
# this file. When the owner later runs it on the guest it reads only /proc and
# ps, and writes three artifacts under OUT_PREFIX:
#   <prefix>.<label>.<UTC>.csv    one row per live target process per sample instant
#   <prefix>.<label>.<UTC>.meta   machine details, method, exact commands, timings
#   <prefix>.<label>.<UTC>.json   summary (machine, method, per-process, targets)
#
# Usage:
#   bash perf_capture.sh [LABEL] [DURATION_S] [INTERVAL_S] [OUT_PREFIX]
# Env inputs (all optional; absent => NOT_MEASURED, never invented):
#   CDX_PIN_SHA, CANOPY_STARTUP_WALL_MS, CANOPY_STARTUP_STAGE_MS,
#   CANOPY_STARTUP_PREMAIN_MS, CANOPY_LAUNCH_LATENCY_MS, CANOPY_TIMING_SOURCE
#
# FAIL-CLOSED POLICY: every unreadable counter is emitted as the literal token
# NOT_MEASURED in CSV and as null plus a status in JSON. NA/empty is never
# converted to 0. No value is extrapolated from another counter or run.
# WSET caveat: Windows Working Set has no exact Linux counterpart; the closest
# analogue is peak RSS from smaps_rollup, reported as "peak WSET-equivalent"
# alongside peak PSS — never as a measured Windows WSET.
# ps %%cpu is a process-LIFETIME average, not an interval utilisation; interval
# CPU is computed separately from utime/stime deltas in the JSON summary.
set -u

LABEL="${1:-UNLABELLED}"
DURATION_S="${2:-300}"
INTERVAL_S="${3:-5}"
OUT_PREFIX="${4:-./perf_capture}"
PIN_SHA="${CDX_PIN_SHA:-NOT_MEASURED}"

LABEL_SAFE=$(printf '%s' "$LABEL" | tr -c 'A-Za-z0-9_-' '_')
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
CSV="${OUT_PREFIX}.${LABEL_SAFE}.${STAMP}.csv"
META="${OUT_PREFIX}.${LABEL_SAFE}.${STAMP}.meta"
JSON="${OUT_PREFIX}.${LABEL_SAFE}.${STAMP}.json"
mkdir -p "$(dirname "$OUT_PREFIX")" || exit 1

NM='NOT_MEASURED'
kv() { printf '%s=%s\n' "$1" "$(printf '%s' "$2" | tr '\r\n' '  ')" >> "$META"; }

# --- machine details and method (recorded once, before sampling) --------------
: > "$META"
kv schema 'canopy.perf-capture/1'
kv label "$LABEL"
kv pin_sha "$PIN_SHA"
kv host "$(hostname 2>/dev/null || printf '%s' "$NM")"
kv kernel "$(uname -r 2>/dev/null || printf '%s' "$NM")"
kv uname "$(uname -a 2>/dev/null || printf '%s' "$NM")"
kv os_pretty "$(. /etc/os-release 2>/dev/null && printf '%s' "${PRETTY_NAME:-$NM}" || printf '%s' "$NM")"
kv arch "$(uname -m 2>/dev/null || printf '%s' "$NM")"
kv cpu_model "$(awk -F: '/^model name/{gsub(/^[ \t]+/,"",$2); print $2; exit}' /proc/cpuinfo 2>/dev/null || printf '%s' "$NM")"
kv ncpu "$(getconf _NPROCESSORS_ONLN 2>/dev/null || printf '%s' "$NM")"
kv clk_tck "$(getconf CLK_TCK 2>/dev/null || printf '%s' "$NM")"
kv requested_duration_s "$DURATION_S"
kv requested_interval_s "$INTERVAL_S"
kv start_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
kv not_measured_policy 'literal NOT_MEASURED token in CSV; null + status in JSON; never 0, never inferred'
kv method 'read-only /proc/<pid>/smaps_rollup Pss/Rss, /proc/<pid>/stat, /proc/<pid>/status, /proc/stat, ps %cpu; exact argv0 roles; WSET-equivalent=peak RSS analogue; ps %cpu is lifetime average, interval CPU from tick deltas'
# TODO(owner): supply these from tools/qa/classic_startup_measure.py and the
# dock round; they cannot be sampled from /proc and MUST stay NOT_MEASURED otherwise.
kv startup_wall_ms "${CANOPY_STARTUP_WALL_MS:-$NM}"
kv startup_stage_ms "${CANOPY_STARTUP_STAGE_MS:-$NM}"
kv startup_pre_main_ms "${CANOPY_STARTUP_PREMAIN_MS:-$NM}"
kv launch_latency_ms "${CANOPY_LAUNCH_LATENCY_MS:-$NM}"
kv timing_source "${CANOPY_TIMING_SOURCE:-$NM}"

# --- fail-closed readers -----------------------------------------------------
field_from() { # file, key -> value or NOT_MEASURED
  f="$1"; key="$2"
  [ -r "$f" ] || { printf '%s' "$NM"; return; }
  v=$(awk -v k="$key" 'index($0,k":")==1 {sub(/^[^:]*:[ \t]*/,""); print $1; exit}' "$f" 2>/dev/null)
  [ -n "$v" ] && printf '%s' "$v" || printf '%s' "$NM"
}

stat_fields() { # pid -> utime stime starttime rss_pages (each possibly NOT_MEASURED)
  pid="$1"
  if [ ! -r "/proc/$pid/stat" ]; then printf '%s %s %s %s\n' "$NM" "$NM" "$NM" "$NM"; return; fi
  line=$(cat "/proc/$pid/stat" 2>/dev/null) || { printf '%s %s %s %s\n' "$NM" "$NM" "$NM" "$NM"; return; }
  rest=${line##*) }
  read -ra arr <<< "$rest"
  if [ "${#arr[@]}" -lt 22 ]; then printf '%s %s %s %s\n' "$NM" "$NM" "$NM" "$NM"; return; fi
  printf '%s %s %s %s\n' "${arr[11]:-$NM}" "${arr[12]:-$NM}" "${arr[19]:-$NM}" "${arr[21]:-$NM}"
}

ps_cpu_pct() { # pid -> ps lifetime %cpu or NOT_MEASURED
  v=$(ps -p "$1" -o %cpu= 2>/dev/null | tr -d '[:space:]')
  [ -n "$v" ] && printf '%s' "$v" || printf '%s' "$NM"
}

sys_ticks() { # -> idle_ticks total_ticks
  if [ ! -r /proc/stat ]; then printf '%s %s\n' "$NM" "$NM"; return; fi
  awk '/^cpu / {printf "%s %s\n", $5, $2+$3+$4+$5+$6+$7+$8+$9; exit}' /proc/stat 2>/dev/null || printf '%s %s\n' "$NM" "$NM"
}

# Exact argv0 roles only — no substring guessing. Emit: pid role comm.
discover() {
  for p in /proc/[0-9]*; do
    [ -r "$p/cmdline" ] || continue
    pid=${p##*/}
    argv0=$(tr '\0' '\n' < "$p/cmdline" 2>/dev/null | head -n 1)
    base=${argv0##*/}
    case "$base" in
      startplasma-x11|kwin_x11|plasmashell) printf '%s shell %s\n' "$pid" "$base" ;;
      canopy-classic*)                      printf '%s canopy %s\n' "$pid" "$base" ;;
    esac
  done
}

exe_sha() { # pid -> sha256 of /proc/<pid>/exe target, else NOT_MEASURED
  [ -r "/proc/$1/exe" ] || { printf '%s' "$NM"; return; }
  target=$(readlink -f "/proc/$1/exe" 2>/dev/null) || { printf '%s' "$NM"; return; }
  [ -r "$target" ] && sha256sum "$target" 2>/dev/null | awk '{print $1; exit}' || printf '%s' "$NM"
}

# --- sample loop ------------------------------------------------------------
printf 't_rel_s,utc,pid,role,comm,starttime_ticks,utime_ticks,stime_ticks,rss_smaps_kib,rss_status_kib,pss_kib,ps_cpu_pct_lifetime,vol_ctx,invol_ctx,wakeups,sys_idle_ticks,sys_total_ticks\n' > "$CSV"

start=$(date +%s); n=0
while :; do
  now=$(date +%s); t=$((now - start))
  utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  read -r idle total <<< "$(sys_ticks)"
  while read -r pid role comm; do
    [ -n "$pid" ] || continue
    read -r utime stime starttime rss_pages <<< "$(stat_fields "$pid")"
    if [ "$rss_pages" = "$NM" ]; then rss_smaps="$NM"; else rss_smaps=$((rss_pages * 4)); fi
    rss_status=$(field_from "/proc/$pid/status" 'VmRSS')
    pss=$(field_from "/proc/$pid/smaps_rollup" 'Pss')
    ps_cpu=$(ps_cpu_pct "$pid")
    vol=$(field_from "/proc/$pid/status" 'voluntary_ctxt_switches')
    invol=$(field_from "/proc/$pid/status" 'nonvoluntary_ctxt_switches')
    wake=$(field_from "/proc/$pid/sched" 'se.nr_wakeups')
    printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
      "$t" "$utc" "$pid" "$role" "$comm" "$starttime" "$utime" "$stime" \
      "$rss_smaps" "$rss_status" "$pss" "$ps_cpu" "$vol" "$invol" "$wake" "$idle" "$total" >> "$CSV"
  done < <(discover)
  n=$((n + 1))
  [ "$t" -ge "$DURATION_S" ] && break
  sleep "$INTERVAL_S"
done

kv end_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
kv observed_duration_s "$t"
kv sample_instants "$n"
kv sample_rows "$(awk 'END{print NR-1}' "$CSV")"
kv csv "$CSV"

# Best-effort executed-binary identity; absent => EVIDENCE_GAP in the summary.
canopy_hash=$NM
while read -r pid role comm; do
  [ "$role" = canopy ] || continue
  canopy_hash=$(exe_sha "$pid")
  kv canopy_pid "$pid"
  break
done < <(discover)
kv canopy_exe_sha256 "$canopy_hash"

# --- JSON summary (python3 on the guest; fail closed if unavailable) --------
if command -v python3 >/dev/null 2>&1; then
python3 - "$CSV" "$META" "$JSON" <<'PY'
import csv, json, statistics, sys

csv_path, meta_path, out_path = sys.argv[1:4]
NM_TOKENS = {"NOT_MEASURED", "NA", "", None}
meta = {}
with open(meta_path, encoding="utf-8", errors="replace") as fh:
    for line in fh:
        if "=" in line:
            k, v = line.rstrip("\n").split("=", 1)
            meta[k] = v

def num(v):
    if v in NM_TOKENS:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def series(vals):
    nums = [x for x in (num(v) for v in vals) if x is not None]
    if not nums:
        return None
    return {"min": min(nums), "max": max(nums),
            "mean": round(statistics.fmean(nums), 3),
            "first": nums[0], "last": nums[-1], "samples": len(nums)}

with open(csv_path, newline="", encoding="utf-8", errors="replace") as fh:
    rows = list(csv.DictReader(fh))

columns = ["rss_smaps_kib", "rss_status_kib", "pss_kib", "ps_cpu_pct_lifetime",
           "vol_ctx", "invol_ctx", "wakeups", "sys_idle_ticks", "sys_total_ticks",
           "utime_ticks", "stime_ticks", "starttime_ticks"]
reasons = {
    "pss_kib": "smaps_rollup unavailable or no Pss: line",
    "wakeups": "se.nr_wakeups not exported by kernel",
    "ps_cpu_pct_lifetime": "ps failed for PID",
    "sys_idle_ticks": "/proc/stat cpu line unavailable",
}
not_measured = []
for col in columns:
    vals = [r.get(col) for r in rows]
    if not vals or all(v in NM_TOKENS for v in vals):
        not_measured.append({"counter": col, "status": "NOT_MEASURED",
                             "reason": reasons.get(col, "no readable kernel/probe source")})

clk = num(meta.get("clk_tck")) or 100.0
by_key = {}
for r in rows:
    key = (r.get("pid"), r.get("starttime_ticks"))
    by_key.setdefault(key, []).append(r)

per_process = []
for (pid, starttime), samples in sorted(by_key.items(), key=lambda kv: str(kv[0][0])):
    samples.sort(key=lambda r: num(r.get("t_rel_s")) or 0.0)
    first, last = samples[0], samples[-1]
    t0, t1 = num(first.get("t_rel_s")), num(last.get("t_rel_s"))
    span = max(1.0, (t1 - t0)) if t0 is not None and t1 is not None else None
    tick_vals = [num(last.get(c)) for c in ("utime_ticks", "stime_ticks")]
    tick_vals += [num(first.get(c)) for c in ("utime_ticks", "stime_ticks")]
    ticks = (num(last["utime_ticks"]) + num(last["stime_ticks"])
             - num(first["utime_ticks"]) - num(first["stime_ticks"])) \
        if all(v is not None for v in tick_vals) else None
    pss_s = series([r.get("pss_kib") for r in samples])
    rss_s = series([r.get("rss_smaps_kib") for r in samples])
    per_process.append({
        "pid": pid, "role": first.get("role"), "comm": first.get("comm"),
        "starttime_ticks": starttime, "samples": len(samples),
        "interval_cpu_pct_of_one_core": round(100.0 * ticks / clk / span, 4)
        if ticks is not None and span else None,
        "cpu_status": "NOT_MEASURED" if ticks is None else "OK",
        "ps_cpu_pct_lifetime": series([r.get("ps_cpu_pct_lifetime") for r in samples]),
        "pss_kib": pss_s, "rss_kib": rss_s,
        "peak_pss_kib": pss_s["max"] if pss_s else None,
        "peak_rss_kib_wset_equivalent": rss_s["max"] if rss_s else None,
        "wakeups_exported": all(r.get("wakeups") not in NM_TOKENS for r in samples),
        "voluntary_ctx": series([r.get("vol_ctx") for r in samples]),
        "nonvoluntary_ctx": series([r.get("invol_ctx") for r in samples]),
    })

def aggregate(role):
    group = [p for p in per_process if p["role"] == role]
    if not group:
        return {"status": "NOT_MEASURED", "reason": "no exact-role PIDs observed"}
    pss_mean = [p["pss_kib"]["mean"] for p in group if p["pss_kib"]]
    pss_peak = [p["peak_pss_kib"] for p in group if p["peak_pss_kib"] is not None]
    rss_peak = [p["peak_rss_kib_wset_equivalent"] for p in group
                if p["peak_rss_kib_wset_equivalent"] is not None]
    return {"status": "OK", "processes": len(group),
            "pss_kib_sum_mean": round(sum(pss_mean), 3) if pss_mean else None,
            "pss_kib_sum_of_per_process_peaks": sum(pss_peak) if pss_peak else None,
            "rss_kib_sum_of_per_process_peaks_wset_equivalent": sum(rss_peak) if rss_peak else None}

instants = sorted({num(r.get("t_rel_s")) for r in rows if num(r.get("t_rel_s")) is not None})
gaps = [{"from_s": a, "to_s": b, "delta_s": b - a,
         "classification": "UNCLASSIFIED_NO_READONLY_EVIDENCE"}
        for a, b in zip(instants, instants[1:]) if b - a > 120]
observed = (num(meta.get("observed_duration_s")) or
            (instants[-1] - instants[0] if len(instants) > 1 else None))

def timing(key):
    v = num(meta.get(key))
    return {"value_ms": v, "status": "OK" if v is not None else "NOT_MEASURED",
            "source": meta.get("timing_source", "NOT_MEASURED")}

exe = meta.get("canopy_exe_sha256", "NOT_MEASURED")
summary = {
    "schema": "canopy.perf-capture-summary/1",
    "label": meta.get("label"), "pin_sha": meta.get("pin_sha"),
    "start_utc": meta.get("start_utc"), "end_utc": meta.get("end_utc"),
    "requested_duration_s": num(meta.get("requested_duration_s")),
    "requested_interval_s": num(meta.get("requested_interval_s")),
    "observed_duration_s": observed,
    "sample_instants": len(instants), "sample_rows": len(rows),
    "clk_tck": clk,
    "machine": {k: meta.get(k) for k in ("host", "kernel", "uname", "os_pretty",
                                         "arch", "cpu_model", "ncpu")},
    "method": meta.get("method"),
    "not_measured_policy": meta.get("not_measured_policy"),
    "csv_path": meta.get("csv"),
    "per_process": per_process,
    "aggregate_shell": aggregate("shell"),
    "aggregate_canopy": aggregate("canopy"),
    "incremental_over_plasma_baseline": {
        "canopy_process_set": aggregate("canopy"),
        "shell_delta_vs_stock": {
            "status": "NOT_MEASURED",
            "reason": "requires a paired STOCK run before CDX install; this is a single-label capture",
        },
        "vm_overhead_host_layer": {
            "status": "NOT_MEASURED",
            "reason": "host hypervisor RSS/config is not visible from the guest; use VBoxManage showvminfo and host VBox* process RSS",
        },
    },
    "sample_gaps_gt_120s": gaps,
    "startup": {"wall_ms": timing("startup_wall_ms"),
                "stage_ms": timing("startup_stage_ms"),
                "pre_main_ms": timing("startup_pre_main_ms")},
    "app_launch_latency": timing("launch_latency_ms"),
    "reclamation": {"status": "NOT_MEASURED",
                    "reason": "no allocation-to-release trigger defined; time series only"},
    "wakeups": {"status": "PROXY_OR_NOT_RUN",
                "note": "se.nr_wakeups exported only if per_process.wakeups_exported; "
                        "context-switch deltas are a proxy; no frame timestamps"},
    "executed_binary_identity": {"sha256": None if exe in NM_TOKENS else exe,
                                 "status": "EVIDENCE_GAP" if exe in NM_TOKENS else "OK"},
    "not_measured": not_measured,
    "capture_status": "CAPTURED" if rows else "NO_VALID_SAMPLES",
    "targets_are_not_measurements": {
        "canopy_incremental_idle_pss": "<100 MiB", "shell_pss": "<=200 MiB",
        "canopy_idle_cpu_pct_of_one_core": "<=0.1",
        "shell_cpu_pct_of_one_core": "<=1 for >=300 s continuous",
        "status": "TARGET_ONLY_NO_PASS_GATE",
    },
}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(summary, fh, indent=2, sort_keys=True)
    fh.write("\n")
print(json.dumps({"out": out_path, "status": summary["capture_status"],
                  "instants": len(instants), "rows": len(rows),
                  "not_measured": [n["counter"] for n in not_measured]}, indent=2))
PY
else
  printf '{"schema":"canopy.perf-capture-summary/1","status":"NOT_MEASURED","reason":"python3 unavailable; raw CSV %s retained; no summary synthesised"}\n' "$CSV" > "$JSON"
fi
