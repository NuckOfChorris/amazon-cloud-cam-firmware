"""Send one thing to the console and log what comes back.

    python serial_send.py COM8 [seconds] [--hex 03] [--text "help"] [--baud 115200] [--out prefix]

--hex sends the given bytes as they are (03 is Ctrl-C). --text sends the
string followed by a carriage return. With neither it only listens. Listens
for half a second first, sends, then logs for [seconds] (default 10). Saves
raw bytes to <prefix>.raw and text to <prefix>.txt (default prefix
docs/captures/<timestamp>-send in this repo).

Anything sent to a U-Boot prompt runs: keep to read-only commands. See
CLAUDE.md.
"""
import datetime
import os
import sys
import time

import serial

argv = sys.argv[1:]


def opt(name, default, cast=str):
    if name in argv:
        i = argv.index(name)
        v = cast(argv[i + 1])
        del argv[i:i + 2]
        return v
    return default


baud = opt("--baud", 115200, int)
hexbytes = opt("--hex", None)
text = opt("--text", None)
prefix = opt("--out", None)
if prefix is None:
    cap = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "captures")
    os.makedirs(cap, exist_ok=True)
    prefix = os.path.normpath(os.path.join(cap, f"{datetime.datetime.now():%Y-%m-%d-%H%M%S}-send"))
port = argv[0]
seconds = float(argv[1]) if len(argv) > 1 else 10.0

payload = b""
if hexbytes:
    payload += bytes.fromhex(hexbytes)
if text is not None:
    payload += text.encode("ascii") + b"\r"

ser = serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1, timeout=0.05)
raw = open(prefix + ".raw", "wb")
txt = open(prefix + ".txt", "w", encoding="utf-8")


def show(line, note=""):
    s = line.decode("utf-8", "replace").rstrip("\r\n")
    s = "".join(c if c.isprintable() or c == "\t" else "." for c in s)
    out = f"{time.time() - t0:8.3f}  {s}{note}"
    try:
        print(out, flush=True)
    except UnicodeEncodeError:
        print(out.encode("ascii", "replace").decode(), flush=True)
    txt.write(out + "\n")


t0 = time.time()
buf = b""
total = 0
sent = False
last_rx = t0
try:
    while time.time() - t0 < seconds + 0.5:
        if not sent and time.time() - t0 >= 0.5:
            sent = True
            if payload:
                ser.write(payload)
                show(b"", f"<sent {payload!r}>")
        data = ser.read(4096)
        if data:
            last_rx = time.time()
            total += len(data)
            raw.write(data)
            buf += data
            while b"\n" in buf:
                head, buf = buf.split(b"\n", 1)
                show(head)
        elif buf and time.time() - last_rx > 0.7:
            show(buf, "  <no newline>")
            buf = b""
except KeyboardInterrupt:
    pass
finally:
    if buf:
        show(buf, "  <no newline>")
    print(f"done: {total} bytes received", flush=True)
    raw.close()
    txt.close()
    ser.close()
