#!/system/bin/sh
# Started once by init from our own ramdisk (service "benchguard"). The last
# line of defence for a new image that is on trial.
#
# "slotctl watch" (native/slot-init.sh) marks a trial start successful when
# the camera works, and restarts the camera after five minutes when it does
# not; each such start costs the trial one of its tries, and with none left
# the bootloader goes back to the image before. That needs slotctl to run.
# An image in which it does not (missing, damaged, hanging) would sit there
# for ever, and the only cure was pulling the plug three times.
#
# So this script, which needs nothing of ours but a shell: seven minutes
# after the start it asks whether the running slot is marked successful. If
# it is not, or if slotctl cannot even be run, the camera is restarted.
#
# It does nothing when the slot record cannot be read or makes no sense: a
# start that cannot be counted must not become a loop.
sleep 420
OUT=$(/bench/slotctl show 2> /dev/null)
R=$?
if [ $R = 126 ] || [ $R = 127 ]; then
	log -t benchguard "slotctl cannot be run ($R): this image is not in order. Restarting"
	sync
	/system/bin/reboot
	exit 0
fi
case "$OUT" in
*record=valid*) ;;
*)
	log -t benchguard "the slot record cannot be read: nothing to do here"
	exit 0
	;;
esac
case "$OUT" in
*running=a*) L="a: " ;;
*running=b*) L="b: " ;;
*)
	log -t benchguard "which slot is running is not known: nothing to do here"
	exit 0
	;;
esac
if echo "$OUT" | grep "^$L" | grep -q "successful=1"; then
	exit 0
fi
log -t benchguard "seven minutes after the start the running slot is still on trial: restarting"
sync
/system/bin/reboot
exit 0
