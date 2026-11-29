#!/usr/bin/env bash
# Wait for a power cycle, catch fastboot, set usr_flags to a value and restart into the normal system.
#   bash tools/flags_boot.sh <value> [COM8] [wait_seconds]
# For finding which flag bit changes the LED: the owner power cycles, then reports what the LED does.
# WRITES usr_flags and leaves it set.
value="${1:?value, for example 0x0000ffff}"
port="${2:-COM8}"
wait="${3:-600}"
here="$(cd "$(dirname "$0")" && pwd)"
src="$(powershell -NoProfile -Command "(Get-NetIPAddress -InterfaceAlias Ethernet -AddressFamily IPv4).IPAddress" | tr -d '\r\n ')"
PYTHONIOENCODING=utf-8 python "$here/serial_poke.py" "$port" "$wait" --poke-seconds 4 --exit-on "Listening for Fastboot" | tail -n 2
sleep 3
python "$here/fastboot_udp.py" --src "$src" "oem flags" "oem flags $value" "oem flags" reboot
