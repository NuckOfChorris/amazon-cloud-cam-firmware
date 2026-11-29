"""Try to stop U-Boot autoboot: send a key repeatedly while logging the console.

    python serial_poke.py COM8 [seconds] [--baud 115200] [--out prefix] [--key " "] [--poke-seconds 8]

Sends the key every 30 ms from the first received byte until --poke-seconds
later, then only listens. Saves raw bytes to <prefix>.raw and prints text as
it arrives (default prefix docs/captures/<timestamp>-poke in this repo), including a trailing partial line such as a prompt.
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
prefix = opt("--out", None)
if prefix is None:
    cap = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "captures")
    os.makedirs(cap, exist_ok=True)
    prefix = os.path.normpath(os.path.join(cap, f"{datetime.datetime.now():%Y-%m-%d-%H%M%S}-poke"))
key = opt("--key", " ").encode("ascii")
poke_seconds = opt("--poke-seconds", 8.0, float)
exit_on = opt("--exit-on", None)  # stop 1.5 s after this text is seen, freeing the port
seen = b""
port = argv[0]
seconds = float(argv[1]) if len(argv) > 1 else 120.0

ser = serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1, timeout=0.03)
raw = open(prefix + ".raw", "wb")
txt = open(prefix + ".txt", "w", encoding="utf-8")
print(f"listening on {port} at {baud} 8N1 for {seconds:g} s; will send {key!r} for {poke_seconds:g} s after the first byte", flush=True)

t0 = time.time()
first = None
total = sent = 0
line = b""
last_rx = time.time()


def emit(chunk, partial=False):
    stamp = f"{time.time() - first:9.3f}  " if first is not None else ""
    text = chunk.decode("utf-8", "replace").rstrip("\r\n")
    text = "".join(c if c.isprintable() or c == "\t" else "." for c in text)
    out = stamp + text + ("  <no newline>" if partial else "")
    try:
        print(out, flush=True)
    except UnicodeEncodeError:
        print(out.encode("ascii", "replace").decode(), flush=True)
    txt.write(out + "\n")
    txt.flush()


try:
    while time.time() - t0 < seconds:
        data = ser.read(4096)
        now = time.time()
        if first is not None and now - first < poke_seconds:
            ser.write(key)
            sent += 1
        if not data:
            if line and now - last_rx > 1.0:
                emit(line, partial=True)
                line = b""
            continue
        if first is None:
            first = now
        last_rx = now
        total += len(data)
        if exit_on:
            seen = (seen + data)[-4096:]
            if exit_on.encode("ascii") in seen:
                seconds = min(seconds, time.time() - t0 + 1.5)
                exit_on = None
        raw.write(data)
        raw.flush()
        line += data
        while b"\n" in line:
            head, line = line.split(b"\n", 1)
            emit(head)
except KeyboardInterrupt:
    pass
finally:
    if line:
        emit(line, partial=True)
    print(f"done: {total} bytes received, {sent} keys sent", flush=True)
    raw.close()
    txt.close()
    ser.close()
