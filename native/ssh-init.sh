#!/system/bin/sh
# Started by init from our own ramdisk (service "benchssh"). SSH for root,
# key login only (native/dropbear): "maintenance access".
#
# It can be switched off. The SSH server runs while either of these holds:
#   - the setting "ssh" (the control service's PUT /ssh; Home Assistant's
#     switch "Maintenance access") does not say 0. No file means DEFAULT
#     below.
#   - /tmp/keyd/ssh exists: the button was pressed three times within three
#     seconds, which gives one hour (native/keyd.c). So there is a way in for
#     somebody standing at the camera when the control service is not
#     reachable.
# When neither holds any more, this script ends. init then ends every
# process of the service, the open sessions with it, and starts the script
# again, which waits for one of the two.
#
# DEFAULT was 1 while the first camera was being worked on (up to bench28).
# From release 1.0 it is 0: the key on the owner's PC is the one file that
# gives complete control of every camera. A camera that is being worked on
# has the setting at 1.
#
# The host key lives in /data/bench so the camera keeps its identity across
# restarts. If /data cannot be used (full, damaged, wiped), a key made in RAM
# is used for this start, so there is still a way in; the PC will then warn
# that the host key changed, which is true.
#
# IPv4 only: with a router that hands out global IPv6 addresses, port 22
# would otherwise be reachable on one.
DEFAULT=0
wanted() {
	[ -e /tmp/keyd/ssh ] && return 0
	S=$(cat /data/bench/settings/ssh 2> /dev/null)
	case "$S" in
	0) return 1 ;;
	1) return 0 ;;
	esac
	[ $DEFAULT = 1 ]
}
while ! wanted; do
	sleep 2
done
K=/data/bench/dropbear_ed25519_host_key
if ! /bench/dropbearkey -y -f $K > /dev/null 2>&1; then
	mkdir -p /data/bench
	chmod 711 /data/bench
	rm -f $K
	/bench/dropbearkey -t ed25519 -f $K > /dev/null 2>&1
	sync
fi
if ! /bench/dropbearkey -y -f $K > /dev/null 2>&1; then
	K=/tmp/dropbear_ed25519_host_key
	rm -f $K
	/bench/dropbearkey -t ed25519 -f $K > /dev/null 2>&1
	log -t benchssh "no usable host key in /data/bench: using one made in RAM for this start"
fi
/bench/dropbear -F -r $K -p 0.0.0.0:22 &
D=$!
log -t benchssh "maintenance access is on: the SSH server runs"
while wanted && kill -0 $D 2> /dev/null; do
	sleep 2
done
log -t benchssh "maintenance access is off (or the server ended): ending it and its sessions"
# The server and every session it holds. A session's process has left this
# script's process group, so "kill 0" alone leaves open sessions running
# (seen 30 Nov 2026): every dropbear process is ended by name first.
for p in $(ps | grep "/bench/dropbear" | grep -v grep | while read u p rest; do echo $p; done); do
	kill $p 2> /dev/null
done
kill 0
exit 0
