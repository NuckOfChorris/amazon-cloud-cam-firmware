#!/system/bin/sh
# Started by init from our own ramdisk (service "benchspeak" in
# init.mt7628.rc, see tools/make_bootimg.py --wifi). The announce service:
# a sound sent to TCP port 8555, with the stream's user name and password,
# is played through the speaker (native/speakd.c, native/speak.c).
#
# speakd opens the port and reads the password file as root, then runs as
# user 9999 ("nobody") with the groups for the network and the sound devices.
# The speaker volume it is given to keep lives in /data/bench/settings, which
# init makes and hands to that user. Its messages go to /tmp, which is RAM.
# The last two arguments are for GET /info: the file the Ethernet script
# writes (which unit this is) and the stream's port (native/rtsp-init.sh).
# The last two are for updates over the network: where an update file that
# was sent is put down for the updater (native/otad.c), and the updater's
# status file. And two for Wi-Fi: where a request to store or take away a
# network is put down for wifid (native/wifid.c), and wifid's status file.
# The last two: the files in which gstrun says whether something moves, and
# what the picture is doing (night vision, the light sensor). After them:
# the file in which rtspserve keeps the stream's latest key frame, and the
# directory of its clips of motion. The last two are for GET /health: what
# watchd has seen and done (native/watchd.c), and how often the pipeline was
# started (native/rtsp-init.sh). The very last: the file in which gstrun
# says which sounds are heard. Messages are appended: watchd cuts a log
# that grows.
exec /bench/speakd 8555 /data/bench/rtsp.conf 9999 /bench/speak /data/bench/settings /tmp/unit.info 8554 /tmp/state/stream /tmp/keyd /tmp/update/incoming /tmp/otad/status /tmp/state/wifi-request /tmp/wifid/status /tmp/motion/state /tmp/motion/picture /tmp/state/keyframe /data/bench/clips /tmp/watchd/status /tmp/stream-starts /tmp/motion/sound 2>> /tmp/speakd.log
