#!/bin/bash
# Runs on the Pi: the checked build of speakd with a stand-in for "speak"
# (it stores what it is given and takes two seconds), and every request the
# service knows, right and wrong.
cd ~/cloud-cam/rtsptest || exit 1
pkill -f speakd-host 2>/dev/null
rm -rf sd && mkdir -p sd/settings
PW=only-for-this-test
printf 'username: cam\npassword: %s\n' "$PW" > sd/cred.txt
printf 'username: cam\npassword: %sx\n' "$PW" > sd/wrong.txt
printf 'cam:%s\n' "$(printf 'cam:cloudcam:%s' "$PW" | md5sum | cut -d' ' -f1)" > sd/test.conf
cat > sd/fake-speak <<'EOF'
#!/bin/sh
echo "args: $*" > "$(dirname "$0")/last-args"
cat > "$(dirname "$0")/last-sound"
sleep 2
EOF
chmod 755 sd/fake-speak
printf 'id=a0b1c2d3e4f5
name=cloudcam-test01
firmware=benchtest
' > sd/unit.info
mkdir -p sd/state
/tmp/speakd-host 8555 sd/test.conf 0 "$PWD/sd/fake-speak" "$PWD/sd/settings" "$PWD/sd/unit.info" 18554 "$PWD/sd/state/stream" "$PWD/sd/keyd" "$PWD/sd/update-in" "$PWD/sd/no-updater" "$PWD/sd/wifi-request" "$PWD/sd/no-wifid" "$PWD/sd/state/motion" 2> sd/serve.log &
sleep 1
A="python3 announce.py"
echo "== viewers: no state file";  $A sd/cred.txt 127.0.0.1 status
printf 'clients=2\nvideo=1\n' > sd/state/stream
echo "== viewers: two";            $A sd/cred.txt 127.0.0.1 status
touch -d "20 seconds ago" sd/state/stream
echo "== viewers: stale file";     $A sd/cred.txt 127.0.0.1 status
echo "== status light off";        $A sd/cred.txt 127.0.0.1 status-light off; $A sd/cred.txt 127.0.0.1 status; cat sd/settings/status-light
echo "== status light, bad word";  $A sd/cred.txt 127.0.0.1 status-light maybe
echo "== status light on";         $A sd/cred.txt 127.0.0.1 status-light on; $A sd/cred.txt 127.0.0.1 status-light
echo "== identify";                $A sd/cred.txt 127.0.0.1 identify; ls sd/state
echo "== identify without login";  curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:8555/identify
echo "== info";                   $A sd/cred.txt 127.0.0.1 info --show-id
echo "== info, id shortened";     $A sd/cred.txt 127.0.0.1 info
echo "== info without login";     curl -s -o /dev/null -w "%{http_code}
" http://127.0.0.1:8555/info
echo "== info, wrong password";   $A sd/wrong.txt 127.0.0.1 info
printf 'id=a0b1"c2
name=two words
firmware=<b>
' > sd/unit.info
echo "== info, file with characters that do not belong"; $A sd/cred.txt 127.0.0.1 info --show-id
rm sd/unit.info
echo "== info, no file";          $A sd/cred.txt 127.0.0.1 info --show-id
printf 'id=a0b1c2d3e4f5
name=cloudcam-test01
firmware=benchtest
' > sd/unit.info
echo "== status";            $A sd/cred.txt 127.0.0.1 status
echo "== wrong password";    $A sd/wrong.txt 127.0.0.1 status
echo "== volume, default";   $A sd/cred.txt 127.0.0.1 volume
echo "== set volume 55";     $A sd/cred.txt 127.0.0.1 volume 55; cat sd/settings/speaker-volume
echo "== set volume 300";    $A sd/cred.txt 127.0.0.1 volume 300
echo "== motion, no detector";       $A sd/cred.txt 127.0.0.1 motion
printf 'motion=1\ncount=3\nchanged=77\nlevel=41\n' > sd/state/motion
echo "== motion, detector says yes"; $A sd/cred.txt 127.0.0.1 motion
touch -d "20 seconds ago" sd/state/motion
echo "== motion, file grown old";    $A sd/cred.txt 127.0.0.1 motion
echo "== motion sensitivity";        $A sd/cred.txt 127.0.0.1 motion-sensitivity; $A sd/cred.txt 127.0.0.1 motion-sensitivity 33; $A sd/cred.txt 127.0.0.1 motion-sensitivity 101; $A sd/cred.txt 127.0.0.1 motion
echo "== infrared, defaults";       $A sd/cred.txt 127.0.0.1 ir-fixed; $A sd/cred.txt 127.0.0.1 ir-level
echo "== infrared fixed on, 35";     $A sd/cred.txt 127.0.0.1 ir-fixed on; $A sd/cred.txt 127.0.0.1 ir-level 35; cat sd/settings/ir-fixed sd/settings/ir-level
echo "== infrared level 0";          $A sd/cred.txt 127.0.0.1 ir-level 0; $A sd/cred.txt 127.0.0.1 ir-level
echo "== infrared level 101";        $A sd/cred.txt 127.0.0.1 ir-level 101
echo "== infrared level, a word";    $A sd/cred.txt 127.0.0.1 ir-level bright
echo "== infrared fixed, bad word";  $A sd/cred.txt 127.0.0.1 ir-fixed maybe
echo "== status, all fields";      $A sd/cred.txt 127.0.0.1 status
echo "== mic volume, default";     $A sd/cred.txt 127.0.0.1 mic-volume
echo "== set mic volume 8";        $A sd/cred.txt 127.0.0.1 mic-volume 8; cat sd/settings/mic-volume
echo "== set mic volume 13";       $A sd/cred.txt 127.0.0.1 mic-volume 13
echo "== night vision, default";   $A sd/cred.txt 127.0.0.1 night-vision
echo "== night vision night";      $A sd/cred.txt 127.0.0.1 night-vision night; cat sd/settings/night-vision
echo "== night vision dusk";       $A sd/cred.txt 127.0.0.1 night-vision dusk
echo "== night vision day";        $A sd/cred.txt 127.0.0.1 night-vision day; cat sd/settings/night-vision
echo "== status after that";       $A sd/cred.txt 127.0.0.1 status
echo "== night vision auto";       $A sd/cred.txt 127.0.0.1 night-vision auto; cat sd/settings/night-vision
echo "== play (small file)"; $A sd/cred.txt 127.0.0.1 play chime.wav
echo "== status while playing"; $A sd/cred.txt 127.0.0.1 status
echo "== play again at once"; $A sd/cred.txt 127.0.0.1 play chime.wav
sleep 3
echo "== what the player got"; cat sd/last-args; cmp chime.wav sd/last-sound && echo "the same bytes as sent"
echo "== play with volume (big file, 3.5 MB)"; $A sd/cred.txt 127.0.0.1 play tone20.wav --volume 40; sleep 1
echo "== stop"; $A sd/cred.txt 127.0.0.1 stop; sleep 1; $A sd/cred.txt 127.0.0.1 status; cat sd/last-args
echo "== not a WAV file"; head -c 2000 /dev/urandom > sd/junk; $A sd/cred.txt 127.0.0.1 play sd/junk
echo "== curl with digest"; curl -s --digest -u "cam:$PW" http://127.0.0.1:8555/status; curl -s -o /dev/null -w "%{http_code}\n" --digest -u "cam:$PW" --data-binary @chime.wav http://127.0.0.1:8555/play; sleep 3
echo "== curl without login"; curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8555/status
echo "== unknown path"; curl -s -o /dev/null -w "%{http_code}\n" --digest -u "cam:$PW" http://127.0.0.1:8555/nothing
echo "== too large"; curl -s -o /dev/null -w "%{http_code}\n" --digest -u "cam:$PW" -H "Content-Length: 99999999" -X POST http://127.0.0.1:8555/play --max-time 5
echo "== malformed input"
python3 - <<'EOF'
import socket, random
random.seed(2)
def send(data):
    try:
        s = socket.create_connection(("127.0.0.1", 8555), timeout=3); s.sendall(data); s.settimeout(0.05)
        try: s.recv(4096)
        except Exception: pass
        s.close()
    except Exception: pass
cases = [b"\r\n\r\n", b"GARBAGE\r\n\r\n", b"GET\r\n\r\n", b"A" * 6000, b"GET /status HTTP/1.1\r\nAuthorization: Digest " + b"x" * 3000 + b"\r\n\r\n",
         b"GET /status HTTP/1.1\r\nAuthorization: Digest username=\"cam\", nonce=\"zz-zz\", uri=\"/\", response=\"0\"\r\n\r\n",
         b"GET /status HTTP/1.1\r\nAuthorization: Digest username=\"cam\", nonce=\"-\", uri=, response\r\n\r\n",
         b"POST /play HTTP/1.1\r\nContent-Length: -5\r\n\r\n", b"POST /play HTTP/1.1\r\nContent-Length: 100\r\n\r\nshort",
         b"PUT /speaker-volume HTTP/1.1\r\nContent-Length: 3\r\n\r\nabc", b"\x00" * 50]
for c in cases: send(c)
for i in range(200):
    b = bytearray(random.choice(cases[4:10]))
    for _ in range(random.randint(1, 6)): b[random.randrange(len(b))] = random.randrange(256)
    send(bytes(b))
print("sent", len(cases) + 200)
EOF
echo "== still answering"; $A sd/cred.txt 127.0.0.1 status
pkill -f speakd-host
echo "== server log"; grep -E "runtime error|Sanitizer|SUMMARY|stack smashing|overflow" sd/serve.log | head; head -2 sd/serve.log
rm -f sd/cred.txt sd/wrong.txt
