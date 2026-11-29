"""Drive the nano_so_gate sketch from the PC.

    python nano_gate.py COM6 d|a|h [timeout_seconds]

Opens the Nano's port (which resets it), waits for its banner, sends one
command and prints everything it says until its report ends.
  d  dry run: watch one camera boot, report, do not touch the flash line
  a  armed: pull the flash data-out line low on the next camera boot
  h  hold the line low for 6 s (camera in fastboot only)
"""
import sys
import time

import serial

port, cmd = sys.argv[1], sys.argv[2]
timeout = float(sys.argv[3]) if len(sys.argv) > 3 else 200.0
if cmd not in ("d", "a", "h", "l"):
    sys.exit("command must be d, a, h or l (l = report the console line level)")

ser = serial.Serial(port, 115200, timeout=0.2)
buf = b""
t0 = time.time()
while b"ready" not in buf and time.time() - t0 < 8:
    buf += ser.read(256)
print(buf.decode("utf-8", "replace").strip(), flush=True)
if b"ready" not in buf:
    sys.exit("no banner from the Nano: wrong port or sketch not loaded")

ser.write(cmd.encode())
ser.flush()
end_marker = {"h": b"released", "l": b"samples"}.get(cmd, b"ready: d")
buf = b""
t0 = time.time()
while time.time() - t0 < timeout:
    d = ser.read(256)
    if d:
        buf += d
        sys.stdout.write(d.decode("utf-8", "replace"))
        sys.stdout.flush()
        if end_marker in buf:
            break
else:
    print("\n--- timed out waiting for the Nano", flush=True)
ser.close()
