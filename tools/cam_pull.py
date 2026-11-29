#!/usr/bin/env python3
"""Copy a file from the camera's Linux to the PC over the Ethernet link.

    python cam_pull.py COM8 <path on the camera> <local file>
                       [--camera-ip 169.254.111.111] [--port 9001]

The camera serves the file once (`nc -l <port> < file`), the PC connects and
reads to the end, and the camera's md5 is compared with the local one. The PC
only makes an outgoing connection. Only for our own Linux image (`root@pie`).
"""
import hashlib
import re
import socket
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


cam_ip = opt("--camera-ip", "169.254.111.111")
tcp_port = opt("--port", 9001, int)
port, remote, local = argv[:3]
if not re.fullmatch(r"[A-Za-z0-9_./-]+", remote):
    sys.exit("STOP: unexpected characters in the remote path")
ser = serial.Serial(port, 115200, timeout=0.05)


def sh(cmd, wait=2.0):
    ser.reset_input_buffer()
    ser.write(cmd.encode("ascii") + b"\r")
    buf = b""
    t = time.time()
    while time.time() - t < wait:
        d = ser.read(4096)
        if d:
            buf += d
            if buf.rstrip().endswith(b"#") and time.time() - t > 0.3:
                break
    return buf.decode("ascii", "replace")


if "root@pie" not in sh("echo ready", 2):
    sys.exit("STOP: no root@pie prompt on the console")
out = sh(f"md5 {remote}", 20)
m = re.search(r"\b([0-9a-f]{32})\b", out)
if not m:
    sys.exit(f"STOP: no md5 from the camera for {remote}\n{out}")
sh(f"nc -l {tcp_port} < {remote} &", 1.0)
time.sleep(0.5)
s = socket.create_connection((cam_ip, tcp_port), timeout=10)
s.settimeout(20)
chunks = []
while True:
    b = s.recv(1 << 16)
    if not b:
        break
    chunks.append(b)
s.close()
data = b"".join(chunks)
got = hashlib.md5(data).hexdigest()
if got != m.group(1):
    sys.exit(f"STOP: md5 differs: camera {m.group(1)}, received {got} ({len(data)} bytes)")
open(local, "wb").write(data)
print(f"{remote} -> {local}: {len(data)} bytes, md5 {got} matches")
