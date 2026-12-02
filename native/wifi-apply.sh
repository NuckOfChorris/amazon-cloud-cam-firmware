#!/system/bin/sh
# Run by wifid (native/wifid.c) after it has rewritten the list of Wi-Fi
# networks:
#
#   wifi-apply.sh on    a network was stored (or one of several taken away)
#   wifi-apply.sh off   the last network was taken away
#
# on: when wpa_supplicant is running it reads the list again and looks for a
# network; when Wi-Fi is not running at all, the service that brings it up
# (benchwifi, native/wifi-init.sh) is started. off: Wi-Fi is stopped and the
# radio switched off.
export ANDROID_ROOT=/system
export ANDROID_DATA=/data
D=/data/bench/wifi
W="/system/bin/wpa_cli -p $D/sockets -i wlan0"
case "$1" in
on)
	# In set-up mode (native/setup-init.sh) the radio has the access point
	# driver, and joining a network takes a start with the other one. The
	# new network is on trial in that start (see "trial" in wifi-init.sh).
	# Three seconds first: the page that sent it reads the answer.
	if [ -e /tmp/wifid/setup-mode ]; then
		log -t benchwifi "a network was stored in set-up mode: restarting to join it"
		echo trial > $D/setup-trial
		rm -f $D/setup-next
		sync
		sleep 3
		reboot
		exit 0
	fi
	if [ -d /sys/class/net/wlan0 ] && $W ping 2> /dev/null | grep -q PONG; then
		log -t benchwifi "the list of networks changed: wpa_supplicant reads it again"
		if $W reconfigure 2> /dev/null | grep -q OK; then
			$W reconnect > /dev/null 2>&1
		else
			log -t benchwifi "it did not take the new list: starting Wi-Fi again"
			/system/bin/stop benchwifi
			sleep 1
			/system/bin/start benchwifi
		fi
	else
		log -t benchwifi "a network was stored: starting Wi-Fi"
		# a new network is a new reason to try (see the count in wifi-init.sh)
		rm -f $D/load-tries
		/system/bin/stop benchwifi
		sleep 1
		/system/bin/start benchwifi
	fi
	;;
off)
	log -t benchwifi "no network is stored any more: stopping Wi-Fi"
	/system/bin/stop benchwifi
	$W terminate > /dev/null 2>&1
	[ -d /sys/class/net/wlan0 ] && ip link set wlan0 down
	# The Wi-Fi script decides what a camera without a network does now: with
	# an address on the cable, nothing; without, it restarts into set-up mode.
	sleep 1
	/system/bin/start benchwifi
	;;
*)
	exit 1
	;;
esac
exit 0
