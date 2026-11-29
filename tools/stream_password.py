#!/usr/bin/env python3
"""Set the user name and password for the camera's video stream. RUN THIS
YOURSELF, in your own terminal (PowerShell or cmd): it asks for the password,
and nobody else should see that.

    python tools\\stream_password.py [--host 169.254.111.111] [--port 22]
                                    [--key %USERPROFILE%\\.ssh\\id_ed25519_cloudcam]
                                    [--remove]

It asks for a user name and a password (twice, not shown) and stores, over
SSH, one line in /data/bench/rtsp.conf on the camera:

    <user>:<MD5 of "user:cloudcam:password">

That is what the stream's login (HTTP Digest) needs; the password itself is
not stored anywhere, not on the PC and not on the camera. Then it restarts
the stream and the announce service so the new login applies (viewers are
cut off for a few seconds).

Afterwards the stream is  rtsp://<user>:<password>@<camera address>:8554/
(that line is for Home Assistant, go2rtc, VLC or ffmpeg).

--remove deletes the file: nobody can watch until a password is set again.

Needs the image "bench4" or later on the camera (native/rtspserve.c).
"""
import getpass
import hashlib
import os
import re
import subprocess
import sys

argv = sys.argv[1:]


def opt(name, default):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


host = opt("--host", "169.254.111.111")
port = opt("--port", "22")
key = opt("--key", os.path.join(os.path.expanduser("~"), ".ssh", "id_ed25519_cloudcam"))
known = os.path.join(os.path.expanduser("~"), ".ssh", "known_hosts_cloudcam")
SSH = ["ssh", "-i", key, "-p", port, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
       "-o", "HostKeyAlias=cloudcam", "-o", "StrictHostKeyChecking=accept-new",
       "-o", f"UserKnownHostsFile={known}", f"root@{host}"]
F = "/data/bench/rtsp.conf"
# both services read the password file once, at their start
RESTART = "stop benchstream; stop benchspeak; sleep 3; start benchstream; start benchspeak"


def remote(command, data=None):
    return subprocess.run(SSH + [command], input=data, capture_output=True)


def text(b):
    return b.decode(errors="replace").strip()


r = remote("echo ok")
if r.stdout.strip() != b"ok":
    sys.exit(f"Cannot use SSH to the camera at {host} port {port}:\n{text(r.stderr)}")

if "--remove" in argv:
    r = remote(f"rm -f {F} {F}.new; sync; [ ! -e {F} ] && echo gone; {RESTART}")
    if b"gone" in r.stdout:
        print("Removed. Nobody can watch the stream until a password is set again.")
        sys.exit(0)
    sys.exit("Could not remove it: " + text(r.stderr))

user = input("User name for the stream [cam]: ").strip() or "cam"
if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", user):
    sys.exit("A user name here is 1 to 32 letters, digits, dots, dashes or underscores. Nothing was sent.")
password = getpass.getpass("Password (not shown): ")
if len(password) < 8:
    sys.exit("Use at least 8 characters. Nothing was sent.")
if password != getpass.getpass("The same password again: "):
    sys.exit("The two entries differ. Nothing was sent.")
awkward = sorted(set(password) & set("@:/?#%& \"'\\"))
if any(ord(ch) < 33 or ord(ch) > 126 for ch in password):
    sys.exit("Use only plain letters, digits and punctuation (no spaces or accents). Nothing was sent.")
line = f"{user}:{hashlib.md5(f'{user}:cloudcam:{password}'.encode()).hexdigest()}\n".encode("ascii")
del password
# Written beside the real file and moved into place; readable by root only.
r = remote(f"mkdir -p /data/bench && chmod 700 /data/bench && cat > {F}.new && [ -s {F}.new ] && "
           f"chmod 600 {F}.new && mv {F}.new {F} && sync && echo stored; {RESTART}", line)
del line
if b"stored" not in r.stdout:
    sys.exit("Could not store it on the camera: " + text(r.stderr))
print(f"Stored. The stream has been restarted and now wants the user name \"{user}\" and that password.")
print(f"Address for Home Assistant and players:  rtsp://{user}:<password>@{host}:8554/")
if awkward:
    print("Note: the password contains " + " ".join(awkward) + " . Inside an rtsp:// address such characters must be "
          "written in percent form (for example @ as %40); a password of letters and digits avoids that.")
