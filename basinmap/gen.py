"""Synthetic marked-volume construction helpers.

These helpers build volumes in exactly the on-disk format consumed by
:func:`basinmap.scan`.  The benchmark generator follows the exercise brief:
width ``1_000_000_000``, height ``120_000``, three cut points and four
colour segments per row, seed ``216``; every 211th row is emitted with a
deliberately wrong CRC.
"""

from __future__ import annotations

import random
import struct
import zlib

_HEADER = struct.Struct("<4sII")
_SEG = struct.Struct("<BI")

DEFAULT_WIDTH = 1_000_000_000
DEFAULT_HEIGHT = 120_000
DEFAULT_SEED = 216
BAD_EVERY = 211


def row_bytes(segments, bad_crc=False):
    """Encode one row: u16 count, segments, CRC-32 over count+segments."""
    payload = bytearray()
    payload += struct.pack("<H", len(segments))
    for colour, length in segments:
        payload += _SEG.pack(colour, length)
    crc = zlib.crc32(bytes(payload)) & 0xFFFFFFFF
    if bad_crc:
        crc ^= 0xFFFF_FFFF
    return bytes(payload) + struct.pack("<I", crc)


def header_bytes(width, height):
    return _HEADER.pack(b"BA01", width, height)


def benchmark_chunks(width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT,
                     seed=DEFAULT_SEED, bad_every=BAD_EVERY, chunk_size=1 << 16):
    """Yield the benchmark volume as byte chunks.

    ``chunk_size=None`` yields one ``bytes`` object per row; ``chunk_size=1``
    produces a byte-at-a-time stream.  Otherwise chunks have the requested
    size except the final one.
    """
    rng = random.Random(seed)
    pending = bytearray(header_bytes(width, height))

    for row in range(height):
        cuts = sorted(rng.sample(range(1, width), 3))
        bounds = [0] + cuts + [width]
        segments = [(k, bounds[k + 1] - bounds[k]) for k in range(4)]
        pending += row_bytes(segments, bad_crc=(
            bad_every and row % bad_every == bad_every - 1))
        if chunk_size is None:
            yield bytes(pending)
            pending = bytearray()
        elif len(pending) >= chunk_size:
            full = len(pending) // chunk_size
            for i in range(full):
                yield bytes(pending[i * chunk_size:(i + 1) * chunk_size])
            del pending[:full * chunk_size]
    if chunk_size is not None and pending:
        yield bytes(pending)


def benchmark_volume(width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT,
                     seed=DEFAULT_SEED, bad_every=BAD_EVERY):
    """Return the benchmark volume as one ``bytes`` object."""
    return b"".join(benchmark_chunks(width, height, seed, bad_every, None))
