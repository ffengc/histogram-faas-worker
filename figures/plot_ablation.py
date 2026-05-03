#!/usr/bin/env python3
"""
plot_ablation.py — Figure 5: CoW × Predictor Ablation

Reads:
    <campaign>/summary.csv

Output:
    figures/pre_final/fig5_ablation.{png,pdf}

Layout:
    Grouped bar chart, one group per mode, two bars per group:
      - solid colour:  CoW=ON
      - hatched:       CoW=OFF
    Error bars show 95% CI (n=5).
    Δ (cold reduction from CoW) annotated above each pair.

This figure decomposes the contribution of CoW vs. the predictor:
    "How much of our cold-start improvement is CoW alone? How much is the
     predictor? Are they synergistic?"

Usage:
    python3 figures/plot_ablation.py logs/multitrial_<TIMESTAMP>/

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
    "ewma_adaptive": "Adaptive\nCUSUM",
    "ewma":          "Fixed CUSUM\n(ours)",
    "reactive":      "Reactive",
    "arima":         "ARIMA",
}


def main():
    if len(sys.argv) != 2:
        print(__doc__); sys.exit(1)
    root = sys.argv[1].rstrip("/")
    summary = read_summary(os.path.join(root, "summary.csv"))

    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cow_means, cow_cis     = [], []
    nocow_means, nocow_cis = [], []
    for mode in MODES_ORDER:
        cr = summary.get((mode, "cow"), {})
        nr = summary.get((mode, "nocow"), {})
        cow_means.append(float(cr.get("total_mean", 0)))
        cow_cis.append(float(cr.get("total_ci95", 0)))
        nocow_means.append(float(nr.get("total_mean", 0)))
        nocow_cis.append(float(nr.get("total_ci95", 0)))

    n = len(MODES_ORDER)
    x = np.arange(n)
    width = 0.38

    fig, ax = plt.subplots(figsize=(9.0, 5.0))

    # Cap y-axis to keep the comparison readable. Static-15's bimodal
    # cold-start distribution gives CIs > 200 that would dominate the
    # figure; we truncate above Y_CAP and annotate the extreme.
    Y_CAP = 200.0

    bars_cow   = ax.bar(x - width/2, cow_means, width,
                        label="CoW = ON", color="#2E7D32",
                        edgecolor="black", linewidth=0.6)
    bars_nocow = ax.bar(x + width/2, nocow_means, width,
                        label="CoW = OFF (--no-cow)", color="#E57373",
                        hatch="//", edgecolor="black", linewidth=0.6)

    # Manually draw error bars, capped at Y_CAP if needed.
    def _capped_errorbar(xi, m, h):
        upper = m + h
        lower = max(0, m - h)
        truncated = upper > Y_CAP
        upper_draw = min(upper, Y_CAP)
        ax.errorbar(xi, m, yerr=[[m - lower], [upper_draw - m]],
                    fmt="none", color="black", capsize=4,
                    capthick=1.0, linewidth=0.9)
        if truncated:
            ax.annotate("", xy=(xi, Y_CAP - 1), xytext=(xi, Y_CAP - 10),
                        arrowprops=dict(arrowstyle="->", color="black", lw=1.0))
            ax.text(xi + 0.04, Y_CAP - 6, f"±{h:.0f}",
                    ha="left", va="top", fontsize=7.5, color="dimgrey",
                    style="italic")

    for i in range(n):
        _capped_errorbar(x[i] - width/2, cow_means[i], cow_cis[i])
        _capped_errorbar(x[i] + width/2, nocow_means[i], nocow_cis[i])

    # Annotate Δ above each pair: nocow - cow (positive = CoW saves cold)
    for i, mode in enumerate(MODES_ORDER):
        delta = nocow_means[i] - cow_means[i]
        # For Δ placement: above the higher of the two means (not their CI tops),
        # so labels stay inside Y_CAP.
        anchor = max(cow_means[i], nocow_means[i])
        anchor = min(anchor + 12, Y_CAP - 8)
        sign  = "+" if delta > 0 else ""
        col   = "#1B5E20" if delta > 0 else "#B71C1C"
        ax.text(x[i], anchor, f"Δ = {sign}{delta:.0f}",
                ha="center", fontsize=9, fontweight="bold", color=col)

    # Annotate each bar with its mean (just above the bar top)
    for bars, means in ((bars_cow, cow_means), (bars_nocow, nocow_means)):
        for b, m in zip(bars, means):
            ax.text(b.get_x() + b.get_width()/2, m + 1.5,
                    f"{m:.0f}", ha="center", va="bottom", fontsize=8.5)

    ax.set_xticks(x)
    ax.set_xticklabels([MODE_LABELS[m] for m in MODES_ORDER], fontsize=9.5)
    ax.set_ylabel("Total cold starts per run (n=5, 95% CI)", fontsize=10)
    ax.set_title("Ablation — CoW × Predictor: cold-start reduction attributable to CoW",
                 fontsize=11)
    ax.legend(loc="upper left", fontsize=9.5, framealpha=0.95)
    ax.set_ylim(0, Y_CAP)
    ax.grid(axis="y", linestyle=":", alpha=0.4)

    plt.tight_layout()
    out_dir = "figures/pre_final"
    os.makedirs(out_dir, exist_ok=True)
    for ext in ("png", "pdf"):
        out = os.path.join(out_dir, f"fig5_ablation.{ext}")
        plt.savefig(out, dpi=150 if ext == "png" else None, bbox_inches="tight")
        print(f"Wrote {out}")
    plt.close()


if __name__ == "__main__":
    main()
