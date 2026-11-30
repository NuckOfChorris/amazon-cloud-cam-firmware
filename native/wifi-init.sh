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
# NOT YET PROVEN ON A NETWORK (30 Nov 2026): the camera's antenna was not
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
# this runs at every start. So the attempts that did not get through are
# counted (the count is cleared a minute after the driver and
# wpa_supplicant are up), and after three in a row the driver is loaded
# later and later: after 2 minutes, then 4, 8 and so on up to an hour. It is
# never given up: a camera without a cable has no other way to be reached,
# and the pause is there so that a driver that cannot start does not make
# the camera restart twice a minute. (Until 30 Nov 2026 Wi-Fi was left off
# after three, "so that the cable still gives a way in".) At nine the count
# is not written any more: one start an hour for ever, and no wear.
c=$(cat $D/load-tries 2>/dev/null)
case "$c" in
"") c=0 ;;
[1-9]) ;;
*) c=9 ;;
esac
# leave time to get in (over the cable, or by SSH) before the driver is loaded
P=20
if [ $c -ge 3 ]; then
	P=120
	n=3
	while [ $n -lt $c ] && [ $P -lt 3600 ]; do
		P=$((P * 2))
		n=$((n + 1))
	done
	[ $P -gt 3600 ] && P=3600
	say "$c starts in a row did not get through: the driver is loaded in $P s"
fi

if [ ! -d /sys/class/net/wlan0 ]; then
	if [ $c -lt 9 ]; then
		echo $((c + 1)) > $D/load-tries
		sync
	fi
	# tell watchd (native/watchd.c) that this wait is on purpose: it starts
	# Wi-Fi again when the camera has had no address for five minutes
	mkdir -p /tmp/wifid
	touch /tmp/wifid/driver-wait
	sleep $P
	rm -f /tmp/wifid/driver-wait
	insmod /sbin/mt_wifi.ko
	n=0
	while [ ! -d /sys/class/net/wlan0 ] && [ $n -lt 20 ]; do
		sleep 1
		n=$((n + 1))
	done
fi
if [ ! -d /sys/class/net/wlan0 ]; then
	say "the driver gave no wlan0: no Wi-Fi for now (watchd starts this script again)"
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
