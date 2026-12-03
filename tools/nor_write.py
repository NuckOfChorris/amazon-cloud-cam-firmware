#!/usr/bin/env python3
"""Write the changed image to the camera's NOR flash on the Pi jig. Two makes of
chip are known: Macronix MX25V8035F (c2 23 14, the first unit) and Winbond
W25Q80 (ef 40 14, the second unit).

    python3 nor_write.py <original dump> <new image>          dry run: checks and plan only
    python3 nor_write.py <original dump> <new image> --go     do it

The chip is off the camera board, wired as in docs/nor-read-runbook.md, with
WP# tied to 3.3 V. Needs the owner's approval for the image being written.

What it does, each step checked by reading back before the next:

  1. Identification must be one of the two known, the same three times.
  2. The chip's whole content must equal the original dump (or, for a re-run,
     differ from the new image only where this script writes).
  3. Only 4 kB sectors that differ between dump and image are touched, and
     they must all lie in the key sector (0x20000) or the backup U-Boot area
     (0x90000 to the end). Anything else: stop before writing.
  4. Clear the block-protect bits and the bit that guards the status
     register (SRWD on the Macronix, SRP0 on the Winbond) with a ONE-byte
     status write, as Amazon's own driver does (macronix_unlock() and
     winbond_unlock() in drivers/mtd/spi/spi_flash.c). Nothing else in that
     register is changed (on the Winbond the top/bottom bit stays as it is).
     The Macronix configuration register is not written. On the Winbond the
     second status register must read 0x00 before (no SRP1, no complement
     bit, no quad enable, no security lock bit: with SRP1 set the status
     register could be locked for good) and 0x00 after (a one-byte status
     write clears SRP1 and quad enable on this chip; both are 0 already).
  5. Per sector: erase, confirm blank, program the pages that are not blank,
     read back and compare.
  6. Read the whole chip three times and compare with the new image.

Commands used: 9F identify, 05 read status, 15 read configuration (Macronix)
or 35 read status register 2 (Winbond), 03 read,
06 write enable, 01 write status (one data byte), 20 erase 4 kB sector,
02 page program (256 bytes). No chip erase, no 64 kB erase.
"""
import hashlib
import sys
import time

import spidev

dump_path, image_path = sys.argv[1:3]
go = "--go" in sys.argv[3:]

SIZE, SECTOR, PAGE = 0x100000, 0x1000, 0x100
ALLOWED = [(0x20000, 0x21000), (0x90000, 0x100000)]
SR_WIP, SR_WEL = 0x01, 0x02
# what guards the chip's content, by maker: the block-protect bits and the
# bit that guards the status register itself
MAKERS = {
    (0xC2, 0x23, 0x14): ("Macronix MX25V8035F", 0x3C | 0x80, 0x15, "configuration register"),
    (0xEF, 0x40, 0x14): ("Winbond W25Q80", 0x1C | 0x80, 0x35, "status register 2"),
}

dump = open(dump_path, "rb").read()
image = open(image_path, "rb").read()
if len(dump) != SIZE or len(image) != SIZE:
    sys.exit("STOP: dump and image must both be 1 MiB")

spi = spidev.SpiDev()
spi.open(0, 0)
spi.mode = 0
spi.max_speed_hz = 500000


def sr():
    return spi.xfer2([0x05, 0])[1]


def cr():
    return spi.xfer2([SECOND_READ, 0])[1]


def read(addr, n):
    out = bytearray()
    while n:
        k = min(n, 1024)
        out += bytes(spi.xfer2([0x03, addr >> 16 & 0xFF, addr >> 8 & 0xFF, addr & 0xFF] + [0] * k)[4:])
        addr += k
        n -= k
    return bytes(out)


def wait_ready(what, timeout):
    t0 = time.time()
    while True:
        s = sr()
        if not s & SR_WIP:
            return s
        if time.time() - t0 > timeout:
            sys.exit(f"STOP: {what} still busy after {timeout} s (status 0x{s:02x})")
        time.sleep(0.001)


def write_enable(what):
    spi.xfer2([0x06])
    if not sr() & SR_WEL:
        sys.exit(f"STOP: write enable did not latch before {what}")


ident = spi.xfer2([0x9F, 0, 0, 0])[1:]
print("identification:", " ".join(f"{b:02x}" for b in ident))
if tuple(ident) not in MAKERS:
    sys.exit("STOP: not a chip this script knows, or the wiring has moved")
for _ in range(300):
    if spi.xfer2([0x9F, 0, 0, 0])[1:] != ident:
        sys.exit("STOP: the identification is not the same every time: the wiring is not good enough to write through")
CHIP, SR_GUARD, SECOND_READ, SECOND_NAME = MAKERS[tuple(ident)]
print("chip:", CHIP)
s0, c0 = sr(), cr()
print(f"status register 0x{s0:02x}, {SECOND_NAME} 0x{c0:02x}")
if s0 & SR_WIP:
    sys.exit("STOP: chip reports busy before anything was sent")
if ident[0] == 0xEF and c0 != 0x00:
    sys.exit("STOP: the Winbond chip's second status register is not 0x00. With SRP1 or the complement bit "
             "set this script does not know the chip's state; nothing was sent.")

changed = [a for a in range(0, SIZE, SECTOR) if dump[a:a + SECTOR] != image[a:a + SECTOR]]
bad = [a for a in changed if not any(lo <= a and a + SECTOR <= hi for lo, hi in ALLOWED)]
if bad:
    sys.exit("STOP: the image differs from the dump outside the allowed areas, first at "
             f"0x{bad[0]:06x}")
pages = sum(1 for a in changed for p in range(a, a + SECTOR, PAGE) if image[p:p + PAGE] != b"\xff" * PAGE)
print(f"sectors to rewrite: {len(changed)} "
      f"(0x{changed[0]:06x}, then 0x{changed[1]:06x} to 0x{changed[-1] + SECTOR - 1:06x}), "
      f"{pages} pages to program")
print(f"sectors never touched: {SIZE // SECTOR - len(changed)}, including the first-stage loader, "
      "the RPMB reference at 0x28000 and the factory data at 0x80000")

print("reading the chip to compare with the original dump ...", flush=True)
now = read(0, SIZE)
if now == image:
    print("the chip already holds the new image: nothing to write")
    todo = []
elif now == dump:
    print("ok    chip content equals the original dump")
    todo = changed
else:
    diff = [a for a in range(0, SIZE, SECTOR) if now[a:a + SECTOR] != dump[a:a + SECTOR]]
    stray = [a for a in diff if a not in changed]
    if stray:
        sys.exit(f"STOP: the chip differs from the dump in a sector this script does not write "
                 f"(0x{stray[0]:06x}). Check the wiring and read again before anything else.")
    print(f"chip differs from the dump in {len(diff)} of the sectors to be written "
          "(an interrupted earlier run): those will be rewritten")
    todo = [a for a in changed if now[a:a + SECTOR] != image[a:a + SECTOR]]

if not go:
    print("\nDRY RUN: nothing was written. Add --go to write.")
    sys.exit(0)

if todo:
    if s0 & SR_GUARD:
        value = s0 & ~SR_GUARD & 0xFF & ~(SR_WIP | SR_WEL)
        print(f"clearing write protection (one-byte status write, value 0x{value:02x}) ...", flush=True)
        write_enable("the status write")
        spi.xfer2([0x01, value])
        wait_ready("status write", 5)
        s1, c1 = sr(), cr()
        print(f"status register now 0x{s1:02x}, {SECOND_NAME} 0x{c1:02x}")
        if s1 & SR_GUARD:
            sys.exit("STOP: the protection bits did not clear. Is WP# (pin 3) really at 3.3 V? "
                     "Nothing has been erased.")
        if c1 != c0:
            sys.exit(f"STOP: the {SECOND_NAME} changed unexpectedly. Nothing has been erased.")
    t0 = time.time()
    for n, a in enumerate(todo, 1):
        write_enable(f"erase of 0x{a:06x}")
        spi.xfer2([0x20, a >> 16 & 0xFF, a >> 8 & 0xFF, a & 0xFF])
        wait_ready(f"erase of 0x{a:06x}", 10)
        if read(a, SECTOR) != b"\xff" * SECTOR:
            sys.exit(f"STOP: sector 0x{a:06x} is not blank after erase")
        for p in range(a, a + SECTOR, PAGE):
            data = image[p:p + PAGE]
            if data == b"\xff" * PAGE:
                continue
            write_enable(f"program of 0x{p:06x}")
            spi.xfer2([0x02, p >> 16 & 0xFF, p >> 8 & 0xFF, p & 0xFF] + list(data))
            wait_ready(f"program of 0x{p:06x}", 5)
        if read(a, SECTOR) != image[a:a + SECTOR]:
            sys.exit(f"STOP: sector 0x{a:06x} does not read back as written. "
                     "Re-run the script: it resumes from the chip's actual content.")
        if n % 16 == 0 or n == len(todo):
            print(f"  {n}/{len(todo)} sectors written and verified ({time.time() - t0:.0f} s)", flush=True)

print("final check: three full reads against the new image ...", flush=True)
want = hashlib.sha256(image).hexdigest()
ok = True
for n in range(1, 4):
    got = hashlib.sha256(read(0, SIZE)).hexdigest()
    print(f"  pass {n}: sha256 {got}  {'ok' if got == want else 'DIFFERS'}")
    ok &= got == want
print(f"status register 0x{sr():02x}, {SECOND_NAME} 0x{cr():02x}")
spi.close()
print("RESULT:", "the chip holds the new image" if ok else "FAIL: the chip does not match the image")
sys.exit(0 if ok else 1)
