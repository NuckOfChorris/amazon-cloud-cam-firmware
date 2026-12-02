#!/system/bin/sh
# Run by keyd (native/keyd.c) after a reset or a claim, as root: the stream
# and the control service read the login once at their start, as root, and
# then give root up, so a changed login means starting them again. In the
# image as /bench/restart.sh.
# After a reset (keyd says which it was) the stored Wi-Fi networks go too:
# wifid (native/wifid.c) forgets them when it finds this file in its
# directory, stops Wi-Fi, and the Wi-Fi script then restarts a camera that
# has no cable into set-up mode.
if [ "$KEYD_EVENT" = reset ] && [ -d /data/bench/wifi ]; then
	touch /data/bench/wifi/forget-all
	rm -f /data/bench/wifi/setup-next /data/bench/wifi/setup-trial
	sync
fi
/system/bin/stop benchstream
/system/bin/stop benchspeak
sleep 1
/system/bin/start benchspeak
/system/bin/start benchstream
