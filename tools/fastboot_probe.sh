#!/usr/bin/env bash
# Put the camera into fastboot from the console, then see whether it answers on Ethernet.
#   bash tools/fastboot_probe.sh [COM8] [wait_seconds]
# Start this, then power the camera. Read-only on the network side: ping and ARP.
port="${1:-COM8}"
wait="${2:-300}"
here="$(cd "$(dirname "$0")" && pwd)"
PYTHONIOENCODING=utf-8 python "$here/serial_poke.py" "$port" "$wait" --poke-seconds 4 --exit-on "Listening for Fastboot" | tail -n 6
sleep 3   # give the link time to negotiate
echo "--- adapter"
powershell -NoProfile -Command "Get-NetAdapter -Name Ethernet | Select-Object Status, LinkSpeed | Format-List; (Get-NetIPAddress -InterfaceAlias Ethernet -AddressFamily IPv4).IPAddress"
src="$(powershell -NoProfile -Command "(Get-NetIPAddress -InterfaceAlias Ethernet -AddressFamily IPv4).IPAddress" | tr -d '\r\n ')"
echo "--- ping 169.254.111.111 from $src"
ping -n 4 -w 1000 -S "$src" 169.254.111.111 | grep -E "TTL=|timed out|unreachable|failure|Lost"
echo "--- arp"
arp -a -N "$src" | grep -E "Interface|169\.254\.111\.111" || true
