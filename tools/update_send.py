#!/usr/bin/env python3
"""Send a signed update file to the camera over the network and follow what
becomes of it.

    python update_send.py <credentials file> <host> status
    python update_send.py <credentials file> <host> send <file.ccupdate> [--follow [--minutes N]]

The update file is made by tools/update_sign.py. The camera's control
service (native/speakd.c) takes it with the camera's login and hands it to
the updater (native/otad.c), which installs it only if the owner's signature
on it is good: the login alone installs nothing.

--follow keeps asking until the story is over and prints every change:
checking, writing, restarting, then (after the restart) the new image on
trial, and at last "installed", or "not-running" if the camera went back to
the image before. It ends with 0 only for "installed" under the update's
name. Asking is itself part of the trial: the camera confirms a new image
only once a login has been accepted by it.

The credentials file has the two lines the owner keeps in his backup folder
("username: ..." and "password: ..."); the password is used for the HTTP
Digest login and never printed. --port changes the port (8555).

This is also the reference for what Home Assistant has to do:
  1. GET /update with the login. Remember "seq".
  2. POST /update, body the update file, WITH the login already in the
     request (the nonce of step 1 is good for five minutes), so that the
     file travels once. 202 means received.
  3. GET /update until "seq" has changed: only then does "state" speak of
     this file. "refused" or "failed": over, "detail" says why.
     "restarting": the camera goes away.
  4. When it answers again: "last_result" is "trial", then "installed" (and
     GET /info shows the new firmware), or "not-running" if the camera went
     back to the image before.
"""
import hashlib
import http.client
import json
import re
import secrets
import sys
import time

argv = sys.argv[1:]
port = 8555
minutes = 12.0
for flag in ("--port", "--minutes"):
    if flag in argv:
        i = argv.index(flag)
        if flag == "--port":
            port = int(argv[i + 1])
        else:
            minutes = float(argv[i + 1])
        del argv[i:i + 2]
follow = "--follow" in argv
if follow:
    argv.remove("--follow")
if len(argv) < 3:
    sys.exit(__doc__)
cred, host, action, rest = argv[0], argv[1], argv[2], argv[3:]
values = {}
for line in open(cred, encoding="utf-8-sig"):
    m = re.match(r"\s*(username|password)\s*[:=]\s*(.*?)\s*$", line, re.I)
    if m:
        values[m.group(1).lower()] = m.group(2)
if "username" not in values or "password" not in values:
    sys.exit("STOP: the credentials file needs a username line and a password line")
T0 = time.time()
challenge = {}


def md5(text):
    return hashlib.md5(text.encode()).hexdigest()


def login_header(method, path):
    ha1 = md5(f"{values['username']}:{challenge['realm']}:{values['password']}")
    cnonce = secrets.token_hex(8)
    response = md5(f"{ha1}:{challenge['nonce']}:00000001:{cnonce}:auth:{md5(method + ':' + path)}")
    return (f'Digest username="{values["username"]}", realm="{challenge["realm"]}", nonce="{challenge["nonce"]}", '
            f'uri="{path}", qop=auth, nc=00000001, cnonce="{cnonce}", response="{response}"')


def once(method, path, data, timeout):
    c = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        headers = {"Authorization": login_header(method, path)} if challenge else {}
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        text = r.read().decode(errors="replace").strip()
        if r.status == 401:
            m = re.search(r'realm="([^"]*)".*nonce="([^"]*)"', r.getheader("WWW-Authenticate") or "")
            if m:
                challenge.update(realm=m.group(1), nonce=m.group(2))
        return r.status, text
    except OSError as e:
        return 0, str(e)
    finally:
        c.close()


def call(method, path, data=None, timeout=20):
    """One request with the login; a second try when the camera wants a fresh nonce."""
    status, text = once(method, path, data, timeout)
    if status == 401:
        status, text = once(method, path, data, timeout)
    return status, text


def say(text):
    print(f"{time.time() - T0:6.1f} s  {text}", flush=True)


def look():
    """(firmware, update status dict) or (None, None) while the camera does not answer."""
    s1, info = call("GET", "/info", timeout=5)
    s2, upd = call("GET", "/update", timeout=5)
    if s1 != 200 or s2 != 200:
        return None, None
    try:
        return json.loads(info).get("firmware"), json.loads(upd)
    except ValueError:
        return None, None


if action == "status":
    s, text = call("GET", "/update")
    print(s, text)
    sys.exit(0 if s == 200 else 1)
if action != "send" or len(rest) != 1:
    sys.exit(__doc__)
blob = open(rest[0], "rb").read()
if blob[:16] != b"CLOUDCAM-UPDATE1":
    sys.exit("STOP: not an update file (make one with tools/update_sign.py)")
name = ""
size = None
for part in blob[80:336].split(b"\n"):
    if part.startswith(b"name=") and not name:
        name = part[5:].decode("ascii", "replace")
    if part.startswith(b"size=") and size is None and part[5:].isdigit():
        size = int(part[5:])
# What follows the image (the release's notes, see tools/update_sign.py) is
# not for the camera: its updater takes the header and the image, no more.
if size is not None and len(blob) > 336 + size:
    blob = blob[:336 + size]
fw, before = look()
if before is None:
    sys.exit("STOP: the camera does not answer, or the login is not right, or it has no updater")
say(f"the camera runs {fw}; sending update \"{name}\", {len(blob)} bytes")
s, text = call("POST", "/update", blob, timeout=240)
say(f"answer: {s} {text}")
if s != 202:
    sys.exit(1)
if not follow:
    sys.exit(0)
last = None
gone = False
taken = False
deadline = time.time() + minutes * 60
while time.time() < deadline:
    fw, upd = look()
    if upd is None:
        now = "(no answer: restarting)"
        gone = True
    else:
        if gone or upd.get("seq") != before.get("seq"):
            taken = True
        now = f"runs {fw}; state {upd['state']}"
        if upd.get("detail"):
            now += f" ({upd['detail']})"
        if upd.get("last_name"):
            now += f"; last update {upd['last_name']} in slot {upd['last_slot']}: {upd['last_result']}"
        if not taken:
            now = "waiting for the updater to take the file up"
    if now != last:
        say(now)
        last = now
    if upd is not None and taken:
        if upd["state"] in ("refused", "failed") and not gone:
            sys.exit(2)
        if gone and upd.get("last_name") == name and upd.get("last_result") == "installed" and fw == name:
            say(f"DONE: {name} is installed and confirmed")
            sys.exit(0)
        if gone and upd.get("last_result") == "not-running":
            say(f"the camera went back: it runs {fw}, not {name}")
            sys.exit(3)
    time.sleep(1 if not gone else 2)
say("gave up waiting")
sys.exit(4)
