#!/bin/bash
# One restart of the camera, watched: listens (only) on the serial console,
# restarts the camera over SSH, optionally keeps Linux from confirming a
# trial, and prints what the bootloader said and what the slot record is
# afterwards. For the tests of the ninth bootloader build.
#
#   slot_cycle.sh <label> [--before "<command on the camera before the restart>"] [--no-confirm]
#
# --no-confirm: as soon as Linux answers, stop the service that would mark
# the running slot successful (so that this start counts as a failed trial).
cd "$(dirname "$0")/.." || exit 1
LABEL=$1; shift
BEFORE=""; NOCONFIRM=0
while [ $# -gt 0 ]; do
  case "$1" in
    --before) BEFORE=$2; shift 2 ;;
    --no-confirm) NOCONFIRM=1; shift ;;
    *) echo "unknown argument $1"; exit 1 ;;
  esac
done
C="-i $HOME/.ssh/id_ed25519_cloudcam -o BatchMode=yes -o ConnectTimeout=6 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 -o UserKnownHostsFile=$HOME/.ssh/known_hosts_cloudcam -o HostKeyAlias=169.254.111.111"
E='export ANDROID_ROOT=/system ANDROID_DATA=/data;'
CAM=$(python -I -X utf8 tools/mdns_find.py --address-only --seconds 3 | head -1)
[ -n "$CAM" ] || { echo "STOP: camera not found"; exit 1; }
if [ -n "$BEFORE" ]; then
  ssh -p 22 $C root@$CAM "$E $BEFORE" 2>&1 | grep -v tzdata
fi
(python -I -X utf8 tools/serial_log.py COM8 60 --out "dumps/$LABEL" > /dev/null 2>&1 &)
sleep 2
(timeout 15 ssh -p 22 $C root@$CAM 'sync; reboot' > /dev/null 2>&1 &)
sleep 22
n=0
if [ $NOCONFIRM -eq 1 ]; then
  until ssh -p 22 $C root@$CAM "$E stop benchslot; cat /tmp/slotctl.log" 2>/dev/null | grep -v tzdata | grep -q "on trial\|nothing to watch"; do
    n=$((n+1)); [ $n -gt 60 ] && break; sleep 1
  done
else
  until ssh -p 22 $C root@$CAM 'cat /tmp/slotctl.log' 2>/dev/null | grep -q "marked successful\|nothing to watch"; do
    n=$((n+1)); [ $n -gt 40 ] && break; sleep 4
  done
fi
sleep 3
python -I -X utf8 - "$LABEL" <<'EOF'
import glob, re, sys
f = sorted(glob.glob("dumps/" + sys.argv[1] + "*.raw"))[-1]
t = open(f, "rb").read().decode("latin-1").replace("\r", "")
seen_active = False
for l in t.split("\n"):
    if "active_slot is" in l and not seen_active:
        seen_active = True      # the first one is the first-stage loader's: which bootloader copy it loads
        print("  console (first-stage loader):", l.strip()[:60])
    if ("BENCH" in l and "NOR chip" not in l) or "dev+" in l or "U-Boot 2016" in l or "Previous boot" in l:
        print("  console:", l.strip()[:150])
EOF
ssh -p 22 $C root@$CAM "$E echo \"  Linux: image \$(cat /bench/version), uptime \$(uptime | while read a b c d; do echo \$c; done) \$(/bench/slotctl show | while read l; do echo -n \"| \$l \"; done)\"; cat /tmp/slotctl.log | while read l; do echo \"  \$l\"; done" 2>&1 | grep -v tzdata
