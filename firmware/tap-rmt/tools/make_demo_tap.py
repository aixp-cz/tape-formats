#!/usr/bin/env python3
"""Generate main/demo.tap: BASIC program  10 PRINT "AHOJ Z ESP32"  (autostart line 10)."""
import struct, sys, os

def xor(b):
    c = 0
    for x in b:
        c ^= x
    return c

text = b"AHOJ Z ESP32"
body = bytes([0xF5, 0x22]) + text + bytes([0x22, 0x0D])        # PRINT "..." ENTER
line = struct.pack(">H", 10) + struct.pack("<H", len(body)) + body  # line no BE, length LE
prog = line
name = b"ESP32TAPE "
assert len(name) == 10
hdr = bytes([0x00, 0x00]) + name + struct.pack("<HHH", len(prog), 10, len(prog))
hdr_blk = hdr + bytes([xor(hdr)])
dat = bytes([0xFF]) + prog
dat_blk = dat + bytes([xor(dat)])
tap = b"".join(struct.pack("<H", len(b)) + b for b in (hdr_blk, dat_blk))
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "main", "demo.tap")
open(out, "wb").write(tap)
print(f"wrote {out}: {len(tap)} bytes, header {len(hdr_blk)}, data {len(dat_blk)}")
