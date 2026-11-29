"""Listen-only serial logger.

    python serial_log.py COM8 [seconds] [--baud 115200] [--out prefix] [--replug]

Opens the port without ever writing to it, saves the raw bytes to
<prefix>.raw and a timestamped text rendering to <prefix>.txt, and prints the
text as it arrives. Default prefix is docs/captures/<timestamp>-boot in this repo.
Stops after [seconds] (default 180) or on Ctrl-C.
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
    prefix = os.path.normpath(os.path.join(cap, f"{datetime.datetime.now():%Y-%m-%d-%H%M%S}-boot"))
replug = "--replug" in argv
if replug:
    argv.remove("--replug")
port = argv[0]
seconds = float(argv[1]) if len(argv) > 1 else 180.0

if replug:
    # For a power cycle by the rule (camera and serial adapter both unplugged):
    # wait for the adapter to go away and come back before opening the port.
    import serial.tools.list_ports

    def present():
        return any(p.device == port for p in serial.tools.list_ports.comports())

    print(f"waiting for {port} to be unplugged ...", flush=True)
    while present():
        time.sleep(0.3)
    print("unplugged; waiting for it to come back ...", flush=True)
    while not present():
        time.sleep(0.3)
    time.sleep(1.5)
ser = serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1, timeout=0.2)
raw = open(prefix + ".raw", "wb")
txt = open(prefix + ".txt", "w", encoding="utf-8")
print(f"listening on {port} at {baud} 8N1 for {seconds:g} s; writing {prefix}.raw and .txt", flush=True)

t0 = time.time()
first = None
total = 0
line = b""


def emit(chunk):
    stamp = f"{time.time() - first:9.3f}  " if first is not None else ""
    text = chunk.decode("utf-8", "replace").rstrip("\r\n")
    text = "".join(c if c.isprintable() or c == "\t" else "." for c in text)
    out = stamp + text
    try:
        print(out, flush=True)
    except UnicodeEncodeError:
        print(out.encode("ascii", "replace").decode(), flush=True)
    txt.write(out + "\n")
    txt.flush()


try:
    while time.time() - t0 < seconds:
        data = ser.read(4096)
        if not data:
            if line and len(line) > 0 and time.time() - t0 > 1:
                emit(line)
                line = b""
            continue
        if first is None:
            first = time.time()
        total += len(data)
        raw.write(data)
        raw.flush()
        line += data
        while b"\n" in line:
            head, line = line.split(b"\n", 1)
            emit(head)
        if len(line) > 400:
            emit(line)
            line = b""
except KeyboardInterrupt:
    pass
finally:
    if line:
        emit(line)
    print(f"done: {total} bytes", flush=True)
    raw.close()
    txt.close()
    ser.close()
