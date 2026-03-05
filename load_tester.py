"""
load_tester.py

Two-cycle load test harness. Measures warm/cold hit rates across
Warmup → Spike → Cooldown → Drain → Spike phases to demonstrate
EWMA memory-driven pre-warming and scavenger-based scale-down.

CSCI 599: Network Systems for Cloud Computing
University of Southern California

--- Traffic Profile ---
load_tester.py — Edge FaaS Gateway Two-Cycle Benchmark

Traffic profile (two complete cycles to demonstrate EWMA memory + scale-down):

  Cycle 1:
    Warmup  :  2 RPS x 10 s  (let predictor learn a low baseline)
    Spike   : 30 RPS x  5 s  (12x sudden surge; cold starts expected)
    Cooldown:  2 RPS x  6 s  (low traffic; workers serving requests)
    Drain   :  0 RPS x  8 s  (zero traffic → all workers idle 8s > 6s timeout → scavenger kills all)

  Cycle 2:
    Warmup  :  2 RPS x  5 s  (EWMA still elevated → predictor allocates MORE workers than Cycle 1)
    Spike   : 30 RPS x  5 s  (same surge; fewer cold starts because pool was pre-warmed)

Expected observation:
  Cycle 1 Spike  → significant cold starts (workers were minimal, EWMA was at baseline)
  Cycle 2 Spike  → fewer cold starts (EWMA memory → higher N during warmup → more pre-warmed workers)

Results written to:
  logs/test_<timestamp>.log   (full per-request log)
  Printed to stdout as a comparison table.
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
    print(f"\n  [{phase_label}]  {target_rps} RPS x {duration_s}s", flush=True)
    interval = 1.0 / target_rps
    for sec in range(duration_s):
        sec_threads = []
        for _ in range(target_rps):
            t = threading.Thread(target=send_single_request,
                                 args=(phase_label,), daemon=True)
            t.start()
            sec_threads.append(t)
            time.sleep(interval)
        for t in sec_threads:
            t.join(timeout=10.0)
        with _lock:
            done = sum(1 for r in _results if r.get("phase") == phase_label)
        print(f"    sec {sec+1}/{duration_s}  sent={target_rps*(sec+1)}  done={done}",
              flush=True)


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
    print("  Edge FaaS Gateway — Two-Cycle Scale-Down Comparison Test")
    print(f"  Target: {HOST}:{PORT}")
    print(f"  Log   : {log_path}")
    print("=" * 64)
    print("\n  Design:")
    print("   Cycle 1: warmup(2 RPS,10s) -> spike(30 RPS,5s) -> cooldown(2 RPS,6s)")
    print("            -> drain(0 RPS,8s)  [scavenger kills ALL workers]")
    print("   Cycle 2: warmup(2 RPS, 5s) -> spike(30 RPS,5s)")
    print("\n  cold = RTT > 700ms (fallback path ~800ms); warm = RTT <= 700ms (worker ~502ms)")
    print("\n  Expected: Cycle 2 spike has fewer cold starts than Cycle 1 spike")
    print("            because EWMA retains memory of Cycle 1 spike => higher N at warmup.")
    time.sleep(1)

    try:
        # ── Cycle 1 ──────────────────────────────────────────────────────────
        print("\n" + "─" * 64)
        print("  CYCLE 1")
        print("─" * 64)

        run_phase("C1-Warmup",   target_rps=2,  duration_s=10)
        run_phase("C1-Spike",    target_rps=30, duration_s=5)
        run_phase("C1-Cooldown", target_rps=2,  duration_s=6)
        drain_phase(duration_s=8)   # zero traffic: scavenger kills all workers in 6+s

        # ── Cycle 2 ──────────────────────────────────────────────────────────
        print("\n" + "─" * 64)
        print("  CYCLE 2  (pool is empty; EWMA retains spike memory)")
        print("─" * 64)

        run_phase("C2-Warmup",   target_rps=2,  duration_s=5)
        run_phase("C2-Spike",    target_rps=30, duration_s=5)

    except KeyboardInterrupt:
        print("\n[Interrupted]")

    # ── Per-phase summary ─────────────────────────────────────────────────────
    print("\n" + "=" * 64)
    print("  RESULTS")
    print("=" * 64)

    for label in ["C1-Warmup", "C1-Spike", "C1-Cooldown", "C2-Warmup", "C2-Spike"]:
        lat, cold, warm, to, err, total = phase_stats(label)
        print_phase(label, lat, cold, warm, to, err, total)

    # ── Spike comparison ─────────────────────────────────────────────────────
    lat1, c1, w1, t1, e1, n1 = phase_stats("C1-Spike")
    lat2, c2, w2, t2, e2, n2 = phase_stats("C2-Spike")

    print("\n" + "=" * 64)
    print("  SPIKE COMPARISON  (the key metric)")
    print("=" * 64)
    print(f"  {'Metric':<20}  {'Cycle-1 Spike':>16}  {'Cycle-2 Spike':>16}")
    print(f"  {'-'*20}  {'-'*16}  {'-'*16}")
    print(f"  {'Cold starts':<20}  {c1:>16}  {c2:>16}")
    print(f"  {'Warm hits':<20}  {w1:>16}  {w2:>16}")
    print(f"  {'Timeouts':<20}  {t1:>16}  {t2:>16}")
    if lat1:
        p99_1 = f"{percentile(lat1,99):.1f}ms"
        p50_1 = f"{percentile(lat1,50):.1f}ms"
    else:
        p99_1 = p50_1 = "N/A"
    if lat2:
        p99_2 = f"{percentile(lat2,99):.1f}ms"
        p50_2 = f"{percentile(lat2,50):.1f}ms"
    else:
        p99_2 = p50_2 = "N/A"
    print(f"  {'P50 latency':<20}  {p50_1:>16}  {p50_2:>16}")
    print(f"  {'P99 latency':<20}  {p99_1:>16}  {p99_2:>16}")
    if c1 > 0:
        improvement = (c1 - c2) / c1 * 100
        print(f"\n  Cold-start reduction: {c1} -> {c2}  ({improvement:+.0f}%)")
    print()

    # ── Write full log file ───────────────────────────────────────────────────
    with open(log_path, "w") as f:
        f.write(f"Edge FaaS Two-Cycle Test — {ts}\n")
        f.write(f"Target: {HOST}:{PORT}\n\n")
        for line in _log_lines:
            f.write(line + "\n")
        f.write("\n--- Summary ---\n")
        for label in ["C1-Warmup", "C1-Spike", "C1-Cooldown", "C2-Warmup", "C2-Spike"]:
            lat, cold, warm, to, err, total = phase_stats(label)
            f.write(f"\n{label}: total={total} warm={warm} cold={cold} "
                    f"timeout={to} err={err} [threshold=700ms]\n")
            if lat:
                f.write(f"  P50={percentile(lat,50):.1f}ms P95={percentile(lat,95):.1f}ms "
                        f"P99={percentile(lat,99):.1f}ms max={max(lat):.1f}ms\n")

    print(f"  Full log saved -> {log_path}")
