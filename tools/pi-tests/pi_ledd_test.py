#!/usr/bin/env python3
"""Test of native/ledd.c on the Pi: a checked host build, with plain files
standing in for the light chip's sysfs files and for the stream's state file.

    pi_ledd_test.py <path to ledd-host>

Takes about a minute and a half (a fault has to last ten seconds before the
light may show it, and that is tested for real).
"""
import os
import subprocess
import sys
import tempfile
import threading
import time

fails = 0


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""))
    if not ok:
        fails += 1


binary = sys.argv[1] if len(sys.argv) > 1 else "/tmp/ledd-host"
d = tempfile.mkdtemp()
leds, state_dir, settings = (os.path.join(d, n) for n in ("leds", "state", "settings"))
for n in ("R", "G", "B"):
    os.makedirs(os.path.join(leds, n))
    open(os.path.join(leds, n, "brightness"), "w").write("untouched\n")
os.makedirs(state_dir)
os.makedirs(settings)
pattern = os.path.join(d, "led_pattern")
open(pattern, "w").write("untouched\n")
state = os.path.join(state_dir, "stream")

content = {"text": None}        # what the stand-in for rtspserve writes every second; None: nothing


def writer():
    while content["text"] != "stop":
        if content["text"] is not None:
            open(state + ".new", "w").write(content["text"])
            os.replace(state + ".new", state)
        time.sleep(1)


def light():
    def rd(p):
        # ledd writes over the start of the file, as one does with sysfs; a plain
        # file keeps what was behind it, so only the first line counts here
        try:
            return (open(p).read().splitlines() or [""])[0].strip()
        except OSError:
            return "?"
    return (rd(pattern), rd(os.path.join(leds, "R", "brightness")), rd(os.path.join(leds, "G", "brightness")),
            rd(os.path.join(leds, "B", "brightness")))


def wait_for(want, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if light() == want:
            return True
        time.sleep(0.1)
    return False


threading.Thread(target=writer, daemon=True).start()
log = open(os.path.join(d, "ledd.log"), "w")
setup_file = os.path.join(d, "setup-mode")
proc = subprocess.Popen([binary, state, settings, leds, pattern], stderr=log, env=dict(os.environ, LEDD_SETUP_FILE=setup_file))
try:
    time.sleep(3)
    check("no state yet: the light is left as the bootloader set it", light() == ("untouched",) * 4, str(light()))

    content["text"] = "clients=0\nvideo=1\n"
    check("working, nobody watching: program stopped, all dark", wait_for(("0", "0", "0", "0"), 4), str(light()))

    content["text"] = "clients=1\nvideo=1\n"
    check("one viewer: steady blue at 40", wait_for(("0", "0", "0", "40"), 4), str(light()))

    open(os.path.join(settings, "status-light"), "w").write("0\n")
    check("setting status-light 0: dark although the stream is in use", wait_for(("0", "0", "0", "0"), 4), str(light()))
    open(os.path.join(settings, "status-light"), "w").write("1\n")
    check("setting back to 1: blue again", wait_for(("0", "0", "0", "40"), 4), str(light()))

    open(os.path.join(state_dir, "identify"), "w").close()
    seen = set()
    end = time.time() + 3
    while time.time() < end:
        seen.add(light()[1:])
        time.sleep(0.05)
    check("identify: all three colours on and off together", {("90", "90", "90"), ("0", "0", "0")} <= seen, str(seen))
    check("after ten seconds: back to steady blue", wait_for(("0", "0", "0", "40"), 12), str(light()))

    content["text"] = "clients=1\nvideo=0\n"
    time.sleep(6)
    check("no picture for six seconds: no change yet", light() == ("0", "0", "0", "40"), str(light()))
    check("no picture for more than ten seconds: the fault program, levels at 0", wait_for(("3", "0", "0", "0"), 8), str(light()))

    content["text"] = "clients=2\nvideo=1\n"
    check("picture back: steady blue again", wait_for(("0", "0", "0", "40"), 4), str(light()))

    content["text"] = "clients=0\nvideo=1\n"
    check("viewers gone: dark", wait_for(("0", "0", "0", "0"), 4), str(light()))

    # set-up mode (native/setup-init.sh leaves a file): Amazon's "set me up" program
    open(setup_file, "w").write("asked\n")
    end = time.time() + 4
    while time.time() < end and light()[0] != "2":
        time.sleep(0.1)
    check("set-up mode: the 'set me up' program runs", light()[0] == "2", str(light()))
    os.remove(setup_file)
    check("set-up mode over: dark again", wait_for(("0", "0", "0", "0"), 4), str(light()))

    # the lamp and privacy (settings "light", "light-colour", "privacy")
    def setting(name, value):
        open(os.path.join(settings, name), "w").write(f"{value}\n")

    setting("light-colour", 0x402000)
    setting("light", 1)
    check("lamp on: its colour, steady", wait_for(("0", "64", "32", "0"), 4), str(light()))
    setting("light-colour", 0x000030)
    check("another colour while it is on", wait_for(("0", "0", "0", "48"), 4), str(light()))
    content["text"] = "clients=1\nvideo=1\n"
    time.sleep(2.5)
    check("a viewer does not change the lamp", light() == ("0", "0", "0", "48"), str(light()))
    setting("privacy", 1)
    content["text"] = None                      # with privacy on there is no stream program
    check("privacy: steady red at 40, whatever the lamp says", wait_for(("0", "40", "0", "0"), 4), str(light()))
    time.sleep(14)
    check("privacy and no stream program for 14 s: still red, not a fault", light() == ("0", "40", "0", "0"), str(light()))
    setting("privacy", 0)
    content["text"] = "clients=0\nvideo=1\n"
    check("privacy off and the picture back: the lamp again", wait_for(("0", "0", "0", "48"), 6), str(light()))
    setting("light", 0)
    check("lamp off: dark", wait_for(("0", "0", "0", "0"), 4), str(light()))
    setting("light-colour", "rubbish")
    setting("light", 1)
    check("a colour that is not a number: white", wait_for(("0", "255", "255", "255"), 4), str(light()))
    setting("light", 0)
    check("lamp off again: dark", wait_for(("0", "0", "0", "0"), 4), str(light()))

    content["text"] = None                      # the stream program stops reporting
    time.sleep(10)
    check("state file ten seconds old: no change yet", light() == ("0", "0", "0", "0"), str(light()))
    check("state file stale for longer: the fault program", wait_for(("3", "0", "0", "0"), 12), str(light()))
    check("still running", proc.poll() is None)
finally:
    content["text"] = "stop"
    proc.kill()
    proc.wait()
    log.close()
text = open(os.path.join(d, "ledd.log")).read()
check("no report from the checker", "runtime error" not in text, text[-300:])
print("--- its messages:")
print(text.strip())
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
