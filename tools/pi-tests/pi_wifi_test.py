#!/usr/bin/env python3
"""Test of storing Wi-Fi networks, on the Pi: checked host builds of wifid
and speakd, a stand-in for wpa_cli (it says what a file tells it to), a
stand-in for the apply command (it notes how it was called), and the
encryption done by PyNaCl inside the test Home Assistant container (the
library Home Assistant uses), through wifi_client.py.

    pi_wifi_test.py [<wifid-host> [<speakd-host>]]

No radio is involved anywhere. Every login, network name and password in
here is made up for the test. About a minute and a half.
"""
import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time

WIFID = sys.argv[1] if len(sys.argv) > 1 else "/tmp/wifid-host"
SPEAKD = sys.argv[2] if len(sys.argv) > 2 else "/tmp/speakd-host"
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18558
BASE = f"http://127.0.0.1:{PORT}"
T = "/tmp/wifitest"
PW = "only-for-this-test"
fails = 0
procs = {}


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        fails += 1


def client(*args):
    """Run wifi_client.py inside the container; returns (status, body)."""
    out = subprocess.run(["docker", "exec", "-i", "ha-test", "python3", "-", args[0], BASE, "cam", PW, *args[1:]],
                         stdin=open(os.path.join(HERE, "wifi_client.py")), capture_output=True, text=True, timeout=60)
    line = (out.stdout.strip().splitlines() or ["0 " + out.stderr.strip()[-200:]])[-1]
    status, _, body = line.partition(" ")
    return int(status) if status.isdigit() else 0, body


def psk(name, password):
    return hashlib.pbkdf2_hmac("sha1", password.encode(), name.encode(), 4096, 32).hex()


def hexname(name):
    return name.encode().hex()


def status():
    out = {}
    try:
        for line in open(T + "/status/status"):
            k, _, v = line.rstrip("\n").partition("=")
            out[k] = v
    except OSError:
        pass
    return out


def read(name):
    try:
        return open(T + "/wifi/" + name).read()
    except OSError:
        return None


def wait_seq(n, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if status().get("seq") == str(n):
            return status()
        time.sleep(0.2)
    return status()


def start_wifid(owner=None):
    stop("wifid")
    if os.path.exists(T + "/status/status"):
        os.remove(T + "/status/status")
    procs["wifid"] = subprocess.Popen([WIFID, T + "/state/wifi-request", str(os.getuid() if owner is None else owner),
                                       T + "/wifi", T + "/status", T + "/apply", T + "/wpa_cli", str(os.getuid())])
    for _ in range(50):
        if os.path.exists(T + "/status/status"):
            break
        time.sleep(0.1)


def start_speakd(with_wifi=True):
    stop("speakd")
    args = [SPEAKD, str(PORT), T + "/test.conf", "0", "/bin/true", T + "/settings", T + "/unit.info", "18554",
            T + "/state/stream", T + "/keyd", T + "/update/incoming", T + "/nostatus"]
    if with_wifi:
        args += [T + "/state/wifi-request", T + "/status/status"]
    procs["speakd"] = subprocess.Popen(args, stderr=open(T + "/speakd.log", "a"))
    time.sleep(0.7)


def stop(name):
    p = procs.pop(name, None)
    if p:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()


def request(line, mode=0o600):
    """Put a request down the way speakd does."""
    tmp = T + "/state/wifi-request.new"
    with open(tmp, "w") as f:
        f.write(line)
    os.chmod(tmp, mode)
    os.rename(tmp, T + "/state/wifi-request")


shutil.rmtree(T, ignore_errors=True)
for d in ("settings", "state", "wifi", "update"):
    os.makedirs(os.path.join(T, d))
open(T + "/test.conf", "w").write("cam:" + hashlib.md5(f"cam:cloudcam:{PW}".encode()).hexdigest() + "\n")
open(T + "/unit.info", "w").write("id=a0b1c2d3e4f5\nname=cloudcam-test01\nfirmware=benchtest\n")
open(T + "/apply", "w").write(f"#!/bin/sh\necho \"$1\" >> {T}/apply.log\n")
os.chmod(T + "/apply", 0o755)
open(T + "/wpa_cli", "w").write(f"#!/bin/sh\n# says what the test put in a file, as wpa_cli would\n"
                                f"for a in \"$@\"; do last=$a; done\n[ -f {T}/wpa-$last ] || exit 1\ncat {T}/wpa-$last\n")
os.chmod(T + "/wpa_cli", 0o755)

start_wifid()
start_speakd()

# ---------------------------------------------------------------- nothing stored
s, body = client("get")
j = json.loads(body) if s == 200 else {}
check("GET /wifi with nothing stored: off, no networks, room for 4, a key", s == 200 and j.get("state") == "off" and
      j.get("networks") == [] and j.get("max") == 4 and j.get("current") is None and j.get("signal") is None and
      len(j.get("key", "")) == 64 and j.get("seq") == 0, body)
check("no wpa.conf yet", read("wpa.conf") is None)

# ---------------------------------------------------------------- storing
s, body = client("add", "Home Net", "correct horse battery", "NZ")
check("POST /wifi add: 202", s == 202, f"{s} {body}")
st = wait_seq(1)
check("wifid stored it", st.get("result") == "stored" and st.get("count") == "1" and st.get("ssid0") == hexname("Home Net") and
      st.get("country") == "NZ", str(st))
conf = read("wpa.conf") or ""
check("wpa.conf: the network with the WPA2 key worked out from the password, the country, priority 4",
      f"ssid={hexname('Home Net')}\n" in conf and f"psk={psk('Home Net', 'correct horse battery')}\n" in conf and
      "country=NZ\n" in conf and "priority=4\n" in conf and "scan_ssid=1" in conf and "key_mgmt=WPA-PSK" in conf and
      conf.count("network={") == 1 and f"ctrl_interface={T}/wifi/sockets" in conf, conf)
check("the password itself is nowhere on the camera's side", "correct horse" not in conf and "correct horse" not in (read("networks") or "")
      and "correct horse" not in open(T + "/status/status").read())
m = os.stat(T + "/wifi/networks").st_mode
check("our list of networks is readable by root alone; wpa.conf by the wifi user's group",
      stat.S_IMODE(m) == 0o600 and stat.S_IMODE(os.stat(T + "/wifi/wpa.conf").st_mode) == 0o660)
check("the apply command was run with \"on\"", open(T + "/apply.log").read() == "on\n")
s, body = client("get")
j = json.loads(body)
check("GET /wifi: the network's name, no key of it anywhere", j["networks"] == [hexname("Home Net")] and j["seq"] == 1 and
      j["result"] == "stored" and j["country"] == "NZ" and psk("Home Net", "correct horse battery") not in body, body)

s, body = client("add", "Phone hotspot", "another password 1")
st = wait_seq(2)
conf = read("wpa.conf")
check("a second network: preferred (first, priority 4), the first one behind it (priority 3), country kept",
      st.get("ssid0") == hexname("Phone hotspot") and st.get("ssid1") == hexname("Home Net") and st.get("count") == "2" and
      conf.index(hexname("Phone hotspot")) < conf.index(hexname("Home Net")) and conf.count("network={") == 2 and
      "priority=4" in conf and "priority=3" in conf and "country=NZ" in conf, f"{st} {conf}")

s, body = client("add", "Home Net", "a new password for it")
st = wait_seq(3)
conf = read("wpa.conf")
check("a stored network again, with a new password: moved to the front, its key replaced, still two networks",
      st.get("ssid0") == hexname("Home Net") and st.get("count") == "2" and psk("Home Net", "a new password for it") in conf and
      psk("Home Net", "correct horse battery") not in conf and conf.count("network={") == 2, f"{st} {conf}")

client("add", "Third", "third password")
client_seq = wait_seq(4)
client("add", "Fourth", "fourth password")
st = wait_seq(5)
check("four networks", st.get("count") == "4" and st.get("ssid0") == hexname("Fourth") and (read("wpa.conf") or "").count("network={") == 4, str(st))
before = read("wpa.conf")
s, body = client("add", "Fifth", "fifth password")
st = wait_seq(6)
check("a fifth: refused, nothing changed", s == 202 and "take one away" in st.get("result", "") and st.get("count") == "4" and
      read("wpa.conf") == before, str(st))
s, body = client("add", "Fourth", "fourth password again")
st = wait_seq(7)
check("but one of the four can still be given a new key", st.get("result") == "stored" and st.get("count") == "4" and
      psk("Fourth", "fourth password again") in read("wpa.conf"), str(st))

# ---------------------------------------------------------------- how Wi-Fi is
open(T + "/wpa-status", "w").write(f"bssid=02:00:00:00:00:01\nfreq=2437\nssid=Home Net\nid=1\nmode=station\n"
                                   "wpa_state=COMPLETED\nip_address=192.0.2.77\naddress=02:00:00:00:00:02\n")
open(T + "/wpa-signal_poll", "w").write("RSSI=-61\nLINKSPEED=72\nNOISE=9999\nFREQUENCY=2437\n")
time.sleep(7)
s, body = client("get")
j = json.loads(body)
check("connected: state completed, which stored network, the address, the signal",
      j["state"] == "completed" and j["current"] == 1 and j["address"] == "192.0.2.77" and j["signal"] == -61, body)
open(T + "/wpa-status", "w").write("wpa_state=SCANNING\naddress=02:00:00:00:00:02\n")
time.sleep(7)
s, body = client("get")
j = json.loads(body)
check("looking for a network: state scanning, no current network, no address, no signal",
      j["state"] == "scanning" and j["current"] is None and j["address"] == "" and j["signal"] is None, body)
open(T + "/wpa-status", "w").write('wpa_state=COM"PLETED\\\nid=7\nip_address=1.2.3.4"x\n')
time.sleep(7)
s, body = client("get")
try:
    j = json.loads(body)
except ValueError:
    j = None
check("whatever wpa_cli says, GET /wifi stays valid JSON", s == 200 and j is not None, body)
os.remove(T + "/wpa-status")
time.sleep(7)
check("wpa_supplicant not answering: off", json.loads(client("get")[1])["state"] == "off")

# ---------------------------------------------------------------- taking away
s, body = client("remove", "Third")
st = wait_seq(8)
conf = read("wpa.conf")
check("remove: gone from the list and from wpa.conf, the others keep their order", st.get("result") == "removed" and
      st.get("count") == "3" and hexname("Third") not in conf and conf.count("network={") == 3 and
      st.get("ssid0") == hexname("Fourth") and st.get("ssid1") == hexname("Home Net"), f"{st}")
s, body = client("remove", "Never stored")
st = wait_seq(9)
check("remove a network that is not stored: said so, nothing changed", "no such network" in st.get("result", "") and
      read("wpa.conf") == conf, str(st))
open(T + "/apply.log", "w").close()
for i, name in enumerate(("Fourth", "Home Net", "Phone hotspot")):
    client("remove", name)
    st = wait_seq(10 + i)
check("the last one removed: no wpa.conf any more, the apply command run with \"off\"", st.get("count") == "0" and
      read("wpa.conf") is None and open(T + "/apply.log").read() == "on\non\noff\n", f"{st} {open(T + '/apply.log').read()!r}")
seq = 12

# ---------------------------------------------------------------- what must be refused
s, body = client("wrongkey", "Home Net", "correct horse battery")
check("sealed to another key: 400, nothing handed on", s == 400 and status().get("seq") == str(seq), f"{s} {body}")
s, body = client("raw", "zz\\nyy\\nxx\\n")
check("not hexadecimal: 400", s == 400, f"{s} {body}")
s, body = client("plain", "add\\n../../etc/passwd\\n" + "a" * 64)
check("sealed properly but with characters that do not belong: 400, nothing handed on", s == 400 and status().get("seq") == str(seq), f"{s} {body}")
s, body = client("plain", "add\\n" + "61" * 60 + "\\n" + "a" * 64 + "\\nNZ")
check("sealed properly but too long: 400, nothing handed on", s == 400 and status().get("seq") == str(seq), f"{s} {body}")
out = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", BASE + "/wifi"], capture_output=True, text=True).stdout
check("GET /wifi without login: 401", out == "401", out)


def refused(label, line, word="not a request"):
    global seq
    request(line)
    seq += 1
    st = wait_seq(seq)
    check(f"wifid, {label}: refused, nothing stored", word in st.get("result", "") and st.get("count") == "0" and
          read("wpa.conf") is None and not os.path.lexists(T + "/state/wifi-request"), str(st))


K = "ab" * 32
refused("a name that is not hexadecimal", f"add zz {K}\n")
refused("a name of an odd number of digits", f"add 616 {K}\n")
refused("a name of 33 bytes", f"add {'61' * 33} {K}\n")
refused("no name", f"add  {K}\n")
refused("a key of 63 digits", f"add 6162 {K[:-1]}\n")
refused("a key of 66 digits", f"add 6162 {K}ab\n")
refused("a key that is not hexadecimal", f"add 6162 {'zz' * 32}\n")
refused("a country of three letters", f"add 6162 {K} NZL\n")
refused("a country in small letters", f"add 6162 {K} nz\n")
refused("a fifth word", f"add 6162 {K} NZ more\n")
refused("another verb", f"format 6162 {K}\n")
refused("remove with a key", f"remove 6162 {K}\n")
refused("no line end", f"add 6162 {K}")
refused("a zero byte in it", f"add 6162 {K}\0\n")
refused("far too long", "add " + "61" * 200 + "\n", "not a request from")
os.symlink("/etc/hostname", T + "/state/wifi-request")
time.sleep(2.5)
check("wifid, a link in place of the request: taken away, nothing stored", not os.path.lexists(T + "/state/wifi-request") and
      status().get("count") == "0", str(status()))
start_wifid(owner=os.getuid() + 1)
request(f"add 6162 {K}\n")
st = wait_seq(1)
check("wifid, a request that is not the control service's: refused", "not a request from" in st.get("result", "") and
      st.get("count") == "0" and read("wpa.conf") is None, str(st))

# ---------------------------------------------------------------- what is stored outlasts a restart
start_wifid()
client("add", "Home Net", "correct horse battery", "NZ")
wait_seq(1)
client("add", "Phone hotspot", "another password 1")
wait_seq(2)
start_wifid()
st = status()
check("after a restart of wifid: both networks and the country are still there, in order",
      st.get("count") == "2" and st.get("ssid0") == hexname("Phone hotspot") and st.get("ssid1") == hexname("Home Net") and
      st.get("country") == "NZ" and st.get("seq") == "0", str(st))
start_speakd(with_wifi=False)
s, body = client("get")
check("speakd without the Wi-Fi arguments: 503", s == 503, f"{s} {body}")

stop("speakd")
stop("wifid")
log = open(T + "/speakd.log").read() + open(T + "/status/log").read()
check("no checker complaint in the logs", "runtime error" not in log and "stack smashing" not in log and "overflow" not in log, log[-400:])
check("no key in wifid's log", K not in log and psk("Home Net", "correct horse battery") not in log)
print(f"\n{fails} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
