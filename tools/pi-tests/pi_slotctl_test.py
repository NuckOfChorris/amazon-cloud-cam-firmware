#!/usr/bin/env python3
"""Test of native/slotctl.c on the Pi: a checked host build, a plain file
standing in for the misc partition, the running slot and the restart command
given through its test variables.

    pi_slotctl_test.py <path to slotctl-host>

About a minute (the twenty seconds that "working" has to hold, and one time
limit of 8 s, are waited out for real).
"""
import os
import subprocess
import sys
import tempfile
import time

BIN = sys.argv[1] if len(sys.argv) > 1 else "/tmp/slotctl-host"
d = tempfile.mkdtemp()
dev = os.path.join(d, "misc")
fails = 0
MAGIC = bytes.fromhex("00414242")


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        fails += 1


def make(record, filler=0xA5):
    """A 1 MiB 'partition' of a known filler, with these eight bytes at offset 864."""
    blob = bytearray([filler]) * (1 << 20)
    blob[864:872] = record
    open(dev, "wb").write(blob)


def rec(a, b, magic=MAGIC, last=0):
    def byte(s):
        p, t, ok = s
        return p | t << 4 | ok << 7
    return magic + bytes([1, byte(a), byte(b), last])


def slots():
    b = open(dev, "rb").read()
    r = b[864:872]
    untouched = all(x == 0xA5 for x in b[:864]) and all(x == 0xA5 for x in b[872:])
    def un(v):
        return (v & 15, v >> 4 & 7, v >> 7)
    return r[:4] == MAGIC, un(r[5]), un(r[6]), untouched


def run(slot, *args, extra=None, timeout=60):
    env = dict(os.environ, SLOTCTL_DEVICE=dev, SLOTCTL_SLOT=slot)
    if extra:
        env.update(extra)
    p = subprocess.run([BIN, *args], env=env, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


# ---- show
make(rec((15, 0, 1), (14, 0, 1)))
code, out, _ = run("a", "show")
check("show: the device's record as it is today", code == 0 and "running=a" in out and "record=valid" in out
      and "a: priority=15 tries=0 successful=1" in out and "b: priority=14 tries=0 successful=1" in out, out)

# ---- confirm
before = open(dev, "rb").read()
code, _, _ = run("a", "confirm")
check("confirm when already so: nothing is written", code == 0 and open(dev, "rb").read() == before)
make(rec((15, 2, 0), (14, 0, 1)))
code, _, err = run("a", "confirm")
check("confirm on a slot on trial: successful, tries 0, the other unchanged",
      code == 0 and slots() == (True, (15, 0, 1), (14, 0, 1), True), str(slots()))
make(rec((0, 0, 0), (14, 0, 1)))
code, _, _ = run("a", "confirm")
check("confirm on a slot marked unusable (started as a last resort): preferred again",
      code == 0 and slots() == (True, (15, 0, 1), (14, 0, 1), True), str(slots()))
make(rec((15, 2, 0), (0, 0, 0)))
code, _, _ = run("a", "confirm")
check("confirm when the other slot is at priority 0: it is lifted to 1",
      code == 0 and slots() == (True, (15, 0, 1), (1, 0, 0), True), str(slots()))
make(rec((14, 0, 1), (15, 0, 1)))
code, _, _ = run("a", "confirm")
check("confirm on the slot that is behind: it becomes preferred, the other goes behind",
      code == 0 and slots() == (True, (15, 0, 1), (14, 0, 1), True), str(slots()))
make(b"\xa5" * 8)
code, _, _ = run("b", "confirm")
check("confirm with no valid record: a fresh one, running slot good, the other parked (priority 1, never 0)",
      code == 0 and slots() == (True, (1, 0, 0), (15, 0, 1), True), str(slots()))

# ---- try
make(rec((15, 0, 1), (14, 0, 1)))
code, _, _ = run("a", "try", "b", "2")
check("try b 2 from a: b preferred on trial, a behind and still successful",
      code == 0 and slots() == (True, (14, 0, 1), (15, 2, 0), True), str(slots()))
make(rec((15, 0, 1), (0, 0, 0)))
code, _, _ = run("a", "try", "b", "3")
check("try on a slot that was unusable", code == 0 and slots() == (True, (14, 0, 1), (15, 3, 0), True), str(slots()))
make(rec((15, 0, 1), (14, 0, 1)))
before = open(dev, "rb").read()
for label, slot, args in (("the running slot itself", "a", ("try", "a", "2")), ("0 tries", "a", ("try", "b", "0")),
                          ("8 tries", "a", ("try", "b", "8")), ("a slot called c", "a", ("try", "c", "2")),
                          ("no arguments", "a", ()), ("an unknown word", "a", ("erase",))):
    code, _, _ = run(slot, *args)
    check(f"refused: {label}", code != 0 and open(dev, "rb").read() == before)
make(rec((15, 2, 0), (14, 0, 1)))
before = open(dev, "rb").read()
code, _, err = run("a", "try", "b", "2")
check("refused: try while the running slot is itself on trial", code != 0 and open(dev, "rb").read() == before, err)
make(b"\x00" * 8)
before = open(dev, "rb").read()
code, _, _ = run("a", "try", "b", "2")
check("refused: try with no valid record", code != 0 and open(dev, "rb").read() == before)
code, _, _ = run("a", "show", extra={"SLOTCTL_DEVICE": os.path.join(d, "nothing")})
check("a device that is not there: an error, no crash", code != 0)

# ---- watch
state = os.path.join(d, "stream")
reached = os.path.join(d, "reached")
marker = os.path.join(d, "restarted")
restart = {"SLOTCTL_RESTART": f"touch {marker}"}
make(rec((15, 0, 1), (14, 0, 1)))
t = time.time()
code, _, err = run("a", "watch", state, reached, "8", extra=restart)
check("watch on a slot already successful: returns at once, nothing restarted",
      code == 0 and time.time() - t < 2 and not os.path.exists(marker), err)

make(rec((14, 0, 1), (15, 1, 0)))
t = time.time()
code, _, err = run("b", "watch", state, reached, "8", extra=restart)
check("watch on a trial with nothing working: restarts after its time, record untouched",
      os.path.exists(marker) and 7 <= time.time() - t <= 12 and slots() == (True, (14, 0, 1), (15, 1, 0), True), err[-200:])
os.remove(marker)

# picture and address, but nobody has logged in: not enough
open(state, "w").write("clients=0\nvideo=1\n")
p = subprocess.Popen([BIN, "watch", state, reached, "30"], env=dict(os.environ, SLOTCTL_DEVICE=dev, SLOTCTL_SLOT="b", **restart),
                     stderr=subprocess.PIPE, text=True)
keep = time.time()
while time.time() - keep < 24:
    open(state, "w").write("clients=0\nvideo=1\n")
    time.sleep(1)
check("picture and address but no login yet: not confirmed after 24 s",
      p.poll() is None and slots()[2] == (15, 1, 0), str(slots()))
open(reached, "w").close()
t = time.time()
while p.poll() is None and time.time() - t < 30:
    open(state, "w").write("clients=0\nvideo=1\n")
    time.sleep(1)
took = time.time() - t
check("then a login, with its time almost up: confirmed twenty seconds later all the same, no restart",
      p.poll() == 0 and 18 <= took <= 26 and slots() == (True, (14, 0, 1), (15, 0, 1), True) and not os.path.exists(marker),
      f"exit {p.poll()} after {took:.0f} s, {slots()}, {p.stderr.read()[-200:]}")

src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'native', 'slotctl.c')).read() if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'native', 'slotctl.c')) else ''
if src:
    body = src[src.index('static int watch('):src.index('int main(')]
    check("the watch counts its time on the forward-only clock (no time() in it)", 'time(NULL)' not in body)
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
