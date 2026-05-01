"""
plot_sweep.py — Slide 10 figure

Produces the warmup-sweep line plot for the class presentation.
Two series (fixed vs adaptive CUSUM) over six inter-burst intervals.

Data sources:
  - sweep #1 (logs/sweep_20260418_205707/): used for end points W=5s, W=120s
  - sweep #3 (logs/sweep_20260418_233945/): used for interior W=10, 20, 35, 60s
    (post the adaptive C1 init-bug fix in Predictor.hpp, 2026-04-18)

Output:
  figures/pre/slide10_sweep.png
  figures/pre/slide10_sweep.pdf

CSCI 599, University of Southern California, Spring 2026.
"""

import os
import re
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

ROOT          = Path(__file__).resolve().parent.parent
OUT_DIR       = ROOT / "figures" / "pre"
SWEEP1_DIR    = ROOT / "logs" / "sweep_20260418_205707"
SWEEP3_DIR    = ROOT / "logs" / "sweep_20260418_233945"

# Which sweep supplies each point. Sweep #3 is post-fix; use it wherever
# available. Sweep #1 covers the endpoints that sweep #3 skipped.
POINT_SOURCES = {
      5: SWEEP1_DIR,
     10: SWEEP3_DIR,
     20: SWEEP3_DIR,
     35: SWEEP3_DIR,
     60: SWEEP3_DIR,
    120: SWEEP1_DIR,
}

MODES = ("ewma", "ewma_adaptive")

# ---------------------------------------------------------------------------
# Data extraction
# ---------------------------------------------------------------------------

def count_cold_starts(test_log_path: Path) -> int:
    """Total cold starts across all 4 Spike phases in a single run."""
    if not test_log_path.is_file():
        return -1
    pat = re.compile(r"C[1-4]-Spike\s+COLD")
    with test_log_path.open() as f:
        return sum(1 for line in f if pat.search(line))


def gather_sweep_points() -> dict:
    """Return {mode: [(warmup_s, cold_total), ...]} sorted by warmup."""
    series = {m: [] for m in MODES}
    for warmup_s, sweep_dir in sorted(POINT_SOURCES.items()):
        for mode in MODES:
            run_dir = sweep_dir / f"warmup_{warmup_s}s_{mode}"
            test_log = run_dir / "test.log"
            cold = count_cold_starts(test_log)
            if cold < 0:
                print(f"[warn] missing {test_log}", file=sys.stderr)
                continue
            series[mode].append((warmup_s, cold))
    return series


# ---------------------------------------------------------------------------
# Plot
# ---------------------------------------------------------------------------

def plot(series: dict, out_png: Path, out_pdf: Path):
    fig, ax = plt.subplots(figsize=(8.5, 4.8))

    styles = {
        "ewma":          dict(color="#1f77b4", marker="o", label="fixed CUSUM",   linewidth=2.2, markersize=8),
        "ewma_adaptive": dict(color="#d62728", marker="s", label="adaptive CUSUM", linewidth=2.2, markersize=8),
    }
    for mode, style in styles.items():
        pts = sorted(series[mode])
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        ax.plot(xs, ys, **style)

    ax.set_xscale("log")
    ax.set_xticks([5, 10, 20, 35, 60, 120])
    ax.set_xticklabels(["5", "10", "20", "35", "60", "120"])
    ax.set_xlabel("Inter-burst warmup interval (s, log scale)", fontsize=12)
    ax.set_ylabel("Total cold starts per run (of 600 requests)", fontsize=12)
    ax.set_title("Warmup Sweep: fixed vs adaptive CUSUM across inter-burst intervals",
                 fontsize=13, pad=12)

    # Annotations
    # (a) τ_σ cliff on adaptive side
    ax.annotate(
        r"$\tau_\sigma$ cliff — adaptive fails" "\n"
        "(running-scale σ cannot decay\n"
        "between back-to-back bursts)",
        xy=(5, 287), xytext=(4.5, 210),
        fontsize=9, color="#8a1a1a",
        ha="left", va="top",
        arrowprops=dict(arrowstyle="->", color="#8a1a1a", lw=1.2),
    )

    # (b) aliasing miss on fixed side — the W=120 fixed bump
    ax.annotate(
        "aliasing miss (fixed)\nwindow truncates ramp\n→ threshold barely missed",
        xy=(120, 32), xytext=(45, 90),
        fontsize=9, color="#173b6c",
        ha="left", va="bottom",
        arrowprops=dict(arrowstyle="->", color="#173b6c", lw=1.2),
    )

    # (c) "both work" shaded region 20–60 s
    ax.axvspan(20, 60, color="#2ca02c", alpha=0.08, zorder=0)
    ax.text(34, 260, "both work\n(20–60 s)",
            fontsize=9, color="#1e6f1e",
            ha="center", va="center")

    ax.grid(True, which="both", linestyle=":", alpha=0.5)
    ax.set_ylim(-15, 320)
    ax.legend(loc="upper right", fontsize=11, framealpha=0.92)

    fig.tight_layout()
    fig.savefig(out_png, dpi=200)
    fig.savefig(out_pdf)
    plt.close(fig)
    print(f"[ok] wrote {out_png}")
    print(f"[ok] wrote {out_pdf}")


# ---------------------------------------------------------------------------

def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    series = gather_sweep_points()
    print("\nExtracted sweep data (cold starts / 600):")
    for mode in MODES:
        for w, c in sorted(series[mode]):
            print(f"  W={w:>3}s  {mode:<14}  cold={c}")
    plot(series, OUT_DIR / "slide10_sweep.png", OUT_DIR / "slide10_sweep.pdf")


if __name__ == "__main__":
    main()
