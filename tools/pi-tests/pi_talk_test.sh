#!/bin/bash
# Runs on the Pi: the checked build of rtspserve fed from the recording, with
# a stand-in for "speak" that stores what it is given. The test client talks
# for four seconds; what reached the player is compared with what was sent.
cd ~/cloud-cam/rtsptest || exit 1
pkill -f rtspserve-host 2>/dev/null
pkill -f qbox_feed.py 2>/dev/null
rm -rf tk && mkdir tk
PW=only-for-this-test
printf '%s\n' "$PW" > tk/test.pw
printf 'cam:%s\n' "$(printf 'cam:cloudcam:%s' "$PW" | md5sum | cut -d' ' -f1)" > tk/test.conf
cat > tk/fake-speak <<'EOF'
#!/bin/sh
echo "args: $*" > "$(dirname "$0")/last-args"
cat > "$(dirname "$0")/last-sound"
EOF
chmod 755 tk/fake-speak
python3 - <<'EOF'
import wave, struct, math
o = wave.open("tk/talk.wav", "wb"); o.setnchannels(1); o.setsampwidth(2); o.setframerate(8000)
o.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 1000 * i / 8000)) if (i // 4000) % 2 == 0 else 0) for i in range(8000 * 4)))
o.close()
EOF
(python3 qbox_feed.py av.qbox --seconds 60 | /tmp/rtspserve-host 8554 tk/test.conf 0 "$PWD/tk/fake-speak" 2> tk/serve.log) &
sleep 3
echo "=== client that does not ask for talk-back: must not be offered it"
python3 rtsp_check.py 127.0.0.1 --password-file tk/test.pw --seconds 4 | grep -E "RESULT|FAIL"
echo "=== client that talks"
python3 rtsp_check.py 127.0.0.1 --password-file tk/test.pw --seconds 8 --talk tk/talk.wav | grep -E "talk|Talk|RESULT|FAIL|Sound:|Stream:"
sleep 4
echo "=== what the player was given"
cat tk/last-args
python3 - <<'EOF'
import wave, struct
def to_alaw(sample):
    v = sample >> 3; mask = 0xD5
    if v < 0: mask = 0x55; v = -v - 1
    for seg, top in enumerate((0x1F, 0x3F, 0x7F, 0xFF, 0x1FF, 0x3FF, 0x7FF, 0xFFF)):
        if v <= top: return ((seg << 4) | ((v >> 1) & 0xF if seg < 2 else (v >> seg) & 0xF)) ^ mask
    return 0x7F ^ mask
def from_alaw(a):
    a ^= 0x55; t = (a & 0x0F) << 4; seg = (a & 0x70) >> 4
    t = t + 8 if seg == 0 else t + 0x108 if seg == 1 else (t + 0x108) << (seg - 1)
    return t if a & 0x80 else -t
w = wave.open("tk/talk.wav"); pcm = struct.unpack("<%dh" % w.getnframes(), w.readframes(w.getnframes()))
want = struct.pack("<%dh" % len(pcm), *[from_alaw(to_alaw(x)) for x in pcm])
got = open("tk/last-sound", "rb").read()
print("sent %d samples; the player got %d samples" % (len(pcm), len(got) // 2))
print("identical to what A-law decoding should give:", got == want[:len(got)] and len(got) == len(want))
worst = max(abs(a - b) for a, b in zip(pcm, struct.unpack("<%dh" % (len(got) // 2), got))) if got else None
print("largest difference from the original samples:", worst, "(A-law is lossy; a few hundred is normal)")
EOF
echo "=== two talkers at once: the second is ignored, the first is undisturbed"
(python3 rtsp_check.py 127.0.0.1 --password-file tk/test.pw --seconds 7 --talk tk/talk.wav > tk/first.log 2>&1 &)
sleep 2
python3 rtsp_check.py 127.0.0.1 --password-file tk/test.pw --seconds 3 --talk tk/talk.wav | grep -E "RESULT|FAIL"
sleep 8
grep -E "RESULT|FAIL" tk/first.log
echo "=== server log"
grep -E "talk|runtime error|Sanitizer|stack smashing" tk/serve.log | head -12
pkill -f qbox_feed.py; sleep 1; pkill -f rtspserve-host
rm -f tk/test.pw
