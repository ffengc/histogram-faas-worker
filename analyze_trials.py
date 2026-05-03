#!/usr/bin/env python3
"""
analyze_trials.py
Aggregate a multi-trial experiment campaign into mean ± 95% CI.

Reads:
    <root>/trial<N>_<mode>_<cow>/load_tester_output.txt
    <root>/trial<N>_<mode>_<cow>/server.log
    <root>/trial<N>_<mode>_<cow>/resource.csv

For each (mode, cow_state), computes:
    - Cold starts per cycle (C1-Spike / C2-Spike / C3-Spike / C4-Spike), mean ± 95% CI
    - Total cold starts, mean ± 95% CI
    - Predictor inference latency (μs), p50 / p99
    - Average PSS (MB) across the run, mean ± 95% CI
    - Average RSS (MB) across the run, mean ± 95% CI

Output:
    - Markdown summary table to stdout
    - <root>/summary.csv      (machine-readable summary)
    - <root>/per_cycle.csv    (per-cycle breakdown for plotting)

Usage:
    python3 analyze_trials.py logs/multitrial_<TIMESTAMP>/

CSCI 599: Network Systems for Cloud Computing
University of Southern California
"""

import csv
import os
import re
import sys
from collections import defaultdict
from glob import glob
from statistics import mean, stdev

try:
    from scipy.stats import t as student_t
    HAS_SCIPY = True
except ImportError:
    HAS_SCIPY = False


# ────────────────────────────────────────────────────────────────────────────
# Stats helpers
# ────────────────────────────────────────────────────────────────────────────

def ci95(values):
    """
    95% confidence interval half-width. Returns (mean, half_width).
    Falls back to NaN-friendly values for n<2 or constant series.
    """
    if not values:
        return (float("nan"), float("nan"))
    if len(values) == 1:
        return (values[0], float("nan"))
    m = mean(values)
    s = stdev(values)
    if s == 0:
        return (m, 0.0)
    se = s / (len(values) ** 0.5)
    if HAS_SCIPY:
        t_crit = student_t.ppf(0.975, df=len(values) - 1)
    else:
        # Approximation: critical t-values for 95% CI by df.
        t_table = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57,
                   6: 2.45, 7: 2.36, 8: 2.31, 9: 2.26, 10: 2.23}
        t_crit = t_table.get(len(values) - 1, 1.96)  # → z for large n
    return (m, t_crit * se)


def fmt(m, h, decimals=1):
    """Format 'mean ± half_ci' in a fixed-width way."""
    if h != h:  # NaN
        return f"{m:.{decimals}f} (n=1)"
    return f"{m:.{decimals}f} ± {h:.{decimals}f}"


# ────────────────────────────────────────────────────────────────────────────
# Per-trial parsers
# ────────────────────────────────────────────────────────────────────────────

CYCLES = ["C1-Spike", "C2-Spike", "C3-Spike", "C4-Spike"]


def parse_load_tester(path):
    """
    Parse the per-cycle cold-start counts from load_tester's
    'SPIKE COMPARISON' summary table at the end of the output:

        ================================================================
          SPIKE COMPARISON ACROSS CYCLES  (primary metric)
        ================================================================
          Metric                      C1-Spike   C2-Spike   C3-Spike   C4-Spike
          ----------------------  ----------  ----------  ----------  ----------
          Cold starts                      0          14          33           0
          Warm hits                      150         136         117         150
          ...

    Strategy: locate the 'SPIKE COMPARISON' header, then within the next
    ~20 lines find the row whose label (first non-whitespace token) is
    'Cold' (i.e. 'Cold starts'), then extract the 4 trailing integers
    matching the 4 spike phases.

    Returns {cycle_label: cold_count}; missing cycles map to None.
    """
    out = {c: None for c in CYCLES}
    if not os.path.exists(path):
        return out

    with open(path, errors="ignore") as f:
        lines = f.readlines()

    for i, line in enumerate(lines):
        if "SPIKE COMPARISON" not in line:
            continue
        # Found the table header — scan ~20 following lines for the
        # 'Cold starts' row.
        for j in range(i, min(i + 25, len(lines))):
            stripped = lines[j].lstrip()
            if not stripped.startswith("Cold starts"):
                continue
            # Strip the 'Cold starts' label and pull all integers after it.
            nums = re.findall(r"-?\d+", stripped[len("Cold starts"):])
            if len(nums) >= 4:
                for k, c in enumerate(CYCLES):
                    out[c] = int(nums[k])
            break
        break

    return out


# Predictor latency lines (added by A3):
#   [PredLatency] mode=ewma us=12 rps=20 target=3
_PREDLAT_RE = re.compile(r"\[PredLatency\]\s+mode=\S+\s+us=(\d+)")


def parse_pred_latency_us(path):
    """Returns a list of microsecond samples from server.log."""
    out = []
    if not os.path.exists(path):
        return out
    with open(path, errors="ignore") as f:
        for line in f:
            m = _PREDLAT_RE.search(line)
            if m:
                out.append(int(m.group(1)))
    return out


def parse_resource_csv(path):
    """Returns lists: rss_total (MB), pss_total (MB) — sampled at 1 Hz."""
    rss, pss = [], []
    if not os.path.exists(path):
        return rss, pss
    with open(path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                rss.append(float(row.get("rss_total_mb", 0) or 0))
                pss.append(float(row.get("pss_total_mb", 0) or 0))
            except ValueError:
                pass
    return rss, pss


# ────────────────────────────────────────────────────────────────────────────
# Aggregation
# ────────────────────────────────────────────────────────────────────────────

# Directory name patterns this analyzer recognizes:
#
#   Main / ablation:
#     trial<N>_<mode>_<cow>            (run_multi_trial.sh)
#       mode ∈ {ewma, ewma_adaptive, reactive, static_15, arima}
#       cow  ∈ {cow, nocow}
#
#   Warmup sweep (multi-trial):
#     trial<N>_warmup_<W>s_<mode>      (run_sweep.sh --trials N)
#
#   Warmup sweep (single-trial, legacy):
#     warmup_<W>s_<mode>               (run_sweep.sh)
_MAIN_RE     = re.compile(r"^trial(\d+)_([a-z0-9_]+?)_(cow|nocow)$")
_SWEEP_M_RE  = re.compile(r"^trial(\d+)_warmup_(\d+)s_([a-z_]+)$")
_SWEEP_S_RE  = re.compile(r"^warmup_(\d+)s_([a-z_]+)$")


def _extract_metrics(full):
    """Return (cold_dict, total, pred_us_list, rss_list, pss_list)."""
    cold = parse_load_tester(os.path.join(full, "load_tester_output.txt"))
    total = sum(v for v in cold.values() if v is not None)
    pred_us = parse_pred_latency_us(os.path.join(full, "server.log"))
    rss, pss = parse_resource_csv(os.path.join(full, "resource.csv"))
    return cold, total, pred_us, rss, pss


def _new_bucket():
    return {
        "cold": [], "total": [],
        "pred_us_p50": [], "pred_us_p99": [],
        "rss_avg": [], "pss_avg": [],
    }


def _push_metrics(bucket, cold, total, pred_us, rss, pss):
    bucket["cold"].append(cold)
    bucket["total"].append(total)
    if pred_us:
        pred_us.sort()
        bucket["pred_us_p50"].append(pred_us[len(pred_us) // 2])
        bucket["pred_us_p99"].append(pred_us[max(0, int(len(pred_us) * 0.99) - 1)])
    if rss: bucket["rss_avg"].append(mean(rss))
    if pss: bucket["pss_avg"].append(mean(pss))


def collect(root):
    """
    Walk the campaign root directory and route each per-trial dir to the
    right grouping.

    Returns:
        {
          "kind": "main" | "sweep" | "mixed",   # how to render
          "main":  { (mode, cow): bucket },     # for main/ablation
          "sweep": { (W:int, mode): bucket },   # for sweep
        }

    A bucket is a dict with the same fields as before (cold / total /
    pred_us_p50 / pred_us_p99 / rss_avg / pss_avg) — values are lists,
    one entry per trial.
    """
    main  = defaultdict(_new_bucket)
    sweep = defaultdict(_new_bucket)

    for entry in sorted(os.listdir(root)):
        full = os.path.join(root, entry)
        if not os.path.isdir(full):
            continue

        m_main  = _MAIN_RE.match(entry)
        m_sw_m  = _SWEEP_M_RE.match(entry)
        m_sw_s  = _SWEEP_S_RE.match(entry)

        if m_main:
            cold, total, pred_us, rss, pss = _extract_metrics(full)
            _push_metrics(main[(m_main.group(2), m_main.group(3))],
                          cold, total, pred_us, rss, pss)
        elif m_sw_m:
            cold, total, pred_us, rss, pss = _extract_metrics(full)
            _push_metrics(sweep[(int(m_sw_m.group(2)), m_sw_m.group(3))],
                          cold, total, pred_us, rss, pss)
        elif m_sw_s:
            cold, total, pred_us, rss, pss = _extract_metrics(full)
            _push_metrics(sweep[(int(m_sw_s.group(1)), m_sw_s.group(2))],
                          cold, total, pred_us, rss, pss)

    if main and not sweep:
        kind = "main"
    elif sweep and not main:
        kind = "sweep"
    elif main and sweep:
        kind = "mixed"
    else:
        kind = "main"  # empty — render() will print "no data"

    return {"kind": kind, "main": dict(main), "sweep": dict(sweep)}


# ────────────────────────────────────────────────────────────────────────────
# Reporting
# ────────────────────────────────────────────────────────────────────────────

MODES_ORDER = ["static_15", "ewma_adaptive", "ewma", "reactive", "arima"]


# ────────────────────────────────────────────────────────────────────────────
# Renderers
# ────────────────────────────────────────────────────────────────────────────

def _bucket_strs(g):
    """Common per-bucket formatted strings (per-cycle CIs, total, PSS, RSS, pred)."""
    n = len(g["total"])
    cycle_strs = []
    for c in CYCLES:
        vals = [t.get(c) for t in g["cold"] if t.get(c) is not None]
        cycle_strs.append(fmt(*ci95(vals), 1) if vals else "—")
    total_str = fmt(*ci95(g["total"]), 1)
    pss_str = fmt(*ci95(g["pss_avg"]), 0) if g["pss_avg"] else "—"
    rss_str = fmt(*ci95(g["rss_avg"]), 0) if g["rss_avg"] else "—"
    if g["pred_us_p50"]:
        pred_str = f"{int(mean(g['pred_us_p50']))} / {int(mean(g['pred_us_p99']))}"
    else:
        pred_str = "—"
    return n, cycle_strs, total_str, pss_str, rss_str, pred_str


def render_main(main_groups):
    """Print main / ablation summary tables (one per CoW state)."""
    has_ablation = any(cow == "nocow" for (_, cow) in main_groups.keys())
    cols = ["CoW=ON"] + (["CoW=OFF"] if has_ablation else [])

    for col in cols:
        cow_key = "cow" if col == "CoW=ON" else "nocow"
        print(f"## {col}\n")
        print("| Mode | C1-Spike | C2-Spike | C3-Spike | C4-Spike | Total | n | PSS avg (MB) | RSS avg (MB) | pred μs (p50 / p99) |")
        print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for mode in MODES_ORDER:
            g = main_groups.get((mode, cow_key))
            if not g:
                continue
            n, cs, total_str, pss_str, rss_str, pred_str = _bucket_strs(g)
            print(f"| {mode} | {cs[0]} | {cs[1]} | {cs[2]} | {cs[3]} | "
                  f"**{total_str}** | {n} | {pss_str} | {rss_str} | {pred_str} |")
        print()


def render_sweep(sweep_groups):
    """Print warmup-sweep summary: one row per (W, mode), sorted by W asc."""
    print("## Warmup sweep (Fixed vs Adaptive CUSUM across inter-burst intervals)\n")
    print("| W (s) | Mode | C1-Spike | C2-Spike | C3-Spike | C4-Spike | Total | n |")
    print("|---:|---|---:|---:|---:|---:|---:|---:|")

    for w in sorted({W for (W, _m) in sweep_groups.keys()}):
        for mode in ["ewma", "ewma_adaptive"]:   # fixed first, then adaptive
            g = sweep_groups.get((w, mode))
            if not g:
                continue
            n, cs, total_str, _pss, _rss, _pred = _bucket_strs(g)
            print(f"| {w} | {mode} | {cs[0]} | {cs[1]} | {cs[2]} | {cs[3]} | "
                  f"**{total_str}** | {n} |")
    print()


def render_markdown(groups):
    """Print a markdown summary appropriate for the campaign kind."""
    print()
    print("# Multi-trial summary")
    print()
    if groups["kind"] in ("main", "mixed") and groups["main"]:
        render_main(groups["main"])
    if groups["kind"] in ("sweep", "mixed") and groups["sweep"]:
        render_sweep(groups["sweep"])


# ────────────────────────────────────────────────────────────────────────────
# CSV writers
# ────────────────────────────────────────────────────────────────────────────

def _bucket_row(g):
    """Common numeric row for a single bucket — used by both writers."""
    n = len(g["total"])
    if n == 0:
        return None
    mt, ht = ci95(g["total"])
    mp, hp = ci95(g["pss_avg"])
    mr, hr = ci95(g["rss_avg"])
    row = {
        "n_trials": n,
        "total_mean": mt, "total_ci95": ht,
        "pss_avg_mean": mp, "pss_avg_ci95": hp,
        "rss_avg_mean": mr, "rss_avg_ci95": hr,
        "pred_us_p50_mean": mean(g["pred_us_p50"]) if g["pred_us_p50"] else "",
        "pred_us_p99_mean": mean(g["pred_us_p99"]) if g["pred_us_p99"] else "",
    }
    for c in CYCLES:
        vals = [t.get(c) for t in g["cold"] if t.get(c) is not None]
        if vals:
            m, h = ci95(vals)
            row[f"{c}_mean"] = m
            row[f"{c}_ci95"] = h
    return row


def write_summary_csv(groups, out_path):
    """One CSV row per group (main: per (mode,cow); sweep: per (W,mode))."""
    rows = []
    for (mode, cow), g in groups["main"].items():
        r = _bucket_row(g)
        if r:
            r["mode"] = mode; r["cow"] = cow
            rows.append(r)
    for (w, mode), g in groups["sweep"].items():
        r = _bucket_row(g)
        if r:
            r["mode"] = mode; r["warmup_s"] = w
            rows.append(r)
    if not rows:
        return
    fields = sorted({k for r in rows for k in r.keys()})
    with open(out_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def write_per_cycle_csv(groups, out_path):
    """Per-trial per-cycle breakdown for plotting (long format)."""
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["mode", "cow_or_warmup_s", "trial_idx", "cycle", "cold"])
        for (mode, cow), g in groups["main"].items():
            for trial_idx, cold_dict in enumerate(g["cold"], start=1):
                for c in CYCLES:
                    val = cold_dict.get(c)
                    if val is not None:
                        w.writerow([mode, cow, trial_idx, c, val])
        for (warmup_s, mode), g in groups["sweep"].items():
            for trial_idx, cold_dict in enumerate(g["cold"], start=1):
                for c in CYCLES:
                    val = cold_dict.get(c)
                    if val is not None:
                        w.writerow([mode, warmup_s, trial_idx, c, val])


# ────────────────────────────────────────────────────────────────────────────
# Main
# ────────────────────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    root = sys.argv[1].rstrip("/")
    if not os.path.isdir(root):
        print(f"Error: not a directory: {root}", file=sys.stderr)
        sys.exit(1)

    if not HAS_SCIPY:
        print("Note: scipy not installed; using approximate t-table for 95% CI.",
              file=sys.stderr)

    groups = collect(root)
    if not (groups["main"] or groups["sweep"]):
        print(f"No recognised trial directories found under {root}", file=sys.stderr)
        sys.exit(2)

    render_markdown(groups)

    summary_path = os.path.join(root, "summary.csv")
    per_cycle_path = os.path.join(root, "per_cycle.csv")
    write_summary_csv(groups, summary_path)
    write_per_cycle_csv(groups, per_cycle_path)

    print(f"Wrote: {summary_path}")
    print(f"Wrote: {per_cycle_path}")


if __name__ == "__main__":
    main()
