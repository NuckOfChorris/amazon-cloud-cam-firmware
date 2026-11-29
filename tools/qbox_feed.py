#!/usr/bin/env python3
"""Play a recorded qbox capture to stdout over and over at its frame rate,
with time stamps that keep counting up: a stand-in for the video chip when
testing native/rtspserve.c (or h264serve) away from the camera.

    python3 qbox_feed.py dumps/video/cap1.qbox [--fps 30] [--seconds 60] | ./rtspserve 8554 conf
"""
import sys
import time

argv = sys.argv[1:]


def opt(name, default):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


fps = float(opt("--fps", "30"))
seconds = float(opt("--seconds", "60"))
data = open(argv[0], "rb").read()
boxes, pos = [], 0
while pos + 28 <= len(data):
    size = int.from_bytes(data[pos:pos + 4], "big")
    if data[pos + 4:pos + 8] != b"qbox" or size < 28 or pos + size > len(data):
        break
    boxes.append(bytearray(data[pos:pos + size]))
    pos += size
def is_video(b):
    return b[12:14] == b"\0\2"


def is_key(b):
    return is_video(b) and (b"\0\0\0\1\x65" in b or b"\0\0\0\1\x25" in b or b"\0\0\0\1\x45" in b)


# Video and sound boxes in the order recorded, from the first key frame on;
# each pass through the recording continues the time stamps of the one before.
boxes = boxes[next(i for i, b in enumerate(boxes) if is_key(b)):]
stamps = [int.from_bytes(b[20:28], "big") for b in boxes]
video_stamps = [t for b, t in zip(boxes, stamps) if is_video(b)]
if len(video_stamps) > 1 and video_stamps[-1] > video_stamps[0] and "--fps" not in sys.argv:
    span = (video_stamps[-1] - video_stamps[0]) * len(video_stamps) // (len(video_stamps) - 1)
else:                                   # no usable time stamps: one video box per 1/fps
    count = 0
    for i, b in enumerate(boxes):
        stamps[i] = int(count * 90000 / fps)
        count += is_video(b)
    span = int(len(video_stamps) * 90000 / fps)
base = min(stamps)
sys.stderr.write(f"qbox_feed: {len(video_stamps)} video and {len(boxes) - len(video_stamps)} other boxes, "
                 f"{span / 90000:.2f} s per pass, for {seconds:.0f} s\n")
out = sys.stdout.buffer
t0 = time.time()
loop = 0
try:
    while time.time() - t0 < seconds:
        for b, t in zip(boxes, stamps):
            ts = t - base + loop * span
            b[20:28] = ts.to_bytes(8, "big")
            delay = t0 + ts / 90000 - time.time()
            if delay > 0:
                time.sleep(delay)
            out.write(b)
            out.flush()
        loop += 1
except BrokenPipeError:
    pass
