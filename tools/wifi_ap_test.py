"""OLD AND NEVER RUN AS IT IS (bench address, paths from before `wifid`).
The question was answered on 1 Dec 2026 with a script run from the serial
console: no. The driver advertises AP mode, wpa_supplicant fails with
"Failed to set beacon parameters". See
docs/reports/2026-12-01-wifi-first-join.md. Kept for the record.

One-off test: can the camera's Wi-Fi driver run as an access point?
Runs a shell script on the camera over ssh. Throwaway WPA2 passphrase, made
here and never printed. Skips the test if a network has been stored already.
"""
import os
import secrets
import subprocess

HOME = os.path.expanduser("~")
SSH = ["ssh", "-i", HOME + "/.ssh/id_ed25519_cloudcam", "-p", "22", "-o", "BatchMode=yes",
       "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=6",
       "-o", "UserKnownHostsFile=" + HOME + "/.ssh/known_hosts_cloudcam", "root@169.254.111.111", "sh -s"]
script = r"""
export ANDROID_ROOT=/system ANDROID_DATA=/data
D=/data/misc/wifi/bench
if [ -f $D/wpa.conf ]; then echo "SKIP: a network is already stored"; exit 0; fi
mkdir -p $D/aptest
cat > $D/aptest.conf <<EOF
ctrl_interface=$D/aptest
ap_scan=2
network={
	ssid="cloudcam-aptest"
	mode=2
	frequency=2412
	key_mgmt=WPA-PSK
	proto=RSN
	pairwise=CCMP
	psk="PASSPHRASE"
}
EOF
chown wifi:wifi $D $D/aptest $D/aptest.conf
chmod 770 $D $D/aptest
chmod 660 $D/aptest.conf
insmod /sbin/mt_wifi.ko 2>&1
n=0
while [ ! -d /sys/class/net/wlan0 ] && [ $n -lt 20 ]; do sleep 1; n=$((n + 1)); done
echo "interfaces: $(ls /sys/class/net)"
logcat -c
/system/bin/wpa_supplicant -iwlan0 -Dnl80211 -c$D/aptest.conf -P/data/bench/aptest.pid -B
echo "supplicant start exit code: $?"
sleep 15
echo "--- status"
wpa_cli -p $D/aptest -i wlan0 status 2>&1 | grep -E "^(mode|wpa_state|ssid|freq)="
echo "--- log"
logcat -d | grep -i -E "wpa_supplicant" | grep -i -E "AP-ENABLED|AP-DISABLED|mode|fail|not support|beacon|error|interface type" | grep -v -i "psk"
echo "--- kernel"
dmesg | grep -i -E "cfg80211|beacon|AP mode|iftype|softap" | grep -v avc
echo "--- cleanup"
kill $(cat /data/bench/aptest.pid) 2>/dev/null
sleep 2
rm -r $D/aptest $D/aptest.conf /data/bench/aptest.pid 2>/dev/null
ifconfig wlan0 down 2>/dev/null
rmmod mt_wifi 2>&1
echo "modules now: $(cat /proc/modules)"
ls $D
""".replace("PASSPHRASE", secrets.token_hex(12))
r = subprocess.run(SSH, input=script.encode("ascii"), capture_output=True, timeout=120)
out = r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace")
for line in out.splitlines():
    if "tzdata" in line:
        continue
    print(line[:170])
