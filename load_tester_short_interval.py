"""
load_tester_short_interval.py

Two-cycle load test harness. Measures warm/cold hit rates across
Warmup → Ramp → Spike → Cooldown → Drain → Ramp → Spike phases.

The Ramp phase generates a detectable pre-spike signal so that the
EWMA+CUSUM predictor can proactively scale up BEFORE the spike peak,
demonstrating its advantage over purely reactive scaling.

CSCI 599: Network Systems for Cloud Computing
University of Southern California

--- Traffic Profile (Scenario A: Bursty-Ramp, primary experiment) ---

  Cycle 1:
    Warmup   :  2 RPS x  8 s  (predictor learns low baseline: EWMA ≈ 2)
    Ramp     : 20 RPS x  4 s  (pre-spike ramp; CUSUM fires at ~sec 3 →
                                proactively scales to ~15 workers)
    Spike    : 30 RPS x  5 s  (peak traffic; EWMA+CUSUM workers pre-warmed
                                before spike; Reactive still catching up)
    Cooldown :  2 RPS x  5 s  (traffic drops; idle workers start aging)
    Drain    :  0 RPS x  8 s  (all workers idle > 6s → scavenger kills all;
                                clean slate for Cycle 2)

  Cycle 2:
    Warmup   :  2 RPS x  5 s  (SHORT interval: EWMA only partially decays (~15→6),
                                CUSUM sensitivity degraded. Demonstrates the limitation
                                when EWMA memory from C1 spills into C2.)
    Ramp     : 20 RPS x  4 s  (CUSUM does NOT fire — EWMA baseline too elevated)
    Spike    : 30 RPS x  5 s  (EWMA+CUSUM regresses here, Reactive wins C2)

Expected observations (SHORT interval):
  C1-Spike  → EWMA+CUSUM: 0 cold starts (CUSUM fires at ramp window 2)
              Reactive:    ~20 cold starts
  C2-Spike  → EWMA+CUSUM: ~32 cold starts (CUSUM blind due to elevated EWMA)
              Reactive:    ~16 cold starts (Reactive wins C2 in short-interval scenario)
  Interpretation: EWMA "memory" of C1 is a liability when spikes recur within ~30s.
                  Use load_tester.py (long interval, warmup=35s) to show full advantage.

Run modes:
  ./server            EWMA+CUSUM (our method)
  ./server reactive   Reactive baseline
  ./server static 5   Static baseline (fixed N workers)
"""

import socket
import time
import threading
import os
from datetime import datetime

HOST = '127.0.0.1'
PORT = 8080

# Minimal 1x1 PNG (Base64)
IMAGE_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
    "AAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)

HTTP_REQUEST = (
    f"POST /invoke HTTP/1.1\r\n"
    f"Host: {HOST}:{PORT}\r\n"
    f"Content-Length: {len(IMAGE_B64)}\r\n"
    f"Content-Type: text/plain\r\n"
    f"Connection: close\r\n\r\n"
    f"{IMAGE_B64}"
).encode('utf-8')

# ── Shared result storage ────────────────────────────────────────────────────
_lock      = threading.Lock()
_results   = []   # list of dicts: {phase, rtt_ms, cold, timeout, error}
_log_lines = []


def _record(phase, rtt_ms=None, cold=False, timeout=False, error=False, note=""):
    with _lock:
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        entry = {"phase": phase}
        if rtt_ms is not None:
            entry.update({"rtt_ms": rtt_ms, "cold": cold})
            tag = "COLD" if cold else "WARM"
            line = f"[{ts}] {phase:20s} {tag:4s}  {rtt_ms:8.1f} ms  {note}"
        elif timeout:
            entry["timeout"] = True
            line = f"[{ts}] {phase:20s} TIMEOUT"
        else:
            entry["error"] = True
            line = f"[{ts}] {phase:20s} ERROR   {note}"
        _results.append(entry)
        _log_lines.append(line)


def send_single_request(phase, timeout_s=8.0):
    t0 = time.time()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout_s)
            s.connect((HOST, PORT))
            s.sendall(HTTP_REQUEST)
            resp = b""
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                resp += chunk
        rtt = (time.time() - t0) * 1000
        cold = rtt > 700   # warm worker ~502ms, cold fallback ~800ms; midpoint=700
        _record(phase, rtt_ms=rtt, cold=cold)
    except socket.timeout:
        _record(phase, timeout=True)
    except ConnectionRefusedError:
        _record(phase, error=True, note="Connection refused")
    except Exception as e:
        _record(phase, error=True, note=str(e))


def run_phase(phase_label, target_rps, duration_s):
    """
    Fire requests at exactly target_rps based on wall-clock time,
    independent of response latency.

    The original per-second join design caused a feedback loop:
    cold-start responses (0.8s) inflated each "second" to ~1.8s wall-clock,
    halving the effective RPS delivered to the server and preventing CUSUM
    from accumulating to its threshold.
    """
    print(f"\n  [{phase_label}]  {target_rps} RPS x {duration_s}s", flush=True)
    total = target_rps * duration_s
    interval = 1.0 / target_rps
    threads = []

    for i in range(total):
        t = threading.Thread(target=send_single_request,
                             args=(phase_label,), daemon=True)
        t.start()
        threads.append(t)
        time.sleep(interval)   # wall-clock pacing — does NOT wait for responses

    print(f"    {total} requests sent. Waiting for responses...", flush=True)
    for t in threads:
        t.join(timeout=12.0)

    with _lock:
        done = sum(1 for r in _results if r.get("phase") == phase_label)
    print(f"    done={done}/{total}", flush=True)


def drain_phase(duration_s):
    """Zero-traffic drain: let all workers idle > idle_timeout so scavenger kills them."""
    print(f"\n  [Drain]  0 RPS x {duration_s}s  (waiting for scavenger to reap all workers)",
          flush=True)
    for i in range(duration_s):
        time.sleep(1)
        print(f"    draining... {i+1}/{duration_s}s", flush=True)


def percentile(data, p):
    if not data:
        return float('nan')
    s = sorted(data)
    idx = (len(s) - 1) * p / 100
    lo, hi = int(idx), min(int(idx) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (idx - lo)


def phase_stats(phase_label):
    with _lock:
        entries = [r for r in _results if r.get("phase") == phase_label]
    latencies = [r["rtt_ms"] for r in entries if "rtt_ms" in r]
    cold       = sum(1 for r in entries if r.get("cold"))
    warm       = len(latencies) - cold
    timeouts   = sum(1 for r in entries if r.get("timeout"))
    errors     = sum(1 for r in entries if r.get("error"))
    total      = len(entries)
    return latencies, cold, warm, timeouts, errors, total


def print_phase(label, latencies, cold, warm, timeouts, errors, total):
    print(f"\n  ── {label} ──────────────────────────────────────")
    print(f"  Requests : {total}  (warm={warm}, cold={cold}, timeout={timeouts}, err={errors})")
    if latencies:
        print(f"  P50={percentile(latencies,50):.1f}ms  "
              f"P95={percentile(latencies,95):.1f}ms  "
              f"P99={percentile(latencies,99):.1f}ms  "
              f"max={max(latencies):.1f}ms")


# ── Main ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    os.makedirs("logs", exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = f"logs/test_{ts}.log"

    print("=" * 64)
    print("  Edge FaaS Gateway — Bursty-Ramp Two-Cycle Test")
    print(f"  Target: {HOST}:{PORT}")
    print(f"  Log   : {log_path}")
    print("=" * 64)
    print("\n  Scenario A: Bursty-Ramp (primary experiment)")
    print("  Traffic:  warmup(2,8s) → ramp(20,4s) → spike(30,5s) → cooldown(2,5s)")
    print("            → drain(0,8s) → warmup(2,5s) → ramp(20,4s) → spike(30,5s)")
    print("  C2 warmup=5s (SHORT): EWMA stays ~6, CUSUM blind → demonstrates limitation")
    print()
    print("  CUSUM math (drift=5, threshold=20, EWMA_alpha=0.2):")
    print("    Ramp sec1: EWMA≈5.2  CUSUM≈7.8")
    print("    Ramp sec2: EWMA≈8.5  CUSUM≈15.3")
    print("    Ramp sec3: EWMA≈10.8 CUSUM≈20.1  ← FIRES, target≈15 workers")
    print("    Spike arrives: EWMA+CUSUM has ~15 workers; Reactive has ~11")
    print()
    print("  cold = RTT > 700ms (cold fallback ~800ms); warm = RTT ≤ 700ms (~502ms)")
    time.sleep(1)

    PHASES = ["C1-Warmup", "C1-Ramp", "C1-Spike", "C1-Cooldown",
              "C2-Warmup", "C2-Ramp", "C2-Spike"]

    try:
        # ── Cycle 1 ──────────────────────────────────────────────────────────
        print("\n" + "─" * 64)
        print("  CYCLE 1")
        print("─" * 64)

        run_phase("C1-Warmup",   target_rps=2,  duration_s=8)
        run_phase("C1-Ramp",     target_rps=20, duration_s=4)  # CUSUM fires at sec 3
        run_phase("C1-Spike",    target_rps=30, duration_s=5)
        run_phase("C1-Cooldown", target_rps=2,  duration_s=5)
        drain_phase(duration_s=8)   # zero traffic: scavenger kills all workers

        # ── Cycle 2 ──────────────────────────────────────────────────────────
        print("\n" + "─" * 64)
        print("  CYCLE 2  (pool is empty; EWMA retains partial C1 memory)")
        print("─" * 64)

        run_phase("C2-Warmup",   target_rps=2,  duration_s=5)   # short: EWMA stays ~6, CUSUM blind
        run_phase("C2-Ramp",     target_rps=20, duration_s=4)  # CUSUM fires again
        run_phase("C2-Spike",    target_rps=30, duration_s=5)

    except KeyboardInterrupt:
        print("\n[Interrupted]")

    # ── Per-phase summary ─────────────────────────────────────────────────────
    print("\n" + "=" * 64)
    print("  RESULTS")
    print("=" * 64)

    for label in PHASES:
        lat, cold, warm, to, err, total = phase_stats(label)
        print_phase(label, lat, cold, warm, to, err, total)

    # ── Spike comparison (primary metric) ─────────────────────────────────────
    lat1, c1, w1, t1, e1, n1 = phase_stats("C1-Spike")
    lat2, c2, w2, t2, e2, n2 = phase_stats("C2-Spike")

    print("\n" + "=" * 64)
    print("  SPIKE COMPARISON  (primary metric)")
    print("=" * 64)
    print(f"  {'Metric':<22}  {'C1-Spike':>14}  {'C2-Spike':>14}")
    print(f"  {'-'*22}  {'-'*14}  {'-'*14}")
    print(f"  {'Cold starts':<22}  {c1:>14}  {c2:>14}")
    print(f"  {'Warm hits':<22}  {w1:>14}  {w2:>14}")
    print(f"  {'Warm rate':<22}  {w1/n1*100 if n1 else 0:>13.1f}%  {w2/n2*100 if n2 else 0:>13.1f}%")
    print(f"  {'Timeouts':<22}  {t1:>14}  {t2:>14}")
    p50_1 = f"{percentile(lat1,50):.1f}ms" if lat1 else "N/A"
    p99_1 = f"{percentile(lat1,99):.1f}ms" if lat1 else "N/A"
    p50_2 = f"{percentile(lat2,50):.1f}ms" if lat2 else "N/A"
    p99_2 = f"{percentile(lat2,99):.1f}ms" if lat2 else "N/A"
    print(f"  {'P50 latency':<22}  {p50_1:>14}  {p50_2:>14}")
    print(f"  {'P99 latency':<22}  {p99_1:>14}  {p99_2:>14}")
    if c1 > 0:
        improvement = (c1 - c2) / c1 * 100
        print(f"\n  C1→C2 cold reduction: {c1} → {c2}  ({improvement:+.0f}%)")
    print()

    # ── Write full log file ───────────────────────────────────────────────────
    with open(log_path, "w") as f:
        f.write(f"Edge FaaS Bursty-Ramp Test — {ts}\n")
        f.write(f"Scenario: warmup(2,8s)->ramp(20,4s)->spike(30,5s)->cooldown->drain->repeat\n")
        f.write(f"Target: {HOST}:{PORT}\n\n")
        for line in _log_lines:
            f.write(line + "\n")
        f.write("\n--- Summary ---\n")
        for label in PHASES:
            lat, cold, warm, to, err, total = phase_stats(label)
            f.write(f"\n{label}: total={total} warm={warm} cold={cold} "
                    f"timeout={to} err={err} [threshold=700ms]\n")
            if lat:
                f.write(f"  P50={percentile(lat,50):.1f}ms P95={percentile(lat,95):.1f}ms "
                        f"P99={percentile(lat,99):.1f}ms max={max(lat):.1f}ms\n")

    print(f"  Full log saved -> {log_path}")
