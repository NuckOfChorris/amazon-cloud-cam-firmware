#!/system/bin/sh
# Started by init from our own ramdisk (service "benchssh"). SSH for root,
# key login only (native/dropbear).
#
# The host key lives in /data/bench so the camera keeps its identity across
# restarts. If /data cannot be used (full, damaged, wiped), a key made in RAM
# is used for this start, so there is still a way in; the PC will then warn
# that the host key changed, which is true.
#
# IPv4 only: with a router that hands out global IPv6 addresses, port 22
# would otherwise be reachable on one.
K=/data/bench/dropbear_ed25519_host_key
if ! /bench/dropbearkey -y -f $K > /dev/null 2>&1; then
	mkdir -p /data/bench
	chmod 700 /data/bench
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
exec /bench/dropbear -F -r $K -p 0.0.0.0:22
