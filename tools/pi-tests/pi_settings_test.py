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
open(f"{T}/unit.info", "w").write("id=a0b1c2d3e4f5\nname=cloudcam-test01\nfirmware=bench100\nversion=1.0\n")
log = open(f"{T}/speakd.log", "w")
server = subprocess.Popen(
    [SPEAKD, str(PORT), f"{T}/test.conf", "0", "/bin/true", f"{T}/settings", f"{T}/unit.info", "18554",
     f"{T}/state/stream", f"{T}/keyd", f"{T}/update-in", f"{T}/no-updater", f"{T}/wifi-request", f"{T}/no-wifid",
     f"{T}/motion/state", f"{T}/motion/picture", f"{T}/state/keyframe", f"{T}/clips", f"{T}/watchd-status",
     f"{T}/stream-starts", f"{T}/motion/sound"], stderr=log)
try:
    time.sleep(1)
    code, text = call("GET", "/info")
    info = json.loads(text) if code == 200 else {}
    header = open(os.path.expanduser("~/cloud-cam/native/api-level.h")).read()
    level = int(header.split("#define CONTROL_API ")[1].split()[0])
    check("info says the api level of the header, and it is 8 or more", info.get("api") == level and level >= 8, text)
    check("info says the release's number beside the image's name (api 13)",
          info.get("version") == "1.0" and info.get("firmware") == "bench100" and level >= 13, text)

    s = status()
    check("status: the new settings at what the camera starts with",
          (s.get("flip"), s.get("mirror"), s.get("bitrate"), s.get("key_frame_distance"), s.get("frame_rate"),
           s.get("privacy"), s.get("light"), s.get("light_colour")) == (False, False, 3146, 30, 30, False, False, "ffffff"),
          str(s))
    check("status: no pipeline, so night and the light level are unknown",
          s.get("night", 0) is None and s.get("light_level", 0) is None, str(s))
    check("nothing was stored by asking", os.listdir(f"{T}/settings") == [], str(os.listdir(f"{T}/settings")))

    # the switches
    for path, name in (("/flip", "flip"), ("/mirror", "mirror"), ("/privacy", "privacy"), ("/light", "light"),
                       ("/sound-baby-cry", "sound-baby-cry"), ("/sound-dog-bark", "sound-dog-bark"),
                       ("/sound-glass-break", "sound-glass-break"), ("/sound-smoke-alarm", "sound-smoke-alarm"),
                       ("/sound-anomaly", "sound-anomaly")):
        check(f"{path}: off to begin with", call("GET", path) == (200, "off"))
        check(f"{path}: on is stored", call("PUT", path, "on") == (200, "on") and stored(name) == "1", str(stored(name)))
        check(f"{path}: reads back on", call("GET", path) == (200, "on"))
        for bad in ("yes", "1", "", "on off", "onn", "o"):
            code, text = call("PUT", path, bad)
            check(f"{path}: {bad!r} is refused and changes nothing", code == 400 and stored(name) == "1", f"{code} {text}")
        check(f"{path}: off is stored", call("POST", path, "off\n") == (200, "off") and stored(name) == "0")
        check(f"{path}: without a login: 401", call("PUT", path, "on", login=False)[0] == 401 and stored(name) == "0")
        check(f"{path}: with a wrong password: 401", call("PUT", path, "on", password=PW + "x")[0] == 401)

    # the switches that are on to begin with (api 10)
    s = status()
    check("status: ssh and watchdog on to begin with, no button pressed",
          (s.get("ssh"), s.get("watchdog"), s.get("ssh_button"), s.get("button_pressed")) == (True, True, False, False),
          str(s))
    for path, name in (("/ssh", "ssh"), ("/watchdog", "watchdog")):
        check(f"{path}: on to begin with, and nothing stored", call("GET", path) == (200, "on") and stored(name) is None)
        check(f"{path}: off is stored", call("PUT", path, "off") == (200, "off") and stored(name) == "0", str(stored(name)))
        check(f"{path}: the status says off", status().get(name) is False)
        for bad in ("no", "0", "", "offf"):
            code, text = call("PUT", path, bad)
            check(f"{path}: {bad!r} is refused and changes nothing", code == 400 and stored(name) == "0", f"{code} {text}")
        check(f"{path}: without a login: 401", call("PUT", path, "on", login=False)[0] == 401 and stored(name) == "0")
        check(f"{path}: on is stored", call("PUT", path, "on") == (200, "on") and stored(name) == "1")
        os.remove(f"{T}/settings/{name}")
    os.makedirs(f"{T}/keyd", exist_ok=True)
    open(f"{T}/keyd/pressed", "w").close()
    open(f"{T}/keyd/ssh", "w").close()
    s = status()
    check("status: keyd's marks 'pressed' and 'ssh' are reported", s.get("button_pressed") is True and
          s.get("ssh_button") is True and s.get("ssh") is True, str(s))
    os.remove(f"{T}/keyd/pressed")
    os.remove(f"{T}/keyd/ssh")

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

    # the second stream (api 11)
    s = status()
    check("status: the second stream off, 640x360, 5 a second, 300 kbit/s to begin with",
          (s.get("second_stream"), s.get("second_size"), s.get("second_frame_rate"), s.get("second_bitrate")) ==
          (False, "640x360", 5, 300), str(s))
    check("info names the second stream's path", info.get("rtsp_second_path") == "/sub", str(info))
    check("/second-stream: on is stored", call("PUT", "/second-stream", "on") == (200, "on") and
          stored("second-stream") == "1" and status().get("second_stream") is True)
    check("/second-stream: off is stored", call("PUT", "/second-stream", "off") == (200, "off") and
          stored("second-stream") == "0")
    check("/second-size: 640x360 to begin with", call("GET", "/second-size") == (200, "640x360"))
    check("/second-size: 1280x720 is stored as its lines", call("PUT", "/second-size", "1280x720") == (200, "1280x720") and
          stored("second-size") == "720" and status().get("second_size") == "1280x720", str(stored("second-size")))
    for bad in ("1920x1080", "720", "", "640x360x", "640 x 360"):
        code, text = call("PUT", "/second-size", bad)
        check(f"/second-size: {bad!r} is refused and changes nothing", code == 400 and stored("second-size") == "720",
              f"{code} {text}")
    check("/second-size: back to 640x360", call("PUT", "/second-size", "640x360\n") == (200, "640x360") and
          stored("second-size") == "360")
    open(f"{T}/settings/second-size", "w").write("500\n")
    check("/second-size: a stored number that is neither reads as 640x360", call("GET", "/second-size") == (200, "640x360"))
    for path, name, low, high, start in (("/second-frame-rate", "second-frame-rate", 1, 15, 5),
                                         ("/second-bitrate", "second-bitrate", 100, 2000, 300)):
        check(f"{path}: {start} to begin with", call("GET", path) == (200, str(start)))
        for good in (low, high):
            check(f"{path}: {good} is stored", call("PUT", path, str(good)) == (200, str(good)) and stored(name) == str(good))
        for bad in (str(low - 1), str(high + 1), "abc", ""):
            code, text = call("PUT", path, bad)
            check(f"{path}: {bad!r} is refused and changes nothing", code == 400 and stored(name) == str(high), f"{code} {text}")
        check(f"{path}: without a login: 401", call("PUT", path, str(low), login=False)[0] == 401)
    for name in ("second-stream", "second-size", "second-frame-rate", "second-bitrate"):
        os.remove(f"{T}/settings/{name}")

    # sound against picture (api 12)
    check("status: sound-advance 90 to begin with", status().get("sound_advance") == 90, str(status()))
    for good in (0, 500, 120):
        check(f"/sound-advance: {good} is stored", call("PUT", "/sound-advance", str(good)) == (200, str(good)) and
              stored("sound-advance") == str(good) and status().get("sound_advance") == good)
    for bad in ("501", "-1", "abc", ""):
        code, text = call("PUT", "/sound-advance", bad)
        check(f"/sound-advance: {bad!r} is refused and changes nothing", code == 400 and stored("sound-advance") == "120",
              f"{code} {text}")
    os.remove(f"{T}/settings/sound-advance")

    # sounds
    def motion():
        code, text = call("GET", "/motion")
        return json.loads(text) if code == 200 else {"error": f"{code} {text}"}

    s = status()
    check("status: the five kinds of sound, all off",
          [s.get(k) for k in ("sound_baby_cry", "sound_dog_bark", "sound_glass_break", "sound_smoke_alarm",
                              "sound_anomaly")] == [False] * 5, str(s))
    check("motion: no sound file, so 'sounds' is null", motion().get("sounds", 0) is None, str(motion()))
    sound_file = ("anomaly=0\nanomaly_count=4\nbaby_cry=1\nbaby_cry_count=2\ndog_bark=0\ndog_bark_count=0\n"
                  "glass_break=0\nglass_break_count=0\nsmoke_alarm=1\nsmoke_alarm_count=7\n")
    open(f"{T}/motion/sound", "w").write(sound_file)
    check("motion: a sound file but no kind switched on: an empty list", motion().get("sounds") == {}, str(motion()))
    call("PUT", "/sound-smoke-alarm", "on")
    call("PUT", "/sound-dog-bark", "on")
    check("motion: only the kinds that are switched on are reported, with 'heard' and the count",
          motion().get("sounds") == {"dog_bark": {"heard": False, "count": 0}, "smoke_alarm": {"heard": True, "count": 7}},
          str(motion()))
    check("status: says which kinds are on", status().get("sound_smoke_alarm") is True and
          status().get("sound_dog_bark") is True and status().get("sound_baby_cry") is False)
    open(f"{T}/motion/sound", "w").write("smoke_alarm=1x\nsmoke_alarm_count=-3\nrubbish\n\x00\xff")
    m = motion()
    check("motion: a spoiled sound file still gives JSON", m.get("sounds") == {
        "dog_bark": {"heard": False, "count": 0}, "smoke_alarm": {"heard": True, "count": 0}}, str(m))
    open(f"{T}/motion/sound", "w").write(sound_file)
    call("PUT", "/privacy", "on")
    check("motion: with privacy on, 'sounds' is null at once", motion().get("sounds", 0) is None, str(motion()))
    call("PUT", "/privacy", "off")
    old = time.time() - 60
    os.utime(f"{T}/motion/sound", (old, old))
    check("motion: a sound file a minute old: null", motion().get("sounds", 0) is None, str(motion()))
    os.remove(f"{T}/motion/sound")
    call("PUT", "/sound-smoke-alarm", "off")
    call("PUT", "/sound-dog-bark", "off")
    for name in ("sound-smoke-alarm", "sound-dog-bark", "privacy"):
        os.remove(f"{T}/settings/{name}")

    # health
    code, text = call("GET", "/health")
    h = json.loads(text) if code == 200 else {}
    check("health answers", code == 200 and set(h) == {
        "uptime", "time", "temperature", "memory_free", "tmp_used", "clock_settable", "slot", "stream_starts", "network",
        "picture", "storage", "storage_written", "storage_life_used", "storage_free", "storage_size", "wifi_restarts",
        "service_restarts", "logs_trimmed", "restarts_in_a_row", "watchdog_last"}, text)
    check("health: the settings' partition has a size, and no more free than that",
          isinstance(h.get("storage_size"), int) and isinstance(h.get("storage_free"), int)
          and 0 <= h["storage_free"] <= h["storage_size"] and h["storage_size"] > 0, text)
    check("health: without watchd's file and the starts file, their values are null",
          all(h.get(k, 0) is None for k in ("stream_starts", "network", "picture", "storage", "wifi_restarts", "service_restarts",
                                            "logs_trimmed", "restarts_in_a_row", "watchdog_last")), text)
    open(f"{T}/stream-starts", "w").write("3\n")
    open(f"{T}/watchd-status", "w").write(
        "watchdog=on\nnetwork=unused\nservice=up\npicture=up\nwifi_restarts=2\nservice_restarts=1\nlogs_trimmed=4\n"
        "restarts_in_a_row=0\nlast=no network address for 301 s: starting Wi-Fi again\nslot=b\nseq=77\n")
    code, text = call("GET", "/health")
    h = json.loads(text) if code == 200 else {}
    check("health: watchd's values and the pipeline's starts are passed on",
          (h.get("stream_starts"), h.get("network"), h.get("picture"), h.get("wifi_restarts"), h.get("service_restarts"),
           h.get("logs_trimmed"), h.get("restarts_in_a_row"), h.get("slot")) == (3, "unused", "up", 2, 1, 4, 0, "b") and
          h.get("watchdog_last", "").startswith("no network address"), text)
    open(f"{T}/watchd-status", "w").write(
        'watchdog=on\nnetwork=u"p\npicture=\\x\nwifi_restarts=12x\nservice_restarts=99999999999\nlogs_trimmed=-1\n'
        'last=a "quoted" thing\x01\nslot=c\n')
    open(f"{T}/stream-starts", "w").write("rubbish\n")
    code, text = call("GET", "/health")
    try:
        h = json.loads(text)
    except ValueError:
        h = None
    check("health: a spoiled status file still gives JSON, numbers that are none become null",
          code == 200 and h is not None and h.get("wifi_restarts", 0) is None and h.get("service_restarts", 0) is None and
          h.get("logs_trimmed", 0) is None and h.get("stream_starts", 0) is None and '"' not in h.get("network", '"') and
          h.get("slot", 0) is None, text)
    os.remove(f"{T}/watchd-status")
    os.remove(f"{T}/stream-starts")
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
