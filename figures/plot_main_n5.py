#!/usr/bin/env python3
"""
plot_main_n5.py — Figure 4: Main Result (n=5 with 95% CI)

Reads:
    <campaign>/summary.csv     (per (mode, cow) totals + per-cycle CIs)
    <campaign>/per_cycle.csv   (raw per-trial cold counts, used for stack heights)

Output:
    figures/pre_final/fig4_main_result.{png,pdf}

Replaces the legacy single-trial figure (figures/legacy/fig1_spike_cold_starts.png)
with a multi-trial version: same stacked-bar visual, plus an error bar on the
total cold-start count showing the 95% CI.

Filters:
    - Plots CoW=ON only (CoW=OFF goes into the ablation figure)
    - Modes ordered: static_15, ewma_adaptive, ewma (ours), reactive, arima

Usage:
    python3 figures/plot_main_n5.py logs/multitrial_<TIMESTAMP>/

CSCI 599: Network Systems for Cloud Computing
University of Southern California
"""

import csv
import os
import sys
from collections import defaultdict


def read_per_cycle(path):
    """Returns {(mode, cow_or_warmup): {cycle: [cold counts across trials]}}."""
    out = defaultdict(lambda: defaultdict(list))
    with open(path) as f:
        for row in csv.DictReader(f):
            key = (row["mode"], row["cow_or_warmup_s"])
            out[key][row["cycle"]].append(int(row["cold"]))
    return out


def read_summary(path):
    """Returns {(mode, cow): row_dict}."""
    out = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            cow = row.get("cow", "")
            if not cow:  # sweep rows don't have a cow column populated
                continue
            out[(row["mode"], cow)] = row
    return out


MODES_ORDER = ["static_15", "ewma_adaptive", "ewma", "reactive", "arima"]
MODE_LABELS = {
    "static_15":     "Static-15\n(over-provisioned)",
    "ewma_adaptive": "Adaptive CUSUM\n(EWMSD z-score)",
    "ewma":          "Fixed CUSUM\n(ours)",
    "reactive":      "Reactive\n(scale on backlog)",
    "arima":         "ARIMA\n(smoothed Target)",
}
CYCLES = ["C1-Spike", "C2-Spike", "C3-Spike", "C4-Spike"]
CYCLE_COLORS = {
    "C1-Spike": "#4C72B0",  # blue
    "C2-Spike": "#55A868",  # green
    "C3-Spike": "#C44E52",  # red
    "C4-Spike": "#8172B2",  # purple
}


def main():
    if len(sys.argv) != 2:
        print(__doc__); sys.exit(1)
    root = sys.argv[1].rstrip("/")
    summary = read_summary(os.path.join(root, "summary.csv"))
    per_cycle = read_per_cycle(os.path.join(root, "per_cycle.csv"))

    # We need matplotlib at runtime; import here so --help works without it
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8.5, 4.8))

    x = np.arange(len(MODES_ORDER))
    bottom = np.zeros(len(MODES_ORDER))
    bar_width = 0.65

    # Stacked bars per cycle
    for c in CYCLES:
        heights = []
        for mode in MODES_ORDER:
            vals = per_cycle.get((mode, "cow"), {}).get(c, [])
            heights.append(np.mean(vals) if vals else 0)
        heights = np.array(heights)
        ax.bar(x, heights, bottom=bottom, width=bar_width,
               label=c, color=CYCLE_COLORS[c], edgecolor="white", linewidth=0.5)
        bottom += heights

    # Error bars on the totals (using summary.csv's total_ci95)
    totals_mean = []
    totals_ci   = []
    for mode in MODES_ORDER:
        row = summary.get((mode, "cow"), {})
        totals_mean.append(float(row.get("total_mean", 0)))
        totals_ci.append(float(row.get("total_ci95", 0)))

    # Cap y-axis: Static-15 has bimodal cold distribution → CI ~190 dominates
    # the plot if drawn naively. We cap at ~120 and indicate Static-15's
    # extreme CI with a truncation marker + caption-side annotation.
    Y_CAP = 120.0

    # Draw error bars, truncated at the cap; if upper extends beyond,
    # we draw an upward arrow and annotate the actual CI value.
    for i, (m, h) in enumerate(zip(totals_mean, totals_ci)):
        upper = m + h
        lower = max(0, m - h)
        if upper <= Y_CAP:
            ax.errorbar(x[i], m, yerr=[[m - lower], [h]], fmt="none",
                        color="black", capsize=4, capthick=1.2, linewidth=1.2)
        else:
            # Truncate the upper whisker at Y_CAP and add upward-pointing arrow
            ax.errorbar(x[i], m, yerr=[[m - lower], [Y_CAP - m]], fmt="none",
                        color="black", capsize=4, capthick=1.2, linewidth=1.2)
            ax.annotate("", xy=(x[i], Y_CAP - 1), xytext=(x[i], Y_CAP - 12),
                        arrowprops=dict(arrowstyle="->", color="black", lw=1.3))
            ax.text(x[i] + 0.02, Y_CAP - 4,
                    f" CI±{h:.0f}\n (extends to\n {upper:.0f})",
                    ha="left", va="top", fontsize=8, color="dimgrey", style="italic")

    # Annotate totals on the bar — single label per mode (no overlap).
    for i, (m, h) in enumerate(zip(totals_mean, totals_ci)):
        if m == 0:
            ax.text(x[i], 4, "0", ha="center", fontsize=9, fontweight="bold")
            continue
        upper = m + h
        if upper <= Y_CAP:
            ax.text(x[i], upper + 3, f"{m:.0f}±{h:.0f}",
                    ha="center", fontsize=9, fontweight="bold")
        else:
            # For truncated bars, put the mean label atop the bar
            ax.text(x[i], m + 3, f"{m:.0f}",
                    ha="center", fontsize=9, fontweight="bold")

    # Sentinel entry for the legend (since we drew error bars manually per-bar)
    ax.errorbar([], [], yerr=[], fmt="none", color="black", capsize=4,
                capthick=1.2, linewidth=1.2,
                label="Total (mean ± 95% CI, n=5)")

    ax.set_xticks(x)
    ax.set_xticklabels([MODE_LABELS[m] for m in MODES_ORDER], fontsize=9)
    ax.set_ylabel("Total cold starts per run\n(of 600 spike requests across 4 cycles)",
                  fontsize=10)
    ax.set_title("Main result — cold starts by predictor on the Bursty-Ramp workload",
                 fontsize=11)
    ax.legend(loc="upper right", fontsize=9, framealpha=0.95, ncol=2)
    ax.set_ylim(0, Y_CAP)
    ax.grid(axis="y", linestyle=":", alpha=0.4)

    plt.tight_layout()
    out_dir = "figures/pre_final"
    os.makedirs(out_dir, exist_ok=True)
    for ext in ("png", "pdf"):
        out = os.path.join(out_dir, f"fig4_main_result.{ext}")
        plt.savefig(out, dpi=150 if ext == "png" else None, bbox_inches="tight")
        print(f"Wrote {out}")
    plt.close()


if __name__ == "__main__":
    main()
