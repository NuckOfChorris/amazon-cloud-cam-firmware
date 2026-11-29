#!/usr/bin/env python3
"""Test of the control service's settings of api 7 and 8, on the Pi: the
checked host build of speakd with made-up state files.

    pi_settings_test.py [<speakd-host>]

Picture settings (flip, mirror, bitrate, key-frame distance, frame rate),
privacy, the front light as a lamp, the health figures, the clock, what
/status says about night vision and the light sensor, motion zones and the
snapshot. The login is made up for the test. Under a minute.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

SPEAKD = sys.argv[1] if len(sys.argv) > 1 else "/tmp/speakd-host"
PORT = 18559
BASE = f"http://127.0.0.1:{PORT}"
T = "/tmp/settingstest"
PW = "only-for-this-test"
fails = 0


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        fails += 1


def opener(password=PW):
    manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    manager.add_password(None, BASE, "cam", password)
    return urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(manager))


def call(method, path, body=None, password=PW, login=True):
    """Returns (status, text)."""
    data = None if body is None else body if isinstance(body, bytes) else body.encode()
    request = urllib.request.Request(BASE + path, data=data, method=method)
    try:
        with (opener(password) if login else urllib.request.build_opener()).open(request, timeout=10) as r:
            return r.status, r.read().decode().strip()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode().strip()
    except Exception as e:  # noqa: BLE001
        return 0, repr(e)


def fetch(path, login=True):
    """Returns (status, content type, bytes)."""
    try:
        with (opener() if login else urllib.request.build_opener()).open(BASE + path, timeout=10) as r:
            return r.status, r.headers.get("Content-Type"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type"), e.read()


def status():
    code, text = call("GET", "/status")
    return json.loads(text) if code == 200 else {"error": f"{code} {text}"}


def stored(name):
    try:
        return open(f"{T}/settings/{name}").read().strip()
    except OSError:
        return None


shutil.rmtree(T, ignore_errors=True)
os.makedirs(f"{T}/settings")
os.makedirs(f"{T}/state")
os.makedirs(f"{T}/motion")
digest = hashlib.md5(f"cam:cloudcam:{PW}".encode()).hexdigest()
open(f"{T}/test.conf", "w").write(f"cam:{digest}\n")
open(f"{T}/unit.info", "w").write("id=a0b1c2d3e4f5\nname=cloudcam-test01\nfirmware=benchtest\n")
log = open(f"{T}/speakd.log", "w")
server = subprocess.Popen(
    [SPEAKD, str(PORT), f"{T}/test.conf", "0", "/bin/true", f"{T}/settings", f"{T}/unit.info", "18554",
     f"{T}/state/stream", f"{T}/keyd", f"{T}/update-in", f"{T}/no-updater", f"{T}/wifi-request", f"{T}/no-wifid",
     f"{T}/motion/state", f"{T}/motion/picture", f"{T}/state/keyframe"], stderr=log)
try:
    time.sleep(1)
    code, text = call("GET", "/info")
    info = json.loads(text) if code == 200 else {}
    header = open(os.path.expanduser("~/cloud-cam/native/api-level.h")).read()
    level = int(header.split("#define CONTROL_API ")[1].split()[0])
    check("info says the api level of the header, and it is 8 or more", info.get("api") == level and level >= 8, text)

    s = status()
    check("status: the new settings at what the camera starts with",
          (s.get("flip"), s.get("mirror"), s.get("bitrate"), s.get("key_frame_distance"), s.get("frame_rate"),
           s.get("privacy"), s.get("light"), s.get("light_colour")) == (False, False, 3146, 30, 30, False, False, "ffffff"),
          str(s))
    check("status: no pipeline, so night and the light level are unknown",
          s.get("night", 0) is None and s.get("light_level", 0) is None, str(s))
    check("nothing was stored by asking", os.listdir(f"{T}/settings") == [], str(os.listdir(f"{T}/settings")))

    # the switches
    for path, name in (("/flip", "flip"), ("/mirror", "mirror"), ("/privacy", "privacy"), ("/light", "light")):
        check(f"{path}: off to begin with", call("GET", path) == (200, "off"))
        check(f"{path}: on is stored", call("PUT", path, "on") == (200, "on") and stored(name) == "1", str(stored(name)))
        check(f"{path}: reads back on", call("GET", path) == (200, "on"))
        for bad in ("yes", "1", "", "on off", "onn", "o"):
            code, text = call("PUT", path, bad)
            check(f"{path}: {bad!r} is refused and changes nothing", code == 400 and stored(name) == "1", f"{code} {text}")
        check(f"{path}: off is stored", call("POST", path, "off\n") == (200, "off") and stored(name) == "0")
        check(f"{path}: without a login: 401", call("PUT", path, "on", login=False)[0] == 401 and stored(name) == "0")
        check(f"{path}: with a wrong password: 401", call("PUT", path, "on", password=PW + "x")[0] == 401)

    # the numbers
    for path, name, low, high, start in (("/bitrate", "bitrate", 200, 8000, 3146),
                                         ("/key-frame-distance", "key-frame-distance", 5, 300, 30),
                                         ("/frame-rate", "frame-rate", 1, 30, 30)):
        check(f"{path}: {start} to begin with", call("GET", path) == (200, str(start)))
        for good in (low, high, (low + high) // 2):
            check(f"{path}: {good} is stored",
                  call("PUT", path, str(good)) == (200, str(good)) and stored(name) == str(good), str(stored(name)))
        kept = stored(name)
        for bad in (str(low - 1), str(high + 1), "-5", "abc", "", "12345678", "9" * 30, "1e3", " 20"):
            code, text = call("PUT", path, bad)
            check(f"{path}: {bad[:12]!r} is refused and changes nothing", code == 400 and stored(name) == kept,
                  f"{code} {text}")
        check(f"{path}: reads back what was stored last", call("GET", path) == (200, kept))
    # a file that somebody else spoiled reads as the start value
    open(f"{T}/settings/bitrate", "w").write("7\n")
    check("a stored number below the range reads as the start value", call("GET", "/bitrate") == (200, "3146"))
    open(f"{T}/settings/bitrate", "w").write("rubbish\n")
    check("a stored word reads as the start value", call("GET", "/bitrate") == (200, "3146"))

    # the lamp's colour
    check("light colour: white to begin with", call("GET", "/light-colour") == (200, "ffffff"))
    check("light colour: a colour is stored as a number",
          call("PUT", "/light-colour", "40A0ff") == (200, "40a0ff") and stored("light-colour") == str(0x40A0FF),
          str(stored("light-colour")))
    check("light colour: black is a colour", call("PUT", "/light-colour", "000000\n") == (200, "000000"))
    call("PUT", "/light-colour", "102030")
    for bad in ("12345", "1234567", "12345g", "", "#102030", "10 20 30", "0x1020", "102030 x"):
        code, text = call("PUT", "/light-colour", bad)
        check(f"light colour: {bad!r} is refused and changes nothing",
              code == 400 and stored("light-colour") == str(0x102030), f"{code} {text}")
    s = status()
    check("status shows the stored settings",
          (s.get("light_colour"), s.get("bitrate"), s.get("frame_rate"), s.get("flip")) == ("102030", 3146, 15, False),
          str(s))

    # what gstrun says about the picture
    open(f"{T}/motion/picture", "w").write("night_state=1\nlight=57\n")
    s = status()
    check("picture file, day, 57 lux", s.get("night") is False and s.get("light_level") == 57, str(s))
    for state in (2, 3, 4, 5, 6, 7):
        open(f"{T}/motion/picture", "w").write(f"night_state={state}\nlight=0\n")
        s = status()
        check(f"picture file, state {state}: night, 0 lux", s.get("night") is True and s.get("light_level") == 0, str(s))
    open(f"{T}/motion/picture", "w").write("night_state=1\nlight=-1\n")
    s = status()
    check("picture file without a reading: the light level is unknown",
          s.get("night") is False and s.get("light_level", 0) is None, str(s))
    old = time.time() - 30
    os.utime(f"{T}/motion/picture", (old, old))
    s = status()
    check("an old picture file: both unknown", s.get("night", 0) is None and s.get("light_level", 0) is None, str(s))
    open(f"{T}/motion/picture", "w").write("light=12\n")
    s = status()
    check("a picture file without a state: both unknown", s.get("night", 0) is None, str(s))
    open(f"{T}/motion/state", "w").write("motion=1\ncount=3\nchanged=10\nlevel=41\n")
    s = status()
    check("the motion level is in the status", s.get("motion") is True and s.get("motion_level") == 41, str(s))

    # health
    code, text = call("GET", "/health")
    h = json.loads(text) if code == 200 else {}
    check("health answers", code == 200 and set(h) == {"uptime", "time", "temperature", "memory_free", "tmp_used",
                                                        "clock_settable"}, text)
    check("health: uptime, time, memory and the RAM disk make sense",
          h.get("uptime", 0) > 0 and abs(h.get("time", 0) - time.time()) < 5 and h.get("memory_free", 0) > 1000 and
          0 <= h.get("tmp_used", -1) <= 100, text)
    check("health: this test is not root, so the clock is not ours", h.get("clock_settable") is False, text)
    check("health without a login: 401", call("GET", "/health", login=False)[0] == 401)

    # the clock
    before = time.time()
    for bad in ("0", "1700000000", "1767225599", "2145916801", "99999999999", "abc", "", "-1767225600", "1.8e9"):
        code, text = call("PUT", "/time", bad)
        check(f"time: {bad!r} is refused", code == 400, f"{code} {text}")
    code, text = call("PUT", "/time", str(int(time.time())))
    check("time: a sensible time from a process that may not set the clock: 503", code == 503, f"{code} {text}")
    check("time without a login: 401", call("PUT", "/time", str(int(time.time())), login=False)[0] == 401)
    check("the Pi's clock was left alone", abs(time.time() - before) < 20)

    # privacy and updates
    call("PUT", "/privacy", "on")
    code, text = call("POST", "/update", b"x" * 2_000_000)
    check("with privacy on an update is refused: 409", code == 409 and "privacy" in text, f"{code} {text}")
    check("and nothing was put down for the updater", not os.path.exists(f"{T}/update-in"))
    call("PUT", "/privacy", "off")
    code, text = call("POST", "/update", b"x" * 2_000_000)
    check("with privacy off it gets past that (no updater in this test: 503)", code == 503, f"{code} {text}")

    # motion zones
    s = status()
    check("no zones to begin with, and room for four",
          call("GET", "/motion-zones") == (200, "") and s.get("motion_zones") == "" and s.get("motion_zones_max") == 4,
          str(s))
    check("one zone is stored", call("PUT", "/motion-zones", "0,0,100,20") == (200, "0,0,100,20")
          and stored("motion-zones") == "0,0,100,20", str(stored("motion-zones")))
    check("two zones are stored", call("PUT", "/motion-zones", "0,0,60,100;70,0,30,100\n") ==
          (200, "0,0,60,100;70,0,30,100") and stored("motion-zones") == "0,0,60,100;70,0,30,100")
    check("leading zeros and spaces around it come out in the one agreed form",
          call("PUT", "/motion-zones", "  00,05,010,20 \n") == (200, "0,5,10,20") and stored("motion-zones") == "0,5,10,20")
    four = "0,0,10,10;10,10,10,10;20,20,10,10;90,90,10,10"
    check("four zones are stored", call("PUT", "/motion-zones", four) == (200, four) and stored("motion-zones") == four)
    check("the status shows them", status().get("motion_zones") == four)
    for bad in (four + ";50,50,10,10", "0,0,0,10", "0,0,10,0", "50,0,60,10", "0,95,10,10", "a", "0,0,100", "0,0,100,20;",
                "0,0,100,20;;1,1,1,1", "1000,0,1,1", "-1,0,5,5", "0,0,100,20 x", "0,0,100,20,5", "0;0;100;20",
                "0, 0, 100, 20", "0.5,0,10,10", "[[0,0,100,20]]", "9" * 70):
        code, text = call("PUT", "/motion-zones", bad)
        check(f"zones {bad[:24]!r} are refused and change nothing", code == 400 and stored("motion-zones") == four,
              f"{code} {text}")
    open(f"{T}/settings/motion-zones", "w").write("rubbish\n")
    check("a spoiled zones file reads as no zones", call("GET", "/motion-zones") == (200, "") and
          status().get("motion_zones") == "")
    call("PUT", "/motion-zones", four)
    check("an empty body takes the zones away", call("PUT", "/motion-zones", "") == (200, "") and
          stored("motion-zones") == "" and call("GET", "/motion-zones") == (200, ""))
    check("zones without a login: 401", call("PUT", "/motion-zones", "0,0,10,10", login=False)[0] == 401
          and stored("motion-zones") == "")

    # the snapshot
    check("no key frame file: 503", fetch("/snapshot")[0] == 503)
    frame = bytes([0, 0, 0, 1, 0x67]) + os.urandom(20) + bytes([0, 0, 0, 1, 0x68, 1, 2, 0, 0, 0, 1, 0x65]) + os.urandom(60000)
    open(f"{T}/state/keyframe", "wb").write(frame)
    code, kind, got = fetch("/snapshot")
    check("a fresh key frame file comes back byte for byte, as video/h264", code == 200 and kind == "video/h264" and
          got == frame, f"{code} {kind} {len(got)} bytes")
    check("the snapshot without a login: 401", fetch("/snapshot", login=False)[0] == 401)
    call("PUT", "/privacy", "on")
    check("with privacy on: 409", fetch("/snapshot")[0] == 409)
    s = status()
    check("with privacy on the status says nothing about night, light or motion",
          s.get("night", 0) is None and s.get("light_level", 0) is None and s.get("motion", 0) is None, str(s))
    call("PUT", "/privacy", "off")
    old = time.time() - 30
    os.utime(f"{T}/state/keyframe", (old, old))
    check("an old key frame file: 503", fetch("/snapshot")[0] == 503)
    os.remove(f"{T}/state/keyframe")
    open(f"{T}/secret", "wb").write(b"not for anybody")
    os.symlink(f"{T}/secret", f"{T}/state/keyframe")
    code, kind, got = fetch("/snapshot")
    check("a link in the key frame's place is not followed", code == 503 and b"not for" not in got, f"{code} {got[:40]}")
    os.remove(f"{T}/state/keyframe")
    open(f"{T}/state/keyframe", "wb").write(b"")
    check("an empty key frame file: 503", fetch("/snapshot")[0] == 503)
    open(f"{T}/state/keyframe", "wb").write(os.urandom(1024 * 1024 + 10))
    check("a key frame file that is too large: 503", fetch("/snapshot")[0] == 503)

    check("an unknown path is still 404", call("GET", "/flipp")[0] == 404 and call("PUT", "/light-color", "102030")[0] == 404)
    check("the service is still running", server.poll() is None and "playing" in status())
finally:
    server.terminate()
    server.wait(timeout=5)
    log.close()
bad = [line for line in open(f"{T}/speakd.log") if "runtime error" in line or "Sanitizer" in line or "smashing" in line]
check("nothing from the sanitizer in the service's log", not bad, "".join(bad)[:300])
print(f"{fails} failed" if fails else "all passed")
sys.exit(1 if fails else 0)
