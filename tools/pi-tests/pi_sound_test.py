#!/usr/bin/env python3
"""Test of sound against picture in native/rtspserve.c, on the Pi: the checked
host build, fed a made-up stream in which, as on the camera, a sound box
arrives about 0.3 s before the picture frame of the same moment. The client
is tools/rtsp_check.py, expected beside this file.

    pi_sound_test.py [<rtspserve-host>]

What is tested: sound is held until the picture of its moment has been
sent, so that the two arrive together; it is not held for ever when the
picture stops; and the setting "sound-advance" moves the sound's time
stamps earlier by that many milliseconds. About a minute.

The time stamps are made so that the advance can be read from them: frames
are 3000 ticks apart and sound packets 5400 (of the 90 kHz clock), both
counted from 0, so any sound time minus any frame time is a multiple of 600
ticks, less the advance.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time

RTSPSERVE = sys.argv[1] if len(sys.argv) > 1 else "/tmp/rtspserve-host"
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18581
T = "/tmp/soundtest"
PW = "only-for-this-test"
CODE = b"\0\0\0\1"
SPS = bytes([0x67, 0x4D, 0x40, 0x29]) + bytes(range(10, 22))
PPS = bytes([0x68, 0xEE, 0x3C, 0x80])
LEAD_FRAMES = 9             # the sound is this many frames (0.3 s) ahead of the picture that arrives with it
fails = 0


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        fails += 1


def picture(n):
    key = n % 30 == 0
    body = bytes([0x65 if key else 0x41]) + bytes((n * 7 + i) % 250 + 2 for i in range(600))
    payload = b"".join(CODE + u for u in (([SPS, PPS] if key else []) + [body]))
    return struct.pack(">I4sIHHIQ", 28 + len(payload), b"qbox", 0, 2, 0, 0, n * 3000) + payload


def sound(k):
    data = bytes((k + i) % 251 for i in range(120))
    payload = struct.pack(">II", len(data), 0) + data
    return struct.pack(">I4sIHHIQ", 28 + len(payload), b"qbox", 0, 0x18, 8, 0, k * 5400) + payload


feeding = {"picture": True, "stop": False}


def feeder(server):
    """At the moment m (in frames, 30 a second) the frame of m - LEAD_FRAMES arrives, and the sound of m."""
    start = time.time()
    m = 0
    sent_sound = 0
    while not feeding["stop"]:
        try:
            if feeding["picture"] and m >= LEAD_FRAMES:
                server.stdin.write(picture(m - LEAD_FRAMES))
            while sent_sound * 5400 <= m * 3000:
                server.stdin.write(sound(sent_sound))
                sent_sound += 1
            server.stdin.flush()
        except OSError:
            return
        m += 1
        time.sleep(max(0, start + m / 30 - time.time()))


def client(seconds, name):
    out = f"{T}/{name}.json"
    if os.path.exists(out):
        os.remove(out)
    args = [sys.executable, os.path.join(HERE, "rtsp_check.py"), "127.0.0.1", "--port", str(PORT), "--user", "cam",
            "--seconds", str(seconds), "--times", out]
    r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, RTSP_PASSWORD=PW), timeout=seconds + 40)
    text = r.stdout + r.stderr
    m = re.search(r"are (\d+) ms apart", text)
    times = json.load(open(out)) if os.path.exists(out) else {"video": [], "audio": []}
    return text, (int(m.group(1)) if m else -1), times


def advance_seen(times):
    """The advance, modulo 6.67 ms (600 ticks), read from one sound time and one frame time."""
    ticks = round((times["audio"][-1] - times["video"][-1]) * 90000)
    return (-ticks) % 600


def setting(value):
    path = f"{T}/settings/sound-advance"
    if value is None:
        if os.path.exists(path):
            os.remove(path)
    else:
        open(path, "w").write(f"{value}\n")
    time.sleep(1.6)             # it is read once a second


shutil.rmtree(T, ignore_errors=True)
os.makedirs(f"{T}/state")
os.makedirs(f"{T}/settings")
open(f"{T}/test.conf", "w").write("cam:" + hashlib.md5(f"cam:cloudcam:{PW}".encode()).hexdigest() + "\n")
server = subprocess.Popen([RTSPSERVE, str(PORT), f"{T}/test.conf", "0", "/bin/true", "no-hold-back"], stdin=subprocess.PIPE,
                          stderr=open(f"{T}/rtspserve.log", "w"),
                          env=dict(os.environ, STREAM_STATE=f"{T}/state/stream", STREAM_SETTINGS=f"{T}/settings"))
threading.Thread(target=feeder, args=(server,), daemon=True).start()
try:
    time.sleep(2.5)
    text, apart, times = client(8, "a")
    check("sound that arrives 0.3 s before its picture is held: the two are within 0.1 s of each other at the client",
          0 <= apart <= 100, text[-500:])
    check("  nothing missing or out of order in either", "packets missing or out of order: 0" in text and
          "sound packets missing or out of order: 0" in text, text[-500:])
    check("  the sound flows: about 16 packets a second", 100 <= len(times["audio"]) <= 150, str(len(times["audio"])))
    steps = {round((b - a) * 1000) for a, b in zip(times["audio"], times["audio"][1:])}
    check("  its time stamps are 60 ms apart, every one", steps == {60}, str(steps))
    check("without a setting the sound's time stamps are 90 ms earlier (8100 ticks: seen as 300, the rest of 600)",
          advance_seen(times) == 300, str(advance_seen(times)))
    setting(0)
    text, apart, times = client(5, "b")
    check("sound-advance 0: the time stamps as the chip made them", advance_seen(times) == 0 and 0 <= apart <= 100,
          f"{advance_seen(times)} {apart}")
    setting(5)
    text, apart, times = client(5, "c")
    check("sound-advance 5: five milliseconds earlier (450 ticks)", advance_seen(times) == 450, str(advance_seen(times)))
    setting(9999)
    text, apart, times = client(5, "d")
    check("a setting out of range counts as none: 90 ms", advance_seen(times) == 300, str(advance_seen(times)))
    setting(None)

    # ---- the picture stops: the sound must not wait for it for ever
    feeding["picture"] = False
    time.sleep(1.5)
    t0 = time.time()
    args = [sys.executable, os.path.join(HERE, "rtsp_check.py"), "127.0.0.1", "--port", str(PORT), "--user", "cam",
            "--seconds", "6", "--times", f"{T}/e.json"]
    r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, RTSP_PASSWORD=PW), timeout=60)
    text = r.stdout + r.stderr
    # (a client that asked for the picture is sent no sound before its first key frame, so nothing is expected to
    # arrive here; what matters is that the server neither stops nor piles the sound up)
    check("with the picture stopped the server carries on", server.poll() is None, text[-300:])
    feeding["picture"] = True
    time.sleep(2.5)
    text, apart, times = client(6, "f")
    check("the picture back: sound and picture together again, sound flowing", 0 <= apart <= 100 and len(times["audio"]) >= 70,
          f"{apart} {len(times['audio'])} {text[-300:]}")
    check("rtspserve still running", server.poll() is None)
finally:
    feeding["stop"] = True
    time.sleep(0.2)
    server.kill()
    server.wait()
log = open(f"{T}/rtspserve.log").read()
check("no report from the checker", "runtime error" not in log, log[-300:])
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
