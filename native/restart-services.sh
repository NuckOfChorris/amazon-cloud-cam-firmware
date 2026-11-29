#!/system/bin/sh
# Run by keyd (native/keyd.c) after a reset or a claim, as root: the stream
# and the control service read the login once at their start, as root, and
# then give root up, so a changed login means starting them again. In the
# image as /bench/restart.sh.
/system/bin/stop benchstream
/system/bin/stop benchspeak
sleep 1
/system/bin/start benchspeak
/system/bin/start benchstream
