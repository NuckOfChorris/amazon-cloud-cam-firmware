#!/system/bin/sh
# Started by init from our own ramdisk (service "benchbus" in
# init.mt7628.rc, see tools/make_bootimg.py --wifi). Keeps the speaker's
# sound device running at 16 kHz (native/spkbus.c), which the video chip's
# echo canceller needs: with the canceller on, the microphone runs on that
# clock. The stream script (native/rtsp-init.sh) looks for the running clock
# before it asks for the canceller, and does without when it is not there;
# speak plays through spkbus when it runs and by itself when it does not.
#
# To switch all of it off, put 0 into /data/bench/settings/echo-cancel and
# restart the camera: no spkbus, no register correction, the stream without
# the canceller (and with the hold-back instead), speak at 44.1 kHz.
#
# spkbus ends by itself when it cannot get the clock going. It is then tried
# again, less and less often. Its messages go to /tmp, which is RAM, and are
# appended (watchd cuts a log that grows: native/watchd.c).
W=30
while true; do
	E=1
	[ -s /data/bench/settings/echo-cancel ] && E=$(cat /data/bench/settings/echo-cancel)
	if [ "$E" != 0 ]; then
		/bench/spkbus 9999 2>> /tmp/spkbus.log
		echo "spkbus ended ($?); again in $W s" >> /tmp/spkbus.log
	fi
	sleep $W
	[ $W -lt 600 ] && W=$((W * 2))
done
