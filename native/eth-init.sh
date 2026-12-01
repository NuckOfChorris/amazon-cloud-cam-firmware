#!/system/bin/sh
# Started by init in place of Amazon's dhcpcd_eth2.sh (service "dhcpcd_eth2"
# in init.mt7628.rc, see tools/make_bootimg.py --wifi). The Ethernet port:
#
#   - It always has the bench address the bootloader passes (ro.boot.ethip,
#     a link-local address), so a cable straight to the PC works as before.
#   - It also asks the network for an address (DHCP), for as long as it
#     takes, under this unit's own name: "cloudcam-" and the last six digits
#     of the address Amazon gave the unit (/bench/ident, native/ident.c).
#     Plugged into the home network, the camera gets an address there as
#     well; no address is written down here.
#   - It shows the network a hardware address of this unit's own, derived
#     from the same source. The port itself (eth2) cannot carry it: the
#     driver puts back the address the bootloader passes on the kernel
#     command line (00:11:22:33:44:55, the same on every unit) each time the
#     port is brought up, and refuses a change while it is up. So a bridge
#     "lan0" with eth2 as its only port carries the unit's address, and the
#     network addresses and the DHCP client sit on the bridge. Two cameras on
#     one network no longer collide.
#     If the unit's address cannot be read or the bridge cannot be made, the
#     port is used directly with the placeholder and the name "cloudcam", as
#     before bench13.
#   - No default route is taken (--nogateway): the camera talks to its own
#     subnet only, which is also all that its services answer.
#
# Amazon's script used the bench address alone whenever the bootloader gave
# one, which it always does on this unit.
#
# It also writes /tmp/unit.info (id, name, firmware, version) for the control service
# (GET /info) and for mdnsd, which announces the unit under that name.
#
# The log (/tmp/eth.log) names the unit but holds no hardware address.
rm -f /tmp/eth.log
exec >> /tmp/eth.log 2>&1
BENCH=$(getprop ro.boot.ethip)
H=$(/bench/ident name)
[ -n "$H" ] || H=cloudcam
M=$(/bench/ident eth-mac)
ID=$(/bench/ident id)
if [ -n "$ID" ]; then
	{
		echo "id=$ID"
		echo "name=$H"
		echo "firmware=$(cat /bench/version)"
		[ -r /bench/release ] && echo "version=$(cat /bench/release)"
	} > /tmp/unit.info.new
	chmod 644 /tmp/unit.info.new
	mv /tmp/unit.info.new /tmp/unit.info
fi
IF=eth2
ip link set eth2 up
if [ -n "$M" ]; then
	# Made once; found again if init starts this script a second time.
	[ -d /sys/class/net/lan0 ] || ip link add name lan0 type bridge
	echo 0 > /sys/class/net/lan0/bridge/forward_delay
	ip link set lan0 address "$M"
	[ -d /sys/class/net/lan0/brif/eth2 ] || ip link set eth2 master lan0
	ip link set lan0 up
	if [ -d /sys/class/net/lan0/brif/eth2 ] && [ "$(cat /sys/class/net/lan0/address)" = "$M" ]; then
		IF=lan0
		echo "lan0: bridge over eth2 with this unit's own hardware address"
	else
		ip link set eth2 nomaster
		ip link del lan0
		echo "lan0: could not be set up; eth2 is used with the bootloader's address"
	fi
else
	echo "no address of this unit's own found; eth2 is used with the bootloader's address"
fi
echo "name $H on $IF"
case "$BENCH" in
[0-9]*.[0-9]*.[0-9]*.[0-9]*)
	ip addr add "$BENCH/16" brd + dev $IF
	echo "bench address $BENCH on $IF"
	;;
esac
while true; do
	/system/bin/dhcpcd -ABKL --timeout 0 --nogateway -h "$H" $IF
	echo "dhcpcd ended ($?); again in 10 s"
	sleep 10
done
