#!/bin/bash
# Builds MediaTek's MT7628 access point driver as a module for the Cloud
# Cam's kernel. Runs on the build machine (the Pi), not on the camera.
#
#   build.sh <kernel tree, prepared> <driver source, untouched> <work directory>
#
# The kernel tree is Amazon's published source (platform.tar, kernel/mediatek/
# mt7628) with the camera's own configuration (/proc/config.gz) as .config, a
# file .scmversion holding "+", and `make modules_prepare` done. The result
# is <work directory>/build/mt7628.ko with the marker at its end that the
# kernel's signature check looks for (see native/apload.c for how it is
# loaded).
set -e
K=$1
SRC=$2
W=$3
HERE=$(cd "$(dirname "$0")" && pwd)
[ -f "$K/include/generated/utsrelease.h" ] || { echo "the kernel tree is not prepared"; exit 1; }
rm -rf "$W"
cp -r "$SRC" "$W"
rm -rf "$W/.git"
python3 "$HERE/apply_cloudcam.py" "$W"
make -j4 -C "$K" ARCH=mips CROSS_COMPILE=mipsel-linux-gnu- M="$W/build" \
	CONFIG_SUPPORT_OPENWRT=y CONFIG_RALINK_MT7628=y CONFIG_MT_WIFI=m \
	CONFIG_FIRST_IF_EEPROM_FLASH=y CONFIG_RT_FIRST_CARD_EEPROM=flash \
	CONFIG_WIFI_BASIC_FUNC=y CONFIG_WIFI_MODE_AP=y CONFIG_MT_AP_SUPPORT=m \
	CONFIG_MT_MAC=y CONFIG_NEW_RATE_ADAPT_SUPPORT=y CONFIG_UAPSD=y modules > "$W/build.log" 2>&1 || {
	grep -n "error" "$W/build.log" | head -20
	exit 1
}
KO="$W/build/mt7628.ko"
# nothing in it may be able to write the flash chip
if mipsel-linux-gnu-nm -u "$KO" | grep -q "ra_mtd_write"; then
	echo "the module refers to a flash write function: not usable"
	exit 1
fi
mipsel-linux-gnu-strip --strip-debug "$KO"
printf '~Module signature appended~\n' >> "$KO"
ls -l "$KO"
strings "$KO" | grep "^vermagic="
echo "undefined symbols: $(mipsel-linux-gnu-nm -u "$KO" | wc -l)"
