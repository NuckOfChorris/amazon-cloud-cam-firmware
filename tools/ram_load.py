#!/usr/bin/env python3
"""Type a binary into the camera's RAM through the bench U-Boot prompt, check
it, and optionally start it. Nothing is written to the eMMC or the NOR chip.

    python ram_load.py COM8 <binary> <link address, hex> [--wait-boot] [--replug] [--go]

Why: the bench U-Boot on the chip (nor-bench-v1) cannot transmit on the
network, so a fixed build cannot be fetched with tftpboot, and the serial
loaders were trimmed out. `mw` is still there. This lets a new build be tried
from RAM before any new chip image is made.

How:
  - The binary must be LINKED at <link address> (CONFIG_SYS_TEXT_BASE), an
    address nothing has executed or touched since power-up, so that neither
    cache holds stale lines for it. 0x80800000 is used for the bench build.
  - Words are written through the uncached alias (0xAxxxxxxx) with
    `mw.l addr value [count]`, about ten to a line.
  - A line is sent WITHOUT its Enter first; only when the camera has echoed it
    back exactly is Enter sent. A damaged line is cancelled with Ctrl-C and
    sent again, so a dropped character can never run as a command.
  - `crc32` over the uncached alias is compared with the file. Blocks of 4 kB
    that differ are written again.
  - --go: `go <link address>`, then a space at `Hit any key to stop autoboot`
    so the new build stops at its prompt before fastboot.

  --wait-boot  wait for the camera to be powered and stop the chip's U-Boot at
               its autoboot count first (otherwise the prompt must be there)
  --replug     before that, wait for the serial adapter to be unplugged and
               plugged back in (the power-cycle rule in CLAUDE.md)

The only commands this script can type are mw.l into the load range, crc32
over it, and go to its start.
"""
import re
import sys
import time
import zlib

import serial
import serial.tools.list_ports

argv = sys.argv[1:]
# Prompt of the U-Boot that is typed into (the chip build: "pie-mipsel-uboot # ").
PROMPT = b"pie-mipsel-uboot # "
for a in list(argv):
    if a.startswith("--prompt="):
        PROMPT = a[len("--prompt="):].encode("ascii")
        argv.remove(a)
flags = {a for a in argv if a.startswith("--")}
port, path, link = [a for a in argv if not a.startswith("--")][:3]
link = int(link, 16)
if not 0x80400000 <= link < 0x88000000 or link & 0xFFF:
    sys.exit("STOP: link address must be page-aligned, inside 0x80400000..0x88000000")
k1 = link | 0x20000000
data = open(path, "rb").read()
data += b"\0" * (-len(data) % 4)
words = [int.from_bytes(data[i:i + 4], "little") for i in range(0, len(data), 4)]
t0 = time.time()


def say(msg):
    print(f"{time.time() - t0:7.1f}  {msg}", flush=True)


def present():
    return any(p.device == port for p in serial.tools.list_ports.comports())


if "--replug" in flags:
    say(f"waiting for {port} to be unplugged ...")
    while present():
        time.sleep(0.3)
    gone = time.time()
    say("adapter unplugged; waiting for it to come back ...")
    while not present():
        time.sleep(0.3)
    say(f"adapter back after {time.time() - gone:.0f} s")
    time.sleep(1.5)

ser = serial.Serial(port, 115200, timeout=0.02)
log = open(path + ".ramload.console.raw", "ab", buffering=0)


def read_until(marker, timeout):
    buf = b""
    t = time.time()
    while time.time() - t < timeout:
        d = ser.read(4096)
        if d:
            buf += d
            log.write(d)
            if buf.endswith(marker):
                return buf
    return buf


def stop_at_autoboot(timeout):
    """Read the start-up text; one space at the autoboot count; return the text."""
    buf = b""
    poked = 0
    t = time.time()
    while time.time() - t < timeout:
        d = ser.read(4096)
        if d:
            buf += d
            log.write(d)
        if PROMPT in buf:
            break
        if b"stop autoboot" in buf and poked < 5:
            ser.write(b" ")
            poked += 1
        if b"Listening for Fastboot" in buf:
            break
    text = buf.decode("ascii", "replace").replace("\r", "").replace("\x08", "")
    for line in text.splitlines():
        if re.search(r"mmc|MMC|RPMB|Booting|autoboot|astboot|BLOCKED|misc|U-Boot 20|Temperature|gcc", line):
            print("           | " + line, flush=True)
    if PROMPT not in buf:
        sys.exit("STOP: did not reach a prompt before fastboot; nothing more was sent")
    time.sleep(0.3)
    ser.write(b"\x03")
    read_until(PROMPT, 2)


MW = re.compile(r"mw\.l ([0-9a-f]{8}) [0-9a-f]{8}( [0-9a-f]+)?$")


def allowed(text):
    if text == f"go {link:08x}":
        return True
    if re.fullmatch(r"crc32 [0-9a-f]{8} [0-9a-f]+", text):
        return k1 <= int(text.split()[1], 16) < k1 + len(data)
    for part in text.split(";"):
        m = MW.match(part)
        if not m or not k1 <= int(m.group(1), 16) < k1 + len(data):
            return False
    return True


def type_checked(text):
    """Send a line, confirm the echo, then Enter. Cancel and resend if damaged."""
    if not allowed(text):
        sys.exit(f"STOP: refusing to type {text[:60]!r}")
    line = text.encode("ascii")
    for attempt in range(8):
        ser.reset_input_buffer()
        ser.write(line)
        echo = b""
        t = time.time()
        while len(echo) < len(line) and time.time() - t < 2:
            echo += ser.read(len(line) - len(echo))
        if echo == line:
            ser.write(b"\r")
            return
        stats["resent"] += 1
        ser.write(b"\x03")
        read_until(PROMPT, 2)
        time.sleep(0.05)
    sys.exit(f"STOP: the console keeps damaging this line: {text[:40]!r}...")


def run(text, timeout=10):
    type_checked(text)
    return read_until(PROMPT, timeout).decode("ascii", "replace").replace("\r", "")


def write_range(first, last):
    """Write words[first:last]."""
    i = first
    while i < last:
        parts = []
        length = 0
        while i < last and len(parts) < 10:
            n = 1
            while i + n < last and words[i + n] == words[i] and n < 0x4000:
                n += 1
            c = f"mw.l {k1 + 4 * i:08x} {words[i]:08x}" + (f" {n:x}" if n > 1 else "")
            if length + len(c) + 1 > 244:
                break
            parts.append(c)
            length += len(c) + 1
            i += n
        out = run(";".join(parts))
        if "Unknown" in out or "Usage" in out or "rror" in out:
            sys.exit(f"STOP: unexpected reply while writing near word {i}: {out!r}")
        stats["lines"] += 1
        if stats["lines"] % 500 == 0:
            done = (i - first) / (last - first)
            say(f"  {100 * done:5.1f} %  ({stats['resent']} lines sent again)")


def camera_crc(offset, nbytes):
    out = run(f"crc32 {k1 + offset:08x} {nbytes:x}", 30)
    m = re.search(r"==> ([0-9a-f]{8})", out)
    if not m:
        sys.exit(f"STOP: no checksum from the camera: {out!r}")
    return int(m.group(1), 16)


stats = {"lines": 0, "resent": 0}
if "--wait-boot" in flags:
    say("waiting for the camera to be powered ...")
    stop_at_autoboot(900)
    say("chip U-Boot stopped at its prompt, before fastboot")
else:
    ser.write(b"\x03")
    if not read_until(PROMPT, 3).endswith(PROMPT):
        sys.exit("STOP: no prompt")

say(f"writing {len(data)} bytes to 0x{k1:08x} ({len(words)} words) ...")
write_range(0, len(words))
say(f"written: {stats['lines']} lines, {stats['resent']} sent again")

for round_ in range(3):
    if camera_crc(0, len(data)) == zlib.crc32(data) & 0xFFFFFFFF:
        say(f"checksum matches the file: {zlib.crc32(data) & 0xFFFFFFFF:08x}")
        break
    bad = [o for o in range(0, len(data), 0x1000)
           if camera_crc(o, min(0x1000, len(data) - o)) != zlib.crc32(data[o:o + 0x1000]) & 0xFFFFFFFF]
    say(f"checksum differs; {len(bad)} blocks of 4 kB to write again")
    for o in bad:
        write_range(o // 4, min(len(words), (o + 0x1000) // 4))
else:
    sys.exit("STOP: the image in RAM still does not match the file")

if "--go" not in flags:
    say("loaded and checked; not started (no --go)")
    sys.exit(0)

say(f"starting it: go {link:08x}")
type_checked(f"go {link:08x}")
stop_at_autoboot(60)
say("the RAM-loaded U-Boot is at its prompt, before fastboot")
ser.write(b"version\r")
print(read_until(PROMPT, 3).decode("ascii", "replace").replace("\r", ""), flush=True)
