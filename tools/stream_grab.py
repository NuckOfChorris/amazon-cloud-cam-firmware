#!/usr/bin/env python3
"""Record the camera's H.264 stream for a while and report what arrived.

    python stream_grab.py <seconds> <out.h264> [--host 169.254.111.111] [--port 8554]

Connects to native/h264serve on the camera, saves the byte stream as it
comes, and counts access units and key frames. The file plays in anything
that takes raw H.264 (ffmpeg -i out.h264, VLC with the H.264 demuxer).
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
seconds, out_path = float(argv[0]), argv[1]

s = socket.create_connection((host, port), timeout=10)
s.settimeout(5)
t0 = time.time()
first = None
chunks = []
while time.time() - t0 < seconds:
    try:
        b = s.recv(1 << 16)
    except socket.timeout:
        print("no data for 5 s")
        break
    if not b:
        print("the camera closed the connection")
        break
    if first is None:
        first = time.time() - t0
    chunks.append(b)
elapsed = time.time() - t0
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
stream_time = elapsed - (first or 0)
print(f"{len(d)} bytes in {elapsed:.1f} s; first data after {first if first is not None else float('nan'):.2f} s")
print(f"NAL units by type: {dict(sorted(types.items()))}  (1 slice, 5 key-frame slice, 7 SPS, 8 PPS, 9 delimiter)")
if stream_time > 0 and frames:
    print(f"{frames} frames, {types[5]} key frames: {frames / stream_time:.1f} frames/s, "
          f"{len(d) * 8 / stream_time / 1e6:.2f} Mbit/s")
print(f"starts with: {d[:8].hex(' ')}")
