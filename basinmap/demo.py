"""Terminal demo for basinmap.

Shows a real scan of a small marked volume, the controlled rejection of an
invalid volume, recovery from a bad row, and the fact that arbitrary chunk
boundaries do not change the business result.
"""

from __future__ import annotations

import struct
import sys
import zlib


def _row(segments, bad_crc=False):
    payload = bytearray(struct.pack("<H", len(segments)))
    for colour, length in segments:
        payload += struct.pack("<BI", colour, length)
    crc = zlib.crc32(bytes(payload)) & 0xFFFFFFFF
    if bad_crc:
        crc ^= 0xFFFFFFFF
    return bytes(payload) + struct.pack("<I", crc)


def _volume(width, rows, bad=()):
    out = bytearray(struct.pack("<4sII", b"BA01", width, len(rows)))
    for r, segments in enumerate(rows):
        out += _row(segments, bad_crc=(r in bad))
    return bytes(out)


#   row 0: 1 1 0 2
#   row 1: 0 1 0 2
#   row 2: 3 3 3 0
ROWS = [
    [(1, 2), (0, 1), (2, 1)],
    [(0, 1), (1, 1), (0, 1), (2, 1)],
    [(3, 3), (0, 1)],
]


def main():
    from basinmap import scan

    print("== 1. normal scan ==")
    data = _volume(4, ROWS)
    totals, bad_rows = scan([data])
    for colour in sorted(totals):
        count, max_area, perimeter = totals[colour]
        print(f"  colour {colour}: blocks={count} max_area={max_area} "
              f"shore_edges={perimeter}")
    print(f"  bad rows: {bad_rows}")

    print("== 2. valid rows split into same-colour pieces ==")
    split_rows = [
        [(1, 1), (1, 1), (0, 1), (2, 1)],
        [(0, 1), (1, 1), (0, 1), (2, 1)],
        [(3, 1), (3, 2), (0, 1)],
    ]
    split_totals, split_bad = scan([_volume(4, split_rows)])
    print(f"  identical to merged rows: {split_totals == totals} "
          f"(bad rows {split_bad})")

    print("== 3. arbitrary chunks ==")
    byte_chunks = (data[i:i + 1] for i in range(len(data)))
    byte_totals, byte_bad = scan(byte_chunks)
    print(f"  byte-at-a-time identical: {byte_totals == totals and byte_bad == bad_rows}")

    print("== 4. row with a wrong CRC is dry and reported ==")
    damaged = _volume(4, ROWS, bad={1})
    d_totals, d_bad = scan([damaged])
    print(f"  bad rows: {d_bad}")
    print(f"  totals: {d_totals}")

    print("== 5. controlled rejection of an invalid volume header ==")
    try:
        scan([b"BA01" + struct.pack("<II", 4, 0)])
    except ValueError as exc:
        print(f"  ValueError: {exc}")

    print("== 6. next volume in the same process still works ==")
    again, again_bad = scan([_volume(4, [[(2, 4)]])])
    print(f"  totals: {again}, bad rows: {again_bad}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
