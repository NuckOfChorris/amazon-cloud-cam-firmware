#!/bin/bash
# Links all our static programs into one file, "multi" (see native/multi.c
# for why and how). Run by build.sh after the programs themselves are built;
# the single programs stay as they are, for the tests and for trying one on
# a camera from RAM.
#
# Each line: the program's name, then the flags and files it is built from,
# exactly as in build.sh.
set -e
cd "$(dirname "$0")"
CC="mipsel-linux-gnu-gcc -Os -Wall -U_TIME_BITS -U_FILE_OFFSET_BITS"
O=multi-build
rm -rf $O
mkdir $O
: > multi-list.h
one() {
	name=$1
	shift
	objects=
	for f in "$@"; do
		case "$f" in
		-*) flags="$flags $f" ;;
		*)
			o=$O/$name-$(basename "${f%.c}").o
			$CC $flags -c -o "$o" "$f"
			objects="$objects $o"
			;;
		esac
	done
	# One object for the whole program. Its main() becomes <name>_main, and
	# every other name it defines gets the program's name in front, so that
	# two programs with a function of the same name do not meet. (Renamed,
	# not made local: MIPS position-independent code reaches a local name
	# in another way than a global one, and the compiler has chosen already.)
	mipsel-linux-gnu-ld -r -o $O/$name.r.o $objects
	mipsel-linux-gnu-nm -g --defined-only $O/$name.r.o | while read -r value kind symbol; do
		if [ "$symbol" = main ]; then
			echo "main ${name}_main"
		else
			echo "$symbol ${name}__$symbol"
		fi
	done > $O/$name.map
	grep -q "^main ${name}_main$" $O/$name.map || { echo "multi: $name has no main"; exit 1; }
	mipsel-linux-gnu-objcopy --redefine-syms=$O/$name.map $O/$name.r.o
	echo "PROGRAM($name)" >> multi-list.h
	flags=
}
flags=
one rtspserve -Wno-format-zero-length rtspserve.c
one mixer mixer.c
one spkbus spkbus.c
one speak speak.c
one ident ident.c
one ledd ledd.c
one mdnsd mdnsd.c
one speakd -Wno-format-zero-length speakd.c third-party/tweetnacl/tweetnacl.c
one slotctl slotctl.c
one otad otad.c third-party/tweetnacl/tweetnacl.c
one wifid wifid.c
one watchd watchd.c
one apload apload.c
one setupd -Wno-format-zero-length -Wno-unused-function setupd.c third-party/tweetnacl/tweetnacl.c
one keyd keyd.c
mipsel-linux-gnu-gcc -static -Os -Wall -o multi multi.c $O/*.r.o
ls -l multi
# every program must be in it under its own name, and only once
for p in $(sed 's/PROGRAM(\(.*\))/\1/' multi-list.h); do
	[ "$(mipsel-linux-gnu-nm multi | grep -c " T ${p}_main$")" = 1 ] || { echo "multi: ${p}_main is not there once"; exit 1; }
done
echo "multi: $(wc -l < multi-list.h) programs"
