#!/usr/bin/env python3
"""Test of the second, small picture in native/rtspserve.c, on the Pi: the
checked host build, fed a made-up stream in the video chip's framing that
holds two pictures (stream id 0 at 30 frames a second, stream id 1 at 5) and
boxes of a third id that are nobody's. The client is tools/rtsp_check.py,
expected beside this file.

    pi_second_test.py [<rtspserve-host>]

Every frame says in its bytes which picture it belongs to, so that what a
client was sent can be told apart exactly. About a minute.
"""
import hashlib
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
PORT = 18571
T = "/tmp/secondtest"
PW = "only-for-this-test"
CODE = b"\0\0\0\1"
# the two pictures' parameter sets differ, as the chip's do (profile, then level 4.1 and 3.1)
SPS = {0: bytes([0x67, 0x4D, 0x40, 0x29]) + bytes(range(10, 22)), 1: bytes([0x67, 0x4D, 0x40, 0x1F]) + bytes(range(40, 52))}
PPS = {0: bytes([0x68, 0xEE, 0x3C, 0x80]), 1: bytes([0x68, 0xCE, 0x3C, 0x80])}
MARK = {0: 0xA0, 1: 0xB1, 2: 0xC2}      # the first payload byte of every frame of a picture
fails = 0


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        fails += 1


def qbox(stream, n, key, ticks):
    body = bytes([0x65 if key else 0x41, MARK[stream]]) + bytes((n * 7 + i) % 250 + 2 for i in range(700))
    units = ([SPS.get(stream, SPS[0]), PPS.get(stream, PPS[0])] if key else []) + [body]
    payload = b"".join(CODE + u for u in units)
    return struct.pack(">I4sIHHIQ", 28 + len(payload), b"qbox", 0, 2, stream, 0, ticks) + payload


feeding = {"second": False, "third": True, "stop": False}


def feeder(server):
    n = 0
    start = time.time()
    while not feeding["stop"]:
        ticks = n * 3000
        try:
            server.stdin.write(qbox(0, n, n % 30 == 0, ticks))
            if feeding["second"] and n % 6 == 0:            # five a second, a key frame every two seconds
                server.stdin.write(qbox(1, n, n % 60 == 0, ticks))
            if feeding["third"] and n % 15 == 0:
                server.stdin.write(qbox(2, n, n % 30 == 0, ticks))
            server.stdin.flush()
        except OSError:
            return
        n += 1
        time.sleep(max(0, start + n / 30 - time.time()))


def client(path, seconds, out=None):
    args = [sys.executable, os.path.join(HERE, "rtsp_check.py"), "127.0.0.1", "--port", str(PORT), "--user", "cam",
            "--seconds", str(seconds), "--no-audio"]
    if path:
        args += ["--path", path]
    if out:
        args += ["--out", out]
    r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, RTSP_PASSWORD=PW), timeout=seconds + 40)
    return r.stdout + r.stderr


def frames_in(text):
    m = re.search(r"Stream: \d+ packets, (\d+) frames \((\d+) key frames\)", text)
    return (int(m.group(1)), int(m.group(2))) if m else (-1, -1)


def marks(path):
    """Which pictures' frames a saved stream holds, and which parameter sets."""
    data = open(path, "rb").read()
    units = data.split(CODE)[1:]
    return ({u[1] for u in units if u and u[0] in (0x65, 0x41) and len(u) > 1},
            {bytes(u[:4]) for u in units if u and u[0] == 0x67})


shutil.rmtree(T, ignore_errors=True)
os.makedirs(f"{T}/state")
open(f"{T}/test.conf", "w").write("cam:" + hashlib.md5(f"cam:cloudcam:{PW}".encode()).hexdigest() + "\n")
server = subprocess.Popen([RTSPSERVE, str(PORT), f"{T}/test.conf", "0", "/bin/true", "hold-back"], stdin=subprocess.PIPE,
                          stderr=open(f"{T}/rtspserve.log", "w"),
                          env=dict(os.environ, STREAM_STATE=f"{T}/state/stream", STREAM_KEYFRAME=f"{T}/state/keyframe"))
threading.Thread(target=feeder, args=(server,), daemon=True).start()
try:
    time.sleep(2.5)
    # ---- the second picture is not there
    text = client("sub", 3)
    check("no second picture in the feed: asking for /sub gets 404", "404" in text and frames_in(text) == (-1, -1), text[-400:])
    text = client("", 5, f"{T}/main1.h264")
    f, k = frames_in(text)
    check("the stream is served as ever: about 30 frames a second", 120 <= f <= 160 and k >= 4, text[-400:])
    m, s = marks(f"{T}/main1.h264")
    check("  it holds the stream's frames only (none of the third id's)", m == {MARK[0]}, str(m))

    # ---- the second picture appears
    feeding["second"] = True
    time.sleep(3)
    text = client("sub", 8, f"{T}/sub.h264")
    f, k = frames_in(text)
    check("the second picture at /sub: about 5 frames a second, key frames every two seconds", 30 <= f <= 45 and 3 <= k <= 5,
          text[-500:])
    check("  the client found nothing missing or out of order", "packets missing or out of order: 0" in text, text[-500:])
    m, s = marks(f"{T}/sub.h264")
    check("  it holds the second picture's frames only", m == {MARK[1]}, str(m))
    check("  and the second picture's own parameter sets", s == {SPS[1][:4]}, str(s))
    text = client("", 5, f"{T}/main2.h264")
    f, k = frames_in(text)
    m, s = marks(f"{T}/main2.h264")
    check("the stream beside it: still about 30 a second, its own frames and parameter sets only",
          120 <= f <= 160 and m == {MARK[0]} and s == {SPS[0][:4]}, f"{f} {m} {s}")
    text = client("sub/", 3)
    check("/sub/ with a slash at its end is the second picture too", frames_in(text)[0] >= 8, text[-300:])
    text = client("subway", 3, f"{T}/other.h264")
    m, s = marks(f"{T}/other.h264")
    check("a path that only begins like it (/subway) is the stream", m == {MARK[0]}, str(m))
    key = open(f"{T}/state/keyframe", "rb").read()
    check("the key frame kept for still pictures is the stream's", key.split(CODE)[1][:4] == SPS[0][:4] and
          MARK[1] not in {u[1] for u in key.split(CODE)[1:] if u and u[0] == 0x65}, repr(key[:24]))
    check("the state file says the picture arrives", "video=1" in open(f"{T}/state/stream").read())

    # ---- two clients at once, one of each
    results = {}
    a = threading.Thread(target=lambda: results.update(sub=client("sub", 6, f"{T}/sub2.h264")))
    b = threading.Thread(target=lambda: results.update(main=client("", 6, f"{T}/main3.h264")))
    a.start(); b.start(); a.join(); b.join()
    check("one client of each at the same time: each gets its own picture",
          marks(f"{T}/sub2.h264")[0] == {MARK[1]} and marks(f"{T}/main3.h264")[0] == {MARK[0]} and
          frames_in(results["sub"])[0] >= 20 and frames_in(results["main"])[0] >= 140, str(results)[-400:])

    # ---- it goes away again
    feeding["second"] = False
    time.sleep(6.5)
    text = client("sub", 3)
    check("the second picture gone for more than five seconds: 404 again", "404" in text and frames_in(text) == (-1, -1),
          text[-300:])
    text = client("", 3)
    check("the stream carries on", frames_in(text)[0] >= 70, text[-300:])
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
