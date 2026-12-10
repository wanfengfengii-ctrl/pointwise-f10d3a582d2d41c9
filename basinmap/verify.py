"""Local verification entry point.

Runs the regression suite (unit rules, randomized brute-force comparison,
arbitrary fragmentation, error handling) and a short end-to-end check that
the packed decoder agrees with the whole-volume decode under heavy
fragmentation.  Exits non-zero on any failure.
"""

from __future__ import annotations

import sys
import unittest


def _run_tests():
    loader = unittest.TestLoader()
    suite = loader.discover("tests", pattern="test_*.py", top_level_dir=".")
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return result.wasSuccessful()


def _fragmentation_smoke():
    from basinmap import scan
    from basinmap.gen import benchmark_chunks

    # 400 rows of the benchmark pattern: enough to exercise multi-row blocks,
    # bad CRC rows and both 16-bit colour and large lengths.
    data = b"".join(benchmark_chunks(1_000_000_000, 400, chunk_size=None))
    whole = scan([data])
    bytewise = scan(data[i:i + 1] for i in range(len(data)))
    if whole != bytewise:
        print("fragmentation mismatch: byte-at-a-time differs from whole")
        return False
    # Every prefix split point pair must agree too (sampled deterministically).
    for step in (7, 13, 29, 61, 127):
        pieces = [data[i:i + step] for i in range(0, len(data), step)]
        if scan(pieces) != whole:
            print(f"fragmentation mismatch at step {step}")
            return False
    return True


def main():
    ok = _run_tests()
    if ok:
        ok = _fragmentation_smoke()
    if not ok:
        print("VERIFICATION FAILED", file=sys.stderr)
        return 1
    print("verification passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
