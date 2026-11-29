#!/usr/bin/env python3
"""Bench tool: which part of the video chip's analysis frames does Amazon's
motion detector judge by?

    python motion_replay.py <camera address> <recording.qbox> <first byte> <last byte> [<label>]
    python motion_replay.py <camera address> <recording.qbox> scan

--gstrun <path on the camera> names another gstrun than /tmp/gstrun-motion
(/bench/gstrun from bench21 on); --zones "<left,top,width,height;...>" gives
that gstrun a settings directory with these motion zones (per cent of the
picture; gstrun from bench24 on); --state <path on the camera> another state
file than /tmp/state/motion-test (with /tmp/state/motion, and the stream
service stopped for the moment, the control service and Home Assistant see
the replayed motion as if it were the camera's).

The video chip's second output (/dev/video1) gives one "qbox" of 146,056
bytes per frame: its encoder's analysis of the picture. Amazon's element
"motiondetect" reads them. This tool takes a recording of such frames of a
STILL scene (made with gstrun and a filesink), writes random bytes into one
range of the frame for two seconds' worth of frames, replays the lot on the
camera through the detector (a pipe into filesrc, one frame per buffer; the
stream that is running is not touched), and prints what the detector
counted. "scan" does that for a row of ranges across the frame.

Needs on the camera: /tmp/gstrun-motion (native/gstrun.c, built with motion
support) and room for 7 MB in /tmp. Uses the SSH key for the camera.
"""
import os
import random
import re
import subprocess
import sys

FRAME = 146056
SSH = ["-i", os.path.expanduser("~/.ssh/id_ed25519_cloudcam"), "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
       "-o", "UserKnownHostsFile=" + os.path.expanduser("~/.ssh/known_hosts_cloudcam"), "-o", "HostKeyAlias=169.254.111.111"]
REMOTE = r"""
export ANDROID_ROOT=/system ANDROID_DATA=/data HOME=/tmp GST_REGISTRY=/tmp/gst-registry-test.bin GST_DEBUG=motiondetect:5 GST_DEBUG_NO_COLOR=1
cd /tmp
if [ ! -e /tmp/m/0899.qbox ]; then
	rm -rf /tmp/m; mkdir /tmp/m
	n=0
	while [ $n -lt 900 ]; do
		if [ $n -ge 90 ] && [ $n -lt 150 ]; then t=d$(((n % 20) / 10))$((n % 10)); else k=$((n % 26)); t=s$((k / 10))$((k % 10)); fi
		ln -s /tmp/mr/$t.qbox /tmp/m/$((n / 1000))$(((n / 100) % 10))$(((n / 10) % 10))$((n % 10)).qbox
		n=$((n + 1))
	done
fi
[ -s /tmp/motion-sensitivity ] || echo 100 > /tmp/motion-sensitivity
rm -rf /tmp/replay-settings
mkdir /tmp/replay-settings
ZONESFILE
rm -f /tmp/replay.fifo
mknod /tmp/replay.fifo p
(cat /tmp/m/*.qbox > /tmp/replay.fifo &)
GSTRUN 60 "filesrc location=/tmp/replay.fifo blocksize=146056 ! video/x-qbox,width=1920,height=1080,framerate=30/1 ! motiondetect name=Motion output-mode=0 CONFIG ! fakesink name=MotionSink sync=false async=false" NightVision override-state /tmp/none /tmp/none-fixed /tmp/none-level /tmp/motion-sensitivity STATE EXTRA 2> /tmp/replay.log
cat STATE
"""


def run(host, recording, first, last, label, config=""):
    b = open(recording, "rb").read()
    frames = [b[i:i + FRAME] for i in range(0, len(b) - FRAME + 1, FRAME)]
    static = frames[20:46]
    os.makedirs("dumps/motion-replay", exist_ok=True)
    rnd = random.Random(1)
    for i in range(20):
        f = bytearray(static[i])
        for at in range(first, last + 1):
            f[at] = rnd.randrange(256)
        open(f"dumps/motion-replay/d{i:02d}.qbox", "wb").write(f)
    if not os.path.exists("dumps/motion-replay/s00.qbox"):
        for i, f in enumerate(static):
            open(f"dumps/motion-replay/s{i:02d}.qbox", "wb").write(f)
    have = subprocess.run(["ssh", "-p", "22", *SSH, f"root@{host}", "ls /tmp/mr/s25.qbox"], capture_output=True, text=True)
    files = [f"dumps/motion-replay/d{i:02d}.qbox" for i in range(20)]
    if "s25.qbox" not in have.stdout:
        subprocess.run(["ssh", "-p", "22", *SSH, f"root@{host}", "mkdir -p /tmp/mr"], capture_output=True)
        files += [f"dumps/motion-replay/s{i:02d}.qbox" for i in range(26)]
    subprocess.run(["scp", "-q", "-O", "-P", "22", *SSH, *files, f"root@{host}:/tmp/mr/"], check=True)
    out = subprocess.run(["ssh", "-p", "22", *SSH, f"root@{host}", REMOTE.replace("CONFIG", config).replace("GSTRUN", GSTRUN).replace("STATE", STATE)
                          .replace("ZONESFILE", f"echo '{ZONES}' > /tmp/replay-settings/motion-zones" if ZONES is not None else "")
                          .replace("EXTRA", "/tmp/replay-settings /dev/null -" if ZONES is not None else "")], capture_output=True, text=True,
                         timeout=180)
    subprocess.run(["scp", "-q", "-O", "-P", "22", *SSH, f"root@{host}:/tmp/replay.log", "dumps/motion-replay.log"], check=True)
    log = open("dumps/motion-replay.log", encoding="latin-1").read().split("\n")
    per_frame = [l for l in log if "max_area" in l]
    with_motion = [i for i, l in enumerate(per_frame) if "motion 1;" in l]
    peaks = [m.group(1) for l in log for m in [re.search(r"numMotionMB=\[([^\]]*)\]", l)] if m and m.group(1)]
    said = [l.split("gstrun: ")[1] for l in log if "gstrun: motion" in l and "sensitivity" not in l and "detector" not in l]
    state = " ".join(l for l in out.stdout.split("\n") if "=" in l and "tzdata" not in l)
    print(f"{label:>24} bytes {first:6d}..{last:6d}: frames {len(per_frame)}, with motion {len(with_motion)}"
          + (f" (frames {with_motion[0]}..{with_motion[-1]})" if with_motion else "")
          + f"; blocks counted (peaks) {max((max(int(x) for x in p.split(',')) for p in peaks), default=0)}"
          + f"; gstrun said {said}; state file: {state}", flush=True)


GSTRUN = "/tmp/gstrun-motion"
STATE = "/tmp/state/motion-test"
ZONES = None


def main():
    global GSTRUN, STATE, ZONES
    a = sys.argv[1:]
    for flag in ("--gstrun", "--state", "--zones"):
        if flag in a:
            i = a.index(flag)
            if flag == "--gstrun":
                GSTRUN = a[i + 1]
            elif flag == "--zones":
                ZONES = a[i + 1]
                if not re.fullmatch(r"[0-9,;]*", ZONES):
                    sys.exit("--zones: digits, commas and semicolons only")
            else:
                STATE = a[i + 1]
            del a[i:i + 2]
    if len(a) == 3 and a[2] == "scan":
        step = 7200
        for first in range(28, FRAME, step):
            run(a[0], a[1], first + step // 3, min(FRAME - 1, first + 2 * step // 3), f"window at {first}")
    elif len(a) in (4, 5, 6):
        run(a[0], a[1], int(a[2]), int(a[3]), a[4] if len(a) > 4 else "range", a[5] if len(a) > 5 else "")
    else:
        sys.exit(__doc__)


main()
