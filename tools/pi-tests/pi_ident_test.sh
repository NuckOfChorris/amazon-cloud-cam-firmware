#!/bin/bash
# Test of native/ident.c on the Pi with a checked host build and made-up
# identity stores (no real unit's values).
#   pi_ident_test.sh <path to ident-host>
set -u
I=${1:-/tmp/ident-host}
D=$(mktemp -d)
fail=0
mk() {	# mk <file> <mac text or "-" for no entry> [extra]
	python3 - "$@" <<'EOF'
import struct, sys
out, mac = sys.argv[1], sys.argv[2]
def entry(name, size, data):
    return name.encode().ljust(16, b"\0") + struct.pack("<3I", size, 1, 0o444) + data.ljust(size, b"\0")
items = [entry("board_id", 16, b"0123456789abcdef"), entry("serial", 16, b"TESTSERIAL000001")]
if mac != "-":
    items.append(entry("mac_addr", 16, mac.encode()))
items.append(entry("alscal", 32, b"1,2,3"))
blob = b"beefdeed" + struct.pack("<2I", 2, len(items)) + b"".join(items)
if len(sys.argv) > 3 and sys.argv[3] == "cut":
    blob = blob[:16 + 44 + 44 + 30]
if len(sys.argv) > 3 and sys.argv[3] == "magic":
    blob = b"deadbeef" + blob[8:]
open(out, "wb").write(blob.ljust(0x4000, b"\0") if len(sys.argv) < 4 else blob)
EOF
}
want() {	# want <label> <expected stdout> <expected exit> <args...>
	local label=$1 exp=$2 code=$3; shift 3
	local got rc
	got=$("$I" "$@" 2> "$D/err"); rc=$?
	if [ "$got" = "$exp" ] && [ $rc -eq "$code" ]; then echo "ok    $label"; else echo "FAIL  $label: got '$got' exit $rc ($(cat "$D/err"))"; fail=1; fi
}
mk "$D/good" A0B1C2D3E4F5
want "name"                 "cloudcam-d3e4f5"    0 name "$D/good"
want "eth-mac (bit turned)" "a2:b1:c2:d3:e4:f5"  0 eth-mac "$D/good"
want "id"                   "a0b1c2d3e4f5"       0 id "$D/good"
mk "$D/laa" 02b1c2d3e4f5
want "eth-mac from a local address" "00:b1:c2:d3:e4:f5" 0 eth-mac "$D/laa"
mk "$D/none" -
want "no entry"             "" 1 name "$D/none"
mk "$D/short" A0B1C2D3E4
want "ten digits"           "" 1 name "$D/short"
mk "$D/long" A0B1C2D3E4F5A
want "thirteen digits"      "" 1 name "$D/long"
mk "$D/colon" A0:B1:C2:D3:E
want "not hexadecimal"      "" 1 name "$D/colon"
mk "$D/zero" 000000000000
want "all zero"             "" 1 name "$D/zero"
mk "$D/ones" ffffffffffff
want "all ones"             "" 1 name "$D/ones"
mk "$D/group" 01b1c2d3e4f5
want "group address"        "" 1 eth-mac "$D/group"
mk "$D/cut" A0B1C2D3E4F5 cut
want "store cut inside the entry" "" 1 name "$D/cut"
mk "$D/magic" A0B1C2D3E4F5 magic
want "wrong magic"          "" 1 name "$D/magic"
: > "$D/empty"
want "empty store"          "" 1 name "$D/empty"
want "missing store"        "" 1 name "$D/nothing-here"
want "no argument"          "" 1
want "unknown word"         "" 1 serial "$D/good"
rm -rf "$D"
[ $fail -eq 0 ] && echo "ALL PASSED" || echo "SOME FAILED"
exit $fail
