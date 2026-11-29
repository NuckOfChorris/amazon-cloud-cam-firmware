#!/usr/bin/env python3
"""SUPERSEDED (30 Nov 2026): from image bench22 on, Wi-Fi networks are stored
through the control service (POST /wifi; from Home Assistant: Configure > Add
a Wi-Fi network), and kept by wifid in /data/bench/wifi. This tool wrote the
older place, /data/misc/wifi/bench/wpa.conf, which nothing reads any more.
It stops at once; the text below is kept for the record.

Give the camera its Wi-Fi network. RUN THIS YOURSELF, in your own terminal
(PowerShell or cmd): it asks for the Wi-Fi password, and nobody else should
see that.

    python tools\\wifi_setup.py [--host 169.254.111.111] [--port 22]
                               [--key %USERPROFILE%\\.ssh\\id_ed25519_cloudcam]
                               [--country NZ] [--remove]

It asks for the network name and the password (the password is not shown),
turns the password into the 256-bit key WPA2 actually uses, and writes
/data/misc/wifi/bench/wpa.conf on the camera over SSH. The password itself is
not stored anywhere, not on the PC and not on the camera; the derived key is
on the camera only. Then it starts Wi-Fi on the camera and shows whether it
joined and which address the router gave it.

--remove deletes the file again and stops Wi-Fi; the camera stays off Wi-Fi.

The camera must be reachable over the cable (the default address) or already
over Wi-Fi (--host <its address>), and run the image "bench3" or later.
Changing the network over Wi-Fi is asked about twice: a typing mistake there
leaves only the cable as a way in.

The camera's SSH host key is remembered under the name "cloudcam", not under
its address, so the key learned over the cable also proves who answers at a
new Wi-Fi address.

NOT YET PROVEN ON A NETWORK (28 Nov 2026): the antenna was not connected.
"""
import sys

sys.exit(__doc__.split("Give the camera its Wi-Fi network.")[0].strip())

import getpass
import hashlib
import os
import re
import subprocess
import sys
import time

CABLE = "169.254.111.111"
argv = sys.argv[1:]


def opt(name, default):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


host = opt("--host", CABLE)
port = opt("--port", "22")
key = opt("--key", os.path.join(os.path.expanduser("~"), ".ssh", "id_ed25519_cloudcam"))
country = opt("--country", "NZ").upper()
if not re.fullmatch(r"[A-Z]{2}", country):
    sys.exit("--country takes a two-letter country code, such as NZ")
known = os.path.join(os.path.expanduser("~"), ".ssh", "known_hosts_cloudcam")
SSH = ["ssh", "-i", key, "-p", port, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
       "-o", "HostKeyAlias=cloudcam", "-o", "StrictHostKeyChecking=accept-new",
       "-o", f"UserKnownHostsFile={known}", f"root@{host}"]
D = "/data/misc/wifi/bench"


def remote(command, data=None):
    return subprocess.run(SSH + [command], input=data, capture_output=True)


def text(b):
    return b.decode(errors="replace").strip()


r = remote("echo ok")
if r.stdout.strip() != b"ok":
    sys.exit(f"Cannot use SSH to the camera at {host} port {port}:\n{text(r.stderr)}")

if "--remove" in argv:
    r = remote(f"stop benchwifi; export ANDROID_ROOT=/system ANDROID_DATA=/data; "
               f"wpa_cli -p {D}/sockets -i wlan0 terminate > /dev/null 2>&1; "
               f"rm -f {D}/wpa.conf {D}/wpa.conf.new {D}/wpa.conf.off; sync; "
               f"[ ! -e {D}/wpa.conf ] && echo gone")
    if b"gone" in r.stdout:
        print("Removed. Wi-Fi is stopped and stays off.")
        sys.exit(0)
    sys.exit("Could not remove it: " + text(r.stderr))

if host != CABLE:
    print(f"You are changing the network over {host}, not over the cable. If the new name or password\n"
          "is wrong, the camera drops off Wi-Fi and only the cable gets you back in.")
    if input("Type yes to go on: ").strip().lower() != "yes":
        sys.exit("Nothing was changed.")

ssid = input("Wi-Fi network name: ").rstrip("\r\n")
if not 1 <= len(ssid.encode("utf-8")) <= 32:
    sys.exit("A network name has 1 to 32 bytes. Nothing was sent.")
password = getpass.getpass("Wi-Fi password (not shown): ")
if not 8 <= len(password) <= 63:
    sys.exit("A WPA2 password has 8 to 63 characters. Nothing was sent.")
psk = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"), ssid.encode("utf-8"), 4096, 32).hex()
del password
conf = (f"ctrl_interface={D}/sockets\n"
        "update_config=0\n"
        "p2p_disabled=1\n"
        f"country={country}\n"
        "network={\n"
        f"\tssid={ssid.encode('utf-8').hex()}\n"
        "\tscan_ssid=1\n"
        "\tkey_mgmt=WPA-PSK\n"
        f"\tpsk={psk}\n"
        "}\n").encode("ascii")
del psk
# Written beside the real file and moved into place, so that a broken link or
# a full disk cannot leave half a file; the start-up script ignores an empty one.
r = remote(f"mkdir -p {D} && cat > {D}/wpa.conf.new && [ -s {D}/wpa.conf.new ] && "
           f"mv {D}/wpa.conf.new {D}/wpa.conf && chown wifi:wifi {D} {D}/wpa.conf && "
           f"chmod 770 {D} && chmod 660 {D}/wpa.conf && rm -f {D}/wpa.conf.off {D}/load-tries && sync && echo stored", conf)
del conf
if b"stored" not in r.stdout:
    sys.exit("Could not store the network on the camera: " + text(r.stderr))
print(f"Stored on the camera for network \"{ssid}\". Starting Wi-Fi (the driver loads after 20 s) ...")
# The service script ends a wpa_supplicant that is still running by itself.
remote("stop benchwifi; sleep 2; logcat -c; start benchwifi")
state, addr = "", ""
for _ in range(45):
    time.sleep(2)
    r = remote(f"export ANDROID_ROOT=/system ANDROID_DATA=/data; wpa_cli -p {D}/sockets -i wlan0 status 2>/dev/null | grep -E '^(wpa_state|ip_address)='")
    out = dict(line.split("=", 1) for line in r.stdout.decode(errors="replace").split() if "=" in line)
    state, addr = out.get("wpa_state", ""), out.get("ip_address", "")
    if state == "COMPLETED" and addr:
        break
if state == "COMPLETED" and addr:
    print(f"Joined. The router gave the camera the address {addr} (name: cloudcam).")
elif state == "COMPLETED":
    print("Joined the network, but no address from the router yet. Check again in a minute.")
else:
    r = remote("logcat -d | grep -c ASSOC-REJECT; logcat -d | grep -c -E 'WRONG_KEY|4-Way Handshake failed'")
    counts = [int(x) for x in r.stdout.decode(errors="replace").split() if x.isdigit()] + [0, 0]
    print(f"Not joined (state: {state or 'unknown'}).")
    if counts[1]:
        print("The access point refused the key: wrong password. Run this again to re-enter it.")
    elif counts[0]:
        print("The access point did not accept the camera at all (before the password is even checked): "
              "weak signal or the antenna, not the password.")
    else:
        print("The camera has not found the network yet: check the name, the distance and the antenna.")
