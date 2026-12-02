"""Type commands into the camera's Linux console early in a start.

    python console_at_boot.py COM8 <seconds to listen> --out dumps/<name> \
        --at 13 "stop benchwifi" --then "sh /data/bench/x.sh &"

Listens only, until a fresh start has been seen (the first-stage loader's
banner) AND the kernel's own time stamps have passed --at seconds. Nothing
is sent to the bootloader: it repeats its last command on a bare Enter, and
a key during its count stops the start. The commands then go to the root
shell that Linux has on this console, two seconds apart.

The capture holds the kernel command line (the unit's serial number): the
output files belong in dumps/ and are never printed unfiltered.
"""
import argparse
import re
import sys
import time

import serial

ap = argparse.ArgumentParser()
ap.add_argument("port")
ap.add_argument("seconds", type=float)
ap.add_argument("--out", required=True)
ap.add_argument("--at", type=float, default=13.0, help="kernel time, seconds, after which the first command is sent")
ap.add_argument("first")
ap.add_argument("--then", action="append", default=[])
args = ap.parse_args()

STAMP = re.compile(rb"\[ *(\d+)\.\d{6}\]")
commands = [args.first] + args.then
port = serial.Serial(args.port, 115200, timeout=0.2)
raw = open(args.out + ".raw", "wb")
buf = b""
fresh = False
sent = 0
next_send = None
end = time.time() + args.seconds
while time.time() < end:
    data = port.read(4096)
    if data:
        raw.write(data)
        raw.flush()
        buf = (buf + data)[-4096:]
        if not fresh and (b"U-Boot SPL" in buf or b"Booting from ROM" in buf):
            fresh = True
            buf = b""
            print("a fresh start seen", flush=True)
        if fresh and sent == 0 and next_send is None:
            stamps = [int(m.group(1)) for m in STAMP.finditer(buf)]
            # The console goes quiet for long stretches, so the moment is
            # reckoned from the first stamp seen (a small one: the old
            # start's last lines carry large ones) and the PC's clock.
            if stamps and stamps[-1] < args.at:
                next_send = time.time() + (args.at - stamps[-1])
                print("kernel running; the first command goes in %.0f s" % (args.at - stamps[-1]), flush=True)
    if next_send is not None and sent < len(commands) and time.time() >= next_send:
        port.write(commands[sent].encode("ascii") + b"\n")
        port.flush()
        print("sent command %d of %d" % (sent + 1, len(commands)), flush=True)
        sent += 1
        next_send = time.time() + 2.0
raw.close()
if sent < len(commands):
    print("NOT everything was sent (%d of %d)" % (sent, len(commands)))
    sys.exit(1)
print("done")
