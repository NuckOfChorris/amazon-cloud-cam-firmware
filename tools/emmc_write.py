#!/usr/bin/env python3
"""Write one file to one place in the camera's eMMC main area through a bench
U-Boot prompt, with every check the plan asks for. Dry run unless --go.

    python emmc_write.py COM8 <start block, hex> <backup of what is there> <new file>
                         [--pad-to <bytes, hex>] [--prompt "bench8 # "] [--go]
                         [--pc-ip 169.254.201.114] [--camera-ip 169.254.111.111]

EVERY WRITE NEEDS THE OWNER'S WORD FOR THAT WRITE. The plan and the reasons:
docs/reports/2026-11-28-bench7.md.

Needs tools/tftp_serve.py serving the directory that holds <new file>.

Steps, stopping at the first thing that is not as expected:
  1. The prompt must be the one named; the watchdog must be off.
  2. `mmc dev 0 0`: the main area (the build refuses writes anywhere else).
  3. Read what is there now and compare its crc32 with the backup file. It
     must be the backup's content, or already the new content.
  4. tftpboot the new file to RAM (zero-filled first with --pad-to); byte
     count and crc32 must match the file.
  -- a dry run stops here --
  5. `storagewrite on`, `mmc write`, `storagewrite off`.
  6. Read the blocks back to another place in RAM and `cmp.b` them with what
     was written.

Every line is echo-checked before Enter. The script can type nothing but the
commands built here from its arguments. No `mmc erase`, ever.
"""
import re
import sys
import time
import zlib

import serial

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
PROMPT = opt("--prompt", "bench8 # ").encode("ascii")
pad_to = opt("--pad-to", 0, lambda x: int(x, 16))
go = "--go" in argv
if go:
    argv.remove("--go")
port, start_s, backup_path, new_path = argv[:4]
start = int(start_s, 16)
backup = open(backup_path, "rb").read()
new = open(new_path, "rb").read()
name = new_path.replace("\\", "/").split("/")[-1]
payload = new + bytes(max(0, pad_to - len(new)))
if len(payload) % 512:
    payload += bytes(-len(payload) % 512)
wblocks = len(payload) // 512
cblocks = (wblocks + 0xFF) & ~0xFF          # what is compared with the backup first
if cblocks * 512 > len(backup):
    cblocks = len(backup) // 512
if wblocks > cblocks or wblocks * 512 > len(backup):
    sys.exit("STOP: the new content is larger than the backup of the partition")
LOAD, BEFORE, AFTER = 0x81000000, 0x82000000, 0x83000000
if max(wblocks, cblocks) * 512 > 0x1000000:
    sys.exit("STOP: more than 16 MiB; the RAM areas used here would overlap")


def crc(b):
    return f"{zlib.crc32(b) & 0xFFFFFFFF:08x}"


ALLOWED = {
    "md.l 0xb0000120 1", "mmc dev 0 0", "printenv autostart",
    f"setenv ipaddr {cam_ip}", f"setenv serverip {pc_ip}",
    f"mmc read 0x{BEFORE:x} 0x{start:x} 0x{cblocks:x}", f"crc32 0x{BEFORE:x} 0x{cblocks * 512:x}",
    f"mw.b 0x{LOAD:x} 0 0x{len(payload):x}", f"tftpboot 0x{LOAD:x} {name}",
    f"crc32 0x{LOAD:x} 0x{len(new):x}", f"crc32 0x{LOAD:x} 0x{len(payload):x}",
    "storagewrite on", "storagewrite off",
    f"mmc write 0x{LOAD:x} 0x{start:x} 0x{wblocks:x}",
    f"mmc read 0x{AFTER:x} 0x{start:x} 0x{wblocks:x}",
    f"cmp.b 0x{LOAD:x} 0x{AFTER:x} 0x{len(payload):x}",
    f"crc32 0x{AFTER:x} 0x{len(payload):x}",
}
ser = serial.Serial(port, 115200, timeout=0.02)
t0 = time.time()


def say(msg):
    print(f"{time.time() - t0:6.1f}  {msg}", flush=True)


def read_until(timeout):
    buf = b""
    t = time.time()
    while time.time() - t < timeout:
        d = ser.read(4096)
        if d:
            buf += d
            if buf.endswith(PROMPT):
                break
    return buf


def typed(text, timeout=30):
    if text not in ALLOWED:
        sys.exit(f"STOP: refusing to type {text!r}")
    line = text.encode("ascii")
    for attempt in range(5):
        ser.reset_input_buffer()
        ser.write(line)
        echo = b""
        t = time.time()
        while len(echo) < len(line) and time.time() - t < 2:
            echo += ser.read(len(line) - len(echo))
        if echo == line:
            ser.write(b"\r")
            out = read_until(timeout)
            if not out.endswith(PROMPT):
                print(out.decode("ascii", "replace")[-600:])
                sys.exit(f"STOP: no prompt after {text!r}")
            return out.decode("ascii", "replace").replace("\r", "")
        ser.write(b"\x03")
        read_until(2)
    sys.exit(f"STOP: the console keeps damaging the line {text!r}")


def ram_crc(addr, nbytes):
    out = typed(f"crc32 0x{addr:x} 0x{nbytes:x}", 60)
    m = re.search(r"==> ([0-9a-f]{8})", out)
    if not m:
        sys.exit(f"STOP: no crc32 answer: {out!r}")
    return m.group(1)


ser.write(b"\x03")
if not read_until(3).endswith(PROMPT):
    sys.exit(f"STOP: the prompt is not {PROMPT.decode()!r}. Nothing was sent beyond one Ctrl-C.")
say(f"at prompt {PROMPT.decode()!r}; {'WRITE RUN' if go else 'dry run'}: {name} "
    f"({len(new)} bytes, {wblocks} blocks with padding) to block 0x{start:x}")
m = re.search(r"b0000120: ([0-9a-f]{8})", typed("md.l 0xb0000120 1"))
if not m or int(m.group(1), 16) & 0x80:
    sys.exit(f"STOP: the watchdog is armed or unreadable ({m.group(1) if m else None})")
say("watchdog off")
if "mmc0(part 0) is current device" not in typed("mmc dev 0 0"):
    sys.exit("STOP: could not select the eMMC main area")

out = typed(f"mmc read 0x{BEFORE:x} 0x{start:x} 0x{cblocks:x}", 120)
if f"{cblocks} blocks read: OK" not in out:
    sys.exit(f"STOP: reading the present content failed: {out!r}")
have = ram_crc(BEFORE, cblocks * 512)
want_old = crc(backup[:cblocks * 512])
want_new_region = crc(payload + backup[len(payload):cblocks * 512])
if have == want_old:
    say(f"the partition holds what the backup holds (crc32 {have} over 0x{cblocks:x} blocks)")
elif have == want_new_region:
    say(f"the partition already holds the new content (crc32 {have})")
else:
    sys.exit(f"STOP: the partition holds neither the backup's content ({want_old}) nor the new one "
             f"({want_new_region}): crc32 {have}")

if "not defined" not in typed("printenv autostart"):
    sys.exit("STOP: the autostart variable is set")
typed(f"setenv ipaddr {cam_ip}")
typed(f"setenv serverip {pc_ip}")
if pad_to:
    typed(f"mw.b 0x{LOAD:x} 0 0x{len(payload):x}", 30)
out = typed(f"tftpboot 0x{LOAD:x} {name}", 180)
m = re.search(r"Bytes transferred = (\d+)", out)
if not m or int(m.group(1)) != len(new):
    sys.exit(f"STOP: the transfer did not report {len(new)} bytes")
if ram_crc(LOAD, len(new)) != crc(new):
    sys.exit("STOP: the file in RAM does not match the file on the PC")
if len(payload) != len(new) and ram_crc(LOAD, len(payload)) != crc(payload):
    sys.exit("STOP: the padded content in RAM is not the file followed by zeros")
say(f"new content in RAM at 0x{LOAD:x}: crc32 {crc(new)} matches the file"
    + (f"; padded to 0x{len(payload):x} bytes crc32 {crc(payload)}" if len(payload) != len(new) else ""))

if not go:
    say("DRY RUN: every check passed; nothing was written. Add --go to write.")
    sys.exit(0)

out = typed("storagewrite on")
if "ALLOWED" not in out:
    sys.exit(f"STOP: the storage switch did not open: {out!r}")
out = typed(f"mmc write 0x{LOAD:x} 0x{start:x} 0x{wblocks:x}", 300)
wrote_ok = f"{wblocks} blocks written: OK" in out
off = typed("storagewrite off")
if "ALLOWED" in off:
    say("WARNING: the storage switch did not close")
if not wrote_ok:
    sys.exit(f"STOP: the write did not report success: {out.strip()!r}")
say(f"written: {wblocks} blocks at 0x{start:x}; storage switch closed again")
out = typed(f"mmc read 0x{AFTER:x} 0x{start:x} 0x{wblocks:x}", 120)
if f"{wblocks} blocks read: OK" not in out:
    sys.exit(f"STOP: reading back failed: {out!r}")
out = typed(f"cmp.b 0x{LOAD:x} 0x{AFTER:x} 0x{len(payload):x}", 120)
if f"Total of {len(payload)} byte(s) were the same" not in out:
    sys.exit(f"STOP: the read-back differs from what was written: {out.strip()[-200:]!r}")
back = ram_crc(AFTER, len(payload))
if back != crc(payload):
    sys.exit(f"STOP: read-back crc32 {back}, expected {crc(payload)}")
say(f"RESULT: read back and compared: all {len(payload)} bytes the same, crc32 {back}")
