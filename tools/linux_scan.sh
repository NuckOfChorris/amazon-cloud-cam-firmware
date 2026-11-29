#!/usr/bin/env bash
# From fastboot: restart into the normal system, wait for Linux to answer, then scan every TCP port over IPv6.
#   bash tools/linux_scan.sh [settle_seconds]
# Read-only on the camera apart from the fastboot "reboot" command.
settle="${1:-90}"
here="$(cd "$(dirname "$0")" && pwd)"
src="$(powershell -NoProfile -Command "(Get-NetIPAddress -InterfaceAlias Ethernet -AddressFamily IPv4).IPAddress" | tr -d '\r\n ')"
idx="$(powershell -NoProfile -Command "(Get-NetAdapter -Name Ethernet).ifIndex" | tr -d '\r\n ')"
echo "PC address $src, interface index $idx"
python "$here/fastboot_udp.py" --src "$src" reboot 2>&1 | tail -n 2
echo "--- waiting for Linux to answer ping"
up=0
for i in $(seq 1 60); do
  if ping -n 1 -w 1000 -S "$src" 169.254.111.111 | grep -q "TTL="; then up=1; echo "answered after about $((i * 2)) s"; break; fi
  sleep 1
done
if [ "$up" != 1 ]; then echo "no ping reply in two minutes; stopping"; exit 1; fi
sleep "$settle"
v6="fe80::211:22ff:fe33:4455"
ping -6 -n 2 "$v6%$idx" | grep -E "Reply|timed|unreach"
echo "--- IPv6 scan, pass 1"
python "$here/portscan.py" --host "$v6" --scope "$idx" --ports 1-65535 --timeout 0.8 --workers 250
echo "--- still there?"
ping -6 -n 2 "$v6%$idx" | grep -E "Reply|timed|unreach"
ping -n 2 -w 1000 -S "$src" 169.254.111.111 | grep -E "TTL=|timed|unreach"
echo "--- IPv4 scan of common ports, as a cross-check"
python "$here/portscan.py" --src "$src" --ports 1-10000 --timeout 0.8 --workers 250
