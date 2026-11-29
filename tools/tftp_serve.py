#!/usr/bin/env python3
"""Serve files to the camera's U-Boot over TFTP (read requests only).

    python tftp_serve.py <directory> [--pc-ip 169.254.201.114]
                         [--camera-ip 169.254.111.111] [--seconds 600]

For `tftpboot <address> <file>` at the bench U-Boot prompt. Answers only the
camera's address, only for plain file names inside <directory>, and never
writes anything. Needs the same inbound UDP 69 firewall allowance as
emmc_pull.py. Stops after --seconds without a request.
"""
import os
import socket
import struct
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


pc_ip = opt("--pc-ip", "169.254.201.114")
cam_ip = opt("--camera-ip", "169.254.111.111")
idle_limit = opt("--seconds", 600, int)
root = os.path.abspath(argv[0])


def say(msg):
    print(f"{time.strftime('%H:%M:%S')}  {msg}", flush=True)


def send_file(peer, data, opts):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((pc_ip, 0))
    s.settimeout(1.0)
    blksize = 512
    oack = b""
    if b"blksize" in opts:
        blksize = max(8, min(int(opts[b"blksize"]), 1468))
        oack += b"blksize\0" + str(blksize).encode() + b"\0"
    if b"tsize" in opts:
        oack += b"tsize\0" + str(len(data)).encode() + b"\0"
    nblocks = len(data) // blksize + 1
    block = 0
    pkt = struct.pack(">H", 6) + oack if oack else None
    if pkt is None:
        block = 1
        pkt = struct.pack(">HH", 3, 1) + data[:blksize]
    tries = 0
    s.sendto(pkt, peer)
    while True:
        try:
            r, src = s.recvfrom(64)
        except socket.timeout:
            tries += 1
            if tries > 15:
                s.close()
                return False
            s.sendto(pkt, peer)
            continue
        if src != peer or len(r) < 4:
            continue
        op, n = struct.unpack(">HH", r[:4])
        if op == 5:
            s.close()
            return False
        if op != 4 or n != block & 0xFFFF:
            continue
        if block == nblocks:
            s.close()
            return True
        block += 1
        tries = 0
        pkt = struct.pack(">HH", 3, block & 0xFFFF) + data[(block - 1) * blksize:block * blksize]
        s.sendto(pkt, peer)


sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((pc_ip, 69))
sock.settimeout(1.0)
say(f"serving {root} to {cam_ip} on {pc_ip}:69")
last = time.time()
while time.time() - last < idle_limit:
    try:
        pkt, peer = sock.recvfrom(2048)
    except socket.timeout:
        continue
    if peer[0] != cam_ip or len(pkt) < 4 or struct.unpack(">H", pkt[:2])[0] != 1:
        continue
    last = time.time()
    parts = pkt[2:].split(b"\0")
    name = parts[0].decode("ascii", "replace")
    opts = {parts[i].lower(): parts[i + 1] for i in range(2, len(parts) - 1, 2)}
    path = os.path.join(root, name)
    if os.path.basename(name) != name or not os.path.isfile(path):
        say(f"refused: {name!r}")
        sock.sendto(struct.pack(">HH", 5, 1) + b"File not found\0", peer)
        continue
    data = open(path, "rb").read()
    t = time.time()
    ok = send_file(peer, data, opts)
    say(f"{name}: {len(data)} bytes, {'sent' if ok else 'FAILED'} in {time.time() - t:.1f} s")
say("idle limit reached, stopping")
