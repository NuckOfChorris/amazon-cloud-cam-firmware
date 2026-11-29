#!/usr/bin/env python3
"""Replace the backup U-Boot in the camera's NOR chip (0x90000 to the end)
through a bench U-Boot prompt, chip in place. Dry run unless --go.

    python nor_update.py COM8 <chip image now> <chip image wanted> <signed FIT>
                         [--prompt "bench8 # "] [--go] [--area-damaged]
                         [--pc-ip 169.254.201.114] [--camera-ip 169.254.111.111]

THIS WRITE NEEDS THE OWNER'S WORD. Plan and reasons:
docs/reports/2026-11-27-bench4-review.md ("The chip, later: the plan as
reviewed", step 5) and docs/reports/2026-11-28-nor-v2.md.

The two chip images are whole 1 MiB files (dumps/nor-bench-v1.bin and
dumps/nor-bench-v2.bin, the second made and checked by make_nor_image.py).
The script refuses to run unless they are identical below 0x90000 and the
wanted image's backup area is exactly the signed FIT followed by ff. Only
the backup area is ever written; the bench build itself refuses any NOR
write below 0x90000 after a plain `storagewrite on`.

Needs tools/tftp_serve.py serving the directory that holds the signed FIT.

Why this is safe to get wrong: the first-stage loader (below 0x20000, not
touched) tries the U-Boot copies in the eMMC first; the camera has been
starting from those since 28 Nov 2026. The NOR copy is the fallback. An
update that stops half way leaves a fallback the loader rejects, and a
camera that still starts from the eMMC; run this again with --area-damaged.

Steps, stopping at the first thing that is not as expected:
  1. The prompt must be the one named; the watchdog must be off.
  2. `sf probe`; read the whole chip to RAM. Below 0x90000 it must be
     exactly the image's content (proves the read and that the part to be
     left alone is what we think). The backup area must hold what the
     "now" image holds, or already the wanted content.
  3. Fill RAM with ff, tftpboot the signed FIT; byte count and crc32 must
     match the file, and the padded area must match the wanted image.
  -- a dry run stops here --
  4. Watchdog check again, `storagewrite on` (must answer ALLOWED from
     0x90000 up and blocked below), `sf update`, `storagewrite off`.
  5. Read the whole chip back to another place in RAM: `cmp.b` the area with
     what was sent, and the crc32 of the whole chip must be the wanted
     image's.

Every line is echo-checked before Enter. The script can type nothing but the
commands built here. No `sf erase`, no `sf write`, no `sf protect`, no
`storagewrite nor-low`, ever.
"""
import re
import sys
import time
import zlib

import serial

argv = sys.argv[1:]


def opt(name, default):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


def flag(name):
    if name in argv:
        argv.remove(name)
        return True
    return False


pc_ip = opt("--pc-ip", "169.254.201.114")
cam_ip = opt("--camera-ip", "169.254.111.111")
PROMPT = opt("--prompt", "bench8 # ").encode("ascii")
go = flag("--go")
area_damaged = flag("--area-damaged")
port, now_path, want_path, fit_path = argv[:4]
now = open(now_path, "rb").read()
want = open(want_path, "rb").read()
fit = open(fit_path, "rb").read()
name = fit_path.replace("\\", "/").split("/")[-1]

SIZE, AREA = 0x100000, 0x90000
ALEN = SIZE - AREA
if len(now) != SIZE or len(want) != SIZE:
    sys.exit("STOP: a chip image is not 1 MiB")
if now[:AREA] != want[:AREA]:
    sys.exit("STOP: the two chip images differ below 0x90000; this tool never writes there")
payload = fit + b"\xff" * (ALEN - len(fit))
if len(fit) > ALEN or want[AREA:] != payload:
    sys.exit("STOP: the wanted image's backup area is not the signed FIT followed by ff")
LOAD, BEFORE, AFTER = 0x81000000, 0x82000000, 0x83000000
PROBE_A, PROBE_B, SLOT = 0x84000000, 0x84100000, 0x84200000
SPOT, SPOT_LEN = 0xa5c00, 0x400             # a piece in the middle of the area, read by itself
EMMC_SLOTS = (("uboot_a", 0x1000), ("uboot_b", 0x151800))
fit_blocks = (len(fit) + 511) // 512
ADVICE = ("The camera still starts from the eMMC copies. The backup area in the chip may be damaged: "
          "run this again with --area-damaged, and do not use the reset button until it has passed. "
          "A reset or power cycle closes the storage switch.")


def crc(b):
    return f"{zlib.crc32(b) & 0xFFFFFFFF:08x}"


ALLOWED = {
    "md.l 0xb0000120 1", "printenv autostart", "sf probe",
    f"setenv ipaddr {cam_ip}", f"setenv serverip {pc_ip}",
    f"sf read 0x{BEFORE:x} 0x0 0x{SIZE:x}",
    f"crc32 0x{BEFORE:x} 0x{AREA:x}", f"crc32 0x{BEFORE + AREA:x} 0x{ALEN:x}",
    f"mw.b 0x{LOAD:x} 0xff 0x{ALEN:x}", f"tftpboot 0x{LOAD:x} {name}",
    f"crc32 0x{LOAD:x} 0x{len(fit):x}", f"crc32 0x{LOAD:x} 0x{ALEN:x}",
    "storagewrite on", "storagewrite off",
    f"sf update 0x{LOAD:x} 0x{AREA:x} 0x{ALEN:x}",
    f"sf read 0x{AFTER:x} 0x0 0x{SIZE:x}",
    f"cmp.b 0x{LOAD:x} 0x{AFTER + AREA:x} 0x{ALEN:x}",
    f"crc32 0x{AFTER:x} 0x{SIZE:x}", f"crc32 0x{AFTER:x} 0x{AREA:x}",
    f"sf read 0x{PROBE_A:x} 0x{AREA:x} 0x{ALEN:x}", f"cmp.b 0x{BEFORE + AREA:x} 0x{PROBE_A:x} 0x{ALEN:x}",
    f"sf read 0x{PROBE_B:x} 0x{SPOT:x} 0x{SPOT_LEN:x}", f"cmp.b 0x{BEFORE + SPOT:x} 0x{PROBE_B:x} 0x{SPOT_LEN:x}",
    "mmc dev 0 0", f"crc32 0x{SLOT:x} 0x{len(fit):x}",
} | {f"mmc read 0x{SLOT:x} 0x{blk:x} 0x{fit_blocks:x}" for _, blk in EMMC_SLOTS}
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
            return out.decode("ascii", "replace").replace("\r", "\n")
        ser.write(b"\x03")
        read_until(2)
    sys.exit(f"STOP: the console keeps damaging the line {text!r}")


def ram_crc(addr, nbytes):
    out = typed(f"crc32 0x{addr:x} 0x{nbytes:x}", 60)
    m = re.search(r"==> ([0-9a-f]{8})", out)
    if not m:
        sys.exit(f"STOP: no crc32 answer: {out!r}")
    return m.group(1)


def watchdog_off():
    m = re.search(r"b0000120: ([0-9a-f]{8})", typed("md.l 0xb0000120 1"))
    if not m or int(m.group(1), 16) & 0x80:
        sys.exit(f"STOP: the watchdog is armed or unreadable ({m.group(1) if m else None})")


def read_chip(addr):
    out = typed(f"sf read 0x{addr:x} 0x0 0x{SIZE:x}", 120)
    if f"SF: {SIZE} bytes @ 0x0 Read: OK" not in out:
        sys.exit(f"STOP: reading the chip failed: {out.strip()[-200:]!r}")


ser.write(b"\x03")
if not read_until(3).endswith(PROMPT):
    sys.exit(f"STOP: the prompt is not {PROMPT.decode()!r}. Nothing was sent beyond one Ctrl-C.")
say(f"at prompt {PROMPT.decode()!r}; {'WRITE RUN' if go else 'dry run'}: {name} ({len(fit)} bytes) "
    f"to the NOR backup area 0x{AREA:x} to 0x{SIZE:x}")
watchdog_off()
say("watchdog off")

out = typed("sf probe", 30)
m = re.search(r"SF: Detected (\S+) with page size (\d+) Bytes, erase size (\d+) KiB, total (\d+) MiB", out)
if not m:
    sys.exit(f"STOP: `sf probe` did not find the chip: {out.strip()[-200:]!r}")
if m.group(1) != "MX25V8035F" or m.group(4) != "1":
    sys.exit(f"STOP: not the chip expected: {m.group(0)!r}")
erase_kib = int(m.group(3))
if (erase_kib * 1024) & (erase_kib * 1024 - 1) or AREA % (erase_kib * 1024):
    sys.exit(f"STOP: 0x{AREA:x} is not on an erase block boundary ({erase_kib} KiB blocks)")
say(m.group(0))

read_chip(BEFORE)
low = ram_crc(BEFORE, AREA)
if low != crc(now[:AREA]):
    sys.exit(f"STOP: below 0x{AREA:x} the chip (crc32 {low}) is not the image ({crc(now[:AREA])})")
say(f"below 0x{AREA:x} the chip is exactly the image (crc32 {low}); it will not be written")
have = ram_crc(BEFORE + AREA, ALEN)
if have == crc(now[AREA:]):
    say(f"the backup area holds what {now_path} holds (crc32 {have})")
elif have == crc(payload):
    say(f"the backup area already holds the wanted content (crc32 {have})")
elif area_damaged:
    say(f"the backup area holds neither image (crc32 {have}); going on because of --area-damaged")
else:
    sys.exit(f"STOP: the backup area holds neither the present image ({crc(now[AREA:])}) nor the wanted one "
             f"({crc(payload)}): crc32 {have}. After an interrupted update, add --area-damaged.")
area_is_now = have == crc(now[AREA:])

# The whole-chip read starts at address 0, so it does not prove that a
# non-zero address reaches the chip intact. These two reads do, before
# anything is erased at such an address.
out = typed(f"sf read 0x{PROBE_A:x} 0x{AREA:x} 0x{ALEN:x}", 120)
if f"SF: {ALEN} bytes @ 0x{AREA:x} Read: OK" not in out:
    sys.exit(f"STOP: reading the backup area by its own address failed: {out.strip()[-200:]!r}")
if f"Total of {ALEN} byte(s) were the same" not in typed(f"cmp.b 0x{BEFORE + AREA:x} 0x{PROBE_A:x} 0x{ALEN:x}", 120):
    sys.exit("STOP: the backup area read by its own address differs from the whole-chip read")
out = typed(f"sf read 0x{PROBE_B:x} 0x{SPOT:x} 0x{SPOT_LEN:x}", 60)
if f"SF: {SPOT_LEN} bytes @ 0x{SPOT:x} Read: OK" not in out:
    sys.exit(f"STOP: reading 0x{SPOT:x} failed: {out.strip()[-200:]!r}")
if f"Total of {SPOT_LEN} byte(s) were the same" not in typed(f"cmp.b 0x{BEFORE + SPOT:x} 0x{PROBE_B:x} 0x{SPOT_LEN:x}", 60):
    sys.exit(f"STOP: the piece at 0x{SPOT:x} read by its own address differs from the whole-chip read")
say(f"reads at 0x{AREA:x} and 0x{SPOT:x} give the same bytes as the whole-chip read: addresses reach the chip intact")

# The fallback while the area is being rewritten is the eMMC: both copies
# there must be exactly this signed FIT.
if "mmc0(part 0) is current device" not in typed("mmc dev 0 0"):
    sys.exit("STOP: could not select the eMMC main area")
for slot_name, blk in EMMC_SLOTS:
    out = typed(f"mmc read 0x{SLOT:x} 0x{blk:x} 0x{fit_blocks:x}", 120)
    if f"{fit_blocks} blocks read: OK" not in out:
        sys.exit(f"STOP: reading eMMC {slot_name} failed: {out.strip()[-200:]!r}")
    got = ram_crc(SLOT, len(fit))
    if got != crc(fit):
        sys.exit(f"STOP: eMMC {slot_name} does not hold this signed FIT (crc32 {got}, expected {crc(fit)})")
say(f"eMMC uboot_a and uboot_b both hold this signed FIT (crc32 {crc(fit)}): the fallback during the write is good")

if "not defined" not in typed("printenv autostart"):
    sys.exit("STOP: the autostart variable is set")
typed(f"setenv ipaddr {cam_ip}")
typed(f"setenv serverip {pc_ip}")
typed(f"mw.b 0x{LOAD:x} 0xff 0x{ALEN:x}", 30)
out = typed(f"tftpboot 0x{LOAD:x} {name}", 180)
m = re.search(r"Bytes transferred = (\d+)", out)
if not m or int(m.group(1)) != len(fit):
    sys.exit(f"STOP: the transfer did not report {len(fit)} bytes")
if ram_crc(LOAD, len(fit)) != crc(fit):
    sys.exit("STOP: the file in RAM does not match the file on the PC")
if ram_crc(LOAD, ALEN) != crc(payload):
    sys.exit("STOP: the area in RAM is not the file followed by ff")
say(f"new content in RAM at 0x{LOAD:x}: file crc32 {crc(fit)}, whole area crc32 {crc(payload)}, both match")

if not go:
    say("DRY RUN: every check passed; nothing was written. Add --go to write.")
    sys.exit(0)

watchdog_off()
out = typed("storagewrite on")
if (f"NOR writes from 0x{AREA:x} up: ALLOWED" not in out
        or f"NOR writes below 0x{AREA:x}: blocked" not in out):
    typed("storagewrite off")
    sys.exit(f"STOP: the storage switch did not answer as expected: {out!r}")
sector = erase_kib * 1024
differing = sum(now[o:o + sector] != want[o:o + sector] for o in range(AREA, SIZE, sector))
try:
    out = typed(f"sf update 0x{LOAD:x} 0x{AREA:x} 0x{ALEN:x}", 600)
except BaseException:
    # No prompt, a damaged echo, a serial fault, Ctrl-C on the PC: try to
    # close the switch, and say where things stand, before giving up.
    print("\nSTOP during the update.", ADVICE, flush=True)
    try:
        ser.write(b"\x03")
        if read_until(5).endswith(PROMPT) and "ALLOWED" not in typed("storagewrite off"):
            print("The storage switch is closed again.", flush=True)
        else:
            print("The storage switch may still be OPEN (no prompt). Never send a bare Enter: "
                  "it would repeat the last command.", flush=True)
    except BaseException:
        print("The storage switch may still be OPEN (could not ask).", flush=True)
    raise
m = re.search(r"(\d+) bytes written, (\d+) bytes skipped", out)
updated_ok = bool(m) and int(m.group(1)) + int(m.group(2)) == ALEN and "failed" not in out and "BLOCKED" not in out
off = typed("storagewrite off")
if "ALLOWED" in off:
    say("WARNING: the storage switch did not close")
if not updated_ok:
    sys.exit("STOP: the update did not report success: " + repr(out.strip()[-300:]) + "\n" + ADVICE)
say(f"updated: {m.group(1)} bytes written, {m.group(2)} bytes skipped; storage switch closed again")
if area_is_now and int(m.group(1)) != differing * sector:
    say(f"NOTE: expected {differing * sector} bytes written ({differing} of {ALEN // sector} blocks differ); "
        "the read-back below decides")

read_chip(AFTER)
out = typed(f"cmp.b 0x{LOAD:x} 0x{AFTER + AREA:x} 0x{ALEN:x}", 120)
if f"Total of {ALEN} byte(s) were the same" not in out:
    sys.exit(f"STOP: the read-back differs from what was sent: {out.strip()[-200:]!r}\n" + ADVICE)
low = ram_crc(AFTER, AREA)
if low != crc(want[:AREA]):
    sys.exit(f"STOP: below 0x{AREA:x} the chip now reads crc32 {low}, expected {crc(want[:AREA])}. "
             "Do NOT restart or power off the camera; this needs looking at first.")
whole = ram_crc(AFTER, SIZE)
if whole != crc(want):
    sys.exit(f"STOP: whole-chip crc32 {whole}, expected {crc(want)}\n" + ADVICE)
say(f"RESULT: read back: the backup area is the same in all {ALEN} bytes, below 0x{AREA:x} unchanged, "
    f"whole chip crc32 {whole} = {want_path}")
say("Next: `reset` starts the camera from the eMMC as before. To prove the new copy: a cold power-up with the "
    "reset button held; expect `Skipping eMMC boot`, `dev+ OK`, this build's date, "
    "`BENCH: started from the NOR backup: recovery`, then a normal power cycle.")
