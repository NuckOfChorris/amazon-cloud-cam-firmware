#!/bin/bash
# Build a static Dropbear (SSH server, scp, key tool in one binary) for the
# camera, on the Pi, from Debian's source package.
#
#   build-dropbear.sh <dir holding dropbear_<version>.orig.tar.bz2>
#
# The tarball is the one named in Debian's signed .dsc; compare its sha256
# with the .dsc before building (2025.89:
# 0d1f7ca711cfc336dc8a85e672cab9cfd8223a02fe2da0a4a7aeb58c9e113634).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC=${1:-$HOME/cloud-cam/dropbear-src}
V=2025.89
cd "$SRC"
echo "0d1f7ca711cfc336dc8a85e672cab9cfd8223a02fe2da0a4a7aeb58c9e113634  dropbear_$V.orig.tar.bz2" | sha256sum -c -
rm -rf dropbear-$V
tar xjf dropbear_$V.orig.tar.bz2
cd dropbear-$V
cp "$HERE/localoptions.h" localoptions.h
mipsel-linux-gnu-gcc -Os -Wall -c -o android_compat.o "$HERE/android_compat.c"
./configure --host=mipsel-linux-gnu CC=mipsel-linux-gnu-gcc CFLAGS="-Os" \
    --enable-static --disable-zlib --disable-pam --disable-shadow --disable-syslog \
    --disable-lastlog --disable-utmp --disable-utmpx --disable-wtmp --disable-wtmpx \
    --disable-loginfunc --disable-pututline --disable-pututxline > configure.log 2>&1
make -j4 PROGRAMS="dropbear dropbearkey scp" MULTI=1 LIBS="$PWD/android_compat.o" > make.log 2>&1 || { grep -E "error|multiple definition|undefined" make.log | cut -c1-220 | tail -12; exit 1; }
mipsel-linux-gnu-strip dropbearmulti
ls -l dropbearmulti
mipsel-linux-gnu-readelf -h dropbearmulti | grep -E "Type|Machine"
cp dropbearmulti "$HERE/dropbearmulti"
