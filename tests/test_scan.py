"""Business rules: blocks, areas and shorelines on marked volumes."""

import random
import unittest

from basinmap import scan
from tests._build import header, row, volume

# A tiny hand-checked map:
#   row0  1 1 0 2
#   row1  0 1 0 2
#   row2  3 3 3 0
# Blocks: colour1 L-shape area3 (perimeter 8), colour2 area2 (perimeter 6),
# colour3 area3 (perimeter 8).
TINY_ROWS = [
    [(1, 2), (0, 1), (2, 1)],
    [(0, 1), (1, 1), (0, 1), (2, 1)],
    [(3, 3), (0, 1)],
]


def brute_force(rows, width, height, bad):
    """Reference: expand to a grid and flood-fill with a Python set."""
    grid = []
    for r in range(height):
        if r in bad or r >= len(rows):
            grid.append([0] * width)
            continue
        line = []
        for colour, length in rows[r]:
            line.extend([colour] * length)
        grid.append(line)
    seen = [[False] * width for _ in range(height)]
    totals = {}
    for y in range(height):
        for x in range(width):
            colour = grid[y][x]
            if not colour or seen[y][x]:
                continue
            seen[y][x] = True
            stack = [(y, x)]
            area = 0
            per = 0
            while stack:
                yy, xx = stack.pop()
                area += 1
                for ny, nx in ((yy - 1, xx), (yy + 1, xx), (yy, xx - 1), (yy, xx + 1)):
                    if 0 <= ny < height and 0 <= nx < width:
                        if grid[ny][nx] == colour:
                            if not seen[ny][nx]:
                                seen[ny][nx] = True
                                stack.append((ny, nx))
                        else:
                            per += 1
                    else:
                        per += 1
            entry = totals.setdefault(colour, [0, 0, 0])
            entry[0] += 1
            entry[1] = max(entry[1], area)
            entry[2] += per
    return {c: tuple(v) for c, v in totals.items()}


class TinyMapTests(unittest.TestCase):
    def test_known_values(self):
        totals, bad = scan([volume(4, 3, TINY_ROWS)])
        self.assertEqual(bad, [])
        self.assertEqual(totals, {1: (1, 3, 8), 2: (1, 2, 6), 3: (1, 3, 8)})

    def test_abstract_segment_colours_omit_dry(self):
        totals, _ = scan([volume(4, 3, [[(0, 4)]] * 3)])
        self.assertEqual(totals, {})

    def test_diagonal_touch_is_not_connected(self):
        rows = [[(1, 1), (0, 1)], [(0, 1), (1, 1)]]
        totals, bad = scan([volume(2, 2, rows)])
        self.assertEqual(bad, [])
        self.assertEqual(totals, {1: (2, 1, 8)})

    def test_colours_touching_charge_perimeter_to_both(self):
        # One row 1M wide: colour 1 then colour 2.  Outer border 2, plus one
        # vertical seam counted once for each colour.
        totals, _ = scan([volume(10, 1, [[(1, 4), (2, 6)]])])
        self.assertEqual(totals, {1: (1, 4, 10), 2: (1, 6, 14)})

    def test_split_runs_of_one_colour_are_equivalent_to_one_run(self):
        split = [[(1, 2), (1, 3), (0, 5)], [(1, 5), (0, 5)]]
        merged = [[(1, 5), (0, 5)], [(1, 5), (0, 5)]]
        a, _ = scan([volume(10, 2, split)])
        b, _ = scan([volume(10, 2, merged)])
        self.assertEqual(a, b)

    def test_random_against_brute_force(self):
        rng = random.Random(1234)
        for _ in range(200):
            width = rng.randint(1, 24)
            height = rng.randint(1, 14)
            rows = []
            for _r in range(height):
                segs = []
                left = width
                while left:
                    length = rng.randint(1, left)
                    segs.append((rng.randint(0, 4), length))
                    left -= length
                rows.append(segs)
            bad = {r for r in range(height) if rng.random() < 0.12}
            data = volume(width, height, rows, bad)
            totals, bad_rows = scan([data])
            self.assertEqual(totals, brute_force(rows, width, height, bad))
            self.assertEqual([b[0] for b in bad_rows], sorted(bad))

    def test_wide_short_map_large_area(self):
        totals, bad = scan([volume(1_000_000_000, 2,
                                   [[(1, 1_000_000_000)],
                                    [(1, 1_000_000_000)]])])
        self.assertEqual(bad, [])
        self.assertEqual(totals[1][1], 2_000_000_000)


class ChunkingTests(unittest.TestCase):
    def _data(self):
        rng = random.Random(99)
        rows = []
        for _r in range(40):
            segs = []
            left = 77
            while left:
                length = rng.randint(1, left)
                segs.append((rng.randint(0, 3), length))
                left -= length
            rows.append(segs)
        return volume(77, 40, rows), rows

    def test_whole_and_byte_at_a_time_match(self):
        data, _ = self._data()
        whole, whole_bad = scan([data])
        single, single_bad = scan(data[i:i + 1] for i in range(len(data)))
        self.assertEqual(whole, single)
        self.assertEqual(whole_bad, single_bad)

    def test_arbitrary_slices_match(self):
        data, _ = self._data()
        whole, whole_bad = scan([data])
        rng = random.Random(5)
        for _ in range(20):
            cuts = sorted(rng.sample(range(1, len(data)), 6))
            pieces = []
            prev = 0
            for cut in cuts:
                pieces.append(data[prev:cut])
                prev = cut
            pieces.append(data[prev:])
            totals, bad = scan(pieces)
            self.assertEqual(totals, whole)
            self.assertEqual(bad, whole_bad)


class ErrorTests(unittest.TestCase):
    def test_bad_crc_row_is_dry_and_offset_reported(self):
        data = volume(3, 2, [[(1, 3)], [(2, 3)]], bad={0})
        totals, bad = scan([data])
        self.assertEqual(bad, [(0, 12)])
        # Row 1 is now isolated from a dry row above: colour 2, 3 cells.
        self.assertEqual(totals, {2: (1, 3, 8)})

    def test_zero_length_segment_is_bad(self):
        # CRC is correct; the zero length itself makes the row bad.
        import struct
        import zlib

        payload = struct.pack("<HBI", 1, 1, 0)
        data = header(3, 1) + payload + struct.pack("<I", zlib.crc32(payload))
        totals, bad = scan([data])
        self.assertEqual(bad, [(0, 12)])
        self.assertEqual(totals, {})

    def test_width_mismatch_is_bad(self):
        import struct
        import zlib

        payload = struct.pack("<HBI", 1, 1, 2)
        data = header(3, 1) + payload + zlib.crc32(payload).to_bytes(4, "little")
        totals, bad = scan([data])
        self.assertEqual(bad, [(0, 12)])
        self.assertEqual(totals, {})

    def test_zero_segments_is_bad(self):
        import zlib

        payload = b"\0\0"
        data = header(3, 1) + payload + zlib.crc32(payload).to_bytes(4, "little")
        totals, bad = scan([data])
        self.assertEqual(bad, [(0, 12)])

    def test_too_many_segments_is_bad(self):
        import struct
        import zlib

        payload = struct.pack("<H", 1025)
        data = header(3, 1) + payload + struct.pack("<I", zlib.crc32(payload))
        totals, bad = scan([data])
        self.assertEqual(bad, [(0, 12)])

    def test_truncated_row_stops_and_later_rows_are_dry(self):
        good = volume(2, 3, [[(1, 2)], [(1, 2)], [(1, 2)]])
        cut = header(2, 3) + good[12:12 + 11 + 4]
        cut = cut[:-3]  # truncate inside row 1's CRC
        totals, bad = scan([cut])
        self.assertEqual(bad, [(1, 12 + 11)])
        self.assertEqual(totals, {1: (1, 2, 6)})

    def test_missing_rows_are_dry(self):
        data = header(2, 3) + volume(2, 1, [[(1, 2)]])[12:]
        totals, bad = scan([data])
        self.assertEqual(bad, [])
        self.assertEqual(totals, {1: (1, 2, 6)})

    def test_trailing_bytes_raise(self):
        data = volume(2, 1, [[(1, 2)]]) + b"\x00"
        with self.assertRaises(ValueError):
            scan([data])

    def test_bad_header_raises(self):
        for blob in (b"", b"BA0", b"BA02" + b"\0" * 8, b"BA01" + b"\0" * 7):
            with self.assertRaises(ValueError):
                scan([blob])

    def test_width_out_of_range_raises(self):
        import struct

        with self.assertRaises(ValueError):
            scan([b"BA01" + struct.pack("<II", 0, 1)])
        with self.assertRaises(ValueError):
            scan([b"BA01" + struct.pack("<II", 1_000_000_001, 1)])
        with self.assertRaises(ValueError):
            scan([b"BA01" + struct.pack("<II", 1, 0)])
        with self.assertRaises(ValueError):
            scan([b"BA01" + struct.pack("<II", 1, 120_001)])

    def test_bad_volume_then_good_volume(self):
        junk = volume(3, 1, [[(1, 3)]], bad={0})
        first, first_bad = scan([junk])
        self.assertEqual(first_bad, [(0, 12)])
        good = volume(3, 1, [[(1, 3)]])
        second, second_bad = scan([good])
        self.assertEqual(second_bad, [])
        self.assertEqual(second, {1: (1, 3, 8)})



if __name__ == "__main__":
    unittest.main()


class ByteOffsetTests(unittest.TestCase):
    def test_offsets_are_absolute_across_chunks(self):
        data = volume(5, 3, [[(1, 5)], [(1, 5)], [(1, 5)]], bad={1})
        # Feed in 3-byte pieces; row 1 must be reported at 12 + rowlen(0).
        pieces = [data[i:i + 3] for i in range(0, len(data), 3)]
        row0_len = 2 + 5 + 4
        totals, bad = scan(pieces)
        self.assertEqual(bad, [(1, 12 + row0_len)])

    def test_offsets_with_byte_at_a_time(self):
        data = volume(5, 3, [[(1, 5)], [(1, 5)], [(1, 5)]], bad={2})
        _, bad = scan(data[i:i + 1] for i in range(len(data)))
        rowlen = 2 + 5 + 4
        self.assertEqual(bad, [(2, 12 + 2 * rowlen)])

    def test_early_row_does_not_shift_later_offsets(self):
        rows = [[(1, 5)], [(0, 5)], [(1, 5)]]
        data = volume(5, 3, rows, bad={0})
        _, bad = scan([data])
        rowlen = 2 + 5 + 4
        # Row 0 is bad (declared 4 segments? no: one segment), row 1 and 2
        # are fine, so only row 0 is reported.
        self.assertEqual(bad, [(0, 12)])
        self.assertEqual(len(data), 12 + 3 * (2 + 5 + 4))


class HeaderAndRangeTests(unittest.TestCase):
    def test_max_width_and_height_accepted_by_header(self):
        from tests._build import header

        # Declare the maximum dimensions but supply no rows: all dry land.
        totals, bad = scan([header(1_000_000_000, 120_000)])
        self.assertEqual(totals, {})
        self.assertEqual(bad, [])

    def test_huge_width_single_run(self):
        from tests._build import header, row

        data = header(1_000_000_000, 1) + row([(7, 1_000_000_000)])
        totals, bad = scan([data])
        self.assertEqual(bad, [])
        # 1e9 wide, 1 tall: left+right+top+bottom = 2 + 2e9
        self.assertEqual(totals, {7: (1, 1_000_000_000, 2_000_000_002)})

    def test_segment_limit_boundary(self):
        import struct
        import zlib

        segments = [(1, 1)] * 1024
        payload = bytearray(struct.pack("<H", 1024))
        for colour, length in segments:
            payload += struct.pack("<BI", colour, length)
        crc = zlib.crc32(bytes(payload))
        data = header(1024, 1) + bytes(payload) + struct.pack("<I", crc)
        totals, bad = scan([data])
        self.assertEqual(bad, [])
        # Contiguous same-colour segments form one block.
        self.assertEqual(totals, {1: (1, 1024, 2 + 2 * 1024)})

    def test_segment_limit_plus_one_is_bad(self):
        import struct
        import zlib

        payload = bytearray(struct.pack("<H", 1025))
        for _ in range(1025):
            payload += struct.pack("<BI", 1, 1)
        crc = zlib.crc32(bytes(payload))
        data = header(1025, 1) + bytes(payload) + struct.pack("<I", crc)
        totals, bad = scan([data])
        self.assertEqual(bad, [(0, 12)])
        self.assertEqual(totals, {})


class EquivalenceTests(unittest.TestCase):
    def test_split_segments_within_row_match_merged(self):
        rng = random.Random(11)
        for _ in range(50):
            width = rng.randint(1, 15)
            colour = rng.randint(1, 3)
            # Row is one colour split into random pieces; compare against
            # one run.
            pieces = []
            left = width
            while left:
                length = rng.randint(1, left)
                pieces.append((colour, length))
                left -= length
            a, _ = scan([volume(width, 2, [pieces, pieces])])
            b, _ = scan([volume(width, 2, [[(colour, width)]] * 2)])
            self.assertEqual(a, b)

    def test_bad_row_between_pieces_of_same_block(self):
        rows = [[(1, 4)], [(1, 4)], [(1, 4)]]
        clean = volume(4, 3, rows)
        damaged = volume(4, 3, rows, bad={1})
        c_tot, c_bad = scan([clean])
        d_tot, d_bad = scan([damaged])
        self.assertEqual(c_bad, [])
        self.assertEqual(d_bad, [(1, 12 + 11)])
        # With row 1 dry the block is cut into two 1-row blocks.
        self.assertEqual(c_tot, {1: (1, 12, 2 * 4 + 2 * 3)})
        self.assertEqual(d_tot, {1: (2, 4, 2 * (2 + 2 * 4))})


class ExhaustiveSplitTests(unittest.TestCase):
    def test_every_two_and_three_piece_split_matches_whole(self):
        # 3 columns x 4 rows: small enough to enumerate all split points.
        data = volume(3, 4, [[(1, 3)], [(2, 3)], [(1, 3)], [(2, 3)]])
        whole = scan([data])
        for a in range(1, len(data)):
            self.assertEqual(scan([data[:a], data[a:]]), whole, (a,))
        for a in range(1, len(data)):
            for b in range(a + 1, len(data)):
                self.assertEqual(scan([data[:a], data[a:b], data[b:]]), whole,
                                 (a, b))
