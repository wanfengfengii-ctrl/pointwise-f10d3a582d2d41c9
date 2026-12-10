"""Encoding helpers used by the test-suite and demo (not part of scan)."""

from __future__ import annotations

import struct
import zlib

HEADER = struct.Struct("<4sII")
SEG = struct.Struct("<BI")


def header(width, height):
    return HEADER.pack(b"BA01", width, height)


def row(segments, bad_crc=False):
    payload = bytearray(struct.pack("<H", len(segments)))
    for colour, length in segments:
        payload += SEG.pack(colour, length)
    crc = zlib.crc32(bytes(payload)) & 0xFFFFFFFF
    if bad_crc:
        crc = (crc ^ 0x5A5A5A5A) & 0xFFFFFFFF
    return bytes(payload) + struct.pack("<I", crc)


def volume(width, height, rows, bad=()):
    out = bytearray(header(width, height))
    for r in range(height):
        segs = rows[r] if r < len(rows) else []
        out += row(segs, bad_crc=(r in bad))
    return bytes(out)
