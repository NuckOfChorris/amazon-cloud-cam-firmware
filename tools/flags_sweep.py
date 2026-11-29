"""Set usr_flags one bit at a time and see whether anything U-Boot prints changes.

    python flags_sweep.py --src <PC address> [--port COM8] [--bits 0-31] [--values 0x1,0x4]

Needs the camera in fastboot with the console wired both ways. For each value:
`oem flags <value>`, read it back, `reboot`, hold autoboot with keys so the
camera returns to fastboot, and diff the boot log against a baseline taken
with the flags at 0. Always tries to put the flags back to 0 at the end.

THIS WRITES TO THE CAMERA (the usr_flags word in its identity store). If the
camera does not come back to fastboot after a value, the sweep stops there and
that value stays set. Owner approved 20 Nov 2026.
"""
import datetime
import difflib
import os
import re
import sys
import time

import serial

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fastboot_udp import Fastboot  # noqa: E402

argv = sys.argv[1:]


def opt(name, default):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


src = opt("--src", None)
port = opt("--port", "COM8")
bits = opt("--bits", "0-31")
values_arg = opt("--values", None)
if values_arg:
    values = [int(v, 0) for v in values_arg.split(",")]
else:
    lo, hi = (int(x) for x in bits.split("-"))
    values = [1 << b for b in range(lo, hi + 1)]

cap = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "captures")
os.makedirs(cap, exist_ok=True)
log_path = os.path.normpath(os.path.join(cap, f"{datetime.datetime.now():%Y-%m-%d-%H%M%S}-flags-sweep.txt"))
log = open(log_path, "w", encoding="utf-8")


def out(s=""):
    print(s, flush=True)
    log.write(s + "\n")
    log.flush()


def fb_connect(tries=20):
    last = None
    for _ in range(tries):
        try:
            fb = Fastboot(src=src)
            fb.connect(tries=3)
            return fb
        except Exception as e:
            last = e
            time.sleep(0.5)
    raise RuntimeError(f"fastboot did not answer: {last}")


def flags_read(fb):
    lines = fb.command("oem flags")
    return " | ".join(f"{k} {b}".strip() for k, b in lines)


def reboot_to_fastboot(fb):
    """Send reboot, hold autoboot with spaces, return (reached_fastboot, text)."""
    ser = serial.Serial(port, 115200, timeout=0.03)
    ser.reset_input_buffer()
    try:
        try:
            fb.command("reboot")
        except Exception as e:
            out(f"   reboot command: {type(e).__name__}: {e}")
        buf = b""
        t0 = time.time()
        first = None
        done_at = None
        while time.time() - t0 < 30:
            data = ser.read(4096)
            now = time.time()
            if data:
                if first is None:
                    first = now
                buf += data
                if done_at is None and b"Listening for Fastboot" in buf:
                    done_at = now + 0.8
            if first is not None and done_at is None and now - first < 12:
                ser.write(b" ")
            if done_at is not None and now > done_at:
                break
        return b"Listening for Fastboot" in buf, buf.decode("utf-8", "replace")
    finally:
        ser.close()


def normalise(text):
    keep = []
    for line in text.replace("\r", "").split("\n"):
        line = line.rstrip()
        if not line.strip() or line.strip() == ".":
            continue
        line = re.sub(r"Temperature \d+C", "Temperature NNC", line)
        line = re.sub(r"SOC Temp: \d+ C", "SOC Temp: NN C", line)
        keep.append(line)
    return keep


out(f"flags sweep, values {[hex(v) for v in values]}, log {log_path}")
fb = fb_connect()
out(f"start: {flags_read(fb)}")
fb.command("oem flags 0x0")
ok, text = reboot_to_fastboot(fb)
if not ok:
    out("baseline boot did not reach fastboot; stopping")
    out(text)
    sys.exit(1)
baseline = normalise(text)
out(f"baseline captured, {len(baseline)} lines")
log.write("\n".join(baseline) + "\n\n")

changed = []
stopped = None
for v in values:
    fb = fb_connect()
    setr = " | ".join(f"{k} {b}".strip() for k, b in fb.command(f"oem flags {v:#x}"))
    rb = flags_read(fb)
    ok, text = reboot_to_fastboot(fb)
    lines = normalise(text)
    diff = [d for d in difflib.unified_diff(baseline, lines, lineterm="", n=0) if not d.startswith(("---", "+++", "@@"))]
    if not ok:
        out(f"{v:#010x}: set [{setr}] read [{rb}] -> DID NOT RETURN TO FASTBOOT")
        out("   log of that boot:")
        for line in lines:
            out("   " + line)
        stopped = v
        break
    fb = fb_connect()
    after = flags_read(fb)
    if diff:
        changed.append(v)
        out(f"{v:#010x}: set [{setr}] after reboot [{after}] -> BOOT LOG CHANGED")
        for d in diff:
            out("   " + d)
    else:
        out(f"{v:#010x}: set [{setr}] after reboot [{after}] -> no change in the boot log")

if stopped is None:
    fb = fb_connect()
    fb.command("oem flags 0x0")
    out(f"restored: {flags_read(fb)}")
    out(f"done. values that changed the boot log: {[hex(v) for v in changed] or 'none'}")
else:
    out(f"stopped at {stopped:#x}; that value is still set. Try a power cycle with keys to get fastboot back.")
log.close()
