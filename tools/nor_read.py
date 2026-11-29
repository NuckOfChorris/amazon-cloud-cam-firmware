#!/usr/bin/env python3
"""Read the camera's 1 MB NOR flash (Macronix MX25V8035F) on a Raspberry Pi.

    python3 nor_read.py [output prefix] [passes] [speed in Hz]
    python3 nor_read.py nor-u703 3 500000

READ ONLY. This script never sends write-enable, erase, program or
write-status commands. It sends four commands and no others:
    0x9F read identification      0x05 read status register
    0x15 read configuration       0x03 read data

The chip is off the camera board and wired to the Pi's SPI0 port; see
docs/nor-read-runbook.md. Needs SPI switched on and python3-spidev.

It reads the whole chip several times, compares the passes and writes
<prefix>-pass<n>.bin plus, when every pass is identical, <prefix>.bin.
The dump holds the device's keys and calibration: it never goes in git.
"""
import hashlib
import sys

import spidev

prefix = sys.argv[1] if len(sys.argv) > 1 else "nor-u703"
passes = int(sys.argv[2]) if len(sys.argv) > 2 else 3
speed = int(sys.argv[3]) if len(sys.argv) > 3 else 500000

SIZE = 0x100000
CHUNK = 1024  # stays under spidev's default 4096-byte transfer limit
EXPECT_ID = [0xC2, 0x23, 0x14]

spi = spidev.SpiDev()
spi.open(0, 0)  # /dev/spidev0.0: bus 0, chip select CE0
spi.mode = 0
spi.max_speed_hz = speed


def command(op, n):
    return spi.xfer2([op] + [0] * n)[1:]


ident = command(0x9F, 3)
print("identification:", " ".join(f"{b:02x}" for b in ident), flush=True)
if ident != EXPECT_ID:
    if ident in ([0xFF] * 3, [0x00] * 3):
        sys.exit("STOP: no answer from the chip. Check power (pin 8), ground (pin 4), "
                 "chip select (pin 1) and data out (pin 2), and that pin 1 is where you think it is.")
    sys.exit("STOP: unexpected identification (expected c2 23 14). "
             "Likely a marginal connection; fix the wiring before reading.")

status = command(0x05, 1)[0]
config = command(0x15, 1)[0]
bp = (status >> 2) & 0xF
print(f"status register: 0x{status:02x}  "
      f"(status write disable {status >> 7 & 1}, quad enable {status >> 6 & 1}, "
      f"block protect {bp:04b}, write enable latch {status >> 1 & 1}, busy {status & 1})")
print(f"configuration register: 0x{config:02x}")
if status & 1:
    sys.exit("STOP: the chip reports busy. That should not happen on a read-only session.")


def read_all():
    out = bytearray()
    for addr in range(0, SIZE, CHUNK):
        out += bytes(spi.xfer2([0x03, addr >> 16 & 0xFF, addr >> 8 & 0xFF, addr & 0xFF] + [0] * CHUNK)[4:])
    return bytes(out)


digests = []
images = []
for n in range(1, passes + 1):
    data = read_all()
    digest = hashlib.sha256(data).hexdigest()
    digests.append(digest)
    images.append(data)
    with open(f"{prefix}-pass{n}.bin", "wb") as f:
        f.write(data)
    print(f"pass {n}: sha256 {digest}", flush=True)
spi.close()

if len(set(digests)) != 1:
    for a in range(1, passes):
        diffs = [i for i in range(SIZE) if images[0][i] != images[a][i]]
        print(f"pass 1 against pass {a + 1}: {len(diffs)} bytes differ"
              + (f", first at 0x{diffs[0]:06x}" if diffs else ""))
    sys.exit("STOP: the passes differ. Shorten the wires, add the capacitor, "
             "or lower the speed (third argument, try 100000), then read again.")

data = images[0]
with open(prefix + ".bin", "wb") as f:
    f.write(data)
print(f"all {passes} passes identical: wrote {prefix}.bin")

# Sanity checks against the layout the camera's own boot log reports.
FDT_MAGIC = bytes.fromhex("d00dfeed")


def blank(lo, hi):
    part = data[lo:hi]
    return part == b"\xff" * len(part) or part == b"\x00" * len(part)


checks = [
    ("first-stage loader at 0x000000 is not blank", not blank(0x0, 0x20000)),
    ("key device tree at 0x020000 starts with d00dfeed", data[0x20000:0x20004] == FDT_MAGIC),
    ("factory data at 0x080000 is not blank", not blank(0x80000, 0x90000)),
    ("backup U-Boot at 0x090000 starts with d00dfeed", data[0x90000:0x90004] == FDT_MAGIC),
]
for name, ok in checks:
    print(("ok    " if ok else "CHECK ") + name)
print("whole chip blank:", "YES, this is not a real read" if blank(0, SIZE) else "no")
print("Copy the .bin files off the Pi to a safe place outside any repository before doing anything else.")
