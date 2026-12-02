#!/bin/bash
# Build our programs for the camera on the Pi (Debian's mipsel cross gcc).
#   build.sh <dir holding the extracted /system as sys/>
#
# hello     static, glibc. Runs on Amazon's 3.10 kernel (FPU emulation).
# v4l2cap   static, glibc. Lists a V4L2 device's formats and saves frames.
# h264serve static, glibc. qbox stream on stdin to H.264 for TCP clients.
# gstrun    dynamic like geoboot, against the camera's GStreamer: runs a
#           pipeline description for a number of seconds.
# geoboot   dynamic, against the camera's own bionic libc and
#           libgc6500util.so: soft-float, position-independent, bionic's
#           linker, SysV hash table, no toolchain start files.
set -e
FW=${1:-$HOME/cloud-cam/fw}
cd "$(dirname "$0")"
mipsel-linux-gnu-gcc -static -Os -o hello hello.c
# 32-bit time_t: the 3.10 kernel only knows the V4L2 structures with a 32-bit timeval.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o v4l2cap v4l2cap.c
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o h264serve h264serve.c
# rtspserve: static, glibc. The same qbox stream as RTSP with a password.
mipsel-linux-gnu-gcc -static -Os -Wall -Wno-format-zero-length -U_TIME_BITS -U_FILE_OFFSET_BITS -o rtspserve rtspserve.c
# mixer: static, glibc. Lists and sets a sound card's controls (no amixer on the camera).
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o mixer mixer.c
# codecpeek: static, glibc. Reads the audio chip's registers straight from the chip.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o codecpeek codecpeek.c
# spkbus: static, glibc. Keeps the speaker device running at 16 kHz for the echo canceller;
# shares sound.h with speak.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o spkbus spkbus.c
# speak: static, glibc. Plays a WAV file or bare samples through the speaker: through spkbus
# when that runs, else straight to the device at 44.1 kHz.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o speak speak.c
# ident: static, glibc. This unit's name and Ethernet address, from the identity store.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o ident ident.c
# ledd: static, glibc. Sets the front light from what the camera is doing.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o ledd ledd.c
# mdnsd: static, glibc. Answers multicast DNS for the unit's name and announces the service.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o mdnsd mdnsd.c
# speakd: static, glibc. The announce service; shares common.h with rtspserve.
# (with TweetNaCl, public domain, for the encrypted claim; see third-party/tweetnacl/README.txt)
mipsel-linux-gnu-gcc -static -Os -Wall -Wno-format-zero-length -U_TIME_BITS -U_FILE_OFFSET_BITS -o speakd speakd.c third-party/tweetnacl/tweetnacl.c
# slotctl: static, glibc. Linux's side of the two Linux image slots (confirm, try, watch).
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o slotctl slotctl.c
# otad: static, glibc. Installs a signed update into the slot that is not running
# (TweetNaCl again: Ed25519 and SHA-512; the public key is update-key.h).
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o otad otad.c third-party/tweetnacl/tweetnacl.c
# wifid: static, glibc. The list of Wi-Fi networks, and how Wi-Fi is.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o wifid wifid.c
# watchd: static, glibc. The camera looks after itself: network, control service, picture, logs.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o watchd watchd.c
# apload: static, glibc. Loads the access point driver for set-up mode (see its header).
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o apload apload.c
# setupd: static, glibc. The set-up page's web server (with TweetNaCl, as speakd).
mipsel-linux-gnu-gcc -static -Os -Wall -Wno-format-zero-length -Wno-unused-function -U_TIME_BITS -U_FILE_OFFSET_BITS -o setupd setupd.c third-party/tweetnacl/tweetnacl.c
# mempeek: static, glibc. A bench tool: reads the processor's registers (pin functions, GPIO).
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o mempeek mempeek.c
# v4l2ctl: static, glibc. A bench tool: lists and sets the video chip's picture controls.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o v4l2ctl v4l2ctl.c
# keyd: static, glibc. The button: reset, and who may give the camera its login.
mipsel-linux-gnu-gcc -static -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS -o keyd keyd.c
mipsel-linux-gnu-gcc -mips32r2 -msoft-float -Os -fPIE -pie \
    -fno-stack-protector -fno-builtin -nostdlib -nostartfiles \
    -Wl,-dynamic-linker,/system/bin/linker -Wl,--hash-style=sysv \
    -Wl,-rpath-link,$FW/sys/lib -Wl,-e,__start \
    -o geoboot geoboot.c -L$FW/sys/lib -lgc6500util -lc
python3 fix_dynamic.py geoboot
mipsel-linux-gnu-gcc -mips32r2 -msoft-float -Os -fPIE -pie     -fno-stack-protector -fno-builtin -nostdlib -nostartfiles     -Wl,-dynamic-linker,/system/bin/linker -Wl,--hash-style=sysv     -Wl,-rpath-link,$FW/sys/lib -Wl,-e,__start     -Wl,--export-dynamic -o gstrun gstrun.c -L$FW/sys/lib -lgstreamer-1.0 -lgobject-2.0 -lglib-2.0 -lgc6500util -lc
python3 fix_dynamic.py gstrun
# all the static programs of the image as one file (see multi.c)
bash build-multi.sh
ls -l hello v4l2cap h264serve geoboot gstrun
mipsel-linux-gnu-readelf -d geoboot | grep -E "NEEDED|HASH|FLAGS"
mipsel-linux-gnu-readelf -l geoboot | grep -E "interpreter|Type|DYN"
