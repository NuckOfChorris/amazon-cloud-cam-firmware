#!/usr/bin/env python3
"""Test of reset and claim on the Pi: checked host builds of keyd and speakd,
a named pipe standing in for the button, and the claim's encryption done by
PyNaCl inside the test Home Assistant container (the library Home Assistant
uses), through claim_client.py.

    pi_claim_test.py [<keyd-host> [<speakd-host>]]

Every login in here is made up for the test. Takes about two minutes (the
ten-second hold and a 20-second claim window are waited out for real).
"""
import hashlib
import os
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import time

KEYD = sys.argv[1] if len(sys.argv) > 1 else "/tmp/keyd-host"
SPEAKD = sys.argv[2] if len(sys.argv) > 2 else "/tmp/speakd-host"
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18556
BASE = f"http://127.0.0.1:{PORT}"
T = "/tmp/claimtest"
WINDOW_S = 20
fails = 0


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        fails += 1


def client(*args):
    """Run claim_client.py inside the container; returns (status, body)."""
    out = subprocess.run(["docker", "exec", "-i", "ha-test", "python3", "-", *args],
                         stdin=open(os.path.join(HERE, "claim_client.py")), capture_output=True, text=True, timeout=60)
    line = (out.stdout.strip().splitlines() or ["0 " + out.stderr.strip()[-200:]])[-1]
    status, _, body = line.partition(" ")
    return int(status) if status.isdigit() else 0, body


shutil.rmtree(T, ignore_errors=True)
for d in ("settings", "state", "own"):
    os.makedirs(os.path.join(T, d))
pwfile = os.path.join(T, "rtsp.conf")
request = os.path.join(T, "state", "claim-request")
OLD_PW = "old-" + secrets.token_urlsafe(9)
open(pwfile, "w").write("cam:" + hashlib.md5(f"cam:cloudcam:{OLD_PW}".encode()).hexdigest() + "\n")
for name in ("speaker-volume", "mic-volume", "night-vision", "status-light", "echo-cancel"):
    open(os.path.join(T, "settings", name), "w").write("1\n")
open(os.path.join(T, "unit.info"), "w").write("id=a0b1c2d3e4f5\nname=cloudcam-test01\nfirmware=benchtest\n")
open(os.path.join(T, "fake-speak"), "w").write("#!/bin/sh\ncat > /dev/null\n")
os.chmod(os.path.join(T, "fake-speak"), 0o755)
# what keyd runs after a reset or a claim: start the control service again, so it reads the login anew
restart = os.path.join(T, "restart.sh")
open(restart, "w").write(f"""#!/bin/sh
echo restart >> {T}/restarts
echo "$KEYD_EVENT" >> {T}/events
pkill -f "speakd-host {PORT} " 2>/dev/null
sleep 0.5
{SPEAKD} {PORT} {pwfile} 0 {T}/fake-speak {T}/settings {T}/unit.info 18554 {T}/state/stream {T}/own 2>> {T}/speakd.log &
""")
os.chmod(restart, 0o755)
fifo = os.path.join(T, "button")
os.mkfifo(fifo)
button = os.open(fifo, os.O_RDWR)          # keeps the pipe open at both ends, like a device that is always there


def key(value):
    os.write(button, struct.pack("llHHi", 0, 0, 1, 0x198, value))     # EV_KEY, some key code, 1 down / 0 up


def flag(name):
    return os.path.exists(os.path.join(T, "own", name))


def wait(cond, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


klog = open(os.path.join(T, "keyd.log"), "w")
keyd = subprocess.Popen([KEYD, fifo, pwfile, os.path.join(T, "settings"), request, str(os.getuid()),
                         os.path.join(T, "own"), restart, str(WINDOW_S)], stderr=klog)
subprocess.run(["sh", restart])
os.remove(os.path.join(T, "restarts"))
time.sleep(1.5)
try:
    # ---- a camera that has its login
    check("claimed at the start: no flags", not flag("unclaimed") and not flag("window") and not flag("holding"))
    s, b = client("get", BASE)
    check("GET /claim says claimed, gives no key", s == 200 and '"unclaimed": false' in b and '"key": ""' in b, f"{s} {b}")
    check("the old login works", client("login", BASE, "cam", OLD_PW)[0] == 200)
    s, b = client("claim", BASE, "hass", "a-new-password-123")
    check("a claim on a claimed camera is refused (409)", s == 409, f"{s} {b}")
    key(1); time.sleep(0.3); key(0); time.sleep(0.6)
    check("a brief press on a claimed camera opens nothing", not flag("window"))
    open(request, "w").write("evil:" + "0" * 32 + "\n")
    check("a request file on a claimed camera is deleted", wait(lambda: not os.path.exists(request), 2))
    check("  and the login is untouched", client("login", BASE, "cam", OLD_PW)[0] == 200)

    # ---- the hold
    key(1)
    check("held two seconds: 'holding' appears", wait(lambda: flag("holding"), 3.5) and os.path.exists(pwfile))
    time.sleep(2)
    key(0)
    check("released at about four seconds: no reset", wait(lambda: not flag("holding"), 1.5) and os.path.exists(pwfile)
          and not flag("unclaimed"))
    key(1)
    check("held ten seconds: the login is gone", wait(lambda: not os.path.exists(pwfile), 12))
    key(0)
    left = sorted(os.listdir(os.path.join(T, "settings")))
    check("  the four settings are gone, the echo canceller's switch stays", left == ["echo-cancel"], str(left))
    check("  unclaimed, open to a claim, not 'holding'",
          wait(lambda: flag("unclaimed") and flag("window") and not flag("holding"), 5))
    check("  the services were started again", wait(lambda: os.path.exists(os.path.join(T, "restarts")), 3))
    time.sleep(1.5)
    check("  the old login no longer works", client("login", BASE, "cam", OLD_PW)[0] == 401)
    s, b = client("get", BASE)
    check("GET /claim: unclaimed, window open, a 64-digit key",
          s == 200 and '"unclaimed": true' in b and '"window": true' in b and len(b.split('"key": "')[1].split('"')[0]) == 64, f"{s} {b}")

    # ---- the window runs out
    check(f"after {WINDOW_S} s the window closes by itself", wait(lambda: not flag("window"), WINDOW_S + 3))
    s, b = client("claim", BASE, "hass", "a-new-password-123")
    check("a claim with the window closed is refused (403, press the button)", s == 403 and "button" in b, f"{s} {b}")
    open(request, "w").write("evil:" + "0" * 32 + "\n")
    check("a request file with the window closed is deleted, nothing installed",
          wait(lambda: not os.path.exists(request), 2) and not os.path.exists(pwfile))

    # ---- a brief press opens it; what must not get through
    key(1); time.sleep(0.3); key(0)
    check("a brief press on an unclaimed camera opens the window", wait(lambda: flag("window"), 2))
    s, b = client("wrongkey", BASE, "hass", "a-new-password-123")
    check("encrypted to another key: refused (400)", s == 400 and not os.path.exists(pwfile), f"{s} {b}")
    for label, body in (("empty lines", "\\n\\n\\n"), ("not hexadecimal", "zz\\nzz\\nzz\\n"), ("one line only", "00ff"),
                        ("short key", "00" * 31 + "\\n" + "00" * 24 + "\\n" + "00" * 40 + "\\n"),
                        ("all zeros of the right lengths", "00" * 32 + "\\n" + "00" * 24 + "\\n" + "00" * 40 + "\\n")):
        s, b = client("raw", BASE, body)
        check(f"malformed body ({label}): refused (400)", s == 400 and not os.path.exists(pwfile), f"{s} {b}")
    for label, user, pw in (("capital letters and a space in the name", "Bad User", "a-new-password-123"),
                            ("a colon in the name", "a:b", "a-new-password-123"), ("an empty name", "", "a-new-password-123"),
                            ("a name of 33", "u" * 33, "a-new-password-123"), ("a password of 7", "hass", "1234567"),
                            ("a password of 129", "hass", "p" * 129), ("a password with a control character", "hass", "abc\tdefgh")):
        s, b = client("claim", BASE, user, pw)
        check(f"a claim with {label}: refused (400)", s == 400 and not os.path.exists(pwfile) and not os.path.exists(request),
              f"{s} {b}")
    os.symlink("/etc/hostname", request)
    check("a symbolic link as the request file is removed, nothing installed",
          wait(lambda: not os.path.lexists(request), 2) and not os.path.exists(pwfile))
    for label, text in (("no line end", "hass:" + "a" * 32), ("capital hex digits", "hass:" + "A" * 32 + "\n"),
                        ("31 digits", "hass:" + "a" * 31 + "\n"), ("two lines", "hass:" + "a" * 32 + "\nx\n"),
                        ("a slash in the name", "../x:" + "a" * 32 + "\n")):
        open(request, "w").write(text)
        check(f"a request file with {label} is thrown away",
              wait(lambda: not os.path.exists(request), 2) and not os.path.exists(pwfile))

    # ---- the real thing
    NEW_PW = secrets.token_urlsafe(32)
    restarts_before = len(open(os.path.join(T, "restarts")).read().split())
    s, b = client("claim", BASE, "hass", NEW_PW)
    check("a proper claim is accepted (200)", s == 200 and '"claimed": true' in b, f"{s} {b}")
    check("  the login is installed within two seconds", wait(lambda: os.path.exists(pwfile), 2))
    line = open(pwfile).read() if os.path.exists(pwfile) else ""
    check("  as 'hass:' and the right hash, readable by its owner only",
          line == "hass:" + hashlib.md5(f"hass:cloudcam:{NEW_PW}".encode()).hexdigest() + "\n"
          and oct(os.stat(pwfile).st_mode & 0o777) == "0o600", oct(os.stat(pwfile).st_mode & 0o777) if line else "no file")
    check("  the password itself is in no file of the test directory",
          NEW_PW.encode() not in b"".join(open(os.path.join(dp, f), "rb").read() for dp, _, fs in os.walk(T)
                                          for f in fs if f != "button"))
    check("  flags: claimed, window closed", wait(lambda: not flag("unclaimed") and not flag("window"), 2))
    check("  the services were started again",
          wait(lambda: len(open(os.path.join(T, "restarts")).read().split()) == restarts_before + 1, 3))
    time.sleep(1.5)
    check("  the new login works", client("login", BASE, "hass", NEW_PW)[0] == 200)
    check("  a wrong password does not", client("login", BASE, "hass", NEW_PW + "x")[0] == 401)
    check("  the old login does not", client("login", BASE, "cam", OLD_PW)[0] == 401)
    s, b = client("claim", BASE, "other", "another-password-1")
    check("a second claim is refused (409)", s == 409, f"{s} {b}")

    # ---- a login taken away by other means is noticed
    os.remove(pwfile)
    check("login file removed by hand: the camera turns unclaimed", wait(lambda: flag("unclaimed"), 2))
    open(pwfile, "w").write(line)
    check("  and put back: claimed again", wait(lambda: not flag("unclaimed"), 2))

    # ---- the marks of a press, and three presses (maintenance access)
    check("the marks of the earlier presses end by themselves",
          wait(lambda: not flag("pressed") and not flag("ssh") and not flag("ack"), 2 * WINDOW_S + 3))
    key(1); time.sleep(0.2); key(0)
    check("a brief press on a claimed camera: 'pressed' appears", wait(lambda: flag("pressed"), 1))
    check("  one press is not maintenance access", not flag("ssh") and not flag("ack"))
    check(f"  'pressed' ends by itself after {WINDOW_S} s", not wait(lambda: not flag("pressed"), WINDOW_S - 3) and
          wait(lambda: not flag("pressed"), 6))
    key(1); time.sleep(0.2); key(0); time.sleep(0.3); key(1); time.sleep(0.2); key(0)
    time.sleep(3.5)
    key(1); time.sleep(0.2); key(0)
    check("two presses, a pause of three and a half seconds and a third: no maintenance access",
          not wait(lambda: flag("ssh"), 1))
    time.sleep(3.2)
    for _ in range(3):
        key(1); time.sleep(0.2); key(0); time.sleep(0.3)
    check("three presses within three seconds: 'ssh' and 'ack' appear", wait(lambda: flag("ssh") and flag("ack"), 1))
    check("  'ack' ends after three seconds", not wait(lambda: not flag("ack"), 1.5) and wait(lambda: not flag("ack"), 3))
    check("  'ssh' is still there", flag("ssh"))
    check(f"  'ssh' ends by itself after {2 * WINDOW_S} s (in the image: an hour)",
          not wait(lambda: not flag("ssh"), 2 * WINDOW_S - 8) and wait(lambda: not flag("ssh"), 8))
    check("  the login was not touched by any of this", client("login", BASE, "hass", NEW_PW)[0] == 200)
    wait(lambda: not flag("pressed"), WINDOW_S + 2)
    # ---- five presses (set-up mode)
    for _ in range(5):
        key(1); time.sleep(0.15); key(0); time.sleep(0.25)
    check("five presses within five seconds: 'setup' and 'ack' appear", wait(lambda: flag("setup") and flag("ack"), 1))
    check("  the maintenance access that the third of them switched on is taken back", not flag("ssh"))
    wait(lambda: not flag("pressed") and not flag("ack"), WINDOW_S + 4)
    check("  'setup' stays (until the restart it asks for)", flag("setup"))
    check("  the login was not touched", client("login", BASE, "hass", NEW_PW)[0] == 200)
    events = open(os.path.join(T, "events")).read().split()
    check("the restart script was told what happened each time: a reset or a claim, nothing else",
          "reset" in events and "claim" in events and set(events) == {"reset", "claim"}, str(events))
    key(1); time.sleep(2.6); key(0)
    check("a hold of two and a half seconds is not a brief press", not wait(lambda: flag("pressed"), 0.8))
    check("keyd still running", keyd.poll() is None)
finally:
    keyd.send_signal(signal.SIGTERM)
    subprocess.run(["pkill", "-f", f"speakd-host {PORT} "])
    klog.close()
logs = open(os.path.join(T, "keyd.log")).read() + open(os.path.join(T, "speakd.log")).read()
check("no report from the checker in either program's messages", "runtime error" not in logs, logs[-400:])
print("--- keyd's messages:")
print(open(os.path.join(T, "keyd.log")).read().strip())
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
