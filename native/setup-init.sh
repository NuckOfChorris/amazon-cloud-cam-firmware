#!/system/bin/sh
# Set-up mode: the camera is a Wi-Fi network of its own, so that somebody
# with a phone and nothing else can tell it which network to join.
#
#   setup.sh none|asked|failed
#
# Run by the Wi-Fi script (native/wifi-init.sh, service "benchwifi") in place
# of its normal work, in a start in which
#   none     no network is stored (a camera that was never given one, or one
#            that was reset), or
#   asked    the button was pressed five times, or
#   failed   a network given in set-up mode could not be joined.
#
# Why a start of its own: the radio has two drivers and neither does both
# jobs. Amazon's (mt_wifi.ko) can only join a network; MediaTek's own access
# point driver (mt7628.ko, built by tools/apdriver) can only be one. The
# kernel cannot unload a driver, so a start has one or the other, and going
# from set-up mode to normal work is a restart.
#
# What happens here:
#   1. Settings for the access point driver are laid over Amazon's (in RAM,
#      as wifi-init.sh does for the client): a network named like the camera
#      (cloudcam-<last six>), no password, channel 1, this unit's own
#      hardware address.
#   2. /bench/apload loads the driver (see native/apload.c for how, and for
#      what keeps that from doing harm).
#   3. ra0 gets the address 192.168.4.1; dnsmasq gives addresses to whoever
#      joins and answers every name with ours, so that a phone's "is this
#      the internet?" question lands on our page and the phone opens it.
#   4. /bench/setupd serves the page (native/setupd.c).
#   5. The radio lists what it hears, for the page: every 45 s until a phone
#      has joined, then no more (the radio leaves its channel for seconds to
#      listen, and a phone that has just joined and gets no answers is slow
#      to show the page).
#
# How it ends:
#   - Somebody gives a network: wifid stores it and runs wifi-apply.sh, which
#     sees set-up mode, marks the network as on trial and restarts the
#     camera. The normal start then has three minutes to join it; if it
#     cannot, the network is forgotten again and the camera comes back here
#     ("failed").
#   - Nobody does, and networks are stored (the button was pressed, or a
#     trial failed): after ten minutes (twenty once a phone has joined) the
#     camera restarts normally. With nothing stored it stays here.
#
# The network has no password because the camera has nowhere to show one.
# What that costs and what is done about it is in native/setupd.c.
export ANDROID_ROOT=/system
export ANDROID_DATA=/data
D=/data/bench/wifi
T=/tmp/wifid
R=/system/etc/Wireless/RT2860
ADDR=192.168.4.1
REASON=${1:-none}
say() { log -t benchsetup "$*"; }

mkdir -p $T
# others look at these two: the light (ledd), the page (setupd), the script
# run when a network is stored (wifi-apply.sh), and watchd, which must not
# "start Wi-Fi again" while there is no network address on purpose
echo "$REASON" > $T/setup-mode
chmod 644 $T/setup-mode
touch $T/driver-wait
say "set-up mode ($REASON)"

# Something went wrong: say so, wait (so that a camera that cannot do this
# does not restart twice a minute), then start again.
give_up() {
	say "$1: restarting in $2 s"
	sleep $2
	sync
	reboot
	exit 1
}

# never two drivers for one radio in one start
if grep -q "^mt_wifi " /proc/modules; then
	echo "$REASON" > $D/setup-next
	sync
	give_up "Amazon's driver is loaded in this start" 5
fi

NAME=$(/bench/ident name)
[ -n "$NAME" ] || NAME=cloudcam
ID=$(/bench/ident id)
M="${ID:0:2}:${ID:2:2}:${ID:4:2}:${ID:6:2}:${ID:8:2}:${ID:10:2}"

if [ ! -d /sys/class/net/ra0 ]; then
	rm -rf $T/profile
	mkdir $T/profile || give_up "no place for the driver's settings" 600
	cp $R/SingleSKU.dat* $T/profile/ 2> /dev/null
	{
		echo "Default"
		# region 0 is channels 1 to 11, allowed everywhere
		echo "CountryRegion=0"
		echo "BssidNum=1"
		echo "SSID1=$NAME"
		echo "WirelessMode=9"
		echo "Channel=1"
		echo "AutoChannelSelect=0"
		echo "BeaconPeriod=100"
		echo "DtimPeriod=1"
		echo "TxPower=100"
		echo "HT_BW=0"
		echo "HT_GI=1"
		echo "HT_MCS=33"
		echo "HT_HTC=1"
		echo "HT_BAWinSize=64"
		echo "HT_AutoBA=1"
		echo "HT_AMSDU=0"
		echo "WmmCapable=1"
		echo "AuthMode=OPEN"
		echo "EncrypType=NONE"
		echo "MaxStaNum=4"
		echo "NoForwarding=1"
		echo "HideSSID=0"
		echo "IdleTimeout=300"
		[ ${#ID} = 12 ] && echo "MacAddress=$M"
	} > $T/profile/RT2860.dat
	chmod 755 $T/profile
	chmod 644 $T/profile/*
	mount -o bind $T/profile $R || give_up "the driver's settings could not be laid over Amazon's" 600
	/bench/apload /bench/mt7628.ko >> $T/setup.log 2>&1 || give_up "the access point driver could not be loaded" 600
	n=0
	while [ ! -d /sys/class/net/ra0 ] && [ $n -lt 10 ]; do
		sleep 1
		n=$((n + 1))
	done
fi
[ -d /sys/class/net/ra0 ] || give_up "the driver gave no ra0" 600
ip link set ra0 up || give_up "ra0 could not be brought up" 600
ip addr add $ADDR/24 dev ra0 2> /dev/null
say "the network $NAME is up"

# Addresses for whoever joins, and every name answered with ours. Its
# standard input is a pipe that never says anything: Android's dnsmasq
# takes orders there and must not see it end.
(
	while true; do
		(while true; do sleep 3600; done) | /system/bin/dnsmasq --keep-in-foreground --interface=ra0 --bind-interfaces \
			--no-resolv --no-hosts --dhcp-authoritative --dhcp-range=192.168.4.10,192.168.4.60,10m \
			--dhcp-option=3,$ADDR --dhcp-option=6,$ADDR --address=/#/$ADDR \
			--dhcp-leasefile=$T/leases --pid-file=$T/dnsmasq.pid --user=root >> $T/setup.log 2>&1
		say "dnsmasq ended ($?); again in 5 s"
		sleep 5
	done
) &

# the page
(
	while true; do
		/bench/setupd 80 9999 /bench/setup-page "$NAME" /tmp/state/wifi-request $T/status $T/survey $T/setup-mode >> $T/setup.log 2>&1
		say "setupd ended ($?); again in 5 s"
		sleep 5
	done
) &

n=0		# seconds in set-up mode, roughly
round=0
LIMIT=600
while true; do
	if [ $((round % 9)) = 0 ] && [ ! -s $T/leases ]; then
		# what the radio hears; it leaves its channel for a few seconds
		iwpriv ra0 set SiteSurvey=1 > /dev/null 2>&1
		sleep 4
		n=$((n + 4))
		if iwpriv ra0 get_site_survey > $T/survey.new 2> /dev/null; then
			chmod 644 $T/survey.new
			mv $T/survey.new $T/survey
		fi
	fi
	round=$((round + 1))
	sleep 5
	n=$((n + 5))
	# somebody has joined: give them time
	[ -s $T/leases ] && LIMIT=1200
	if [ -s $D/wpa.conf ] && [ $n -ge $LIMIT ]; then
		say "nobody gave a network in $LIMIT s: a normal start"
		sync
		reboot
	fi
done
