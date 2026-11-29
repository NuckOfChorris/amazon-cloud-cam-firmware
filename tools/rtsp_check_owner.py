#!/usr/bin/env python3
"""Run tools/rtsp_check.py with the owner's stream login, without showing it.

    python rtsp_check_owner.py <credentials file> <host> [rtsp_check options]

The credentials file has the two lines the owner keeps in his backup folder:

    username: <user>
    password: <password>

The password goes to rtsp_check.py in the environment (RTSP_PASSWORD) and is
never printed, by this script or by that one.
"""
import os
import re
import subprocess
import sys

cred, rest = sys.argv[1], sys.argv[2:]
values = {}
for line in open(cred, encoding="utf-8-sig"):
    m = re.match(r"\s*(username|password)\s*[:=]\s*(.*?)\s*$", line, re.I)
    if m:
        values[m.group(1).lower()] = m.group(2)
if "username" not in values or "password" not in values:
    sys.exit("The file needs a 'username:' line and a 'password:' line.")
env = dict(os.environ, RTSP_PASSWORD=values["password"])
here = os.path.dirname(os.path.abspath(__file__))
sys.exit(subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(here, "rtsp_check.py")]
                        + rest + ["--user", values["username"]], env=env).returncode)
