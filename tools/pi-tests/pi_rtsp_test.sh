#!/bin/bash
# Runs on the Pi: the checked (ASan/UBSan) build of rtspserve fed from a
# recording, then the test client, ffprobe, and some malformed input.
cd ~/cloud-cam/rtsptest || exit 1
pkill -f rtspserve-host 2>/dev/null
pkill -f qbox_feed.py 2>/dev/null
PW=only-for-this-test
printf '%s\n' "$PW" > test.pw
printf 'cam:%s\n' "$(printf 'cam:cloudcam:%s' "$PW" | md5sum | cut -d' ' -f1)" > test.conf
(python3 qbox_feed.py cap1.qbox --fps 30 --seconds 140 | /tmp/rtspserve-host 8554 test.conf 2> serve.log) &
sleep 2
echo "=== test client"
python3 rtsp_check.py 127.0.0.1 --password-file test.pw --seconds 8 --negative --out got.h264
echo "=== ffprobe, TCP asked for"
timeout 25 ffprobe -v error -rtsp_transport tcp -select_streams v:0 -show_entries stream=codec_name,profile,width,height,avg_frame_rate,r_frame_rate -of default=nw=1 "rtsp://cam:$PW@127.0.0.1:8554/" 2>&1 | head -12
echo "=== ffprobe, default transport (asks for UDP first)"
timeout 25 ffprobe -v error -select_streams v:0 -show_entries stream=codec_name,width,height -of default=nw=1 "rtsp://cam:$PW@127.0.0.1:8554/" 2>&1 | head -8
echo "=== ffmpeg: 5 s through RTSP into a file, decode check"
timeout 40 ffmpeg -v error -rtsp_transport tcp -i "rtsp://cam:$PW@127.0.0.1:8554/" -t 5 -c copy -y via-rtsp.mp4 2>&1 | head -8
ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames,duration,avg_frame_rate -of default=nw=1 via-rtsp.mp4 2>&1 | head -6
timeout 60 ffmpeg -v error -i via-rtsp.mp4 -f null - 2>&1 | head -5; echo "decode exit: $?"
echo "=== ffprobe with a wrong password"
timeout 15 ffprobe -v error -rtsp_transport tcp "rtsp://cam:wrong@127.0.0.1:8554/" 2>&1 | head -3
echo "=== malformed input"
python3 - <<'EOF'
import os, socket, random
random.seed(1)
def send(data, wait=0.3):
    s = socket.create_connection(("127.0.0.1", 8554), timeout=3)
    try:
        s.sendall(data); s.settimeout(wait)
        try: s.recv(4096)
        except Exception: pass
    except Exception: pass
    s.close()
cases = [b"\r\n\r\n", b"GARBAGE\r\n\r\n", b"DESCRIBE\r\n\r\n", b"DESCRIBE rtsp://x/ RTSP/1.0\r\n\r\n",
         b"DESCRIBE rtsp://x/ RTSP/1.0\r\nCSeq: abc\r\n\r\n", b"A" * 5000, b"$\x00\xff\xff" + b"B" * 70000,
         b"OPTIONS " + b"u" * 400 + b" RTSP/1.0\r\nCSeq: 1\r\n\r\n",
         b"DESCRIBE rtsp://x/ RTSP/1.0\r\nCSeq: 1\r\nAuthorization: Digest " + b"username=\"" + b"a" * 900 + b"\"\r\n\r\n",
         b"DESCRIBE rtsp://x/ RTSP/1.0\r\nCSeq: 1\r\nAuthorization: Digest username=\"cam\", nonce=\"\", uri=\"\", response=\"\"\r\n\r\n",
         b"DESCRIBE rtsp://x/ RTSP/1.0\r\nCSeq: 1\r\nAuthorization: Digest username=\"cam, nonce=, uri=, response\r\n\r\n",
         b"SETUP rtsp://x/ RTSP/1.0\r\nCSeq: 2\r\nTransport: RTP/AVP/TCP;interleaved=999999999999-7\r\nContent-Length: 99999999999\r\n\r\n",
         b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\n\r\n" * 60, b"\x00" * 100, b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\nX: \x00\r\n\r\n",
         b"OPTIONS * RTSP/1.0\r\nCSeq: " + b"9" * 31 + b"\r\n\r\n", b"OPTIONS * RTSP/1.0\r\nCSeq: " + b"9" * 40 + b"\r\n\r\n"]
for c in cases: send(c)
for i in range(300):
    base = bytearray(random.choice(cases[3:13]))
    for _ in range(random.randint(1, 8)):
        base[random.randrange(len(base))] = random.randrange(256)
    send(bytes(base), 0.02)
print("sent", len(cases) + 300, "malformed requests")
EOF
echo "=== still serving after that?"
python3 rtsp_check.py 127.0.0.1 --password-file test.pw --seconds 4 | tail -4
sleep 1
pkill -f qbox_feed.py; sleep 1; pkill -f rtspserve-host
echo "=== server log: sanitizer reports and summary"
grep -c "client .* connected" serve.log
grep -E "ERROR|runtime error|Sanitizer|SUMMARY" serve.log | head -10
tail -3 serve.log
rm -f test.pw
