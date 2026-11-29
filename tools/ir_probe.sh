#!/bin/bash
# Bench check of the infrared LEDs' brightness: forces night vision, sets the
# video chip's infrared power to each value given (with /tmp/geoboot on the
# camera, see native/geoboot.c), takes a still through the test Home
# Assistant after each and prints how bright the picture is. Puts night
# vision back to automatic at the end.
#
#   CLOUDCAM_CREDENTIALS=<file> ir_probe.sh <camera address> <camera entity on the test HA> <value> [<value> ...]
#
# Uses the owner's login only through tools/announce.py.
cd "$(dirname "$0")/.." || exit 1
CAM=$1; ENTITY=$2; shift 2
# the file with the camera's login ("username: ..." and "password: ..." lines)
CRED=${CLOUDCAM_CREDENTIALS:?set CLOUDCAM_CREDENTIALS to the file with the camera login}
C="-i $HOME/.ssh/id_ed25519_cloudcam -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 -o UserKnownHostsFile=$HOME/.ssh/known_hosts_cloudcam -o HostKeyAlias=169.254.111.111"
E='export ANDROID_ROOT=/system ANDROID_DATA=/data;'
mkdir -p dumps/ir
measure() {
  python -I -X utf8 tools/ha_test.py image "$ENTITY" "dumps/ir/$1.jpg" > /dev/null 2>&1
  python -I -X utf8 - "dumps/ir/$1.jpg" "$1" <<'EOF'
import sys
from PIL import Image, ImageStat
im = Image.open(sys.argv[1]).convert("L")
s = ImageStat.Stat(im)
w, h = im.size
c = ImageStat.Stat(im.crop((w // 3, h // 3, 2 * w // 3, 2 * h // 3)))
print(f"  {sys.argv[2]:>12}: mean brightness {s.mean[0]:6.1f} of 255 (centre {c.mean[0]:6.1f}), {w}x{h}")
EOF
}
measure "as-found"
python -I -X utf8 tools/announce.py "$CRED" "$CAM" night-vision night
sleep 8
measure "night-default"
for v in "$@"; do
  timeout 20 ssh -p 22 $C root@$CAM "$E /tmp/geoboot ir $v" 2>&1 | grep -v tzdata
  sleep 5
  measure "night-ir-$v"
done
python -I -X utf8 tools/announce.py "$CRED" "$CAM" night-vision auto
sleep 8
measure "back-to-auto"
