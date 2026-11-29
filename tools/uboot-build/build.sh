#!/bin/bash
# build.sh <config: user|userdebug|bench> [make target...]
#
# user, userdebug: Amazon's two configurations as published.
# bench: our configuration (configs/pie_bench_defconfig, written by
#        apply_bench.py), compiled as the debug variant.
C=${1:-bench}; shift
case "$C" in
  user) V=user ;;
  *)    V=userdebug ;;
esac
SRC=~/cloud-cam/src/bootable/bootloader/u-boot/mt7628
OUT=~/cloud-cam/out-${OUTNAME:-$C}
mkdir -p $OUT
cd $SRC
ARGS="O=$OUT ARCH=mips CROSS_COMPILE=mipsel-linux-gnu- TARGET_BUILD_VARIANT=$V TARGET_PRODUCT=pie"
[ -f $OUT/.config ] || make $ARGS pie_${C}_defconfig
make $ARGS -j4 "$@"
