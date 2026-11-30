#!/system/bin/sh
# Started by init from our own ramdisk (service "benchmdns" in
# init.mt7628.rc, see tools/make_bootimg.py --wifi). Lets the network find
# the camera by name: multicast DNS for <name>.local and the service
# _cloudcam._tcp (native/mdnsd.c). mdnsd opens its port as root and then
# runs as user 9999 ("nobody") with the group for the network. It waits by
# itself for /tmp/unit.info, which the Ethernet script writes. The two
# ports it announces are the control service's (native/speak-init.sh) and
# the stream's (native/rtsp-init.sh).
exec /bench/mdnsd 9999 /tmp/unit.info 8555 8554 /tmp/keyd/unclaimed 2>> /tmp/mdnsd.log
