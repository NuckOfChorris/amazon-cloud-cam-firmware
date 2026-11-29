"""PC-timed pull on the flash data-out line.

    python relay_gate.py <nano port> <console port> <out prefix> dry|armed [capture_s] [wait_s] [cold]

The PC listens to the camera console on its own serial adapter and, the moment
"idme_init" arrives, tells the Nano (sketch nano_so_gate, command p) to pull
the line low for 150 ms. Nothing of the Nano is connected to the console pad.

dry   only measure: timing of the console lines, and the PC-to-Nano round trip
armed send the pulse for real on the next camera boot
cold  everything is unplugged: wait for both ports to disappear and come back,
      then attach as fast as possible, without resetting the Nano

Writes <prefix>.raw and <prefix>.txt (console, with arrival times) and prints a
timing table plus the kernel command-line field that shows the result. The
console prints the serial number: keep the prefix under dumps/.
"""
import re
import statistics
import sys
import time

import serial
from serial.tools import list_ports

nano_port, con_port, prefix, mode = sys.argv[1:5]
capture = float(sys.argv[5]) if len(sys.argv) > 5 else 120.0
wait = float(sys.argv[6]) if len(sys.argv) > 6 else 300.0
cold = len(sys.argv) > 7 and sys.argv[7] == "cold"
armed = mode == "armed"
if mode not in ("dry", "armed"):
    sys.exit("mode must be dry or armed")

TRIGGER = b"idme_init"
MARKS = [b"SF: Detected", b"idme_init", b"Hardware reset", b"Enabling Kernel console",
         b"Net:", b"Hit any key", b"Linux version"]


def present():
    names = {p.device for p in list_ports.comports()}
    return nano_port in names and con_port in names


def absent():
    names = {p.device for p in list_ports.comports()}
    return nano_port not in names and con_port not in names


def open_quiet(port, timeout):
    """Open without raising DTR or RTS, so a Nano is not reset by the open."""
    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.timeout = timeout
    s.dtr = False
    s.rts = False
    s.open()
    return s


if cold:
    t0 = time.time()
    while not absent() and time.time() - t0 < 120:
        time.sleep(0.2)
    print("both ports are gone: GO, plug everything in", flush=True)
    t0 = time.time()
    while not present():
        if time.time() - t0 > wait:
            sys.exit("ports did not come back")
        time.sleep(0.03)
    t_ports = time.perf_counter()
    con = None
    for _ in range(100):  # the driver can refuse the open for a moment
        try:
            con = open_quiet(con_port, 0.002)
            break
        except serial.SerialException:
            time.sleep(0.03)
    if con is None:
        sys.exit("could not open the console port")
    nano = None
    for _ in range(100):
        try:
            nano = open_quiet(nano_port, 0.15)
            break
        except serial.SerialException:
            time.sleep(0.03)
    if nano is None:
        sys.exit("could not open the Nano port")
    ok = False
    t0 = time.time()
    while time.time() - t0 < 6:      # the Nano may still be in its bootloader
        nano.reset_input_buffer()
        nano.write(b"e")
        nano.flush()
        if b"E" in nano.read(8):
            ok = True
            break
    print(f"console open, Nano {'answering' if ok else 'NOT answering'} "
          f"{time.perf_counter() - t_ports:.1f} s after the ports appeared", flush=True)
else:
    nano = serial.Serial(nano_port, 115200, timeout=0.2)
    buf = b""
    t0 = time.time()
    while b"ready" not in buf and time.time() - t0 < 8:
        buf += nano.read(256)
    if b"ready" not in buf:
        sys.exit("no banner from the Nano")
    con = serial.Serial(con_port, 115200, timeout=0.002)
    con.reset_input_buffer()

nano.timeout = 0.5
trips = []
for _ in range(5):
    a = time.perf_counter()
    nano.write(b"e")
    nano.flush()
    if nano.read(1) == b"E":
        trips.append((time.perf_counter() - a) * 1000)
if not trips:
    print("WARNING: the Nano does not answer the echo command", flush=True)
else:
    print(f"PC to Nano and back: median {statistics.median(trips):.1f} ms, worst {max(trips):.1f} ms", flush=True)
nano.reset_input_buffer()
nano.timeout = 0

raw = open(prefix + ".raw", "wb")
print(f"{mode.upper()}: watching the console", flush=True)

data = bytearray()
stamps = []          # (offset into data, arrival time)
first = None
t_trig = t_sent = t_ack = None
nano_said = b""
start = time.perf_counter()
while True:
    now = time.perf_counter()
    if first is None and now - start > wait:
        break
    if first is not None and now - first > capture:
        break
    d = con.read(1)
    if d:
        d += con.read(con.in_waiting or 0)
        now = time.perf_counter()
        if first is None:
            first = now
        if t_trig is None:
            tail = bytes(data[-len(TRIGGER):]) + d
            if TRIGGER in tail:
                t_trig = now
                if armed:
                    nano.write(b"p")
                    nano.flush()
                    t_sent = time.perf_counter()
        stamps.append((len(data), now))
        data += d
        raw.write(d)
        raw.flush()
    n = nano.read(64)
    if n:
        if t_ack is None and b"P" in n:
            t_ack = time.perf_counter()
        nano_said += n
raw.close()
con.close()
nano.close()

if first is None:
    sys.exit("no console output: camera not power-cycled, or console silent")


def arrival(offset):
    t = stamps[0][1]
    for off, when in stamps:
        if off > offset:
            break
        t = when
    return t


text = data.decode("utf-8", "replace")
with open(prefix + ".txt", "w", encoding="utf-8") as f:
    pos = 0
    for line in text.split("\n"):
        f.write(f"{arrival(pos) - first:9.3f}  {line.rstrip()}\n")
        pos += len(line.encode("utf-8", "replace")) + 1

print(f"console bytes: {len(data)}")
if t_trig is None:
    print("trigger text never seen")
else:
    print("arrival at the PC, ms after the trigger text:")
    for m in MARKS:
        idxs = [x.start() for x in re.finditer(re.escape(m), bytes(data))]
        if m == b"SF: Detected":
            idxs = idxs[1:2]  # the second probe is the one that matters
        for i in idxs[:1]:
            print(f"  {m.decode():26s} {(arrival(i + len(m) - 1) - t_trig) * 1000:8.1f}")
    if armed:
        print(f"pulse command sent {((t_sent - t_trig) * 1000):.2f} ms after the trigger text reached the PC")
        if t_ack:
            print(f"Nano confirmed the pull {((t_ack - t_trig) * 1000):.1f} ms after the trigger (includes the trip back)")
        else:
            print("NO confirmation from the Nano")
    print("Nano said:", nano_said.decode("utf-8", "replace").strip() or "(nothing)")
m = re.search(r"pie_nor_spi\.size=\S+", text)
print("kernel command line:", m.group(0) if m else "not seen yet")
for line in text.split("\n"):
    if "amzn_fos" in line or "adbd" in line or "factoryadb" in line or "NOR_SPI 0x" in line:
        print("  " + line.strip()[:120])
