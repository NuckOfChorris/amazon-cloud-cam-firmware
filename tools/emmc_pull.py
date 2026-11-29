#!/usr/bin/env python3
"""Copy the camera's eMMC to the PC through the bench U-Boot prompt.

    python emmc_pull.py COM8 <output image> [--blocks 0x748000] [--start 0]
                        [--chunk-mb 32] [--hwpart 0]
                        [--pc-ip 169.254.201.114] [--camera-ip 169.254.111.111]
                        [--prompt "bench4 # "]

--blocks is the block number to stop before (the size of the area), --start
the block to begin at. Block N always lands at byte N*512 of the output.
--hwpart 0 is the main area, 1 and 2 the two 4 MiB boot areas (0x2000 blocks).

The camera must sit at the bench U-Boot prompt (pie-mipsel-uboot #) with the
Ethernet pads on the PC. For each chunk the script types three commands:

    mmc read 0x81000000 <block> <count>     eMMC to the camera's RAM
    crc32 0x81000000 <bytes>                checksum on the camera
    tftpput 0x81000000 <bytes> <name>       RAM to this script over Ethernet

and compares the camera's checksum with the checksum of what arrived. A chunk
that does not match is fetched again (three tries). Progress goes to
<output image>.log, one line per good chunk; a re-run skips those chunks.

Nothing here writes to the camera's storage. The only commands this script
can type are the ones in ALLOWED below; anything else is refused before it
reaches the serial port. `setenv` changes RAM only and is never followed by
`saveenv`.

The PC end is a small TFTP receiver in this script, bound to the PC's address
on the camera cable only. Windows Firewall has to let UDP port 69 in from the
camera for the duration (see docs/reports/2026-11-27-first-start.md).
"""
import os
import re
import socket
import struct
import sys
import threading
import time
import zlib

import serial

ADDR = 0x81000000
ALLOWED = ("mmc read ", "mmc dev ", "crc32 ", "tftpput ", "setenv serverip ", "setenv ipaddr ", "echo ")

argv = sys.argv[1:]


def opt(name, default, cast=str):
    if name in argv:
        i = argv.index(name)
        v = cast(argv[i + 1])
        del argv[i:i + 2]
        return v
    return default


def num(s):
    return int(s, 0)


total_blocks = opt("--blocks", 0x748000, num)
start_block = opt("--start", 0, num)
chunk_blocks = opt("--chunk-mb", 32, int) * 2048
hwpart = opt("--hwpart", 0, int)
pc_ip = opt("--pc-ip", "169.254.201.114")
cam_ip = opt("--camera-ip", "169.254.111.111")
# The chip build and the second build show "pie-mipsel-uboot # ", the fourth "bench4 # ".
PROMPT = opt("--prompt", "pie-mipsel-uboot # ").encode("ascii")
port, out_path = argv[0], argv[1]
log_path = out_path + ".log"


def say(msg):
    print(f"{time.strftime('%H:%M:%S')}  {msg}", flush=True)


# ---------------------------------------------------------------- serial side
ser = serial.Serial(port, 115200, bytesize=8, parity="N", stopbits=1, timeout=0.05)
console = open(out_path + ".console.txt", "ab", buffering=0)


def read_until_prompt(timeout):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = ser.read(4096)
        if d:
            buf += d
            console.write(d)
            if buf.endswith(PROMPT):
                return buf
    return None


def cmd(text, timeout=20):
    if not text.startswith(ALLOWED):
        sys.exit(f"STOP: refusing to type a command outside the allowed list: {text!r}")
    ser.reset_input_buffer()
    ser.write(text.encode("ascii") + b"\r")
    out = read_until_prompt(timeout)
    if out is None:
        return None
    return out.decode("ascii", "replace")


# ------------------------------------------------------------------ TFTP side
class Receiver(threading.Thread):
    """Accepts one write request at a time from the camera and keeps the data."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((pc_ip, 69))
        self.sock.settimeout(0.5)
        self.files = {}
        self.requests = 0
        self.lock = threading.Lock()

    def run(self):
        while True:
            try:
                pkt, peer = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            if peer[0] != cam_ip or len(pkt) < 4 or struct.unpack(">H", pkt[:2])[0] != 2:
                continue
            self.requests += 1
            parts = pkt[2:].split(b"\0")
            name = parts[0].decode("ascii", "replace")
            opts = {parts[i].lower(): parts[i + 1] for i in range(2, len(parts) - 1, 2)}
            data = self.receive(peer, opts)
            with self.lock:
                self.files[name] = data

    def receive(self, peer, opts):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind((pc_ip, 0))
        s.settimeout(1.0)
        blksize = 512
        if b"blksize" in opts:
            blksize = max(8, min(int(opts[b"blksize"]), 1468))
            reply = struct.pack(">H", 6) + b"blksize\0" + str(blksize).encode() + b"\0"
        else:
            reply = struct.pack(">HH", 4, 0)
        s.sendto(reply, peer)
        chunks = []
        expect = 1
        idle = 0
        while True:
            try:
                pkt, src = s.recvfrom(blksize + 64)
            except socket.timeout:
                idle += 1
                if idle > 15:
                    s.close()
                    return None
                s.sendto(reply, peer)
                continue
            if src != peer or len(pkt) < 4:
                continue
            op, blk = struct.unpack(">HH", pkt[:4])
            if op != 3:
                continue
            idle = 0
            if blk == expect & 0xFFFF:
                chunks.append(pkt[4:])
                expect += 1
                reply = struct.pack(">HH", 4, blk)
                s.sendto(reply, peer)
                if len(pkt) - 4 < blksize:
                    s.close()
                    return b"".join(chunks)
            else:
                s.sendto(reply, peer)

    def take(self, name):
        with self.lock:
            return self.files.pop(name, "missing")


# ------------------------------------------------------------------- the copy
done = {}
if os.path.exists(log_path):
    for line in open(log_path):
        m = re.match(r"(\d+) (\d+) ([0-9a-f]{8})$", line.strip())
        if m:
            done[int(m.group(1))] = (int(m.group(2)), m.group(3))

# Ctrl-C, not Enter: a bare Enter makes U-Boot repeat its last command.
ser.write(b"\x03")
if read_until_prompt(3) is None:
    sys.exit("STOP: no bench U-Boot prompt on the console. Nothing was sent beyond one Ctrl-C.")

try:
    rx = Receiver()
except OSError as e:
    sys.exit(f"STOP: cannot open UDP port 69 on {pc_ip}: {e}")
rx.start()

cmd(f"setenv ipaddr {cam_ip}")
cmd(f"setenv serverip {pc_ip}")
out = cmd(f"mmc dev 0 {hwpart}", 15)
if out is None or "is current device" not in out:
    sys.exit(f"STOP: could not select eMMC area {hwpart}: {out!r}")

mode = "r+b" if os.path.exists(out_path) else "w+b"
img = open(out_path, mode)
log = open(log_path, "a")
end_block = total_blocks
t_start = time.time()
copied = 0
say(f"copying blocks 0x{start_block:x} to 0x{end_block:x} of eMMC area {hwpart} "
    f"in chunks of {chunk_blocks // 2048} MiB; {len(done)} chunks already logged")

blk = start_block
while blk < end_block:
    count = min(chunk_blocks, end_block - blk)
    nbytes = count * 512
    if blk in done and done[blk][0] == count:
        blk += count
        continue
    for attempt in range(1, 4):
        out = cmd(f"mmc read 0x{ADDR:x} 0x{blk:x} 0x{count:x}", 180)
        if out is None or f"{count} blocks read: OK" not in out:
            sys.exit(f"STOP: eMMC read failed at block 0x{blk:x}: {out!r}")
        out = cmd(f"crc32 0x{ADDR:x} 0x{nbytes:x}", 60)
        m = re.search(r"==> ([0-9a-f]{8})", out or "")
        if not m:
            sys.exit(f"STOP: no checksum from the camera at block 0x{blk:x}: {out!r}")
        want = m.group(1)
        name = f"blk{blk:07x}.bin"
        before = rx.requests
        out = cmd(f"tftpput 0x{ADDR:x} 0x{nbytes:x} {name}", 240)
        if out is None:
            ser.write(b"\x03")
            read_until_prompt(5)
            if rx.requests == before:
                sys.exit("STOP: the camera's write request never reached this PC. "
                         "Is UDP port 69 allowed in from the camera? Is the cable on?")
            say(f"block 0x{blk:x}: transfer timed out (try {attempt})")
            continue
        data = rx.take(name)
        if not isinstance(data, bytes) or len(data) != nbytes:
            say(f"block 0x{blk:x}: transfer incomplete (try {attempt}): {out.strip().splitlines()[-2:]}")
            continue
        got = f"{zlib.crc32(data) & 0xFFFFFFFF:08x}"
        if got != want:
            say(f"block 0x{blk:x}: checksum {got} here, {want} on the camera (try {attempt})")
            continue
        img.seek(blk * 512)
        img.write(data)
        img.flush()
        log.write(f"{blk} {count} {want}\n")
        log.flush()
        copied += nbytes
        break
    else:
        sys.exit(f"STOP: block 0x{blk:x} failed three times")
    blk += count
    rate = copied / (time.time() - t_start)
    left = (end_block - blk) * 512 / rate if rate else 0
    say(f"0x{blk:07x} / 0x{end_block:x}  {100 * (blk - start_block) / (end_block - start_block):5.1f} %  "
        f"{rate / 1e6:.2f} MB/s  about {left / 60:.0f} min left")

img.close()
log.close()
say("RESULT: every chunk copied and its checksum matched")
