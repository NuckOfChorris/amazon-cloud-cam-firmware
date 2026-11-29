#!/usr/bin/env python3
"""Watch the camera's motion detector from the PC: one line whenever what it
says changes, and a level bar while something moves.

    python motion_watch.py <credentials file> <host> [--seconds N] [--port 8555]

Asks GET /motion twice a second with the camera's login (the credentials
file has the two lines "username: ..." and "password: ..."; the password is
used for the HTTP Digest login and never printed). Stop it with Ctrl-C.

What the answer means (native/speakd.c, native/gstrun.c): "motion" is held
for ten seconds after the last movement; "count" goes up by one each time
motion starts; "level" is the detector's own measure, 0 to about 250, the
highest of the last two seconds; "sensitivity" is the setting (0 off, 33
low, 66 medium, 100 high; change it with tools/announce.py
motion-sensitivity N, or in Home Assistant).
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request

argv = sys.argv[1:]
port, seconds = "8555", 0.0
for flag in ("--port", "--seconds"):
    if flag in argv:
        i = argv.index(flag)
        if flag == "--port":
            port = argv[i + 1]
        else:
            seconds = float(argv[i + 1])
        del argv[i:i + 2]
if len(argv) != 2:
    sys.exit(__doc__)
values = {}
for line in open(argv[0], encoding="utf-8-sig"):
    m = re.match(r"\s*(username|password)\s*[:=]\s*(.*?)\s*$", line, re.I)
    if m:
        values[m.group(1).lower()] = m.group(2)
base = f"http://{argv[1]}:{port}"
mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
mgr.add_password(None, base, values["username"], values["password"])
opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(mgr))
start = time.time()
last = None
print("watching", base + "/motion", "(Ctrl-C to stop)", flush=True)
try:
    while not seconds or time.time() - start < seconds:
        try:
            with opener.open(base + "/motion", timeout=5) as r:
                d = json.loads(r.read())
            state = "MOTION" if d["motion"] else "detector not running" if d["motion"] is None else "still"
            now = (state, d["count"])
            if now != last or d["motion"]:
                bar = "#" * min(50, d["level"] // 5)
                print(f"{time.strftime('%H:%M:%S')}  {state:<20} starts so far {d['count']:<3} level {d['level']:<3} {bar}"
                      f"   (sensitivity {d['sensitivity']})", flush=True)
            last = now
        except (OSError, ValueError, KeyError, urllib.error.URLError) as e:
            if last != "error":
                print(f"{time.strftime('%H:%M:%S')}  no answer: {getattr(e, 'reason', e)}", flush=True)
            last = "error"
        time.sleep(0.5)
except KeyboardInterrupt:
    pass
