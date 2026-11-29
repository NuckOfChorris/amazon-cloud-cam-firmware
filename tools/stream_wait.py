#!/usr/bin/env python3
"""Watch the camera's stream port through a power cycle, without the serial
console: wait for it to go away, wait for it to come back, then record a few
seconds and count frames.

    python stream_wait.py <out.h264> [--host 169.254.111.111] [--port 8554]
                          [--timeout 540] [--seconds 4]
"""
import collections
import socket
import sys
import time

argv = sys.argv[1:]


def opt(name, default, cast=str):
    if name in argv:
        i = argv.index(name)
        v = cast(argv[i + 1])
        del argv[i:i + 2]
        return v
    return default


host = opt("--host", "169.254.111.111")
port = opt("--port", 8554, int)
timeout = opt("--timeout", 540, int)
seconds = opt("--seconds", 4, float)
out_path = argv[0]
t0 = time.time()


def say(msg):
    print(f"{time.time() - t0:6.1f}  {msg}", flush=True)


def up():
    try:
        s = socket.create_connection((host, port), timeout=1.5)
        s.close()
        return True
    except OSError:
        return False


say("waiting for the stream port to go away (camera unplugged) ...")
while up():
    if time.time() - t0 > timeout:
        sys.exit("the stream never went away")
    time.sleep(1)
gone = time.time()
say("port gone; waiting for it to come back ...")
while not up():
    if time.time() - t0 > timeout:
        sys.exit(f"the stream did not come back within {timeout} s")
    time.sleep(1)
say(f"port back {time.time() - gone:.0f} s after it went away")

s = socket.create_connection((host, port), timeout=10)
s.settimeout(30)
t1 = time.time()
first = None
chunks = []
while True:
    try:
        b = s.recv(1 << 16)
    except socket.timeout:
        say("no data for 30 s")
        break
    if not b:
        break
    if first is None:
        first = time.time()
        say(f"first video data {first - gone:.0f} s after the port went away")
    chunks.append(b)
    if time.time() - first > seconds:
        break
s.close()
d = b"".join(chunks)
open(out_path, "wb").write(d)
types = collections.Counter()
i = 0
while True:
    i = d.find(b"\x00\x00\x00\x01", i)
    if i < 0 or i + 4 >= len(d):
        break
    types[d[i + 4] & 0x1F] += 1
    i += 4
frames = types[1] + types[5]
if first and frames:
    say(f"{frames} frames, {types[5]} key frames in {time.time() - first:.1f} s: "
        f"{frames / (time.time() - first):.1f} frames/s")
else:
    say("no frames received")
