#!/usr/bin/env python3
"""Make our own boot image from Amazon's: same kernel, changed ramdisk.

    python make_bootimg.py <boot_a.img> <out.img> [--report <changes.diff>]

For starting from RAM with the bench U-Boot (third build or later), which
refuses Amazon's own image and only starts one whose header name begins with
"bench". Background and the reason for every removal:
docs/reports/2026-11-27-firmware-survey.md.

Kernel: byte-identical to Amazon's (checked).

Ramdisk changes, each of which must match the stock text exactly once or the
script stops:

  removed   /sbin/update_uboot, /sbin/ota_applier          (the files)
  init.rota.rc   services ota_applier and uboot_updater and the trigger that
                 starts uboot_updater: nothing may rewrite the bootloader
  init.wifi.rc   the Wi-Fi driver is not loaded (the camera has a saved
                 network and must stay off it); load it by hand when wanted
  default.prop   ro.secure=0, ro.debuggable=1, ro.adb.secure=0,
                 service.adb.tcp.port=5555
  init.rc        the serial console shell runs as root
  init.usb.rc    adbd is started, not stopped, when USB is "none" (the camera
                 has no USB device port; adbd listens on TCP 5555)

Header: name "bench1"; androidboot.selinux=enforcing becomes permissive.
Amazon's signature is not copied; 8 kB of zeros follow the image.

With --wifi <dir> (the same directory, also holding dropbearmulti,
wifi-init.sh and authorized_keys) it makes "bench22", the image for a camera
on a network. (Each line below marked benchN came with that image; earlier
images lack it.) Everything of "bench2", and:

  removed   /sbin/adbd; the adb settings of the bench images are not applied
  added     /bench/dropbearmulti with the names dropbear, scp, dropbearkey;
            /bench/home/.ssh/authorized_keys (a PUBLIC key); /bench/wifi.sh
            /bench/ssh.sh (native/ssh-init.sh)
  init.zygote32.rc   the zygote service (Amazon's Java services) is removed
  init.rc            the two "onrestart restart zygote" lines are removed;
                     no service is "critical" any more (bench4)
  stream             /bench/rtspserve and native/rtsp-init.sh as
                     /bench/stream.sh in place of h264serve: RTSP on port
                     8554 with the password from tools/stream_password.py,
                     served by a process that is not root (bench4)
                     Night vision: Amazon's gc6500nightvision element in
                     the pipeline, automatic; the gstrun of this image hands
                     it the light sensor calibration (bench5)
                     Sound: the chip's Opus stream as a second RTSP track,
                     merged into the pipe by a funnel element (bench6)
                     /bench/mixer (native/mixer.c); the stream script sets
                     the microphone volume after each start (bench7)
                     Announce service: /bench/speakd and /bench/speak,
                     native/speak-init.sh as /bench/speak.sh, service
                     "benchspeak" (port 8555, the stream's login, not root);
                     /data/bench becomes 0711 and gets a settings directory
                     for user 9999 (bench9; there is no image "bench8", to
                     keep the name apart from the eighth bootloader build)
                     Talking back through the stream (rtspserve starts
                     /bench/speak for it). Ethernet: native/eth-init.sh as
                     /bench/eth.sh in place of Amazon's dhcpcd_eth2.sh: the
                     bench address and, as well, DHCP (bench10)
                     Echo cancelling: /bench/spkbus (native/spkbus.c) and
                     native/bus-init.sh as /bench/bus.sh, service "benchbus",
                     keep the speaker device running at 16 kHz; the stream
                     script then starts the microphone with the video chip's
                     canceller; speak plays through spkbus (bench11)
                     Control service: speakd also takes the microphone
                     volume and the day/night choice; gstrun follows the
                     latter while the stream runs (bench12)
                     Each unit its own name and Ethernet address:
                     /bench/ident (native/ident.c) reads the unit's address
                     from the identity store; eth.sh puts a bridge "lan0"
                     with that address over the port (the driver keeps the
                     bootloader's placeholder on eth2 itself) and uses the
                     unit's name for DHCP (bench13)
                     Found without an address: /bench/mdnsd
                     (native/mdnsd.c, service "benchmdns") answers
                     multicast DNS for <name>.local and announces the
                     service _cloudcam._tcp; speakd answers GET /info;
                     /bench/version holds this image's name (bench14)
                     The front light: /bench/ledd (native/ledd.c, service
                     "benchled"): off when idle, steady while the stream
                     is in use, flashing on a fault; rtspserve reports its
                     viewers, speakd passes them on and takes the light's
                     switch and "identify" (bench15)
                     The button and the login: /bench/keyd (native/keyd.c,
                     service "benchkey"): held ten seconds it forgets the
                     login and the settings; an unclaimed camera takes a
                     new login from Home Assistant, encrypted, within five
                     minutes of a button press (speakd /claim);
                     /bench/restart.sh starts the two services again
                     (bench16)
                     Two Linux image slots: the same image has to work
                     from boot_a and from boot_b, so /system is always
                     system_a (fstab: no "slotselect"; the camera's
                     system_b is another firmware version, and our
                     programs are built against system_a).
                     /bench/slotctl (native/slotctl.c) and service
                     "benchslot" (native/slot-init.sh): a slot on trial
                     is marked successful once the camera works, and the
                     camera restarts if it does not (bench17)
                     slotctl counts its time limit on the forward-only
                     clock (in bench17 the date's jump at start-up made
                     every trial restart at once) and never writes a
                     priority of 0 (bench18)
                     Updates over the network: /bench/otad (native/otad.c,
                     service "benchota", root) installs a signed update
                     that speakd was sent (POST /update) into the slot
                     that is not running and puts it on trial. The
                     millisecond clock of all our programs no longer
                     overflows after 24.86 days of running (bench19)
                     The infrared LEDs' brightness: gstrun holds them at
                     a level at night when asked (settings ir-fixed and
                     ir-level; speakd /ir-fixed, /ir-level); a reset by
                     the button forgets these too (bench20)
                     Wi-Fi networks without a cable: /bench/wifid
                     (native/wifid.c, service "benchwifid", root) keeps up
                     to four networks that speakd was sent sealed (POST
                     /wifi) and /bench/wifi-apply.sh applies a change.
                     Motion: the stream script adds Amazon's detector on
                     the video chip's second output, gstrun reports it,
                     speakd has /motion and /motion-sensitivity. mdnsd
                     announces the real level of the interface (bench21)
                     After a review: Wi-Fi's files in a directory of
                     root's own (/data/bench/wifi), the motion state in
                     one too (/tmp/motion); a network's key is never
                     replaced in place, and the network in use is not
                     taken away without a cable (bench22)
                     Picture settings (flip, mirror, bitrate, key-frame
                     distance, frame rate), privacy, the light sensor's
                     reading and the night state (gstrun), the front
                     light as a lamp and a privacy colour (ledd), health
                     figures and the clock set by whoever manages the
                     camera (speakd, api 7); the night vision element's
                     own messages no longer fill the log (bench23)
                     Motion zones (areas the detector ignores; gstrun,
                     speakd /motion-zones); the stream's latest key frame
                     kept by rtspserve and handed out as a still picture
                     (speakd /snapshot); gstrun can list an element's
                     properties and hand the video chip a configuration
                     of ours (GEO_CONFIG; not used by this image); api 8
                     (bench24)
                     Clips of motion kept on the camera (rtspserve; the
                     settings record and record-space; speakd /clips);
                     "on post-fs-data: mkdir /data/bench/clips"; api 9
                     (bench25)
                     The camera looks after itself: /bench/watchd
                     (native/watchd.c, service "benchwatch": Wi-Fi, the
                     control service or the camera started again when the
                     network, the service or the picture stays away, with
                     growing patience; logs in RAM cut back when they
                     grow) and native/guard-init.sh as /bench/guard.sh
                     (service "benchguard": a trial that nothing has
                     confirmed after seven minutes is restarted, with
                     nothing of ours needed but a shell). Wi-Fi is never
                     left off after failed starts any more. Maintenance
                     access (SSH) can be switched off (setting "ssh";
                     three presses of the button give an hour). The
                     updater refuses an image older than the one running
                     unless the button was pressed. More in /health;
                     api 10 (bench26)
                     A second, small stream: gstrun gives the video chip
                     Amazon's configuration with a second encoder added
                     (made on the camera at every start, only with the
                     setting "second-stream") and starts and tunes that
                     channel; rtspserve serves it at /sub; speakd
                     /second-stream, /second-size, /second-frame-rate,
                     /second-bitrate; watchd no longer asks the control
                     service in its first minute; api 11 (bench27)
                     Sound against picture: rtspserve marks the sound
                     earlier by the setting "sound-advance" (90 ms) and
                     holds a sound packet until a frame of its moment has
                     gone out; speakd /sound-advance; api 12 (bench28)
                     Release numbers: /bench/release holds "1.0", speakd
                     says it as "version" in /info; mdnsd sends its packets
                     from the routed address; SSH is off unless the setting
                     "ssh" says 1; api 13 (1.0, whose image is "bench100")
                     Wi-Fi: the driver is given this unit's own hardware
                     address through a copy of its settings file in RAM (it
                     sent from zeros); wpa_supplicant is told to scan while
                     it does nothing; each interface answers ARP only for
                     its own address (1.1)
                     Wi-Fi beside a cable that is or was plugged in: what
                     comes from the Wi-Fi address leaves by Wi-Fi (a rule
                     and a routing table of its own), and mdnsd answers on
                     every interface in the asker's network (1.2)
                     watchd: an address on a Wi-Fi interface counts as
                     "on a network" only while the interface is joined
                     (the DHCP client keeps the address when the access
                     point is gone) (1.3)
  init.mt7628.rc     services "benchssh" (SSH on port 22, IPv4, key login
                     only) and "benchwifi" (driver, wpa_supplicant, DHCP;
                     does nothing until the owner has stored a network);
                     "on post-fs-data: mkdir /data/bench"; Amazon's factory
                     reset trigger and its two services removed; their
                     "ping_logger" service disabled

With --stream <dir> (holding gstrun, h264serve and stream-init.sh, built by
native/build.sh) it makes "bench2", the image meant to start by itself from
the eMMC. On top of the above:

  removed   /sbin/update_verifier and its service: it can mark the running
            slot unbootable and restart into the other one, which is
            Amazon's and cannot start with our bootloader
  added     /bench/gstrun, /bench/h264serve, /bench/stream.sh
  init.mt7628.rc   Amazon's camera application (pimpserv) is not started;
                   service "benchstream" starts our stream and is restarted
                   by init when it ends
"""
import difflib
import gzip
import hashlib
import io
import struct
import sys

argv = sys.argv[1:]
report_path = None
if "--report" in argv:
    i = argv.index("--report")
    report_path = argv[i + 1]
    del argv[i:i + 2]
stream_dir = None
if "--stream" in argv:
    i = argv.index("--stream")
    stream_dir = argv[i + 1]
    del argv[i:i + 2]
# --trial-fail (with --wifi): a TEST image that cannot pass its trial. It is
# the same image under the name with an "x" added, but its control service
# is never started, so no login is ever accepted and Linux never marks the
# slot successful: for proving that a bad update comes back by itself.
trial_fail = "--trial-fail" in argv
if trial_fail:
    argv.remove("--trial-fail")
# --no-watchdogd (with --wifi): a TEST image for a bootloader that leaves the
# hardware watchdog armed across the jump to Linux (the tenth build,
# tools/uboot-build/apply_bench10.py): Android's watchdogd is not started, so
# nothing in it ever opens /dev/watchdog. Started by such a bootloader it must
# be restarted after a minute. Only ever to be started from RAM (bootm at the
# bootloader's prompt); it is named "...w" and is not for a slot.
no_watchdogd = "--no-watchdogd" in argv
if no_watchdogd:
    argv.remove("--no-watchdogd")
wifi_dir = None
if "--wifi" in argv:
    i = argv.index("--wifi")
    wifi_dir = argv[i + 1]
    del argv[i:i + 2]
    stream_dir = wifi_dir
src_path, out_path = argv[:2]
# The release's number, as the owner and Home Assistant see it. Releases have
# numbers from 1.0 on; before that the images were called bench1 to bench28.
# The image's own name is derived from it and nobody has to think of it: it
# must start with "bench" (the bootloader starts no other) and the number in
# it must count upwards (the updater refuses a lower one unless the button
# was pressed): 1.0 is "bench100", 1.12 is "bench112", 2.0 is "bench200".
VERSION = (1, 7)
assert VERSION[0] >= 1 and 0 <= VERSION[1] < 100
SUFFIX = b"x" if trial_fail else b"w" if no_watchdogd else b""      # test images, never installed for good
RELEASE = b"%d.%d" % VERSION + SUFFIX
NAME = (b"bench%d" % (VERSION[0] * 100 + VERSION[1]) + SUFFIX) if wifi_dir else b"bench2" if stream_dir else b"bench1"

d = open(src_path, "rb").read()
if d[:8] != b"ANDROID!":
    sys.exit("STOP: not an Android boot image")
ksz, kaddr, rsz, raddr, ssz, saddr, tags, page, w28, osver = struct.unpack("<10I", d[8:48])
if ssz or w28:
    sys.exit("STOP: unexpected second stage or device tree in the source image")
pages = lambda n: (n + page - 1) // page * page
koff = page
roff = koff + pages(ksz)
kernel = d[koff:koff + ksz]
ramdisk = gzip.decompress(d[roff:roff + rsz])
cmdline = d[64:576].rstrip(b"\0").decode("ascii")


# ----------------------------------------------------------------- cpio newc
def cpio_read(blob):
    out = []
    p = 0
    while True:
        if blob[p:p + 6] != b"070701":
            sys.exit(f"STOP: bad cpio magic at {p}")
        f = [int(blob[p + 6 + 8 * i:p + 14 + 8 * i], 16) for i in range(13)]
        namesize, filesize = f[11], f[6]
        name = blob[p + 110:p + 110 + namesize - 1].decode("ascii")
        p = (p + 110 + namesize + 3) & ~3
        data = blob[p:p + filesize]
        p = (p + filesize + 3) & ~3
        if name == "TRAILER!!!":
            return out
        out.append([name, f, data])


def cpio_write(entries):
    b = io.BytesIO()

    def put(name, f, data):
        f = list(f)
        f[6], f[11] = len(data), len(name) + 1
        b.write(b"070701" + b"".join(b"%08X" % v for v in f))
        b.write(name.encode("ascii") + b"\0")
        b.write(b"\0" * (-b.tell() % 4))
        b.write(data)
        b.write(b"\0" * (-b.tell() % 4))

    for name, f, data in entries:
        put(name, f, data)
    put("TRAILER!!!", [0] * 13, b"")
    b.write(b"\0" * (-b.tell() % 512))
    return b.getvalue()


entries = cpio_read(ramdisk)
files = {e[0]: e for e in entries}
changes = []


def edit(name, old, new, count=1):
    text = files[name][2].decode("utf-8")
    if text.count(old) != count:
        sys.exit(f"STOP: {name}: expected {count} match(es) of {old!r}, found {text.count(old)}")
    new_text = text.replace(old, new)
    changes.append((name, text, new_text))
    files[name][2] = new_text.encode("utf-8")


def remove(name):
    if name not in files:
        sys.exit(f"STOP: {name} is not in the ramdisk")
    entries.remove(files.pop(name))
    changes.append((name, None, None))


# Nothing may rewrite the bootloader chip.
remove("sbin/update_uboot")
remove("sbin/ota_applier")
edit("init.rota.rc", """# ota binaries on rootfs so we need to use seclabel to get the right context
service ota_applier /sbin/ota_applier -f
	seclabel u:r:ota_applier:s0
	disabled
	oneshot
	class main
""", "# BENCH: ota_applier service removed\n")
edit("init.rota.rc", """# Update backup U-Boot from known good one in current slot
service uboot_updater /sbin/update_uboot
	seclabel u:r:uboot_updater:s0
	oneshot
	disabled
	class main

# Run after update_verifier to ensure boot was good before updating
on property:init.svc.update_verifier=stopped
	start uboot_updater
""", "# BENCH: uboot_updater service and its trigger removed\n")

# Stay off the saved Wi-Fi network.
edit("init.wifi.rc", "on fs\n\tinsmod sbin/mt_wifi.ko\n",
     "# BENCH: Wi-Fi driver not loaded at start. By hand: insmod /sbin/mt_wifi.ko\n")

edit("default.prop", "ro.secure=1\n", "ro.secure=0\n")
if wifi_dir:
    # For a camera on a network: debuggable (that is what starts the serial
    # console shell), but no adb at all. Remote access is SSH with a key.
    edit("default.prop", "ro.debuggable=0\n", "ro.debuggable=1\n")
    remove("sbin/adbd")
else:
    # Bench only: adb without authorisation on TCP 5555.
    edit("default.prop", "ro.debuggable=0\n",
         "ro.debuggable=1\nro.adb.secure=0\nservice.adb.tcp.port=5555\n")
    edit("init.usb.rc", "on property:sys.usb.config=none\n    stop adbd\n",
         "on property:sys.usb.config=none\n    start adbd\n")

# Root shell on the serial console.
edit("init.rc", """service console /system/bin/sh
    class core
    console
    disabled
    user shell
    group shell log
    seclabel u:r:shell:s0
""", """service console /system/bin/sh
    class core
    console
    disabled
    user root
    group root shell log
    seclabel u:r:shell:s0
""")

gone = ["update_uboot", "ota_applier", "uboot_updater"]
if stream_dir:
    # ---- the image that is meant to start by itself from the eMMC ("bench2")
    # update_verifier can mark the running slot unbootable and restart into
    # the other one (after a factory reset it compares /boot with Amazon's
    # record of it, and ours will not match). Slot B is Amazon's and cannot
    # start here, so it must never be chosen.
    remove("sbin/update_verifier")
    edit("init.rota.rc", """service update_verifier /sbin/update_verifier
	seclabel u:r:update_verifier:s0
	oneshot
	class main
""", "# BENCH: update_verifier service removed\n")
    gone.append("update_verifier")

    # Amazon's camera application would hold the video chip; ours takes it.
    edit("init.mt7628.rc",
         "\tuser root\n\tgroup audio camera inet\n\tclass main\n\nimport /init.pimpserv_debug.rc\n",
         "\tuser root\n\tgroup audio camera inet\n\tclass main\n\tdisabled\n\nimport /init.pimpserv_debug.rc\n")
    edit("init.mt7628.rc", "# end product specific\n", """# end product specific

# BENCH: our own stream (native/stream-init.sh). Not oneshot: init starts it
# again when the pipeline ends.
service benchstream /system/bin/sh /bench/stream.sh
	class main
	user root
	group root camera audio inet
	seclabel u:r:shell:s0
""")

    # Our programs travel in the ramdisk, so a wipe of /data does not lose them.
    import os
    next_ino = max(e[1][0] for e in entries) + 1
    template_dir = list(files["sbin"][1])
    template_file = list(files["sbin/healthd"][1])

    def add(name, data, mode, template):
        global next_ino
        if name in files:
            sys.exit(f"STOP: {name} is already in the ramdisk")
        f = list(template)
        f[0], f[1], f[2], f[3] = next_ino, mode, 0, 0
        next_ino += 1
        entry = [name, f, data]
        entries.append(entry)
        files[name] = entry
        changes.append((name, "ADDED", f"{len(data)} bytes, mode {mode:o}"))

    add("bench", b"", 0o040755, template_dir)
    if wifi_dir:
        # ---- the image for a camera on Wi-Fi ("bench3")
        # Amazon's Java services are not started: nothing of theirs talks to
        # the network, and the pairing behaviour of CVE-2025-6031 never runs.
        # "disabled" would not be enough: init starts a disabled service when
        # another one names it in "onrestart restart" (servicemanager and
        # surfaceflinger do), and a bare `start` in a shell starts it too. So
        # the service does not exist in this image.
        edit("init.zygote32.rc",
             "service zygote /system/bin/app_process -Xzygote /system/bin --zygote --start-system-server\n"
             "    class main\n"
             "    socket zygote stream 660 root system\n"
             "    onrestart write /sys/android_power/request_state wake\n"
             "    onrestart write /sys/power/state on\n"
             "    onrestart restart media\n"
             "    onrestart restart netd\n",
             "# BENCH: the zygote service (Amazon's Java services) is removed\n")
        edit("init.rc", "    onrestart restart zygote\n", "    # BENCH: zygote is removed\n", 2)
        # No service is "critical" (ueventd, healthd, lmkd, servicemanager
        # were). Amazon's init restarts "into recovery" when a critical
        # service dies more than four times in four minutes; on this board
        # that restart reason is the factory reset order: the bootloader
        # passes androidboot.mode=factoryreset and /sbin/factoryreset then
        # formats /data and /cache (stored Wi-Fi network and SSH host key
        # gone, and a camera with no cable attached is out of reach).
        # Without the word, init just starts the service again.
        edit("init.rc", "    critical\n", "    # BENCH: not critical (no restart into recovery)\n", 4)
        # Amazon's factory reset: the peripheral daemon sets sys.factory.reset
        # on a long press of the reset button; that started a script which
        # orders a wipe of /data and restarts "into recovery". It would take
        # the stored Wi-Fi network and the SSH host key with it. The property
        # now starts nothing. /sbin/factoryreset (run at every start, acts
        # only on such an order) is left in: after real damage to /data it is
        # what makes the camera usable again over the cable.
        edit("init.mt7628.rc", """on property:sys.factory.reset=true
	start factory_reset

# shipmode writes to /cache/recovery/command which is owned by system
service factory_reset /system/bin/shipmode.sh --script /system/etc/factory_reset.json
	seclabel u:r:shipmode:s0
	disabled
	oneshot
	user system
	group system

service wipe_userdata /system/bin/shipmode.sh --script /system/etc/wipe_userdata.json
	seclabel u:r:shipmode:s0
	disabled
	oneshot
	user system
	group system
""", "# BENCH: the factory reset trigger and the factory_reset and wipe_userdata services are removed\n")
        # Amazon's pinger: every two minutes it pings the gateway and once an
        # hour starts a Java runtime to send a broadcast. Not wanted.
        edit("init.mt7628.rc", """service ping_logger /system/etc/ping_logger.sh
	class late_start
	user inet
	group inet
""", """service ping_logger /system/etc/ping_logger.sh
	class late_start
	user inet
	group inet
	disabled
""")
        if no_watchdogd:
            # TEST image only (see --no-watchdogd above)
            edit("init.mt7628.rc", """service watchdog /sbin/watchdogd 5 5
	seclabel u:r:watchdogd:s0
	class main
""", "# TEST image (--no-watchdogd): Android's watchdogd is not started\n")
        edit("init.mt7628.rc", "# BENCH: our own stream (native/stream-init.sh).",
             """# BENCH: SSH for root, key login only (native/dropbear, started by
# native/ssh-init.sh). The host key is made at the first start and kept in
# /data/bench; without a usable /data one is made in RAM. Class core, so it
# does not wait for everything else to be in order.
on post-fs-data
	mkdir /data/bench 0711 root root
	mkdir /data/bench/settings 0700 9999 9999
	mkdir /data/bench/clips 0700 9999 9999
	mkdir /data/bench/wifi 0750 root wifi
	mkdir /data/bench/wifi/sockets 0770 wifi wifi

service benchssh /system/bin/sh /bench/ssh.sh
	class core
	user root
	group root shell inet
	seclabel u:r:shell:s0

# BENCH: Wi-Fi without Amazon's framework (native/wifi-init.sh). Does nothing
# until /data/bench/wifi/wpa.conf exists (written by wifid); with it,
# the script stays running and keeps trying.
service benchwifi /system/bin/sh /bench/wifi.sh
	class main
	user root
	group root wifi inet net_admin net_raw
	seclabel u:r:shell:s0
	oneshot

# BENCH: the announce service (native/speakd.c, started by
# native/speak-init.sh): a sound sent to port 8555 with the stream's login is
# played through the speaker. It gives up root by itself.
service benchspeak /system/bin/sh /bench/speak.sh
	class main
	user root
	group root inet audio
	seclabel u:r:shell:s0

# BENCH: the speaker's bus (native/spkbus.c, started by native/bus-init.sh):
# keeps the speaker device running at 16 kHz so that the video chip's echo
# canceller has its clock. Root for the I2C bus and the device; it gives up
# root by itself.
service benchbus /system/bin/sh /bench/bus.sh
	class main
	user root
	group root audio
	seclabel u:r:shell:s0

# BENCH: the two Linux image slots (native/slotctl.c, started by
# native/slot-init.sh): when this start is a trial of a new image, mark the
# slot successful once the camera works, or restart if it does not. Does
# nothing when the running slot is already marked successful. Root: it
# writes the slot record (one block of the misc partition).
service benchslot /system/bin/sh /bench/slot.sh
	class main
	user root
	group root
	seclabel u:r:shell:s0
	oneshot

# BENCH: updates over the network (native/otad.c). speakd, which is not
# root, puts an update file it was sent into /tmp/update (RAM; this program
# makes the directory); this program checks the owner's signature on it, writes the image to the slot
# that is NOT running, reads it back, puts that slot on trial (slotctl) and
# restarts. Root on purpose, and the only thing here that writes an image.
service benchota /bench/otad /tmp/update/incoming 9999 /tmp/otad /bench/slotctl /dev/block/platform/mtk-sd.0/by-name/boot_%c /system/bin/reboot /data/bench/update-last /bench/version
	class main
	user root
	group root
	seclabel u:r:shell:s0

# BENCH: the list of Wi-Fi networks (native/wifid.c). speakd, which is not
# root, is sent a network's name and key sealed and puts the request into
# /tmp/state; this program checks it, keeps up to four networks in
# /data/bench/wifi (root's) and has Wi-Fi started or told to read the list again
# (native/wifi-apply.sh). Root: that directory is the system's. It starts no
# radio by itself: with no network stored, Wi-Fi stays off.
service benchwifid /bench/wifid /tmp/state/wifi-request 9999 /data/bench/wifi /tmp/wifid "/system/bin/sh /bench/wifi-apply.sh" /system/bin/wpa_cli
	class main
	user root
	group root
	seclabel u:r:shell:s0

# BENCH: the button and the login (native/keyd.c): reset by a ten-second
# hold, and the only way a new login gets installed (a claim, handed over by
# speakd, accepted for five minutes after a button press). Root on purpose:
# the programs that talk to the network are not.
service benchkey /bench/keyd /dev/input/event0 /data/bench/rtsp.conf /data/bench/settings /tmp/state/claim-request 9999 /tmp/keyd /bench/restart.sh
	class main
	user root
	group root
	seclabel u:r:shell:s0

# BENCH: the front light (native/ledd.c): off, steady while the stream is in
# use, flashing on a fault. Root: the light chip's pattern file takes writes
# from root only. It reads two small files and writes the light, no more.
service benchled /bench/ledd /tmp/state/stream /data/bench/settings
	class main
	user root
	group root
	seclabel u:r:shell:s0

# BENCH: found on the network by name (native/mdnsd.c, started by
# native/mdns-init.sh): multicast DNS for <name>.local and the service
# _cloudcam._tcp. It gives up root by itself.
service benchmdns /system/bin/sh /bench/mdns.sh
	class main
	user root
	group root inet
	seclabel u:r:shell:s0

# BENCH: the camera looks after itself (native/watchd.c): no network address,
# no answer from the control service or no picture for a long time means
# Wi-Fi, the service or the camera is started again, with growing patience;
# and the logs in RAM are cut back when they grow. Root: it restarts
# services and the camera. The setting "watchdog" switches the restarting
# off.
service benchwatch /bench/watchd /tmp/watchd /tmp /data/bench/settings /data/bench/wifi/wpa.conf /tmp/wifid/driver-wait /tmp/state/stream 8555 /data/bench/watchd-count "/system/bin/stop benchwifi; sleep 2; /system/bin/start benchwifi" "/system/bin/stop benchspeak; sleep 1; /system/bin/start benchspeak" /system/bin/reboot
	class main
	user root
	group root inet
	seclabel u:r:shell:s0

# BENCH: the last line of defence for an image on trial
# (native/guard-init.sh): seven minutes after the start, a running slot that
# is still not marked successful means a restart, which costs the trial a
# try. It needs a shell and nothing else of ours.
service benchguard /system/bin/sh /bench/guard.sh
	class main
	user root
	group root
	seclabel u:r:shell:s0
	oneshot

# BENCH: our own stream (native/stream-init.sh).""")
        add("bench/version", NAME + b"\n", 0o100644, template_file)
        add("bench/release", RELEASE + b"\n", 0o100644, template_file)
        add("bench/mdns.sh", open(os.path.join(wifi_dir, "mdns-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        add("bench/dropbearmulti", open(os.path.join(wifi_dir, "dropbearmulti"), "rb").read(), 0o100755, template_file)
        for link in ("dropbear", "scp", "dropbearkey"):
            add("bench/" + link, b"dropbearmulti", 0o120777, template_file)
        add("bench/wifi.sh", open(os.path.join(wifi_dir, "wifi-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        add("bench/ssh.sh", open(os.path.join(wifi_dir, "ssh-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        add("bench/speak.sh",
            b"#!/system/bin/sh\n# TEST image (--trial-fail): no control service, so its trial cannot pass\nsleep 1000000\n"
            if trial_fail else open(os.path.join(wifi_dir, "speak-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        add("bench/eth.sh", open(os.path.join(wifi_dir, "eth-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        add("bench/bus.sh", open(os.path.join(wifi_dir, "bus-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        # Ethernet: the bench address and DHCP, in place of the bench address alone
        edit("init.mt7628.rc", "service dhcpcd_eth2 /system/bin/dhcpcd_eth2.sh\n",
             "# BENCH: native/eth-init.sh in place of /system/bin/dhcpcd_eth2.sh\n"
             "service dhcpcd_eth2 /system/bin/sh /bench/eth.sh\n")
        add("bench/wifi-apply.sh", open(os.path.join(wifi_dir, "wifi-apply.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        add("bench/restart.sh", open(os.path.join(wifi_dir, "restart-services.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        add("bench/slot.sh", open(os.path.join(wifi_dir, "slot-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        add("bench/guard.sh", open(os.path.join(wifi_dir, "guard-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        # /system is system_a whichever slot the boot image was started from
        edit("fstab.mt7628", "by-name/system    /system", "by-name/system_a  /system")
        edit("fstab.mt7628", "wait,slotselect,verify", "wait,verify")
        # From release 1.7 our static programs are one file, /bench/multi, and
        # each is a link to it (native/multi.c says why: one copy of the C
        # library in place of fifteen, and an image a third smaller). A
        # directory without "multi" gives an image with the single programs,
        # as before.
        multi_path = os.path.join(wifi_dir, "multi")
        in_multi = set()
        if os.path.exists(multi_path):
            in_multi = set(l[len("PROGRAM("):-1] for l in open(os.path.join(wifi_dir, "multi-list.h")).read().split() if l.startswith("PROGRAM("))
            add("bench/multi", open(multi_path, "rb").read(), 0o100755, template_file)

        def program(prog, name=None):
            if prog in in_multi:
                add(name or "bench/" + prog, b"multi", 0o120777, template_file)
            else:
                add(name or "bench/" + prog, open(os.path.join(wifi_dir, prog), "rb").read(), 0o100755, template_file)

        for prog in ("speak", "speakd", "spkbus", "mdnsd", "ledd", "keyd", "slotctl", "otad", "wifid", "watchd"):
            program(prog)
        # Set-up mode (native/setup-init.sh, from release 1.4): the camera as a
        # Wi-Fi network of its own, with a page for giving it a network. The
        # driver for that, mt7628.ko, is MediaTek's access point driver built
        # by tools/apdriver/build.sh. It is theirs and is not in the
        # repository: an image built without it has no set-up mode (the Wi-Fi
        # script checks for the file) and this program says so.
        add("bench/setup.sh", open(os.path.join(wifi_dir, "setup-init.sh"), "rb").read().replace(b"\r\n", b"\n"),
            0o100755, template_file)
        for prog in ("apload", "setupd"):
            program(prog)
        add("bench/setup-page", b"", 0o040755, template_dir)
        add("bench/setup-page/index.html", open(os.path.join(wifi_dir, "setup-page", "index.html"), "rb").read().replace(b"\r\n", b"\n"),
            0o100644, template_file)
        add("bench/setup-page/nacl.js", open(os.path.join(wifi_dir, "setup-page", "nacl.js"), "rb").read(), 0o100644, template_file)
        driver = os.path.join(wifi_dir, "mt7628.ko")
        if os.path.exists(driver):
            blob = open(driver, "rb").read()
            if not blob.startswith(b"\x7fELF") or not blob.endswith(b"~Module signature appended~\n"):
                sys.exit("STOP: mt7628.ko is not a module with the kernel's marker at its end")
            add("bench/mt7628.ko", blob, 0o100644, template_file)
        else:
            print("NOTE: no mt7628.ko in %s: THIS IMAGE HAS NO SET-UP MODE" % wifi_dir)
        add("bench/home", b"", 0o040755, template_dir)
        add("bench/home/.ssh", b"", 0o040700, template_dir)
        key = open(os.path.join(wifi_dir, "authorized_keys"), "rb").read().replace(b"\r\n", b"\n")
        if not key.startswith(b"ssh-ed25519 ") or b"PRIVATE" in key:
            sys.exit("STOP: authorized_keys must hold one Ed25519 PUBLIC key")
        add("bench/home/.ssh/authorized_keys", key, 0o100600, template_file)
    # The network image serves RTSP with a password (native/rtspserve.c,
    # native/rtsp-init.sh); "bench2" keeps the bare H.264 on a TCP port.
    stream_files = ((("gstrun", "bench/gstrun"), ("rtspserve", "bench/rtspserve"),
                     ("mixer", "bench/mixer"), ("ident", "bench/ident"),
                     ("rtsp-init.sh", "bench/stream.sh")) if wifi_dir else
                    (("gstrun", "bench/gstrun"), ("h264serve", "bench/h264serve"),
                     ("stream-init.sh", "bench/stream.sh")))
    for local, name in stream_files:
        if wifi_dir and local in in_multi:
            add(name, b"multi", 0o120777, template_file)
            continue
        blob = open(os.path.join(stream_dir, local), "rb").read()
        if name.endswith(".sh"):
            blob = blob.replace(b"\r\n", b"\n")
        add(name, blob, 0o100755, template_file)

# The removed programs must not be named by anything that is left.
for name, f, data in entries:
    if not name.endswith(".rc"):
        continue
    for line in data.decode("utf-8", "replace").splitlines():
        if line.lstrip().startswith("#"):
            continue
        if any(w in line for w in gone):
            sys.exit(f"STOP: {name} still names a removed program: {line.strip()!r}")
        if wifi_dir and any(w in line for w in ("service zygote", "restart zygote", "start zygote",
                                                "sys.factory.reset", "factory_reset", "wipe_userdata")):
            sys.exit(f"STOP: {name} still has a zygote or factory reset line: {line.strip()!r}")
        if wifi_dir and line.strip() == "critical":
            sys.exit(f"STOP: {name} still has a critical service")

new_ramdisk = gzip.compress(cpio_write(entries), compresslevel=9, mtime=0)
if "androidboot.selinux=enforcing" not in cmdline:
    sys.exit("STOP: the source command line has no androidboot.selinux=enforcing")
new_cmdline = cmdline.replace("androidboot.selinux=enforcing", "androidboot.selinux=permissive")
if len(new_cmdline) >= 512:
    sys.exit("STOP: the command line does not fit the header field with its terminating NUL")
if "pie_nor_spi" in new_cmdline.replace("-", "_") or "mtdparts" in new_cmdline:
    sys.exit("STOP: the command line must not set NOR partitions (the bench U-Boot refuses it)")

sha = hashlib.sha1()
for part in (kernel, new_ramdisk, b""):
    sha.update(part)
    sha.update(struct.pack("<I", len(part)))
hdr = bytearray(page)
hdr[0:8] = b"ANDROID!"
hdr[8:48] = struct.pack("<10I", ksz, kaddr, len(new_ramdisk), raddr, 0, saddr, tags, page, 0, osver)
hdr[48:48 + len(NAME)] = NAME
hdr[64:64 + len(new_cmdline)] = new_cmdline.encode("ascii")
hdr[576:596] = sha.digest()
pad = lambda b: b + b"\0" * (-len(b) % page)
img = bytes(hdr) + pad(kernel) + pad(new_ramdisk) + b"\0" * 8192
open(out_path, "wb").write(img)

# ------------------------------------------------------------------- report
check = open(out_path, "rb").read()
assert check[page:page + ksz] == kernel
back = cpio_read(gzip.decompress(check[page + pages(ksz):page + pages(ksz) + len(new_ramdisk)]))
assert [e[0] for e in back] == [e[0] for e in entries]
lines = [f"source  {src_path}: kernel {ksz} bytes sha256 {hashlib.sha256(kernel).hexdigest()}",
         f"output  {out_path}: {len(img)} bytes sha256 {hashlib.sha256(img).hexdigest()}",
         f"kernel in output is byte-identical: {check[page:page + ksz] == kernel}",
         f"ramdisk {rsz} -> {len(new_ramdisk)} bytes, {len(cpio_read(ramdisk))} -> {len(entries)} entries",
         f"name    {NAME.decode()!r}" + (f", release {RELEASE.decode()!r}" if wifi_dir else ""),
         f"cmdline {new_cmdline!r}", ""]
for name, old, new in changes:
    if old is None:
        lines.append(f"REMOVED FILE {name}\n")
    elif old == "ADDED":
        lines.append(f"ADDED {name}: {new}\n")
    else:
        lines += list(difflib.unified_diff(old.splitlines(), new.splitlines(), "stock/" + name, "bench/" + name, lineterm=""))
        lines.append("")
text = "\n".join(lines)
print(text)
if report_path:
    open(report_path, "w", encoding="utf-8", newline="\n").write(text + "\n")
