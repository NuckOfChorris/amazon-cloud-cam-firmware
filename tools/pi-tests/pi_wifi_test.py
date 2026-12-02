#!/usr/bin/env python3
"""Test of storing Wi-Fi networks, on the Pi: checked host builds of wifid
and speakd, a stand-in for wpa_cli (it says what a file tells it to), a
stand-in for the apply command (it notes how it was called), and the
encryption done by PyNaCl inside the test Home Assistant container (the
library Home Assistant uses), through wifi_client.py.

    pi_wifi_test.py [<wifid-host> [<speakd-host>]]

No radio is involved anywhere. Every login, network name and password in
here is made up for the test. About three minutes.
"""
import hashlib
import json
import os
import re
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


def wait_seq(n, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if status().get("seq") == str(n):
            return status()
        time.sleep(0.2)
    return status()


def applied():
    try:
        return open(T + "/apply.log").read()
    except OSError:
        return ""


def wait_applied(text, seconds=8):
    end = time.time() + seconds
    while time.time() < end and applied() != text:
        time.sleep(0.2)
    return applied()


def start_wifid(owner=None, no_cable=False):
    stop("wifid")
    if os.path.exists(T + "/status/status"):
        os.remove(T + "/status/status")
    env = dict(os.environ)
    if no_cable:
        env["WIFID_NO_CABLE"] = "1"
    procs["wifid"] = subprocess.Popen([WIFID, T + "/state/wifi-request", str(os.getuid() if owner is None else owner),
                                       T + "/wifi", T + "/status", T + "/apply", T + "/wpa_cli", str(os.getgid())], env=env)
    for _ in range(50):
        if os.path.exists(T + "/status/status"):
            break
        time.sleep(0.1)


def start_speakd(with_wifi=True):
    stop("speakd")
    args = [SPEAKD, str(PORT), T + "/test.conf", "0", "/bin/true", T + "/settings", T + "/unit.info", "18554",
            T + "/state/stream", T + "/keyd", T + "/update/incoming", T + "/nostatus"]
    if with_wifi:
        args += [T + "/state/wifi-request", T + "/status/status", T + "/motion-state"]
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


def connected(index, name):
    open(T + "/wpa-status", "w").write(f"ssid={name}\nid={index}\nwpa_state=COMPLETED\nip_address=192.0.2.77\n")
    open(T + "/wpa-signal_poll", "w").write("RSSI=-61\n")
    time.sleep(6.5)


shutil.rmtree(T, ignore_errors=True)
for d in ("settings", "state", "update"):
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

# ---------------------------------------------------------------- the directory, and nothing stored
check("wifid made its directory (no writing for others) and the sockets place in it",
      stat.S_IMODE(os.stat(T + "/wifi").st_mode) == 0o750 and stat.S_IMODE(os.stat(T + "/wifi/sockets").st_mode) == 0o770)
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
check("wifid stored it, and says so BEFORE it touches the link", st.get("result") == "stored" and st.get("count") == "1" and
      st.get("ssid0") == hexname("Home Net") and st.get("country") == "NZ" and applied() == "", f"{st} {applied()!r}")
conf = read("wpa.conf") or ""
check("wpa.conf: the network with the WPA2 key worked out from the password, the country, priority 4",
      f"ssid={hexname('Home Net')}\n" in conf and f"psk={psk('Home Net', 'correct horse battery')}\n" in conf and
      "country=NZ\n" in conf and "priority=4\n" in conf and "scan_ssid=1" in conf and "key_mgmt=WPA-PSK" in conf and
      conf.count("network={") == 1 and f"ctrl_interface={T}/wifi/sockets" in conf, conf)
check("the password itself is nowhere on the camera's side", "correct horse" not in conf and "correct horse" not in (read("networks") or "")
      and "correct horse" not in open(T + "/status/status").read())
check("our list is readable by root alone; wpa.conf by its group, written by nobody else; nothing left beside them",
      stat.S_IMODE(os.stat(T + "/wifi/networks").st_mode) == 0o600 and stat.S_IMODE(os.stat(T + "/wifi/wpa.conf").st_mode) == 0o640 and
      sorted(os.listdir(T + "/wifi")) == ["networks", "sockets", "wpa.conf"], str(os.listdir(T + "/wifi")))
check("two seconds later the apply command is run with \"on\"", wait_applied("on\n") == "on\n", repr(applied()))
s, body = client("get")
j = json.loads(body)
check("GET /wifi: the network's name, no key of it anywhere", j["networks"] == [hexname("Home Net")] and j["seq"] == 1 and
      j["result"] == "stored" and j["country"] == "NZ" and psk("Home Net", "correct horse battery") not in body, body)

client("add", "Phone hotspot", "another password 1")
st = wait_seq(2)
conf = read("wpa.conf")
check("a second network: preferred (first, priority 4), the first one behind it (priority 3), country kept",
      st.get("ssid0") == hexname("Phone hotspot") and st.get("ssid1") == hexname("Home Net") and st.get("count") == "2" and
      conf.index(hexname("Phone hotspot")) < conf.index(hexname("Home Net")) and conf.count("network={") == 2 and
      "priority=4" in conf and "priority=3" in conf and "country=NZ" in conf, f"{st} {conf}")

client("add", "Home Net", "correct horse battery")
st = wait_seq(3)
conf = read("wpa.conf")
check("the very same name and password again: only moved to the front, still two entries",
      st.get("ssid0") == hexname("Home Net") and st.get("count") == "2" and conf.count("network={") == 2, f"{st}")

client("add", "Home Net", "a new password for it")
st = wait_seq(4)
conf = read("wpa.conf")
check("a stored name with ANOTHER password: a second entry in front, the old key still there (a mistake cannot cut it off)",
      st.get("count") == "3" and st.get("ssid0") == hexname("Home Net") and st.get("ssid1") == hexname("Home Net") and
      psk("Home Net", "a new password for it") in conf and psk("Home Net", "correct horse battery") in conf and
      conf.index(psk("Home Net", "a new password for it")) < conf.index(psk("Home Net", "correct horse battery")), f"{st}")

client("add", "Fourth", "fourth password")
st = wait_seq(5)
check("four entries", st.get("count") == "4" and st.get("ssid0") == hexname("Fourth") and (read("wpa.conf") or "").count("network={") == 4, str(st))
before = read("wpa.conf")
s, body = client("add", "Fifth", "fifth password")
st = wait_seq(6)
check("a fifth: refused, nothing changed", s == 202 and "take one away" in st.get("result", "") and st.get("count") == "4" and
      read("wpa.conf") == before, str(st))
s, body = client("stale", "Sixth", "sixth password")
check("a request made for an earlier state of the list (or sent again): 409, nothing handed on",
      s == 409 and status().get("seq") == "6" and not os.path.exists(T + "/state/wifi-request"), f"{s} {body}")
seq = 6

# ---------------------------------------------------------------- how Wi-Fi is
open(T + "/wpa-status", "w").write("bssid=02:00:00:00:00:01\nfreq=2437\nssid=Home Net\nid=1\nmode=station\n"
                                   "wpa_state=COMPLETED\nip_address=192.0.2.77\naddress=02:00:00:00:00:02\n")
open(T + "/wpa-signal_poll", "w").write("RSSI=-61\nLINKSPEED=72\nNOISE=9999\nFREQUENCY=2437\n")
time.sleep(7)
s, body = client("get")
j = json.loads(body)
check("connected: state completed, which stored entry, the address, the signal",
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
open(T + "/wpa_cli-hang", "w").write("#!/bin/sh\nsleep 600\n")
os.remove(T + "/wpa-status")
time.sleep(7)
check("wpa_supplicant not answering: off", json.loads(client("get")[1])["state"] == "off")

# ---------------------------------------------------------------- taking away (a cable is there: the Pi has one)
# entries now: Fourth, Home Net (new key), Home Net (old key), Phone hotspot
connected(1, "Home Net")
s, body = client("remove", "Home Net")
seq += 1
st = wait_seq(seq)
conf = read("wpa.conf")
check("remove a name stored twice while connected through the newer: the OTHER entry goes, the one in use stays",
      st.get("result") == "removed" and st.get("count") == "3" and psk("Home Net", "a new password for it") in conf and
      psk("Home Net", "correct horse battery") not in conf, f"{st}")
os.remove(T + "/wpa-status")
time.sleep(6.5)
s, body = client("remove", "Never stored")
seq += 1
st = wait_seq(seq)
check("remove a network that is not stored: said so, nothing changed", "no such network" in st.get("result", "") and
      read("wpa.conf") == conf, str(st))
time.sleep(2.5)
open(T + "/apply.log", "w").close()
for name in ("Fourth", "Home Net", "Phone hotspot"):
    client("remove", name)
    seq += 1
    st = wait_seq(seq)
    time.sleep(2.6)
check("with a cable, the last one can be removed too: no wpa.conf any more, the apply command run with \"off\"",
      st.get("count") == "0" and read("wpa.conf") is None and applied() == "on\non\noff\n", f"{st} {applied()!r}")
check("and no key is left in our list file", not re.search("[0-9a-f]{64}", read("networks") or ""), repr(read("networks")))

# ---------------------------------------------------------------- taking away without a cable
start_wifid(no_cable=True)
seq = 0
client("add", "Home Net", "correct horse battery")
seq += 1
wait_seq(seq)
s, body = client("remove", "Home Net")
seq += 1
st = wait_seq(seq)
check("no cable: the only network stored is not taken away", "only network" in st.get("result", "") and st.get("count") == "1" and
      read("wpa.conf") is not None, str(st))
client("add", "Phone hotspot", "another password 1")
seq += 1
wait_seq(seq)
connected(1, "Home Net")
s, body = client("remove", "Home Net")
seq += 1
st = wait_seq(seq)
check("no cable: the network the camera is connected through is not taken away", "connected through it" in st.get("result", "") and
      st.get("count") == "2", str(st))
s, body = client("remove", "Phone hotspot")
seq += 1
st = wait_seq(seq)
check("no cable: a network that is not in use can go", st.get("result") == "removed" and st.get("count") == "1" and
      st.get("ssid0") == hexname("Home Net"), str(st))
client("add", "Home Net", "a typing mistake")
seq += 1
st = wait_seq(seq)
connected(1, "Home Net")
s, body = client("remove", "Home Net")
seq += 1
st = wait_seq(seq)
check("no cable: after a mistyped new password for the network in use, remove takes the mistyped entry, not the working one",
      st.get("result") == "removed" and st.get("count") == "1" and psk("Home Net", "correct horse battery") in read("wpa.conf") and
      psk("Home Net", "a typing mistake") not in read("wpa.conf"), f"{st}")
os.remove(T + "/wpa-status")

# ---------------------------------------------------------------- what must be refused
s, body = client("wrongkey", "Home Net", "correct horse battery")
check("sealed to another key: 400, nothing handed on", s == 400 and status().get("seq") == str(seq), f"{s} {body}")
s, body = client("raw", "zz\\nyy\\nxx\\n")
check("not hexadecimal: 400", s == 400, f"{s} {body}")
s, body = client("plain", "add\\nSEQ\\n../../etc/passwd\\n" + "a" * 64)
check("sealed properly but with characters that do not belong: 400, nothing handed on", s == 400 and status().get("seq") == str(seq), f"{s} {body}")
s, body = client("plain", "add\\nSEQ\\n" + "61" * 60 + "\\n" + "a" * 64 + "\\nNZ")
check("sealed properly but too long: 400, nothing handed on", s == 400 and status().get("seq") == str(seq), f"{s} {body}")
s, body = client("plain", "add\\n" + "6162" + "\\n" + "a" * 64)
check("sealed properly but without the list's number: refused, nothing handed on", s in (400, 409) and status().get("seq") == str(seq), f"{s} {body}")
s, body = client("plain", "user\\na password of sorts")
check("a claim's plaintext sent to /wifi: 400", s == 400, f"{s} {body}")
out = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", BASE + "/wifi"], capture_output=True, text=True).stdout
check("GET /wifi without login: 401", out == "401", out)
stop("wifid")
request("add 6162 " + "ab" * 32 + "\n")
s, body = client("add", "Other", "other password")
check("a second request while one is still waiting: 409, the waiting one untouched",
      s == 409 and open(T + "/state/wifi-request").read().startswith("add 6162"), f"{s} {body}")
os.remove(T + "/state/wifi-request")


def refused(label, line, word="not a request"):
    global seq
    before = (status().get("count"), read("wpa.conf"), read("networks"))
    request(line)
    seq += 1
    st = wait_seq(seq)
    check(f"wifid, {label}: refused, nothing changed", word in st.get("result", "") and
          (st.get("count"), read("wpa.conf"), read("networks")) == before and not os.path.lexists(T + "/state/wifi-request"), str(st))


start_wifid()
seq = 0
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
seq += 1
st = wait_seq(seq)
check("wifid, a link in place of the request: taken away, nothing changed", not os.path.lexists(T + "/state/wifi-request") and
      "not a request from" in st.get("result", ""), str(st))
os.mkdir(T + "/state/wifi-request")
open(T + "/state/wifi-request/x", "w").write("x")
time.sleep(4.5)
st = status()
log = open(T + "/status/log").read()
check("wifid, a directory with something in it in place of the request: said once that the place is blocked, not once a second",
      "blocked" in st.get("result", "") and log.count("blocked") == 1 and st.get("seq") == str(seq + 1), f"{st} {log.count('blocked')}")
shutil.rmtree(T + "/state/wifi-request")
seq += 1
time.sleep(1.5)
refused("and requests are taken again afterwards (a bad one)", f"format 6162 {K}\n")
start_wifid(owner=os.getuid() + 1)
request(f"add 6162 {K}\n")
st = wait_seq(1)
check("wifid, a request that is not the control service's: refused", "not a request from" in st.get("result", "") and
      hexname("ab") not in (read("networks") or ""), str(st))

# ---------------------------------------------------------------- restarts, and files that are not as they should be
start_wifid()
client("add", "Phone hotspot", "another password 1", "NZ")
wait_seq(1)
start_wifid()
st = status()
check("after a restart of wifid: the networks and the country are still there, in order",
      st.get("count") == "2" and st.get("ssid0") == hexname("Phone hotspot") and st.get("ssid1") == hexname("Home Net") and
      st.get("country") == "NZ" and st.get("seq") == "0", str(st))
stop("wifid")
good = read("wpa.conf")
open(T + "/wifi/wpa.conf", "w").write("something else entirely\n")
start_wifid()
check("at a start, wpa.conf is made again from our list (the two cannot stay apart)", read("wpa.conf") == good)
stop("wifid")
listed = read("networks")
os.remove(T + "/wifi/networks")
os.mkfifo(T + "/wifi/networks")
start_wifid()
check("a pipe in place of our list: wifid starts all the same, with nothing stored, and is not stuck",
      status().get("count") == "0" and procs["wifid"].poll() is None, str(status()))
stop("wifid")
os.remove(T + "/wifi/networks")
open(T + "/wifi/networks", "w").write(listed)
os.chmod(T + "/wifi/networks", 0o600)
shutil.copy(T + "/wpa_cli", T + "/wpa_cli.good")
open(T + "/wpa_cli", "w").write("#!/bin/sh\nsleep 600\n")
t0 = time.time()
start_wifid()
request(f"remove {hexname('Phone hotspot')}\n")
end = time.time() + 60
while time.time() < end and status().get("seq") != "1":
    time.sleep(0.5)
check("a wpa_cli that never answers does not stop wifid for good (it is ended after its time)",
      status().get("seq") == "1" and time.time() - t0 < 60, f"{status()} {time.time() - t0:.0f} s")
stop("wifid")
subprocess.run(["pkill", "-f", T + "/wpa_cli"], capture_output=True)
shutil.copy(T + "/wpa_cli.good", T + "/wpa_cli")
# ---- forgetting without a request from the network: a failed set-up
# (forget-newest, looked at when wifid starts) and a reset by the button
# (forget-all, looked at all the time)
stop("speakd")
stop("wifid")
for name in ("networks", "wpa.conf"):
    try:
        os.remove(T + "/wifi/" + name)
    except OSError:
        pass
start_wifid(no_cable=True)
request(f"add {hexname('Older')} {'aa' * 32}\n")
wait_seq(1)
request(f"add {hexname('Newest')} {'bb' * 32}\n")
st = wait_seq(2)
check("two networks stored, the newest first", st.get("count") == "2" and st.get("ssid0") == hexname("Newest"), str(st))
stop("wifid")
open(T + "/wifi/forget-newest", "w").close()
start_wifid(no_cable=True)
st = status()
conf = read("wpa.conf") or ""
check("forget-newest at the start: the newest is gone, the older stays, the file is gone",
      st.get("count") == "1" and st.get("ssid0") == hexname("Older") and not os.path.exists(T + "/wifi/forget-newest")
      and "bb" * 32 not in conf and "aa" * 32 in conf, str(st))
open(T + "/apply.log", "w").close()
open(T + "/wifi/forget-all", "w").close()
st = wait_seq(1)
check("forget-all while running: nothing stored and no wpa.conf, although there is no other way in",
      st.get("count") == "0" and read("wpa.conf") is None and "reset" in st.get("result", "")
      and not os.path.exists(T + "/wifi/forget-all"), str(st))
check("  and the apply command is run with \"off\"", wait_applied("off\n") == "off\n", repr(applied()))
os.symlink("/etc/passwd", T + "/wifi/forget-all")
time.sleep(2.5)
check("a link named forget-all is removed and does nothing",
      not os.path.lexists(T + "/wifi/forget-all") and status().get("seq") == "1", str(status()))
check("  and what it pointed at is still there", os.path.exists("/etc/passwd"))

start_wifid()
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
