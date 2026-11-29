#!/usr/bin/env python3
"""Copy a file to the camera's Linux over the Ethernet link, using the root
shell on the serial console and the camera's own nc.

    python cam_push.py COM8 <local file> <path on the camera> [--mode 755]
                       [--camera-ip 169.254.111.111] [--port 9000]

The camera listens (`nc -l <port> > file`), the PC connects and sends, and
the camera's md5 of the result is compared with the local one. The PC only
makes an outgoing connection, so no firewall change is needed.
Only for our own Linux image (prompt `root@pie`).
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
tcp_port = opt("--port", 9000, int)
mode = opt("--mode", "755")
port, local, remote = argv[:3]
if not re.fullmatch(r"[A-Za-z0-9_./-]+", remote) or not re.fullmatch(r"[0-7]{3,4}", mode):
    sys.exit("STOP: unexpected characters in the remote path or mode")
data = open(local, "rb").read()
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
sh(f"nc -l {tcp_port} > {remote} &", 1.0)  # OpenBSD nc: no -p with -l
time.sleep(0.5)
s = socket.create_connection((cam_ip, tcp_port), timeout=10)
s.sendall(data)
s.shutdown(socket.SHUT_WR)
try:
    s.settimeout(5)
    s.recv(1)
except OSError:
    pass
s.close()
time.sleep(0.5)
out = sh(f"md5 {remote}; chmod {mode} {remote}", 15)
m = re.search(r"\b([0-9a-f]{32})\b", out)
want = hashlib.md5(data).hexdigest()
if not m or m.group(1) != want:
    sys.exit(f"STOP: md5 on the camera is {m.group(1) if m else None}, local is {want}\n{out}")
print(f"{local} -> {remote}: {len(data)} bytes, md5 {want} matches")
