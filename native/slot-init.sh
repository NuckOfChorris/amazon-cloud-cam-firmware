#!/system/bin/sh
# Started once by init from our own ramdisk (service "benchslot" in
# init.mt7628.rc, see tools/make_bootimg.py --wifi). When this start is the
# trial of a newly written image, slotctl waits for the camera to work
# (picture arriving, a network address, and a login accepted by the control
# service) and then marks the slot successful; if that does not happen in
# five minutes it restarts the camera, and after the trial's starts are
# used up the bootloader goes back to the other image by itself. When the
# running slot is already marked successful it does nothing.
exec /bench/slotctl watch /tmp/state/stream /tmp/state/reached 300 2>> /tmp/slotctl.log
