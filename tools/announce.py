#!/usr/bin/env python3
"""Talk to the camera's announce and control service (native/speakd.c): play
a sound through its speaker, stop it, read or set the speaker volume, the
microphone volume and the day/night choice.

    python announce.py <credentials file> <host> play <file.wav> [--volume N]
    python announce.py <credentials file> <host> stop
    python announce.py <credentials file> <host> status
    python announce.py <credentials file> <host> info [--show-id]            (which unit this is)
    python announce.py <credentials file> <host> volume [N]                  (speaker, 0 to 100)
    python announce.py <credentials file> <host> mic-volume [N]              (0 to 12)
    python announce.py <credentials file> <host> night-vision [auto|day|night]
    python announce.py <credentials file> <host> status-light [on|off]       (the steady light while the stream is in use)
    python announce.py <credentials file> <host> identify                    (the light flashes white for ten seconds)
    python announce.py <credentials file> <host> ir-fixed [on|off]           (hold the infrared LEDs at ir-level at night)
    python announce.py <credentials file> <host> ir-level [N]                (0 to 100 per cent; 0 is off)
    python announce.py <credentials file> <host> motion                      (is something moving; how often since the start)
    python announce.py <credentials file> <host> motion-sensitivity [N]      (0 off, 33 low, 66 medium, 100 high)
    python announce.py <credentials file> <host> flip|mirror|privacy|light [on|off]
    python announce.py <credentials file> <host> bitrate [kbit/s] | key-frame-distance [frames] | frame-rate [N]
    python announce.py <credentials file> <host> light-colour [rrggbb]       (the front light as a lamp)
    python announce.py <credentials file> <host> health                      (running time, temperature, memory, clock)
    python announce.py <credentials file> <host> time now                    (set the camera's clock from this computer's)
    python announce.py <credentials file> <host> motion-zones [<left,top,width,height;...> | none]   (per cent; ignored areas)
    python announce.py <credentials file> <host> snapshot <file.h264>        (the stream's latest key frame)
    python announce.py <credentials file> <host> record [on|off] | record-space [megabytes]   (clips of motion on the camera)
    python announce.py <credentials file> <host> clips                       (the list)
    python announce.py <credentials file> <host> clip <name> <file.h264>     (fetch one)
    python announce.py <credentials file> <host> clip-delete <name>
    python announce.py <credentials file> <host> second-stream [on|off]      (a second, small picture at rtsp://<camera>:8554/sub)
    python announce.py <credentials file> <host> second-size [640x360|1280x720] | second-frame-rate [1-15] | second-bitrate [kbit/s]
    python announce.py <credentials file> <host> sound-advance [ms]          (how much earlier the stream's sound is marked; 90)
    python announce.py <credentials file> <host> ssh [on|off]                (maintenance access: the SSH server)
    python announce.py <credentials file> <host> watchdog [on|off]           (the camera restarts what stays away)
    python announce.py <credentials file> <host> sound-baby-cry|sound-dog-bark|sound-glass-break|sound-smoke-alarm|sound-anomaly [on|off]
                                                                             (what the sound detector listens for; "motion" shows what it hears)

The credentials file has the two lines the owner keeps in his backup folder
("username: ..." and "password: ..."); the password is used for the HTTP
Digest login and never printed. --port changes the port (8555).

This is also the reference for what Home Assistant has to send: a POST of
the WAV file's bytes to http://<camera>:8555/play with Digest login.
"""
import re
import sys
import urllib.error
import urllib.request

argv = sys.argv[1:]
port = "8555"
if "--port" in argv:
    i = argv.index("--port")
    port = argv[i + 1]
    del argv[i:i + 2]
volume = None
if "--volume" in argv:
    i = argv.index("--volume")
    volume = argv[i + 1]
    del argv[i:i + 2]
cred, host, action, rest = argv[0], argv[1], argv[2], argv[3:]
values = {}
for line in open(cred, encoding="utf-8-sig"):
    m = re.match(r"\s*(username|password)\s*[:=]\s*(.*?)\s*$", line, re.I)
    if m:
        values[m.group(1).lower()] = m.group(2)
base = f"http://{host}:{port}"
mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
mgr.add_password(None, base, values["username"], values["password"])
opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(mgr))


def call(method, path, data=None):
    req = urllib.request.Request(base + path, data=data, method=method)
    try:
        with opener.open(req, timeout=60) as r:
            return r.status, r.read().decode(errors="replace").strip()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace").strip()


if action == "play":
    path = "/play" + (f"?volume={volume}" if volume is not None else "")
    status, text = call("POST", path, open(rest[0], "rb").read())
elif action == "stop":
    status, text = call("POST", "/stop", b"")
elif action == "status":
    status, text = call("GET", "/status")
elif action == "info":
    status, text = call("GET", "/info")
    if "--show-id" not in rest:
        # the id is the unit's hardware address: its last six digits are in the name anyway
        text = re.sub(r'("id": ")([0-9a-f]{6})([0-9a-f]{6})"', r'\1<six digits>\3"', text)
elif action == "volume":
    status, text = call("PUT", "/speaker-volume", rest[0].encode()) if rest else call("GET", "/speaker-volume")
elif action == "identify":
    status, text = call("POST", "/identify", b"")
elif action == "motion":
    status, text = call("GET", "/motion")
elif action == "snapshot":
    try:
        with opener.open(base + "/snapshot", timeout=30) as r:
            data = r.read()
            open(rest[0], "wb").write(data)
            status, text = r.status, f"{len(data)} bytes, {r.headers.get('Content-Type')}, saved to {rest[0]}"
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode(errors="replace").strip()
elif action == "clips":
    status, text = call("GET", "/clips")
elif action == "clip-delete":
    status, text = call("DELETE", "/clips/" + rest[0])
elif action == "clip":
    try:
        with opener.open(base + "/clips/" + rest[0], timeout=120) as r:
            data = r.read()
            open(rest[1], "wb").write(data)
            status, text = r.status, f"{len(data)} bytes, {r.headers.get('Content-Type')}, saved to {rest[1]}"
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode(errors="replace").strip()
elif action == "motion-zones":
    status, text = (call("PUT", "/motion-zones", b"" if rest[0] == "none" else rest[0].encode()) if rest
                    else call("GET", "/motion-zones"))
elif action == "health":
    status, text = call("GET", "/health")
elif action == "time":
    import time

    status, text = call("PUT", "/time", str(int(time.time()) if rest[0] == "now" else rest[0]).encode())
elif action in ("mic-volume", "night-vision", "status-light", "ir-fixed", "ir-level", "motion-sensitivity", "flip",
                "mirror", "privacy", "light", "bitrate", "key-frame-distance", "frame-rate", "light-colour", "record",
                "record-space", "ssh", "watchdog", "sound-baby-cry", "sound-dog-bark", "sound-glass-break",
                "sound-smoke-alarm", "sound-anomaly", "second-stream", "second-size", "second-frame-rate",
                "second-bitrate", "sound-advance"):
    status, text = call("PUT", "/" + action, rest[0].encode()) if rest else call("GET", "/" + action)
else:
    sys.exit("unknown action")
print(status, text)
sys.exit(0 if status == 200 else 1)
