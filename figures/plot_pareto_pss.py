#!/usr/bin/env python3
"""
plot_pareto_pss.py — Figure 7: Pareto trade-off (PSS-corrected memory)

Reads:
    <campaign>/summary.csv

Output:
    figures/pre_final/fig7_pareto_pss.{png,pdf}

X axis: average PSS (MB) across the run    — true physical memory usage
                                              (CoW shared pages NOT double-counted)
Y axis: total cold starts (mean ± 95% CI)
Points: 5 modes (CoW=ON only); error bar caps show CI on cold count

This figure replaces the legacy RSS-based Pareto chart
(figures/legacy/fig3_pareto.png), which double-counted CoW shared pages by
2-4× and consequently put EWMA+CUSUM "lowest-memory" claim on shaky
ground. Using PSS the comparison is fair across baselines that differ in
worker count.

Usage:
    python3 figures/plot_pareto_pss.py logs/multitrial_<TIMESTAMP>/

CSCI 599: Network Systems for Cloud Computing
University of Southern California
"""

import csv
import os
import sys


def read_summary(path):
    out = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            cow = row.get("cow", "")
            if not cow:
                continue
            out[(row["mode"], cow)] = row
    return out


MODES_ORDER  = ["static_15", "ewma_adaptive", "ewma", "reactive", "arima"]
MODE_LABELS  = {
    "static_15":     "Static-15",
    "ewma_adaptive": "Adaptive CUSUM",
    "ewma":          "Fixed CUSUM (ours)",
    "reactive":      "Reactive",
    "arima":         "ARIMA",
}
MODE_COLORS  = {
    "static_15":     "#7E57C2",
    "ewma_adaptive": "#43A047",
    "ewma":          "#1E88E5",
    "reactive":      "#FB8C00",
    "arima":         "#E53935",
}
MODE_MARKERS = {
    "static_15":     "s",   # square
    "ewma_adaptive": "D",   # diamond
    "ewma":          "*",   # star (ours, draw attention)
    "reactive":      "^",   # triangle
    "arima":         "v",
}


def main():
    if len(sys.argv) != 2:
        print(__doc__); sys.exit(1)
    root = sys.argv[1].rstrip("/")
    summary = read_summary(os.path.join(root, "summary.csv"))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8.2, 5.2))

    # Manual label offsets to avoid overlapping (ARIMA / Reactive / Static-15
    # all cluster near (~2800 MB, ~70 cold)).
    LABEL_OFFSETS = {
        "static_15":     (10,  20),
        "ewma_adaptive": (12,   6),
        "ewma":          (-12, 14),   # "ours" — bold + slight up-left
        "reactive":      ( 10, -18),  # below
        "arima":         (-10, -22),  # below-left
    }

    Y_CAP_HI = 110.0   # cap upper CI display

    points = []
    for mode in MODES_ORDER:
        row = summary.get((mode, "cow"), {})
        if not row:
            continue
        pss      = float(row.get("pss_avg_mean", 0))
        cold_m   = float(row.get("total_mean",   0))
        cold_ci  = float(row.get("total_ci95",   0))
        points.append((mode, pss, cold_m, cold_ci))

    for mode, pss, cold_m, cold_ci in points:
        # Clip the lower whisker at 0 (cold count cannot be negative);
        # clip the upper whisker at Y_CAP_HI for clarity, annotate if truncated.
        lower_err = min(cold_ci, cold_m)              # never go below 0
        upper_err = min(cold_ci, Y_CAP_HI - cold_m)
        ax.errorbar(pss, cold_m,
                    yerr=[[lower_err], [max(upper_err, 0)]],
                    fmt=MODE_MARKERS[mode],
                    markersize=15 if mode == "ewma" else 12,
                    color=MODE_COLORS[mode], ecolor=MODE_COLORS[mode],
                    capsize=4, capthick=1.3, linewidth=1.3,
                    markeredgecolor="black", markeredgewidth=0.8,
                    label=MODE_LABELS[mode])

        if cold_m + cold_ci > Y_CAP_HI:
            # Up-arrow indicating CI extends beyond cap
            ax.annotate("", xy=(pss, Y_CAP_HI - 1), xytext=(pss, Y_CAP_HI - 8),
                        arrowprops=dict(arrowstyle="->",
                                        color=MODE_COLORS[mode], lw=1.0))

        # Label
        dx, dy = LABEL_OFFSETS.get(mode, (8, 6))
        ax.annotate(MODE_LABELS[mode],
                    xy=(pss, cold_m), xytext=(dx, dy),
                    textcoords="offset points", fontsize=9.5,
                    fontweight="bold" if mode == "ewma" else "normal",
                    color=MODE_COLORS[mode])

    # Pareto-ideal shading at the bottom-left
    ax.axhspan(0, 5, color="#E8F5E9", alpha=0.4, zorder=0)
    ax.text(0.02, 0.04, "ideal region (low memory + low cold)",
            transform=ax.transAxes, fontsize=8,
            color="#2E7D32", style="italic")

    ax.set_xlabel("Avg PSS (MB) over the run\n"
                  "[fair memory accounting — CoW shared pages counted once]",
                  fontsize=10)
    ax.set_ylabel("Total cold starts per run (mean ± 95% CI, n=5)", fontsize=10)
    ax.set_title("Pareto trade-off — memory cost vs. cold-start count",
                 fontsize=11)
    ax.set_ylim(0, Y_CAP_HI)
    ax.grid(linestyle=":", alpha=0.4)

    plt.tight_layout()
    out_dir = "figures/pre_final"
    os.makedirs(out_dir, exist_ok=True)
    for ext in ("png", "pdf"):
        out = os.path.join(out_dir, f"fig7_pareto_pss.{ext}")
        plt.savefig(out, dpi=150 if ext == "png" else None, bbox_inches="tight")
        print(f"Wrote {out}")
    plt.close()


if __name__ == "__main__":
    main()
