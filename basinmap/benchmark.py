"""Benchmark harness: full-size volume, single-process timing and memory.

Usage::

    python3 -B -m basinmap.benchmark [--chunk-size N] [--rows H]

Measures wall/CPU time of ``basinmap.scan`` over the benchmark volume
described in the exercise brief (width 1_000_000_000, height 120_000, seed
216, every 211th row with a wrong CRC).  Time and Python allocation peak are
measured in separate passes, matching the brief's "two metrics can be
measured separately".  The generated input is built before each measured
region.
"""

from __future__ import annotations

import argparse
import sys
import time
import tracemalloc

from . import scan
from .gen import benchmark_chunks

WIDTH = 1_000_000_000
HEIGHT = 120_000


def _volume_chunks(chunk_size, height):
    return list(benchmark_chunks(WIDTH, height, chunk_size=chunk_size))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunk-size", type=int, default=1 << 16,
                        help="input fragment size in bytes (default 65536)")
    parser.add_argument("--rows", type=int, default=HEIGHT,
                        help="height override (default 120000)")
    parser.add_argument("--limit-seconds", type=float, default=13.0)
    parser.add_argument("--limit-mib", type=float, default=14.0)
    args = parser.parse_args(argv)

    ok = True

    # Pass 1: timing only.
    chunks = _volume_chunks(args.chunk_size, args.rows)
    cpu0 = time.process_time()
    wall0 = time.perf_counter()
    totals, bad_rows = scan(chunks)
    cpu = time.process_time() - cpu0
    wall = time.perf_counter() - wall0
    print(f"volume: {WIDTH} x {args.rows}, {len(chunks)} fragments "
          f"<= {args.chunk_size} bytes")
    print(f"scan cpu: {cpu:.2f} s, wall: {wall:.2f} s "
          f"(limit {args.limit_seconds:.0f} s)")
    ok = ok and cpu <= args.limit_seconds

    # Pass 2: memory only.
    del chunks
    chunks = _volume_chunks(args.chunk_size, args.rows)
    tracemalloc.start()
    tracemalloc.reset_peak()
    scan(chunks)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(f"python allocation peak: {peak / 2**20:.2f} MiB "
          f"(limit {args.limit_mib:.0f} MiB)")
    ok = ok and peak <= args.limit_mib * 2**20

    print(f"bad rows: {len(bad_rows)}; first: {bad_rows[:3]}; "
          f"last: {bad_rows[-1:]}")
    for colour in sorted(totals):
        print(f"  colour {colour}: {totals[colour]}")

    if not ok:
        print("BENCHMARK LIMIT EXCEEDED", file=sys.stderr)
        return 1
    print("benchmark within limits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
