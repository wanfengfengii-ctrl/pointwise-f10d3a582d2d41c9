"""basinmap - streaming statistics for run-length encoded salt-marsh maps.

The on-disk ("marked volume") format is::

    "BA01" | width (u32 LE) | height (u32 LE)
    row[0] ... row[height-1]

    row  := n (u16 LE) | n * (colour u8 | length u32 LE) | crc32 (u32 LE)

The CRC-32 (zlib.crc32, i.e. the standard reflected polynomial) covers the
segment-count field and the segment bytes, but not the CRC field itself.

Rows are supplied through an arbitrary iterable of byte chunks.  A chunk may
be a single byte; the decoder never needs the whole volume in memory.

Only two rows of labels are ever alive: the previous row's runs and the
current row's runs.  Components are union-find sets whose roots are always
run ids of the current row, so an old row can be freed in one pass.  Run
records live in reusable pools, so a long volume does not cause a proportional
number of Python allocations.
"""

from __future__ import annotations

import struct
import zlib

__all__ = ["scan"]

_MAGIC = b"BA01"
_MAX_WIDTH = 1_000_000_000
_MAX_HEIGHT = 120_000
_MAX_SEGMENTS = 1024

_HEADER = struct.Struct("<4sII")
_SEGMENT = struct.Struct("<BI")

_unpackers = {}


def _unpacker(n):
    """Bounded cache of ``Struct`` unpackers for *n* segment pairs."""
    unpack = _unpackers.get(n)
    if unpack is not None:
        return unpack
    if len(_unpackers) >= 16:
        _unpackers.clear()
    unpack = struct.Struct("<" + "BI" * n).unpack_from
    _unpackers[n] = unpack
    return unpack


class _Reader:
    """Pull-based byte reader over an iterable of chunks."""

    __slots__ = ("_it", "_chunk", "_pos", "abs_pos")

    def __init__(self, chunks):
        self._it = iter(chunks)
        self._chunk = b""
        self._pos = 0
        self.abs_pos = 0  # absolute offset of the next unconsumed byte

    def _fill(self):
        chunk = self._chunk
        if self._pos < len(chunk):
            return True
        it = self._it
        while True:
            try:
                chunk = next(it)
            except StopIteration:
                self._chunk = b""
                self._pos = 0
                return False
            if not isinstance(chunk, bytes):
                if not isinstance(chunk, (bytearray, memoryview)):
                    raise TypeError("chunks must yield bytes-like objects")
                chunk = bytes(chunk)
            if chunk:
                self._chunk = chunk
                self._pos = 0
                return True

    def read(self, n):
        """Return exactly *n* bytes, or None if the stream ends first."""
        if n == 0:
            return b""
        chunk = self._chunk
        pos = self._pos
        if pos + n <= len(chunk):
            self._pos = pos + n
            self.abs_pos += n
            return chunk[pos:pos + n]
        out = bytearray()
        while n:
            if not self._fill():
                break
            chunk = self._chunk
            pos = self._pos
            take = len(chunk) - pos
            if take > n:
                take = n
            out += chunk[pos:pos + take]
            pos += take
            self._pos = pos
            self.abs_pos += take
            n -= take
        if n:
            return None
        return bytes(out)

    def at_end(self):
        return not self._fill()


class _Engine:
    """Row-by-row connected components over run-length rows.

    Each run is a four-slot record ``[start, end, colour, component_id]``.
    Records are drawn from two reusable pools (previous row / current row).
    """

    __slots__ = ("totals", "par", "area", "per", "acc", "colour", "mark",
                 "free", "stamp", "prev", "prev_n", "prev_ids", "cur",
                 "cur_n")

    def __init__(self):
        self.totals = {}
        self.par = []
        self.area = []
        self.per = []
        self.acc = []
        self.colour = bytearray()
        self.mark = []
        self.free = []
        self.stamp = 0
        self.prev = []
        self.prev_n = 0
        self.prev_ids = ()
        self.cur = []
        self.cur_n = 0

    def _new(self, colour):
        free = self.free
        if free:
            i = free.pop()
            self.par[i] = i
            self.area[i] = 0
            self.per[i] = 0
            self.acc[i] = 0
            self.colour[i] = colour
            self.mark[i] = 0
        else:
            i = len(self.par)
            self.par.append(i)
            self.area.append(0)
            self.per.append(0)
            self.acc.append(0)
            self.colour.append(colour)
            self.mark.append(0)
        return i

    def _find(self, x):
        par = self.par
        root = x
        while par[root] != root:
            root = par[root]
        while par[x] != root:
            nxt = par[x]
            par[x] = root
            x = nxt
        return root

    def begin_row(self, vals, n, width):
        """Load the current row from an unpacked segment tuple.

        Returns False when the row is invalid (zero-length segment or a total
        length that differs from *width*); the caller then treats it as dry.
        """
        total = 0
        k = 1
        stop = 2 * n
        while k < stop:
            length = vals[k]
            if not length:
                return False
            total += length
            k += 2
        if total != width:
            return False

        cur = self.cur
        # Grow the reusable record pool.
        have = len(cur)
        while have < n:
            cur.append([0, 0, 0, 0])
            have += 1
        area = self.area
        acc = self.acc
        per = self.per
        new = self._new
        cnt = 0
        pos = 0
        prev_colour = -1
        k = 0
        while k < stop:
            c = vals[k]
            length = vals[k + 1]
            end = pos + length
            if c:
                if c == prev_colour:
                    # Same colour directly follows: extend the run.
                    rec = cur[cnt - 1]
                    rec[1] = end
                    area[rec[3]] += length
                else:
                    ci = new(c)
                    area[ci] = length
                    acc[ci] = 2
                    per[ci] = 0
                    rec = cur[cnt]
                    rec[0] = pos
                    rec[1] = end
                    rec[2] = c
                    rec[3] = ci
                    cnt += 1
                prev_colour = c
            else:
                prev_colour = -1
            pos = end
            k += 2
        self.cur_n = cnt
        return True

    def dry_row(self):
        self.cur_n = 0

    def process_row(self, row, width, height):
        """Sweep the current row against the previous one."""
        per = self.per
        acc = self.acc
        area = self.area
        cur = self.cur
        cur_n = self.cur_n
        prev = self.prev
        prev_n = self.prev_n
        iz = self._find
        par = self.par
        bottom = height - 1

        if row == bottom:
            for t in range(cur_n):
                rec = cur[t]
                acc[rec[3]] += rec[1] - rec[0]

        i = j = pos = 0
        while i < prev_n or j < cur_n:
            while i < prev_n and prev[i][1] <= pos:
                i += 1
            while j < cur_n and cur[j][1] <= pos:
                j += 1
            if i >= prev_n and j >= cur_n:
                break
            top = prev[i] if i < prev_n else None
            bot = cur[j] if j < cur_n else None
            if top is not None and top[0] > pos:
                nxt = top[0]
            else:
                nxt = width
            if bot is not None and bot[0] > pos:
                if bot[0] < nxt:
                    nxt = bot[0]
            elif bot is not None:
                if bot[1] < nxt:
                    nxt = bot[1]
            if top is not None and top[0] <= pos:
                if top[1] < nxt:
                    nxt = top[1]
            if bot is not None and bot[0] <= pos:
                if bot[1] < nxt:
                    nxt = bot[1]
            d = nxt - pos
            top_on = top is not None and top[0] <= pos
            bot_on = bot is not None and bot[0] <= pos
            if top_on:
                if bot_on:
                    if top[2] == bot[2]:
                        # Same colour: merge, no shoreline here.
                        rb = iz(top[3])
                        rc = iz(bot[3])
                        if rb != rc:
                            par[rb] = rc
                            area[rc] += area[rb]
                            per[rc] += per[rb]
                    else:
                        # Two colours share the edge; each counts it.
                        acc[top[3]] += d
                        acc[bot[3]] += d
                else:
                    acc[top[3]] += d
            elif bot_on:
                acc[bot[3]] += d
            pos = nxt
        self._finish_row()

    def _finish_row(self):
        find = self._find
        per = self.per
        acc = self.acc
        prev = self.prev
        prev_n = self.prev_n
        cur = self.cur
        cur_n = self.cur_n

        # Fold per-run accumulators into component roots.  A previous-row id
        # is either an ancestor of a current-row root or the root of a block
        # that ends here.
        for t in range(prev_n):
            i = prev[t][3]
            per[find(i)] += acc[i]
            acc[i] = 0
        for t in range(cur_n):
            i = cur[t][3]
            per[find(i)] += acc[i]
            acc[i] = 0

        stamp = self.stamp + 1
        self.stamp = stamp
        mark = self.mark
        for t in range(cur_n):
            mark[find(cur[t][3])] = stamp

        totals = self.totals
        area = self.area
        colour = self.colour
        free = self.free
        prev_ids = self.prev_ids
        for i in prev_ids:
            root = find(i)
            if mark[root] != stamp:
                mark[root] = stamp  # close this block exactly once
                c = colour[root]
                a = area[root]
                entry = totals.get(c)
                if entry is None:
                    totals[c] = [1, a, per[root]]
                else:
                    entry[0] += 1
                    if a > entry[1]:
                        entry[1] = a
                    entry[2] += per[root]
            free.append(i)

        # Swap the row pools.
        self.prev, self.cur = cur, prev
        self.prev_n = cur_n
        self.prev_ids = [cur[t][3] for t in range(cur_n)]
        self.cur_n = 0

    def finish(self):
        """Close every block still alive after the last row."""
        find = self._find
        totals = self.totals
        per = self.per
        acc = self.acc
        prev = self.prev
        prev_n = self.prev_n
        for t in range(prev_n):
            i = prev[t][3]
            per[find(i)] += acc[i]
            acc[i] = 0
        done = set()
        for i in self.prev_ids:
            root = find(i)
            if root in done:
                continue
            done.add(root)
            c = self.colour[root]
            a = self.area[root]
            entry = totals.get(c)
            if entry is None:
                totals[c] = [1, a, per[root]]
            else:
                entry[0] += 1
                if a > entry[1]:
                    entry[1] = a
                entry[2] += per[root]
        self.prev = []
        self.prev_n = 0
        self.prev_ids = ()
        self.cur = []
        self.cur_n = 0


def scan(chunks):
    """Scan a marked volume and return ``(totals, bad_rows)``.

    ``totals`` maps colour number to ``(block_count, max_area,
    perimeter_sum)``.  ``bad_rows`` lists ``(row_index,
    absolute_byte_offset_of_row_declaration)`` in encounter order.

    A bad row counts as entirely dry land.  A row truncated by the end of
    the stream is reported and terminates parsing; any missing trailing rows
    are dry land.  Invalid/truncated headers and trailing bytes raise
    ``ValueError``.
    """
    if isinstance(chunks, (bytes, bytearray, memoryview)):
        chunks = (chunks,)
    reader = _Reader(chunks)
    head = reader.read(_HEADER.size)
    if head is None:
        raise ValueError("truncated volume header")
    magic, width, height = _HEADER.unpack(head)
    if magic != _MAGIC:
        raise ValueError("invalid volume magic")
    if not (1 <= width <= _MAX_WIDTH):
        raise ValueError("width out of range")
    if not (1 <= height <= _MAX_HEIGHT):
        raise ValueError("height out of range")

    engine = _Engine()
    bad_rows = []
    begin = engine.begin_row
    dry = engine.dry_row
    process = engine.process_row
    crc32 = zlib.crc32
    row = 0
    truncated = False
    while row < height:
        start_off = reader.abs_pos
        # Fast path: the whole row lies inside the reader's current chunk.
        chunk = reader._chunk
        pos = reader._pos
        if pos + 2 <= len(chunk):
            n = chunk[pos] | (chunk[pos + 1] << 8)
            end = pos + 6 + 5 * n
            if end <= len(chunk) and 1 <= n <= _MAX_SEGMENTS:
                body = pos + 2
                seg_end = body + 5 * n
                stored = (chunk[seg_end] | (chunk[seg_end + 1] << 8)
                          | (chunk[seg_end + 2] << 16)
                          | (chunk[seg_end + 3] << 24))
                crc = crc32(chunk[body:seg_end], crc32(chunk[pos:body]))
                if (crc & 0xFFFFFFFF) == stored \
                        and begin(_unpacker(n)(chunk, body), n, width):
                    pass
                else:
                    bad_rows.append((row, start_off))
                    dry()
                reader._pos = end
                reader.abs_pos += end - pos
                process(row, width, height)
                row += 1
                continue

        # Slow path: the row straddles a chunk boundary (or the stream ends).
        nbytes = reader.read(2)
        if nbytes is None:
            if reader.abs_pos != start_off:
                bad_rows.append((row, start_off))
                dry()
                process(row, width, height)
                truncated = True
            break
        n = nbytes[0] | (nbytes[1] << 8)
        seg = reader.read(n * 5)
        if seg is None:
            bad_rows.append((row, start_off))
            dry()
            process(row, width, height)
            truncated = True
            break
        trailer = reader.read(4)
        if trailer is None:
            bad_rows.append((row, start_off))
            dry()
            process(row, width, height)
            truncated = True
            break
        if 1 <= n <= _MAX_SEGMENTS and (
                crc32(seg, crc32(nbytes)) & 0xFFFFFFFF
                == (trailer[0] | (trailer[1] << 8) | (trailer[2] << 16)
                    | (trailer[3] << 24))):
            vals = _unpacker(n)(seg, 0)
            if not begin(vals, n, width):
                bad_rows.append((row, start_off))
                dry()
        else:
            bad_rows.append((row, start_off))
            dry()
        process(row, width, height)
        row += 1

    if not truncated and row < height and engine.prev_n:
        # The stream ended on a row boundary; the missing rows are dry land.
        # One dry row is enough to close every live block along its lower
        # shore.
        dry()
        process(row, width, height)
    if not truncated and not reader.at_end():
        raise ValueError("trailing bytes after declared rows")
    engine.finish()

    totals = {}
    for colour, (count, max_area, perimeter) in engine.totals.items():
        totals[colour] = (count, max_area, perimeter)
    return totals, bad_rows
