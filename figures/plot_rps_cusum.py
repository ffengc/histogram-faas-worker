"""
plot_rps_cusum.py - Slide 6 figure

Two-panel trajectory showing how the fixed-CUSUM predictor converts a bursty
RPS trace into spike alarms:
    Top panel    : RPS + EWMA baseline (log line: [Predictor] RPS=.. EWMA=..)
    Bottom panel : CUSUM accumulator (reconstructed) with alarm threshold
                   and actual SPIKE DETECTED events marked.

Data source:
    logs/sweep_20260418_233945/warmup_35s_ewma/server.log   (fixed CUSUM, W=35s,
    one of the "both work" configurations from sweep #3).

The fixed-mode server.log only prints the CUSUM value at alarm time, so we
replay the formula over the per-tick RPS/EWMA sequence:
        cusum_{t+1} = max(0, cusum_t + rps - ewma - drift)     (drift = 5.0)
        alarm if cusum > threshold (= 8.0)  -> reset to 0
We verify our reconstruction against the logged SPIKE CUSUM values.

Output:
    figures/pre/slide06_rps_cusum.png
    figures/pre/slide06_rps_cusum.pdf
"""

import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

ROOT     = Path(__file__).resolve().parent.parent
OUT_DIR  = ROOT / "figures" / "pre"
LOG_FILE = ROOT / "logs" / "sweep_20260418_233945" / "warmup_35s_ewma" / "server.log"

DRIFT     = 5.0
THRESHOLD = 8.0

# ---------------------------------------------------------------------------
# Log parsing
# ---------------------------------------------------------------------------

DBG_RE = re.compile(
    r"\[DEBUG\]\s+\[(?P<ts>\d+)\]\s+\[Predictor\]\s+"
    r"RPS=(?P<rps>-?\d+)\s+EWMA=(?P<ewma>[\d.]+)"
)
SPK_RE = re.compile(
    r"\[WARNING\]\s+\[(?P<ts>\d+)\]\s+\[Predictor\]\s+SPIKE DETECTED\s+"
    r"CUSUM=(?P<cusum>[\d.]+)"
)


def parse_log(path: Path):
    ticks = []   # list of (ts, rps, ewma)
    spikes = []  # list of (ts, cusum_at_alarm)
    with path.open() as f:
        for line in f:
            m = DBG_RE.search(line)
            if m:
                ticks.append((int(m["ts"]), int(m["rps"]), float(m["ewma"])))
                continue
            m = SPK_RE.search(line)
            if m:
                spikes.append((int(m["ts"]), float(m["cusum"])))
    return ticks, spikes


def reconstruct_cusum(ticks, spikes):
    """Replay CUSUM formula over the tick stream. Reset on any tick that shares
    a timestamp with a logged SPIKE event (that is where the real predictor
    reset). Returns list of (ts, cusum_value)."""
    spike_ts = {s[0] for s in spikes}
    out = []
    cusum = 0.0
    for ts, rps, ewma in ticks:
        cusum = max(0.0, cusum + rps - ewma - DRIFT)
        out.append((ts, cusum))
        # If this tick's timestamp matches a logged SPIKE -> alarm fired AFTER
        # update -> reset. (In C++ code the check happens right after the
        # max().) We append the pre-reset value so the spike is visible.
        if ts in spike_ts and cusum > THRESHOLD:
            cusum = 0.0
    return out

# ---------------------------------------------------------------------------
# Plot
# ---------------------------------------------------------------------------

def plot(ticks, spikes, cusum_traj, out_png: Path, out_pdf: Path):
    t0    = ticks[0][0]
    t_rel = [t - t0 for t, _, _ in ticks]
    rps   = [r for _, r, _ in ticks]
    ewma  = [e for _, _, e in ticks]
    cusum = [c for _, c in cusum_traj]

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(10.0, 5.6), sharex=True,
        gridspec_kw=dict(height_ratios=[1.3, 1.0], hspace=0.12),
    )

    # --- Top: RPS + EWMA ---
    ax1.plot(t_rel, rps,  color="#1f77b4", linewidth=1.8, label="measured RPS")
    ax1.plot(t_rel, ewma, color="#ff7f0e", linewidth=1.8, linestyle="--",
             label="EWMA baseline (α=0.2)")
    # Spike event markers (top panel)
    for ts, _ in spikes:
        ax1.axvline(ts - t0, color="#d62728", linestyle=":", linewidth=1.0,
                    alpha=0.55)
    ax1.set_ylabel("RPS", fontsize=12)
    ax1.set_title(
        "Fixed CUSUM on the Bursty-Ramp workload (W=35 s run)",
        fontsize=13, pad=8,
    )
    ax1.grid(True, linestyle=":", alpha=0.5)
    ax1.legend(loc="upper right", fontsize=10, framealpha=0.92)
    ax1.set_ylim(-2, max(rps) + 5)

    # --- Bottom: CUSUM with threshold ---
    ax2.plot(t_rel, cusum, color="#2ca02c", linewidth=1.8,
             label="CUSUM accumulator")
    ax2.axhline(THRESHOLD, color="#d62728", linestyle="--", linewidth=1.4,
                label=f"alarm threshold h={THRESHOLD:g}")
    ax2.fill_between(t_rel, 0, cusum,
                     where=[c > 0 for c in cusum],
                     color="#2ca02c", alpha=0.12)

    # Mark actual SPIKE DETECTED events
    for ts, logged_cusum in spikes:
        x = ts - t0
        ax2.plot(x, logged_cusum, marker="*", markersize=13,
                 color="#d62728", markeredgecolor="black",
                 markeredgewidth=0.6, zorder=5)
    # One legend handle for SPIKE
    ax2.plot([], [], marker="*", linestyle="none",
             markersize=11, color="#d62728",
             markeredgecolor="black", label=f"SPIKE DETECTED ({len(spikes)} total)")

    ax2.set_xlabel("Time since run start (s)", fontsize=12)
    ax2.set_ylabel("CUSUM", fontsize=12)
    ax2.grid(True, linestyle=":", alpha=0.5)
    ax2.legend(loc="upper right", fontsize=10, framealpha=0.92)
    ax2.set_ylim(-1, max(max(cusum), THRESHOLD) * 1.25)

    fig.savefig(out_png, dpi=200, bbox_inches="tight")
    fig.savefig(out_pdf, bbox_inches="tight")
    plt.close(fig)
    print(f"[ok] wrote {out_png}")
    print(f"[ok] wrote {out_pdf}")


# ---------------------------------------------------------------------------

def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ticks, spikes = parse_log(LOG_FILE)
    print(f"[info] parsed {len(ticks)} ticks, {len(spikes)} SPIKE events")
    cusum_traj = reconstruct_cusum(ticks, spikes)

    # Sanity check: reconstructed vs logged CUSUM at each SPIKE timestamp.
    by_ts = dict(cusum_traj)
    print("[check] reconstructed CUSUM vs logged CUSUM at each SPIKE:")
    for ts, logged in spikes:
        recon = by_ts.get(ts, float("nan"))
        tag = "OK" if abs(recon - logged) < 0.5 else "DIFF"
        print(f"   t={ts}  logged={logged:.2f}  recon={recon:.2f}  {tag}")

    plot(ticks, spikes, cusum_traj,
         OUT_DIR / "slide06_rps_cusum.png",
         OUT_DIR / "slide06_rps_cusum.pdf")


if __name__ == "__main__":
    main()
