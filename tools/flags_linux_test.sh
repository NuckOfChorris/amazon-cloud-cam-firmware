#!/usr/bin/env bash
# From fastboot: set usr_flags to a value, restart into the normal system with
# the serial console being logged (listen only), then scan the network.
#   bash tools/flags_linux_test.sh <value> [COM8]
# WRITES usr_flags and leaves it set: getting back to fastboot to change it
# needs a power cycle with tools/fastboot_probe.sh running.
value="${1:?value, for example 0xffffffff}"
port="${2:-COM8}"
here="$(cd "$(dirname "$0")" && pwd)"
src="$(powershell -NoProfile -Command "(Get-NetIPAddress -InterfaceAlias Ethernet -AddressFamily IPv4).IPAddress" | tr -d '\r\n ')"
stamp="$(date +%Y-%m-%d-%H%M%S)"
prefix="$here/../docs/captures/$stamp-linux-flags-$value"
python "$here/fastboot_udp.py" --src "$src" "oem flags $value" "oem flags"
PYTHONIOENCODING=utf-8 python "$here/serial_log.py" "$port" 240 --out "$prefix" > "$prefix.console.tmp" 2>&1 &
logger=$!
sleep 1
bash "$here/linux_scan.sh" 90
wait "$logger"
echo "--- serial console during that boot: $(wc -c < "$prefix.raw") bytes; last lines:"
tail -n 25 "$prefix.txt"
rm -f "$prefix.console.tmp"
