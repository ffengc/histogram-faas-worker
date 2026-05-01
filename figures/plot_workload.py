"""
plot_workload.py — Slide 7 figure

Conceptual RPS-vs-time diagram of the Bursty-Ramp 4-cycle workload used in
all main experiments. Not derived from a log — this is the design parameter
visualisation.

Phases per cycle (from load_tester.py):
    Warmup    2 RPS   (C1 = 8 s, C2..C4 = 35 s)
    Ramp     20 RPS   4 s
    Spike    30 RPS   5 s
    Cooldown  2 RPS   5 s
    Drain     0 RPS   8 s

Output:
  figures/pre/slide07_workload.png
  figures/pre/slide07_workload.pdf
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT    = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "figures" / "pre"

# (phase_label, rps, duration_s)  — cycle 1 uses short warmup
C1_PHASES = [("Warmup",  2,  8), ("Ramp", 20, 4), ("Spike", 30, 5),
             ("Cooldown", 2, 5), ("Drain", 0, 8)]
C234_PHASES = [("Warmup", 2, 35), ("Ramp", 20, 4), ("Spike", 30, 5),
               ("Cooldown", 2, 5), ("Drain", 0, 8)]

PHASE_COLOR = {
    "Warmup":   "#cfcfcf",
    "Ramp":     "#ffb347",
    "Spike":    "#e04747",
    "Cooldown": "#9bc3e0",
    "Drain":    "#e7e7e7",
}


def build_trace():
    """Return (times, rps_values, cycle_boundaries, phase_rects)."""
    times, rps = [0.0], [0]
    rects = []          # (x0, width, rps_height, phase_label, cycle_idx)
    cycle_boundaries = [0.0]
    t = 0.0
    for cycle_idx, phases in enumerate([C1_PHASES] + [C234_PHASES] * 3, start=1):
        for label, cur_rps, dur in phases:
            rects.append((t, dur, cur_rps, label, cycle_idx))
            if label == "Ramp":
                # draw linear ramp 2 → 20
                times.extend([t, t + dur])
                rps.extend([2, cur_rps])
            else:
                times.extend([t, t + dur])
                rps.extend([cur_rps, cur_rps])
            t += dur
        cycle_boundaries.append(t)
    return times, rps, cycle_boundaries, rects


def plot(out_png: Path, out_pdf: Path):
    times, rps, boundaries, rects = build_trace()

    fig, ax = plt.subplots(figsize=(10.2, 4.0))

    # Phase shading
    seen_labels = set()
    for x0, w, h, label, _ in rects:
        color = PHASE_COLOR[label]
        ax.axvspan(x0, x0 + w, color=color, alpha=0.55 if label in ("Ramp", "Spike") else 0.35,
                   zorder=0,
                   label=label if label not in seen_labels else None)
        seen_labels.add(label)

    # RPS line (on top)
    ax.plot(times, rps, color="#111", linewidth=2.1, zorder=3)

    # Cycle dividers
    for i, b in enumerate(boundaries[1:-1], start=1):
        ax.axvline(b, color="#555", linestyle="--", linewidth=0.9, alpha=0.6, zorder=2)
    # Cycle labels at top
    for i in range(4):
        mid = 0.5 * (boundaries[i] + boundaries[i + 1])
        ax.text(mid, 33.5, f"C{i+1}", fontsize=11, fontweight="bold",
                ha="center", va="bottom")

    ax.set_xlabel("Time (s)", fontsize=12)
    ax.set_ylabel("Target RPS", fontsize=12)
    ax.set_title("Bursty-Ramp workload — 4 cycles "
                 "(C1 warmup = 8 s, C2–C4 warmup = 35 s)",
                 fontsize=13, pad=10)
    ax.set_ylim(-2, 38)
    ax.set_xlim(0, boundaries[-1])
    ax.grid(True, axis="y", linestyle=":", alpha=0.45)

    # Annotate the first Spike
    ax.annotate("peak traffic\n(30 RPS × 5 s)",
                xy=(8 + 4 + 2.5, 30),
                xytext=(8 + 4 + 2.5, 36),
                fontsize=9, ha="center",
                arrowprops=dict(arrowstyle="->", color="#7a1d1d", lw=1.1),
                color="#7a1d1d")
    # Annotate the Ramp in C1
    ax.annotate("Ramp: CUSUM's\ndetection window",
                xy=(8 + 2, 14),
                xytext=(2, 25),
                fontsize=9, ha="left",
                arrowprops=dict(arrowstyle="->", color="#9b5700", lw=1.1),
                color="#9b5700")

    # Legend (phase colors)
    ax.legend(loc="upper right", fontsize=9, framealpha=0.92, ncol=5,
              bbox_to_anchor=(1.0, -0.15))

    fig.tight_layout()
    fig.savefig(out_png, dpi=200, bbox_inches="tight")
    fig.savefig(out_pdf, bbox_inches="tight")
    plt.close(fig)
    print(f"[ok] wrote {out_png}")
    print(f"[ok] wrote {out_pdf}")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    plot(OUT_DIR / "slide07_workload.png", OUT_DIR / "slide07_workload.pdf")


if __name__ == "__main__":
    main()
