#!/usr/bin/env python3
"""Baut ein Test-Plattenabbild: unser MBR-Code + Tabelle (Linux 0x83 nicht aktiv, Windows 0x07 aktiv mit Test-Bootsektor)."""
import struct
import sys

mbr = bytearray(bytes.fromhex(sys.argv[1]) + bytes(72))
mbr[440:444] = b"\x11\x22\x33\x44"


def entry(active, typ, lba, n):
    return struct.pack("<B3sB3sII", 0x80 if active else 0, b"\xfe\xff\xff", typ, b"\xfe\xff\xff", lba, n)


mbr[446:510] = entry(0, 0x83, 2048, 2048) + entry(1, 0x07, 4096, 2048) + bytes(32)
mbr[510:512] = b"\x55\xaa"
img = bytearray(8 * 1024 * 1024)
img[:512] = mbr
img[4096 * 512:4096 * 512 + 512] = open(sys.argv[2], "rb").read()
open(sys.argv[3], "wb").write(img)
