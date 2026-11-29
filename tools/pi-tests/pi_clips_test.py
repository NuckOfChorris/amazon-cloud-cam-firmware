#!/usr/bin/env python3
"""Test of the clips of motion, on the Pi: the checked host builds of
rtspserve (which records them) and speakd (which lists them and hands them
out), with a made-up stream in the video chip's framing.

    pi_clips_test.py [<rtspserve-host> [<speakd-host>]]

The stream is made here: every tenth frame a key frame with its parameter
sets, every frame's bytes known, so that what a clip must hold can be worked
out exactly. The login is made up for the test. About a minute and a half.
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request

RTSPSERVE = sys.argv[1] if len(sys.argv) > 1 else "/tmp/rtspserve-host"
SPEAKD = sys.argv[2] if len(sys.argv) > 2 else "/tmp/speakd-host"
PORT = 18561
BASE = f"http://127.0.0.1:{PORT}"
T = "/tmp/clipstest"
PW = "only-for-this-test"
CODE = b"\0\0\0\1"
SPS = bytes([0x67, 0x4D, 0x40, 0x29]) + bytes(range(10, 22))
PPS = bytes([0x68, 0xEE, 0x3C, 0x80])
GOP = 10
fails = 0


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        fails += 1


def number(n):
    """A frame's number as four bytes none of which is 0 (no start code may appear inside a unit)."""
    return bytes((n // 200 ** k) % 200 + 16 for k in (3, 2, 1, 0))


def frame_units(n, size):
    """The NAL units of frame n: (is key, list of units without start codes)."""
    key = n % GOP == 0
    body = bytes([0x65 if key else 0x41]) + number(n) + bytes((n * 7 + i) % 251 + 1 for i in range(size))
    return key, ([SPS, PPS, body] if key else [body])


def qbox(n, size):
    key, units = frame_units(n, size)
    payload = b"".join(CODE + u for u in units)
    return struct.pack(">I4sIHHIQ", 28 + len(payload), b"qbox", 0, 2, 0, 0, n * 3000) + payload


def in_a_clip(n, size):
    """Frame n as a clip holds it."""
    key, units = frame_units(n, size)
    return b"".join(CODE + u for u in units)


def motion(on):
    tmp = f"{T}/motion/state.new"
    open(tmp, "w").write(f"motion={int(on)}\ncount=1\nchanged=1\nlevel=9\n")
    os.replace(tmp, f"{T}/motion/state")


def clips():
    return sorted(f for f in os.listdir(f"{T}/clips"))


def feed(server, first, count, size, fps=30, during=None):
    """Send frames first..first+count-1 at the given rate; during(n) is called before frame n."""
    for n in range(first, first + count):
        if during:
            during(n)
        server.stdin.write(qbox(n, size))
        server.stdin.flush()
        time.sleep(1 / fps)
    return first + count


def frames_of(data, size):
    """The frame numbers in a clip, read back from the bytes."""
    out = []
    for unit in data.split(CODE)[1:]:
        if unit[0] in (0x65, 0x41) and len(unit) >= 5:
            out.append(sum((unit[1 + i] - 16) * 200 ** (3 - i) for i in range(4)))
    return out


def start_rtspserve(extra_env=None):
    env = dict(os.environ, STREAM_STATE=f"{T}/state/stream", STREAM_KEYFRAME=f"{T}/state/keyframe",
               STREAM_CLIPS=f"{T}/clips", STREAM_MOTION=f"{T}/motion/state", STREAM_SETTINGS=f"{T}/settings")
    env.update(extra_env or {})
    return subprocess.Popen([RTSPSERVE, "18562", f"{T}/test.conf", "0", "/bin/true", "hold-back"], stdin=subprocess.PIPE,
                            stderr=open(f"{T}/rtspserve.log", "a"), env=env)


def call(method, path, body=None, login=True):
    manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    manager.add_password(None, BASE, "cam", PW)
    opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(manager)) if login else urllib.request.build_opener()
    request = urllib.request.Request(BASE + path, data=None if body is None else body.encode(), method=method)
    try:
        with opener.open(request, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


shutil.rmtree(T, ignore_errors=True)
for d in ("settings", "state", "motion", "clips"):
    os.makedirs(f"{T}/{d}")
digest = hashlib.md5(f"cam:cloudcam:{PW}".encode()).hexdigest()
open(f"{T}/test.conf", "w").write(f"cam:{digest}\n")
open(f"{T}/unit.info", "w").write("id=a0b1c2d3e4f5\nname=cloudcam-test01\nfirmware=benchtest\n")
SIZE = 3000
motion(False)
open(f"{T}/clips/1700000000.part", "wb").write(b"left by a restart")
server = start_rtspserve()
speakd = None
try:
    n = feed(server, 0, 25, SIZE)
    check("a clip cut off by an earlier run is cleared away at the start", clips() == [], str(clips()))
    motion(True)
    n = feed(server, n, 30, SIZE)
    check("motion, but recording is not switched on: no clip", clips() == [], str(clips()))
    open(f"{T}/settings/record", "w").write("1\n")
    motion(False)
    n = feed(server, n, 25, SIZE)
    check("recording on, no motion: no clip", clips() == [], str(clips()))

    # motion from frame 87 on: the clip must begin at key frame 80
    motion(True)
    began = time.time()
    n = feed(server, n, 67, SIZE)       # frames 80 to 146
    now = clips()
    check("with motion a clip is being written", len(now) == 1 and now[0].endswith(".part"), str(now))
    motion(False)
    n = feed(server, n, 25, SIZE)       # the motion file is read twice a second
    now = clips()
    check("when the motion ends the clip gets its name", len(now) == 1 and now[0].endswith(".h264"), str(now))
    name = now[0][:-5] if now else "0-0-0"
    start, count, ms = (int(x) for x in name.split("-"))
    data = open(f"{T}/clips/{now[0]}", "rb").read() if now else b""
    got = frames_of(data, SIZE)
    check("the clip begins at the key frame before the motion", got[:1] == [80], str(got[:3]))
    check("the name counts the frames that are in it", count == len(got) and got == list(range(80, 80 + len(got))),
          f"name {count}, file {len(got)}: {got[:3]}..{got[-3:]}")
    check("the clip ends within a second of the motion's end", 147 <= 80 + len(got) <= 147 + 32, str(80 + len(got)))
    check("every byte is the stream's own", data == b"".join(in_a_clip(i, SIZE) for i in got))
    check("the clip starts with the parameter sets", data.startswith(CODE + SPS + CODE + PPS + CODE + b"\x65"))
    check("the name says when it began and how long it is",
          abs(start - began) <= 2 and abs(ms - len(got) * 1000 / 30) < 700, f"{start} vs {began:.0f}; {ms} ms for {len(got)}")
    check("the file is not readable by everybody", oct(os.stat(f"{T}/clips/{now[0]}").st_mode & 0o777) == "0o640")

    # a motion file that has grown old is not motion
    motion(True)
    old = time.time() - 30
    os.utime(f"{T}/motion/state", (old, old))
    n = feed(server, n, 30, SIZE)
    check("an old motion file starts no clip", len(clips()) == 1, str(clips()))

    # the greatest length: a new file at the next key frame
    server.stdin.close()
    server.wait(timeout=10)
    server = start_rtspserve({"STREAM_CLIP_MS": "2000"})
    motion(True)
    n = feed(server, 200, 150, SIZE, during=lambda i: motion(True) if i % 20 == 0 else None)
    motion(False)
    n = feed(server, n, 25, SIZE)
    made = [c for c in clips() if c.endswith(".h264") and c[:-5] != name]
    lengths = [int(c[:-5].split("-")[1]) for c in made]
    check("with a greatest length of two seconds, five seconds of motion make several clips",
          len(made) >= 2 and all(60 <= x <= 80 for x in lengths[:-1]), f"{made}")
    seen = []
    for c in made:
        seen += frames_of(open(f"{T}/clips/{c}", "rb").read(), SIZE)
    check("each begins at a key frame, and together they leave no frame out",
          seen == list(range(seen[0], seen[0] + len(seen))) and all(
              frames_of(open(f"{T}/clips/{c}", "rb").read(), SIZE)[0] % GOP == 0 for c in made), str(seen[:5]))

    # the control service
    log = open(f"{T}/speakd.log", "w")
    speakd = subprocess.Popen(
        [SPEAKD, str(PORT), f"{T}/test.conf", "0", "/bin/true", f"{T}/settings", f"{T}/unit.info", "18554",
         f"{T}/state/stream", f"{T}/keyd", f"{T}/update-in", f"{T}/no-updater", f"{T}/wifi-request", f"{T}/no-wifid",
         f"{T}/motion/state", f"{T}/motion/picture", f"{T}/state/keyframe", f"{T}/clips"], stderr=log)
    time.sleep(1)
    code, text = call("GET", "/clips")
    listing = json.loads(text) if code == 200 else {}
    on_disk = {c[:-5]: os.path.getsize(f"{T}/clips/{c}") for c in clips() if c.endswith(".h264")}
    check("the list names every clip with its size", {c["name"]: c["bytes"] for c in listing.get("clips", [])} == on_disk,
          text[:300].decode(errors="replace"))
    check("and says what they take, the limit and that recording is on",
          listing.get("used") == sum(on_disk.values()) and listing.get("space") == 200 and listing.get("record") is True,
          text[-120:].decode(errors="replace"))
    code, got = call("GET", f"/clips/{name}")
    check("a clip comes back byte for byte", code == 200 and got == data, f"{code}, {len(got)} of {len(data)} bytes")
    check("the list without a login: 401", call("GET", "/clips", login=False)[0] == 401)
    check("a clip without a login: 401", call("GET", f"/clips/{name}", login=False)[0] == 401)
    open(f"{T}/secret", "w").write("not for anybody")
    os.symlink(f"{T}/secret", f"{T}/clips/1-1-1.h264")
    for bad in ("1-1-1", "..%2F..%2Fsecret", "../secret", name + ".h264", name + "x", "1700000000", "a-b-c", "1-2-3-4",
                "1" * 40):
        code, got = call("GET", f"/clips/{bad}")
        check(f"no clip is handed out for {bad[:20]!r}", code == 404 and b"not for" not in got, f"{code} {got[:40]}")
    check("the link is not in the list", "1-1-1" not in [c["name"] for c in json.loads(call("GET", "/clips")[1])["clips"]])
    check("the service still answers while nothing is downloading", call("GET", "/status")[0] == 200)
    check("a clip can be deleted", call("DELETE", f"/clips/{name}")[0] == 200 and not os.path.exists(f"{T}/clips/{name}.h264"))
    check("deleting it again: 404", call("DELETE", f"/clips/{name}")[0] == 404)
    check("deleting without a login: 401", call("DELETE", f"/clips/{made[0][:-5]}", login=False)[0] == 401
          and os.path.exists(f"{T}/clips/{made[0]}"))
    check("recording is a setting", call("GET", "/record") == (200, b"on\n") and call("PUT", "/record", "off")[0] == 200
          and open(f"{T}/settings/record").read().strip() == "0")
    check("so is the room for clips, 20 to 400 MB",
          call("GET", "/record-space") == (200, b"200\n") and call("PUT", "/record-space", "20")[0] == 200
          and call("PUT", "/record-space", "19")[0] == 400 and call("PUT", "/record-space", "401")[0] == 400)
    status = json.loads(call("GET", "/status")[1])
    check("the status shows both", status.get("record") is False and status.get("record_space") == 20, str(status))

    # the ring: 20 MB of room, frames of 60 kB (1.8 MB a second), clips of two seconds
    call("PUT", "/record", "on")
    for c in clips():
        os.remove(f"{T}/clips/{c}")
    BIG = 60000
    motion(True)
    n = feed(server, 1000, 600, BIG, during=lambda i: motion(True) if i % 20 == 0 else None)
    motion(False)
    n = feed(server, n, 25, BIG)
    kept = [c for c in clips() if c.endswith(".h264")]
    total = sum(os.path.getsize(f"{T}/clips/{c}") for c in kept)
    first_kept = frames_of(open(f"{T}/clips/{kept[0]}", "rb").read()[:200], BIG)[0] if kept else -1
    check("36 MB of clips into 20 MB of room: the total stays under the limit",
          kept and total <= 20 * 1024 * 1024, f"{total} bytes in {len(kept)} clips")
    check("the oldest went, the newest are there", first_kept > 1000 and kept == sorted(kept), f"first frame kept {first_kept}")
    check("no half-written file is left", all(c.endswith(".h264") for c in clips()), str(clips()))
finally:
    for p in (server, speakd):
        if p is None:
            continue
        try:
            if p.stdin:
                p.stdin.close()
        except OSError:
            pass
        p.terminate()
        p.wait(timeout=10)
bad = [line for name in ("rtspserve.log", "speakd.log") for line in open(f"{T}/{name}")
       if "runtime error" in line or "Sanitizer" in line or "smashing" in line]
check("nothing from the sanitizer in either log", not bad, "".join(bad)[:300])
print(f"{fails} failed" if fails else "all passed")
sys.exit(1 if fails else 0)
