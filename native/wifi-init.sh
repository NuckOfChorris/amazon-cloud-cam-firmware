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
# First join on 1 Dec 2026, with the antenna on: WPA2, an address by DHCP,
# the stream for a minute without a packet missing. Until then every try had
# ended with the access point not answering, which was not the antenna but
# the driver's hardware address (see "profile" below).
export ANDROID_ROOT=/system
export ANDROID_DATA=/data
D=/data/bench/wifi
W="/system/bin/wpa_cli -p $D/sockets -i wlan0"
say() { log -t benchwifi "$*"; }

# Five presses of the button ask for set-up mode: keyd (native/keyd.c) leaves
# a mark, and whichever loop of this script is running acts on it.
button() {
	if [ -e /tmp/keyd/setup ]; then
		say "the button asked for set-up mode: restarting into it"
		echo asked > $D/setup-next
		sync
		reboot
		sleep 60
	fi
}

# ---- What kind of start is this? ----
# Normal: a network is stored, and the camera joins it (the rest of this
# script). Set-up mode (native/setup-init.sh): the camera is a network of
# its own with a page for giving it one. That takes another driver, and a
# start has one driver or the other, so it is decided here, before either is
# loaded. Set-up mode it is when no network is stored, or when the file
# setup-next says so: "asked" (the button, above) or "failed" (a network
# given in set-up mode could not be joined, see "trial" below).
SETUP=
if [ -e $D/setup-next ]; then
	SETUP=asked
	grep -q "^failed" $D/setup-next && SETUP=failed
	rm -f $D/setup-next
	sync
elif [ ! -s $D/wpa.conf ]; then
	SETUP=none
fi
if [ -n "$SETUP" ] && [ ! -s /bench/mt7628.ko ]; then
	say "set-up mode is not in this image"
	SETUP=
	if [ ! -s $D/wpa.conf ]; then
		say "no $D/wpa.conf: Wi-Fi stays off"
		exit 0
	fi
fi
if [ "$SETUP" = none ]; then
	# A camera on a cable that was never given a Wi-Fi network needs no
	# network of its own: it can be given one over the cable (and the button
	# still asks for set-up mode).
	n=0
	while [ $n -lt 20 ]; do
		ip -4 addr show lan0 2> /dev/null | grep "inet " | grep -v "inet 169\.254\." | grep -q "inet " && break
		sleep 2
		n=$((n + 2))
	done
	if [ $n -lt 20 ]; then
		say "no Wi-Fi network is stored and the cable has an address: Wi-Fi stays off"
		while true; do
			sleep 5
			button
		done
	fi
fi
[ -n "$SETUP" ] && exec /system/bin/sh /bench/setup.sh $SETUP

# A network given in set-up mode is on trial in the start after it
# (native/wifi-apply.sh leaves the file setup-trial). Joined: the trial is
# over. Not joined three minutes after wpa_supplicant was started: the
# network is forgotten again (wifid does that at the next start, told by the
# file forget-newest) and the camera goes back to set-up mode, where the page
# says so. Otherwise a mistyped password would leave a camera that nobody
# can reach.
trial() {
	[ -e $D/setup-trial ] || return
	if $W status 2> /dev/null | grep -q "^wpa_state=COMPLETED" && ip -4 addr show wlan0 2> /dev/null | grep -q "inet "; then
		rm -f $D/setup-trial
		sync
		say "the network given in set-up mode works"
	elif [ $n -ge 180 ]; then
		say "the network given in set-up mode could not be joined in $n s: forgetting it, back to set-up mode"
		rm -f $D/setup-trial
		echo failed > $D/setup-next
		touch $D/forget-newest
		sync
		reboot
		sleep 60
	fi
}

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

# The driver's hardware address. It takes it from the kernel's copy of the
# identity store, and on this firmware that copy is empty (the kernel reads
# the store before the eMMC is there: the same hole as the light sensor's
# calibration, see native/gstrun.c). It then sends from 00:00:00:00:00:00,
# and no access point answers that: seen 1 Dec 2026, every join ended as
# "ASSOC-REJECT status_code=1" with a strong signal. `ip link set address`
# is refused by the driver. What it does take is a line "MacAddress=" in its
# settings file, read each time the interface is brought up. So: a copy of
# Amazon's settings directory in RAM (in a directory of root's) with that
# line added, laid over the original. Nothing on the eMMC changes. The
# address is this unit's own Wi-Fi address, the twelve digits `ident id`
# gives.
# (R, not P: P is the pause before the driver is loaded. Releases 1.1 to 1.3
# used P for both, and the pause was no pause.)
R=/system/etc/Wireless/RT2860
profile() {
	grep -q "^MacAddress=" $R/RT2860.dat 2> /dev/null && return 0	# laid over already
	ID=$(/bench/ident id)
	M="${ID:0:2}:${ID:2:2}:${ID:4:2}:${ID:6:2}:${ID:8:2}:${ID:10:2}"
	if [ ${#ID} != 12 ] || [ ${#M} != 17 ]; then
		say "this unit's own address could not be read: Wi-Fi would send from an address of zeros"
		return 1
	fi
	mkdir -p /tmp/wifid
	rm -rf /tmp/wifid/profile
	mkdir /tmp/wifid/profile && cp $R/* /tmp/wifid/profile/ || return 1
	{
		echo
		echo "MacAddress=$M"
	} >> /tmp/wifid/profile/RT2860.dat
	chmod 755 /tmp/wifid/profile
	chmod 644 /tmp/wifid/profile/*
	mount -o bind /tmp/wifid/profile $R || return 1
	grep -q "^MacAddress=" $R/RT2860.dat
}
if profile; then
	# a driver that was up before this (loaded by hand, or an older start)
	# reads the file when its interface comes up again
	if [ -d /sys/class/net/wlan0 ] && [ "$(cat /sys/class/net/wlan0/address)" = "00:00:00:00:00:00" ]; then
		$W terminate > /dev/null 2>&1
		ip link set wlan0 down
		ip link set wlan0 up
	fi
else
	say "the driver's settings could not be given this unit's address"
fi
# With the cable in as well, two interfaces are in one subnet: each answers
# only for its own address.
echo 1 > /proc/sys/net/ipv4/conf/all/arp_ignore
echo 2 > /proc/sys/net/ipv4/conf/all/arp_announce


# never two drivers for one radio in one start (the kernel cannot unload one)
if grep -q "^mt7628 " /proc/modules; then
	say "the access point driver is loaded in this start: restarting for Wi-Fi"
	sync
	reboot
	sleep 60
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

# Answers from the Wi-Fi address leave by Wi-Fi. The kernel chooses the way
# out by the destination alone. A camera that has (or had) a cable has two
# interfaces in one subnet, and the cable's port keeps its address and its
# route when the cable is pulled (the port is the processor's own side of a
# built-in switch: it never loses its link). Seen 1 Dec 2026: the cable was
# unplugged and the camera, still on Wi-Fi, answered nobody, because every
# answer went into the dead port. So: one more routing table with Wi-Fi as
# its only way, and a rule that sends there whatever comes from the Wi-Fi
# address. Looked at every 5 s, because the address comes and changes with
# the router's lease.
routed=
while ip rule del table 100 2> /dev/null; do :; done
by_source() {
	set -- $(ip -4 addr show wlan0 2> /dev/null | grep "inet ")
	a=${2%/*}
	[ "$a" = "$routed" ] && return
	[ -n "$routed" ] && ip rule del from $routed table 100 2> /dev/null
	routed=
	[ -n "$a" ] || return
	if ip route replace default dev wlan0 table 100 && ip rule add from $a table 100; then
		routed=$a
		say "what comes from the Wi-Fi address leaves by Wi-Fi"
	fi
}

supplicant
(
	# Amazon's wpa_supplicant does not look again by itself when a first
	# look found nothing (seen 1 Dec 2026: it sat "DISCONNECTED" for three
	# minutes beside its own access point until it was told to connect once
	# more). So it is told again every 20 s for as long as it is doing
	# nothing; while it is scanning, joining or connected it is left alone.
	# What gets it going is "scan": it joins from the results by itself.
	# "reconnect" alone is answered with OK and nothing happens.
	n=0
	while true; do
		sleep 5
		n=$((n + 5))
		by_source
		button
		trial
		[ $((n % 20)) = 0 ] || continue
		[ $n = 60 ] && rm -f $D/load-tries
		if ! $W ping 2> /dev/null | grep -q PONG; then
			# start it again if it ever dies
			supplicant
			continue
		fi
		case "$($W status 2> /dev/null | grep "^wpa_state=")" in
		wpa_state=DISCONNECTED | wpa_state=INACTIVE)
			$W reconnect > /dev/null 2>&1
			$W scan > /dev/null 2>&1
			;;
		esac
		if [ "$(cat /sys/class/net/wlan0/address 2> /dev/null)" = "00:00:00:00:00:00" ] && [ $((n % 300)) = 0 ]; then
			say "wlan0 has an address of zeros: no access point will answer it"
		fi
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
