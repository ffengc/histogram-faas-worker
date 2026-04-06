"""
resource_monitor.py
Samples gateway + worker process resource usage every second.
Run in a separate terminal alongside load_tester.py.

Usage:
    python3 resource_monitor.py [output_csv]
    # default output: logs/resource_<timestamp>.csv

Output CSV columns:
    timestamp, rss_gateway_mb, rss_workers_mb, rss_total_mb,
    cpu_gateway_pct, worker_count

How to match with load_tester phases:
    The CSV uses wall-clock timestamps. Cross-reference with the test_*.log
    timestamps to identify which samples fall in which phase.

CSCI 599: Network Systems for Cloud Computing
University of Southern California
"""

import os
import sys
import csv
import time
import signal
import psutil
from datetime import datetime

SAMPLE_INTERVAL = 1.0   # seconds
SERVER_BIN_NAME = "server"   # matches the compiled binary name


def find_gateway_proc():
    """Find the C++ gateway process by executable name."""
    for p in psutil.process_iter(['pid', 'name', 'exe']):
        try:
            if p.info['name'] == SERVER_BIN_NAME:
                return p
            if p.info['exe'] and SERVER_BIN_NAME in p.info['exe']:
                return p
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return None


def count_workers():
    """
    Count alive workers by counting /tmp/faas_worker_*.sock files.
    Each worker creates its socket file on bind() and the C++ server
    calls unlink() when the worker is killed. This is the most reliable
    indicator of live worker count — no /proc fd scanning needed.
    """
    import glob
    return len(glob.glob("/tmp/faas_worker_*.sock"))


def sample(gateway_proc):
    """
    Take one sample. Returns dict of metrics or None if gateway is gone.
    cpu_percent() measures usage since the previous call — the 1s main-loop
    sleep between calls provides the measurement window.
    """
    try:
        rss_gw  = gateway_proc.memory_info().rss / (1024 * 1024)
        cpu_gw  = gateway_proc.cpu_percent()   # interval since last call (~1s)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None

    n_workers = count_workers()
    # Worker RSS: sum RSS of all python3 processes whose cmdline is just
    # "python3 worker_template.py <fd>" — these are the CoW-forked workers.
    # The template process itself has the same cmdline, so we exclude the
    # known template pid (gateway_proc's child with TEMPLATE_CTRL_SOCK open).
    rss_w = 0.0
    try:
        for p in psutil.process_iter(['pid', 'name', 'cmdline']):
            try:
                cmd = p.info['cmdline'] or []
                if len(cmd) >= 2 and 'worker_template.py' in cmd[1]:
                    rss_w += p.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except Exception:
        pass
    rss_w /= (1024 * 1024)

    return {
        "timestamp":       datetime.now().strftime("%H:%M:%S"),
        "rss_gateway_mb":  round(rss_gw, 2),
        "rss_workers_mb":  round(rss_w,  2),
        "rss_total_mb":    round(rss_gw + rss_w, 2),
        "cpu_gateway_pct": round(cpu_gw, 1),
        "worker_count":    n_workers,
    }


def main():
    os.makedirs("logs", exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = sys.argv[1] if len(sys.argv) > 1 else f"logs/resource_{ts}.csv"

    print(f"Resource monitor starting. Output -> {out_path}")
    print("Waiting for gateway process...")

    gateway = None
    while gateway is None:
        gateway = find_gateway_proc()
        if gateway is None:
            time.sleep(0.5)

    print(f"Gateway found: pid={gateway.pid}")
    gateway.cpu_percent()   # initialise counter; first real reading comes after 1s sleep
    print("Sampling every 1s. Ctrl+C to stop.\n")

    fieldnames = ["timestamp", "rss_gateway_mb", "rss_workers_mb",
                  "rss_total_mb", "cpu_gateway_pct", "worker_count"]

    stop = [False]
    def _sig(s, f): stop[0] = True
    signal.signal(signal.SIGINT,  _sig)
    signal.signal(signal.SIGTERM, _sig)

    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        while not stop[0]:
            row = sample(gateway)
            if row is None:
                print("Gateway process exited. Stopping.")
                break
            writer.writerow(row)
            f.flush()
            print(f"  {row['timestamp']}  "
                  f"RSS={row['rss_total_mb']:6.1f}MB "
                  f"(gw={row['rss_gateway_mb']:.1f} + workers={row['rss_workers_mb']:.1f})  "
                  f"CPU={row['cpu_gateway_pct']:.1f}%  "
                  f"workers={row['worker_count']}")
            time.sleep(SAMPLE_INTERVAL)

    print(f"\nDone. CSV saved -> {out_path}")


if __name__ == "__main__":
    main()
