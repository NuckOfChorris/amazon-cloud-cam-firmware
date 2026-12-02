#!/bin/bash
# Runs on the Pi: rebuilds the checked host versions of our programs and runs
# every test that has a verdict, one line each; the full outputs stay in
# /tmp/test-*.out. (A script, because a "pkill -f" typed into an ssh command
# line also finds that command line.)
#
#   run_all_tests.sh [update|slotctl|ledd|mdns|claim|wifi|settings|clips|watchd|second|sound|speakd|setup ...]   (none: all)
cd ~/cloud-cam/native || exit 1
G="gcc -O2 -g -Wall -Wextra -fsanitize=undefined -fno-sanitize-recover=undefined -fstack-protector-all -D_FORTIFY_SOURCE=3"
{
	$G -Wno-format-zero-length -c -o /tmp/speakd.o speakd.c &&
	gcc -O2 -c -o /tmp/tweetnacl.o third-party/tweetnacl/tweetnacl.c &&
	gcc -fsanitize=undefined -o /tmp/speakd-host /tmp/speakd.o /tmp/tweetnacl.o &&
	$G -o /tmp/slotctl-host slotctl.c &&
	$G -o /tmp/keyd-host keyd.c &&
	$G -o /tmp/ledd-host ledd.c &&
	$G -o /tmp/mdnsd-host mdnsd.c &&
	$G -Wno-format-zero-length -o /tmp/rtspserve-host rtspserve.c &&
	$G -o /tmp/spkbus-host spkbus.c &&
	$G -o /tmp/wifid-host wifid.c &&
	$G -o /tmp/watchd-host watchd.c &&
	$G -Wno-unused-function -c -o /tmp/setupd.o setupd.c &&
	gcc -fsanitize=undefined -o /tmp/setupd-host /tmp/setupd.o /tmp/tweetnacl.o
} > /tmp/test-build.out 2>&1 || { echo "BUILD FAILED"; cat /tmp/test-build.out; exit 1; }
[ -s /tmp/test-build.out ] && { echo "build warnings:"; cat /tmp/test-build.out; }
stop_all() {
	pkill -f otad-host; pkill -x speakd-host; pkill -x rtspserve-host; pkill -x keyd-host; pkill -x ledd-host; pkill -x mdnsd-host; pkill -x wifid-host; pkill -x watchd-host
}
verdict() {
	echo "$1: $(grep -c '^ok ' /tmp/test-$1.out) ok, $(grep -c '^FAIL' /tmp/test-$1.out) FAIL, $(tail -1 /tmp/test-$1.out)"
	grep '^FAIL' /tmp/test-$1.out | cut -c1-400
}
cd ~/cloud-cam/rtsptest || exit 1
WANT=${*:-update slotctl ledd mdns claim wifi settings clips watchd second sound speakd setup}
for t in $WANT; do
	stop_all 2> /dev/null
	case $t in
	update)  timeout 700 python3 pi_update_test.py > /tmp/test-update.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-update.out; verdict update ;;
	slotctl) timeout 200 python3 pi_slotctl_test.py > /tmp/test-slotctl.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-slotctl.out; verdict slotctl ;;
	ledd)    timeout 200 python3 pi_ledd_test.py > /tmp/test-ledd.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-ledd.out; verdict ledd ;;
	mdns)    timeout 300 python3 pi_mdns_test.py > /tmp/test-mdns.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-mdns.out; verdict mdns ;;
	claim)   timeout 600 python3 pi_claim_test.py > /tmp/test-claim.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-claim.out; verdict claim ;;
	wifi)    timeout 480 python3 pi_wifi_test.py > /tmp/test-wifi.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-wifi.out; verdict wifi ;;
	settings) timeout 200 python3 pi_settings_test.py > /tmp/test-settings.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-settings.out; verdict settings ;;
	clips)   timeout 300 python3 pi_clips_test.py > /tmp/test-clips.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-clips.out; verdict clips ;;
	watchd)  timeout 600 python3 pi_watchd_test.py > /tmp/test-watchd.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-watchd.out; verdict watchd ;;
	setup)   pkill -x setupd-host; timeout 900 python3 pi_setup_test.py > /tmp/test-setup.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-setup.out; verdict setup ;;
	second)  timeout 300 python3 pi_second_test.py > /tmp/test-second.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-second.out; verdict second ;;
	sound)   timeout 300 python3 pi_sound_test.py > /tmp/test-sound.out 2>&1 < /dev/null; echo "exit $?" >> /tmp/test-sound.out; verdict sound ;;
	speakd)  timeout 200 bash pi_speakd_test.sh > /tmp/test-speakd.out 2>&1 < /dev/null; echo "speakd: output of $(wc -l < /tmp/test-speakd.out) lines in /tmp/test-speakd.out (read it)" ;;
	esac
done
stop_all 2> /dev/null
exit 0
