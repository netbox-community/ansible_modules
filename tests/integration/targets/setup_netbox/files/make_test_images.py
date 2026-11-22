#!/usr/bin/env python3
"""
Writes the two small PNG files the image attachment target uploads, into
the directory given. They are made here, at test time, because a certified
collection may not contain binary files.
"""
import struct
import sys
import zlib
from pathlib import Path


def png(width, height, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "front.png").write_bytes(png(4, 4, (0, 120, 200)))
    (out / "rear.png").write_bytes(png(4, 4, (200, 60, 0)))


if __name__ == "__main__":
    main()
