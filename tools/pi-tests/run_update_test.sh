#!/bin/bash
# Runs on the Pi: builds the checked host versions of speakd and slotctl,
# runs pi_update_test.py with its output in /tmp/update-test.out, and stops
# what the test may have left running. (A script, because a "pkill -f" typed
# into an ssh command line also finds that command line.)
cd ~/cloud-cam/native || exit 1
G="gcc -O2 -g -Wall -Wextra -fsanitize=undefined -fno-sanitize-recover=undefined -fstack-protector-all -D_FORTIFY_SOURCE=3"
$G -Wno-format-zero-length -c -o /tmp/speakd.o speakd.c || exit 1
gcc -O2 -c -o /tmp/tweetnacl.o third-party/tweetnacl/tweetnacl.c || exit 1
gcc -fsanitize=undefined -o /tmp/speakd-host /tmp/speakd.o /tmp/tweetnacl.o || exit 1
$G -o /tmp/slotctl-host slotctl.c || exit 1
pkill -f otad-host
pkill -x speakd-host
cd ~/cloud-cam/rtsptest || exit 1
timeout 480 python3 pi_update_test.py > /tmp/update-test.out 2>&1 < /dev/null
echo "exit $?" >> /tmp/update-test.out
pkill -f otad-host
pkill -x speakd-host
exit 0
