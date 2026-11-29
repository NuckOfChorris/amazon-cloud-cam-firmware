#!/usr/bin/env python3
"""Start the bench U-Boot from RAM and then our boot image, with a check at
every step. Rules and background: docs/reports/2026-11-27-bench4-review.md.

    python boot_bench.py COM8 <bench u-boot.bin> <boot image> <log prefix>
                         [--pc-ip 169.254.201.114] [--camera-ip 169.254.111.111]
                         [--new-prompt "bench6 # "] [--seconds 180] [--uboot-only]

Needs tools/tftp_serve.py running on a directory that holds both files, and
the camera at a network-capable bench U-Boot prompt ("pie-mipsel-uboot # " of
the RAM-loaded second build, or a "benchN # " prompt).

Steps, stopping at the first thing that is not as expected:
  1. tftpboot the U-Boot binary to 0x80020000; byte count and crc32 must
     match the file (tftpboot flushes the caches; never load it another way).
  2. go 80020000; one space at the autoboot count. The new prompt must be
     the expected one and the start-up text must contain
     "BENCH: NOR chip is passed to the kernel as read-only".
  3. tftpboot the boot image to 0x81000000; byte count and crc32 must match.
  4. bootm 0x81000000, then log the console.

Every line typed at a prompt is sent without Enter first and only entered
once the camera has echoed it exactly. The script can type nothing but the
commands in this file. Console output is saved raw to <log prefix>.raw; what
is printed has the serial number and MAC addresses blanked.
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
NEW = opt("--new-prompt", "bench6 # ").encode("ascii")
seconds = opt("--seconds", 180, int)
from_prompt = opt("--from-prompt", None)
uboot_only = "--uboot-only" in argv
if uboot_only:
    argv.remove("--uboot-only")
# --no-stop       do not stop the autoboot count: let the build decide by itself
#                 (recovery ends in fastboot, which is then left with Ctrl-C)
# --reload        load and start the U-Boot file even when its prompt is already there
# --fake-slot-a   before "go", make the build believe the first-stage loader
#                 started it from eMMC slot A: clear bits 1 and 2 of TESTSTAT2
#                 (0xb000001c: 0000000f -> 00000009). A register, not storage.
no_stop = "--no-stop" in argv
reload_uboot = "--reload" in argv
fake_slot_a = "--fake-slot-a" in argv
# --fake-count-2  as --fake-slot-a, and also set the loader's count of starts
#                 to 2 (0x80000009): the build must go to recovery untried
fake_count_2 = "--fake-count-2" in argv
fake_value = "80000009" if fake_count_2 else "00000009"
fake_slot_a = fake_slot_a or fake_count_2
# --expect-linux  after "go", do not wait for a U-Boot prompt: the build is
#                 expected to start Linux from the eMMC by itself; log the console
expect_linux = "--expect-linux" in argv
for f in ("--no-stop", "--reload", "--fake-slot-a", "--fake-count-2", "--expect-linux"):
    if f in argv:
        argv.remove(f)
port, uboot_path, img_path, prefix = argv[:4]
# --from-prompt "bench8 # "   the prompt the camera is at now, when it is that of
#                 another build than the one being loaded (ninth build over eighth)
OLD_PROMPTS = (b"pie-mipsel-uboot # ", NEW) + ((from_prompt.encode("ascii"),) if from_prompt else ())
READONLY_LINE = b"BENCH: NOR chip is passed to the kernel as read-only"
UBOOT_ADDR, IMG_ADDR = 0x80020000, 0x81000000

uboot = open(uboot_path, "rb").read()
img = open(img_path, "rb").read()
if NEW.split(b" ")[0] + b" # " not in uboot or READONLY_LINE not in uboot:
    sys.exit("STOP: the U-Boot file does not contain the expected prompt and read-only line")
if img[:8] != b"ANDROID!" or not img[48:64].startswith(b"bench"):
    sys.exit("STOP: the boot image is not one of ours (header name does not start with bench)")
uname = uboot_path.replace("\\", "/").split("/")[-1]
iname = img_path.replace("\\", "/").split("/")[-1]

ser = serial.Serial(port, 115200, timeout=0.02)
raw = open(prefix + ".raw", "ab", buffering=0)
t0 = time.time()


def blank(text):
    text = re.sub(r"(serialno=|eth_mac_addr=|mac_addr=|Serial[^ ]*[:=] ?)\S+", r"\1[blanked]", text)
    return re.sub(r"\b([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b", "[mac]", text)


def say(msg):
    print(f"{time.time() - t0:7.1f}  {msg}", flush=True)


def show(buf, limit=60):
    lines = blank(buf.decode("ascii", "replace").replace("\r", "").replace("\x08", "")).splitlines()
    for line in lines[-limit:]:
        if line.strip() and set(line.strip()) != {"#"}:
            print("           | " + line[:200], flush=True)


def read_until(markers, timeout):
    buf = b""
    t = time.time()
    while time.time() - t < timeout:
        d = ser.read(4096)
        if d:
            buf += d
            raw.write(d)
            if any(buf.endswith(m) for m in markers):
                break
    return buf


def typed(text, prompts, timeout=20, wait=True):
    ok = (text in ("printenv autostart", f"setenv ipaddr {cam_ip}", f"setenv serverip {pc_ip}",
                   "version", "md.l 0xb0000120 1", f"go {UBOOT_ADDR:08x}", f"bootm 0x{IMG_ADDR:08x}",
                   "md.l 0xb000001c 1", "mw.l 0xb000001c 00000009", "mw.l 0xb000001c 80000009",
                   f"tftpboot 0x{UBOOT_ADDR:08x} {uname}", f"tftpboot 0x{IMG_ADDR:08x} {iname}",
                   f"crc32 0x{UBOOT_ADDR:08x} 0x{len(uboot):x}", f"crc32 0x{IMG_ADDR:08x} 0x{len(img):x}"))
    if not ok:
        sys.exit(f"STOP: refusing to type {text!r}")
    line = text.encode("ascii")
    for attempt in range(5):
        ser.reset_input_buffer()
        ser.write(line)
        echo = b""
        t = time.time()
        while len(echo) < len(line) and time.time() - t < 2:
            echo += ser.read(len(line) - len(echo))
        raw.write(echo)
        if echo == line:
            ser.write(b"\r")
            if not wait:
                return ""
            out = read_until(prompts, timeout)
            if not any(out.endswith(p) for p in prompts):
                show(out)
                sys.exit(f"STOP: no prompt after {text!r}")
            return out.decode("ascii", "replace").replace("\r", "")
        ser.write(b"\x03")
        read_until(prompts, 2)
    sys.exit(f"STOP: the console keeps damaging the line {text!r}")


def load(addr, name, data, prompts):
    out = typed(f"tftpboot 0x{addr:08x} {name}", prompts, 120)
    m = re.search(r"Bytes transferred = (\d+)", out)
    if not m or int(m.group(1)) != len(data):
        show(out.encode())
        sys.exit(f"STOP: {name}: transfer did not report {len(data)} bytes")
    out = typed(f"crc32 0x{addr:08x} 0x{len(data):x}", prompts, 30)
    m = re.search(r"==> ([0-9a-f]{8})", out)
    want = f"{zlib.crc32(data) & 0xFFFFFFFF:08x}"
    if not m or m.group(1) != want:
        sys.exit(f"STOP: {name}: crc32 in RAM is {m.group(1) if m else None}, file is {want}")
    say(f"{name}: {len(data)} bytes in RAM at 0x{addr:08x}, crc32 {want} matches the file")


def log_console(seconds):
    line = b""
    t = time.time()
    while time.time() - t < seconds:
        d = ser.read(4096)
        if not d:
            continue
        raw.write(d)
        line += d
        while b"\n" in line:
            one, line = line.split(b"\n", 1)
            text = blank(one.decode("ascii", "replace").rstrip("\r"))
            if text.strip():
                print(f"{time.time() - t:7.2f} | {text[:220]}", flush=True)
    if line.strip():
        print(f"{time.time() - t:7.2f} | {blank(line.decode('ascii', 'replace'))[:220]}  <no newline>", flush=True)
    say("log window over; the console is left as it is")


# Where are we?
ser.write(b"\x03")
buf = read_until(OLD_PROMPTS, 3)
here = next((p for p in OLD_PROMPTS if buf.endswith(p)), None)
if here is None:
    sys.exit("STOP: no bench U-Boot prompt. Nothing was sent beyond one Ctrl-C.")
say(f"at prompt {here.decode()!r}")
P = (here,)

if here != NEW or reload_uboot:
    if "not defined" not in typed("printenv autostart", P):
        sys.exit("STOP: the autostart variable is set; tftpboot would start what it loads")
    typed(f"setenv ipaddr {cam_ip}", P)
    typed(f"setenv serverip {pc_ip}", P)
    load(UBOOT_ADDR, uname, uboot, P)
    if fake_slot_a:
        out = typed("md.l 0xb000001c 1", P)
        m = re.search(r"b000001c: ([0-9a-f]{8})", out)
        if not m or m.group(1) not in ("0000000f", "00000009", "80000009"):
            sys.exit(f"STOP: TESTSTAT2 reads {m.group(1) if m else None}, expected 0000000f")
        say(f"TESTSTAT2 reads {m.group(1)}")
        typed(f"mw.l 0xb000001c {fake_value}", P)
        out = typed("md.l 0xb000001c 1", P)
        m = re.search(r"b000001c: ([0-9a-f]{8})", out)
        if not m or m.group(1) != fake_value:
            sys.exit(f"STOP: TESTSTAT2 reads {m.group(1) if m else None} after the write, expected {fake_value}")
        say(f"TESTSTAT2 set to {fake_value}: the build will believe it was started from slot A"
            + (" after two unfinished starts" if fake_count_2 else ""))
    say(f"starting it: go {UBOOT_ADDR:08x}")
    typed(f"go {UBOOT_ADDR:08x}", P, wait=False)
    if expect_linux:
        say(f"not touching the console; logging it for {seconds} s")
        log_console(seconds)
        sys.exit(0)
    buf = b""
    poked = 0
    t = time.time()
    while time.time() - t < 60:
        d = ser.read(4096)
        if d:
            buf += d
            raw.write(d)
        if NEW in buf or b"pie-mipsel-uboot # " in buf:
            break
        if b"stop autoboot" in buf and poked < 5 and not no_stop:
            ser.write(b" ")
            poked += 1
        if b"Listening for Fastboot" in buf:
            ser.write(b"\x03")
            buf += read_until((NEW,), 5)
            break
    show(buf, 70)
    if NEW not in buf:
        sys.exit(f"STOP: the prompt {NEW.decode()!r} did not appear. Nothing more was sent.")
    if READONLY_LINE not in buf:
        sys.exit("STOP: the start-up text has no read-only line for the NOR. Nothing more was sent.")
    if b"Enabling Kernel console" not in buf:
        say("note: the start-up text has no 'Enabling Kernel console'")
    time.sleep(0.3)
    ser.write(b"\x03")
    read_until((NEW,), 2)
    say(f"the RAM-loaded build is at its prompt {NEW.decode()!r} and passes the NOR read-only")

P = (NEW,)
show(typed("version", P).encode(), 4)
out = typed("md.l 0xb0000120 1", P)
m = re.search(r"b0000120: ([0-9a-f]{8})", out)
if not m:
    sys.exit("STOP: could not read the watchdog register")
say(f"watchdog control 0x{m.group(1)}: {'ARMED' if int(m.group(1), 16) & 0x80 else 'off'}")
if uboot_only:
    say("stopping here as asked (--uboot-only)")
    sys.exit(0)

if "not defined" not in typed("printenv autostart", P):
    sys.exit("STOP: the autostart variable is set")
typed(f"setenv ipaddr {cam_ip}", P)
typed(f"setenv serverip {pc_ip}", P)
load(IMG_ADDR, iname, img, P)
say(f"starting Linux: bootm 0x{IMG_ADDR:08x}; logging the console for {seconds} s")
typed(f"bootm 0x{IMG_ADDR:08x}", P, wait=False)
log_console(seconds)
