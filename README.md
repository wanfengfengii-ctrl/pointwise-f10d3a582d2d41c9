# basinmap

`basinmap` scans "marked volume" (标记卷) streams of run-length encoded
salt-marsh maps and reports, per colour, the number of connected water
blocks, the largest block's area, and the total shoreline length.

## API

```python
from basinmap import scan

totals, bad_rows = scan(chunks)
```

* `chunks` is any iterable of `bytes`-like fragments of the volume — the
  whole volume in one `bytes`, a generator of single bytes, or arbitrary
  slices. It is never required to be complete or aligned to rows.
* `totals` maps colour number -> `(block_count, max_area, perimeter)`.
  Colours with no blocks are omitted.
* `bad_rows` lists `(row_index, absolute_byte_offset_of_the_row_declaration)`
  in the order the errors were encountered (ascending row order).

A bad row (zero segment count, more than 1024 segments, a zero-length
segment, a total width different from the header width, or a wrong CRC) is
treated as entirely dry land and reported. A row cut off by the end of the
stream is reported and parsing stops; any still-missing rows are dry land.
An invalid or truncated header raises `ValueError`, as do extra bytes after
the declared rows. The call is stateless: one bad volume does not affect the
next one in the same process.

## Format

```
"BA01" | width u32le | height u32le
row[0] .. row[height-1]

row := n u16le | n * (colour u8 | length u32le) | crc32 u32le
```

The CRC-32 is `zlib.crc32` over the segment-count field and the segment
bytes (not the CRC field itself). Width is 1..1_000_000_000 inclusive,
height 1..120_000 inclusive.

Connectivity is 4-neighbour; two water colours sharing an edge each count
that edge in their own shoreline.

## Rules (summary)

* Shoreline = edges against outside-the-map, dry land, or another colour.
  An edge shared by two water colours is counted for each of them.
* Splitting one colour's run into adjacent same-colour segments is
  equivalent to a single run.

## Entry points

From the repository root:

```
python3 -B -m basinmap.verify       # regression + fragmentation checks
python3 -B -m basinmap.demo         # business walkthrough, incl. rejection
python3 -B -m basinmap.benchmark    # full-size timing / allocation check
```

`benchmark` generates the brief's volume (1e9 x 120000, seed 216, every
211th row with a bad CRC) and measures time and Python allocation peak in
separate passes. It exits non-zero if the 13 s / 14 MiB limits are exceeded.
