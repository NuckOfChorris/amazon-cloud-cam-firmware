#!/system/bin/sh
# Started by init from our own ramdisk (service "benchwifi"). Brings Wi-Fi up
# without Amazon's framework: driver, wpa_supplicant, DHCP. Stays running and
# keeps trying; `stop benchwifi` ends it, `start benchwifi` starts it again.
#
# The network names and keys are not in the image. They are in
# /data/bench/wifi/wpa.conf, written by wifid (native/wifid.c) when a network
# is stored through the control service (from Home Assistant). Without that
# file the driver is not even loaded and the camera stays off Wi-Fi.
#
# /data/bench/wifi is root's (wifid makes it; init does too): the file is
# only READ by wpa_supplicant, through the wifi user's group. The one place
# in it that the wifi user owns is "sockets", for wpa_supplicant's control
# socket. This script changes no owner and no mode of anything: a file in a
# directory that another user can write is not something root should chown.
#
# NOT YET PROVEN ON A NETWORK (28 Nov 2026): the camera's antenna was not
# connected. Seen so far: the driver loads, the scan finds the network, the
# router did not accept the association.
export ANDROID_ROOT=/system
export ANDROID_DATA=/data
D=/data/bench/wifi
W="/system/bin/wpa_cli -p $D/sockets -i wlan0"
say() { log -t benchwifi "$*"; }

if [ ! -s $D/wpa.conf ]; then
	say "no $D/wpa.conf: Wi-Fi stays off"
	exit 0
fi

# The kernel restarts the camera on any driver fault (panic_on_oops), and
# this runs at every start. So count the attempts that did not get through,
# and leave Wi-Fi off after three, so that the cable still gives a way in.
# The count is cleared a minute after the driver and wpa_supplicant are up.
c=$(cat $D/load-tries 2>/dev/null)
case "$c" in
"") c=0 ;;
1 | 2) ;;
*)
	say "three starts did not get through: Wi-Fi left off. Delete $D/load-tries to try again"
	exit 0
	;;
esac

if [ ! -d /sys/class/net/wlan0 ]; then
	echo $((c + 1)) > $D/load-tries
	sync
	# leave time to get in over the cable before the driver is loaded
	sleep 20
	insmod /sbin/mt_wifi.ko
	n=0
	while [ ! -d /sys/class/net/wlan0 ] && [ $n -lt 20 ]; do
		sleep 1
		n=$((n + 1))
	done
fi
if [ ! -d /sys/class/net/wlan0 ]; then
	say "the driver gave no wlan0: Wi-Fi stays off"
	exit 0
fi

supplicant() {
	# end one that is still running (it detaches, so `stop` does not end it)
	$W terminate > /dev/null 2>&1
	n=0
	while [ -e $D/sockets/wlan0 ] && [ $n -lt 10 ]; do
		sleep 1
		n=$((n + 1))
	done
	rm -f $D/sockets/wlan0
	# wpa_supplicant gives up root for the wifi user: it reads wpa.conf through
	# its group and makes its socket in the directory that is its own
	/system/bin/wpa_supplicant -iwlan0 -Dnl80211 -c$D/wpa.conf -B
	# Amazon's wpa_supplicant starts "disconnected" and does not even scan
	# until it is told to connect (their Java framework did that). Seen
	# 28 Nov 2026: without this it sits in DISCONNECTED for ever. After it,
	# it keeps trying and rejoins by itself when the access point comes back.
	n=0
	while [ $n -lt 15 ]; do
		$W reconnect 2> /dev/null | grep -q OK && break
		sleep 1
		n=$((n + 1))
	done
	say "wpa_supplicant started and told to connect (tries: $n)"
}

supplicant
(
	sleep 60
	rm -f $D/load-tries
	# start it again if it ever dies
	while true; do
		sleep 60
		$W ping 2> /dev/null | grep -q PONG || supplicant
	done
) &

# The name the router sees: this unit's own (as on the cable, see
# native/eth-init.sh).
H=$(/bench/ident name)
[ -n "$H" ] || H=cloudcam
# Address by DHCP, never a fixed one. -A no ARP probe, -B stay in the
# foreground, -K ignore carrier, -L no link-local fallback (Amazon's options
# for wlan0). --timeout 0: wait for the router for ever (the default gives
# up after 30 s). --nogateway: no default route, so the camera can only talk
# to its own subnet.
while true; do
	say "asking for an address as $H"
	/system/bin/dhcpcd -ABKL --timeout 0 --nogateway -h "$H" wlan0
	say "dhcpcd ended ($?); again in 10 s"
	sleep 10
done
