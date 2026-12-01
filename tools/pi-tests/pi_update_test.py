#!/usr/bin/env python3
"""Test of the update over the network on the Pi: checked host builds of
otad (built here, with a key made for this test), speakd and slotctl; plain
files standing in for the misc partition and the two boot slots; "touch" as
the restart command. Update files are made with the real tools/update_sign.py
and sent through speakd with the real tools/update_send.py.

    pi_update_test.py [<native dir> [<speakd-host> [<slotctl-host>]]]

update_sign.py and update_send.py are expected beside this file. Every login
and key in here is made up for the test. About three minutes. Run it through
run_update_test.sh.
"""
import hashlib
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request

from cryptography.hazmat.primitives import serialization

NATIVE = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/cloud-cam/native")
SPEAKD = sys.argv[2] if len(sys.argv) > 2 else "/tmp/speakd-host"
SLOTCTL = sys.argv[3] if len(sys.argv) > 3 else "/tmp/slotctl-host"
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18557
BASE = f"http://127.0.0.1:{PORT}"
T = "/tmp/updatetest"
OTAD = T + "/otad-host"
MAGIC = bytes.fromhex("00414242")
SLOT_SIZE = 12 << 20
fails = 0
procs = {}


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        fails += 1


def sh(*cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


# ---------------------------------------------------------------- the rig
shutil.rmtree(T, ignore_errors=True)
for d in ("settings", "state"):
    os.makedirs(os.path.join(T, d))
PW = "only-for-this-test"
open(T + "/cred.txt", "w").write(f"username: cam\npassword: {PW}\n")
open(T + "/test.conf", "w").write("cam:" + hashlib.md5(f"cam:cloudcam:{PW}".encode()).hexdigest() + "\n")
open(T + "/unit.info", "w").write("id=a0b1c2d3e4f5\nname=cloudcam-test01\nfirmware=benchold\n")
open(T + "/version", "w").write("benchold\n")
open(T + "/slot", "w").write("a")
# otad calls "slotctl": a wrapper that points the real program at the stand-ins
open(T + "/slotctl", "w").write(f"#!/bin/sh\nSLOTCTL_DEVICE={T}/misc SLOTCTL_SLOT=$(cat {T}/slot) exec {SLOTCTL} \"$@\"\n")
os.chmod(T + "/slotctl", 0o755)

sign = [sys.executable, os.path.join(HERE, "update_sign.py")]
send = [sys.executable, os.path.join(HERE, "update_send.py")]
r = sh(*sign, "keygen", T + "/key.pem")
check("a key for this test is made", r.returncode == 0, r.stderr)
check("keygen refuses to write over a key", sh(*sign, "keygen", T + "/key.pem").returncode != 0)
open(T + "/key.h", "w").write(sh(*sign, "header", T + "/key.pem").stdout)
sh(*sign, "keygen", T + "/other.pem")
CC = ["gcc", "-O2", "-g", "-Wall", "-Wextra", "-fsanitize=undefined", "-fno-sanitize-recover=undefined",
      "-fstack-protector-all", "-D_FORTIFY_SOURCE=3"]
r = sh(*CC, f'-DUPDATE_KEY_FILE="{T}/key.h"', "-c", "-o", T + "/otad.o", os.path.join(NATIVE, "otad.c"))
check("otad compiles without a warning (checked build)", r.returncode == 0 and not r.stderr.strip(), r.stderr[-600:])
# TweetNaCl shifts negative numbers left (defined by GCC): built without the checker
r = sh("gcc", "-O2", "-c", "-o", T + "/tweetnacl.o", os.path.join(NATIVE, "third-party/tweetnacl/tweetnacl.c"))
r2 = sh("gcc", "-fsanitize=undefined", "-o", OTAD, T + "/otad.o", T + "/tweetnacl.o")
check("otad links", r.returncode == 0 and r2.returncode == 0, r.stderr + r2.stderr)
open(T + "/short.h", "w").write("\t0x01, 0x02,\n")
r = sh(*CC, f'-DUPDATE_KEY_FILE="{T}/short.h"', "-c", "-o", T + "/x.o", os.path.join(NATIVE, "otad.c"))
check("otad does not compile with a key of the wrong length", r.returncode != 0 and "32 bytes" in r.stderr, r.stderr[-300:])
open(T + "/zero.h", "w").write("\t" + "0x00, " * 32 + "\n")
sh(*CC, f'-DUPDATE_KEY_FILE="{T}/zero.h"', "-c", "-o", T + "/z.o", os.path.join(NATIVE, "otad.c"))
sh("gcc", "-fsanitize=undefined", "-o", T + "/otad-zero", T + "/z.o", T + "/tweetnacl.o")
r = sh(T + "/otad-zero", T + "/update/incoming", "1000", T + "/zstatus", T + "/slotctl", T + "/boot_%c", "true", T + "/last",
       T + "/version", "test-files", timeout=10)
check("otad with an all-zero key does not start", r.returncode == 1 and not os.path.exists(T + "/zstatus"), r.stderr)


def rec(a, b):
    def byte(s):
        p, t, ok = s
        return p | t << 4 | ok << 7
    return MAGIC + bytes([1, byte(a), byte(b), 0])


def set_slots(a, b, running="a"):
    blob = bytearray([0xA5]) * (1 << 20)
    blob[864:872] = rec(a, b)
    open(T + "/misc", "wb").write(blob)
    open(T + "/slot", "w").write(running)


def slots():
    b = open(T + "/misc", "rb").read()
    r = b[864:872]

    def un(v):
        return (v & 15, v >> 4 & 7, v >> 7)
    return un(r[5]), un(r[6])


def fresh_slots():
    open(T + "/boot_a", "wb").write(b"\xAA" * SLOT_SIZE)
    open(T + "/boot_b", "wb").write(b"\xBB" * SLOT_SIZE)


def slot_untouched(letter):
    fill = {"a": b"\xAA", "b": b"\xBB"}[letter]
    return open(T + f"/boot_{letter}", "rb").read() == fill * SLOT_SIZE


def start_otad(owner=None, pattern=None, test_files=True):
    stop("otad")
    if os.path.exists(T + "/status/status"):
        os.remove(T + "/status/status")
    args = [OTAD, T + "/update/incoming", str(os.getuid() if owner is None else owner), T + "/status", T + "/slotctl",
            pattern or (T + "/boot_%c"), f"touch {T}/restarted", T + "/last", T + "/version"]
    if test_files:
        args.append("test-files")
    procs["otad"] = subprocess.Popen(args)
    for _ in range(50):
        if os.path.exists(T + "/status/status"):
            break
        time.sleep(0.1)


def start_speakd(with_update=True):
    stop("speakd")
    args = [SPEAKD, str(PORT), T + "/test.conf", "0", "/bin/true", T + "/settings", T + "/unit.info", "18554",
            T + "/state/stream", T + "/keyd"]
    if with_update:
        args += [T + "/update/incoming", T + "/status/status"]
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


mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
mgr.add_password(None, BASE, "cam", PW)
opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(mgr))


def call(method, path, data=None, login=True):
    req = urllib.request.Request(BASE + path, data=data, method=method)
    try:
        with (opener.open(req, timeout=60) if login else urllib.request.urlopen(req, timeout=60)) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    except OSError as e:
        return 0, str(e)


def status():
    out = {}
    try:
        for line in open(T + "/status/status"):
            k, _, v = line.rstrip("\n").partition("=")
            out[k] = v
    except OSError:
        pass
    return out


def settle(seconds=20):
    """Wait until otad has dealt with what was put down; returns its status."""
    end = time.time() + seconds
    time.sleep(1.2)
    while time.time() < end:
        s = status()
        if not os.path.lexists(T + "/update/incoming") and s.get("state") not in ("checking", "writing"):
            return s
        time.sleep(0.2)
    return status()


def pages(n):
    return (n + 4095) // 4096 * 4096


def boot_image(name=b"benchnew", ksize=1500000, rsize=1200000, cmdline=b"console=ttyS1 panic=5", magic=b"ANDROID!",
               page=4096, kaddr=0x80b00000, extra=b"", tail=8192, second=0, damage=False):
    """A boot image as tools/make_bootimg.py writes them, with made-up contents."""
    k, r = os.urandom(ksize), os.urandom(rsize)
    hdr = bytearray(4096)
    hdr[:8] = magic
    struct.pack_into("<8I", hdr, 8, ksize, kaddr, rsize, 0x81000000, second, 0x80f00000, 0x80000100, page)
    hdr[48:64] = name.ljust(16, b"\0")
    hdr[64:576] = cmdline.ljust(512, b"\0")[:512]
    hdr[576:596] = hashlib.sha1(k + struct.pack("<I", ksize) + r + struct.pack("<I", rsize) + struct.pack("<I", 0)).digest()
    hdr[608:1632] = extra.ljust(1024, b"\0")[:1024]
    if damage:
        k = bytes([k[0] ^ 1]) + k[1:]
    return bytes(hdr) + k.ljust(pages(ksize), b"\0") + r.ljust(pages(rsize), b"\0") + bytes(tail)


def signed(img, key_file=None, name=None, size=None, digest=None, raw_manifest=None):
    """An update file made here (for the ones update_sign.py refuses to make)."""
    key = serialization.load_pem_private_key(open(key_file or T + "/key.pem", "rb").read(), password=None)
    name = name if name is not None else img[48:64].split(b"\0")[0].decode("latin-1")
    text = raw_manifest if raw_manifest is not None else (
        f"name={name}\nsize={len(img) if size is None else size}\n"
        f"sha512={digest or hashlib.sha512(img).hexdigest()}\n".encode("latin-1"))
    manifest = text.ljust(256, b"\0")
    return b"CLOUDCAM-UPDATE1" + key.sign(manifest) + manifest + img


def put(blob, mode=0o600):
    """Put an update down the way speakd does: beside, then moved."""
    part = T + "/update/incoming.part"
    with open(part, "wb") as f:
        f.write(blob)
    os.chmod(part, mode)
    os.rename(part, T + "/update/incoming")


def refused(label, blob, word, state="refused"):
    before = slots()
    seq = int(status().get("seq", -1))
    put(blob)
    s = settle()
    check(f"{label}: {state}, nothing written, record as before, file gone",
          s.get("state") == state and word in s.get("detail", "") and slot_untouched("a") and slot_untouched("b") and
          slots() == before and not os.path.exists(T + "/update/incoming") and not os.path.exists(T + "/restarted") and
          int(s.get("seq", -1)) == seq + 1, f"{s} {slots()}")


def wait_restarted(seconds=30):
    end = time.time() + seconds
    while time.time() < end and not os.path.exists(T + "/restarted"):
        time.sleep(0.2)
    return os.path.exists(T + "/restarted")


def digest(method, path, uri=None):
    """An Authorization header made by hand, for requests urllib would not send."""
    s0 = socket.create_connection(("127.0.0.1", PORT), timeout=10)
    s0.sendall(b"GET /status HTTP/1.1\r\nHost: x\r\n\r\n")
    first = s0.recv(4096).decode(errors="replace")
    s0.close()
    nonce = first.split('nonce="')[1].split('"')[0]
    uri = uri or path
    ha1 = hashlib.md5(f"cam:cloudcam:{PW}".encode()).hexdigest()
    ha2 = hashlib.md5(f"{method}:{uri}".encode()).hexdigest()
    resp = hashlib.md5(f"{ha1}:{nonce}:00000001:abcdef:auth:{ha2}".encode()).hexdigest()
    return (f'Authorization: Digest username="cam", realm="cloudcam", nonce="{nonce}", uri="{uri}", qop=auth, '
            f'nc=00000001, cnonce="abcdef", response="{resp}"\r\n').encode()


def raw(head, body=b"", close_early=False):
    s = socket.create_connection(("127.0.0.1", PORT), timeout=20)
    s.sendall(head + body)
    if close_early:
        s.shutdown(socket.SHUT_WR)
    out = b""
    try:
        while True:
            d = s.recv(4096)
            if not d:
                break
            out += d
    except OSError:
        pass
    s.close()
    return out.split(b"\r\n")[0].decode(errors="replace")


# ---------------------------------------------------------------- slotctl park
set_slots((15, 0, 1), (14, 0, 1), "a")
r = sh(T + "/slotctl", "park", "a")
check("park: refused for the running slot", r.returncode != 0 and slots() == ((15, 0, 1), (14, 0, 1)), r.stderr)
r = sh(T + "/slotctl", "park", "b")
check("park: the other slot becomes 1/0/not successful, the running one stays", r.returncode == 0 and
      slots() == ((15, 0, 1), (1, 0, 0)), f"{slots()}")
before = os.stat(T + "/misc").st_mtime_ns
r = sh(T + "/slotctl", "park", "b")
check("park: a second time writes nothing", r.returncode == 0 and os.stat(T + "/misc").st_mtime_ns == before)
set_slots((15, 2, 0), (14, 0, 1), "a")
r = sh(T + "/slotctl", "park", "b")
check("park: refused while the running slot is on trial", r.returncode != 0 and slots() == ((15, 2, 0), (14, 0, 1)))
check("park: bad slot letter is the usage", sh(T + "/slotctl", "park", "c").returncode != 0)

# ---------------------------------------------------------------- otad's start
for bad, label in (((T + "/update/incoming", "0"), "owner root"), ((T + "/update/incoming", "12x"), "owner not a number"),
                   (("incoming", "1000"), "incoming without a directory")):
    r = sh(OTAD, bad[0], bad[1], T + "/s2", T + "/slotctl", T + "/boot_%c", "true", T + "/last", T + "/version", timeout=10)
    check(f"otad refuses to start: {label}", r.returncode == 1, r.stderr)
for pat in (T + "/boot_x", T + "/boot_%c%s", T + "/boot_%c_%c"):
    r = sh(OTAD, T + "/update/incoming", "1000", T + "/s2", T + "/slotctl", pat, "true", T + "/last", T + "/version", timeout=10)
    check(f"otad refuses to start: device pattern {os.path.basename(pat)}", r.returncode == 1, r.stderr)
os.symlink("/tmp", T + "/linkdir")
r = sh(OTAD, T + "/update/incoming", "1000", T + "/linkdir", T + "/slotctl", T + "/boot_%c", "true", T + "/last", T + "/version", timeout=10)
check("otad refuses to start: its status directory is a link", r.returncode == 1 and not os.path.exists("/tmp/log.otadtest"), r.stderr)

# ---------------------------------------------------------------- a good update, end to end
set_slots((15, 0, 1), (14, 0, 1), "a")
fresh_slots()
start_otad()
st = os.stat(T + "/update")
check("otad made the place for updates, for its owner alone", (st.st_mode & 0o777) == 0o700)
check("otad's own files cannot be written by others",
      all((os.stat(T + "/status/" + f).st_mode & 0o022) == 0 for f in ("status", "log")) and
      (os.stat(T + "/status").st_mode & 0o022) == 0)
start_speakd()
s, body = call("GET", "/update")
j = json.loads(body) if s == 200 else {}
check("GET /update: idle, seq 0, no last update", s == 200 and j.get("state") == "idle" and j.get("last_name") == "" and
      j.get("seq") == 0, body)
check("GET /update without login: 401", call("GET", "/update", login=False)[0] == 401)
s, body = call("GET", "/info")
check("GET /info says api 3 or later", s == 200 and json.loads(body).get("api", 0) >= 3, body)

img = boot_image()
open(T + "/new.img", "wb").write(img)
r = sh(*sign, "sign", T + "/key.pem", T + "/new.img", T + "/new.ccupdate")
check("update_sign.py signs the image", r.returncode == 0, r.stderr)
pub = sh(*sign, "public", T + "/key.pem").stdout.strip()
r = sh(*sign, "show", T + "/new.ccupdate", pub)
check("update_sign.py show: signature good", "signature: good" in r.stdout, r.stdout)
r = sh(*sign, "show", T + "/new.ccupdate", sh(*sign, "public", T + "/other.pem").stdout.strip())
check("update_sign.py show: not good for another key", "NOT good" in r.stdout, r.stdout)
blob = open(T + "/new.ccupdate", "rb").read()

s, body = call("POST", "/update", blob, login=False)
check("POST /update without login: 401, nothing put down", s == 401 and not os.listdir(T + "/update"), f"{s} {os.listdir(T + '/update')}")
# an earlier refusal must not be taken for the answer to the next file
put(os.urandom(len(blob)))
check("(a refusal is standing)", settle().get("state") == "refused")
t0 = time.time()
r = sh(*send, T + "/cred.txt", "127.0.0.1", "--port", str(PORT), "send", T + "/new.ccupdate", "--follow", "--minutes", "0.25")
check("update_send.py --follow: 202, waits for the updater, sees it through to restarting (the old refusal is not reported)",
      "202" in r.stdout and "state restarting" in r.stdout and "refused" not in r.stdout and r.returncode == 4, r.stdout + r.stderr)
check("the restart command ran", os.path.exists(T + "/restarted"))
log = open(T + "/status/log").read()
check("the log shows checking, writing, restarting, in that order",
      0 < log.rfind("otad: checking") < log.find("otad: writing") < log.find("otad: restarting"), log)
b = open(T + "/boot_b", "rb").read()
check("slot b begins with the image, byte for byte; the rest of it is as before",
      b[:len(img)] == img and b[len(img):] == b"\xBB" * (SLOT_SIZE - len(img)))
check("slot a (running) was not touched", slot_untouched("a"))
check("record: b preferred and on trial for 3, a behind and still successful", slots() == ((14, 0, 1), (15, 3, 0)), str(slots()))
check("the note of what was installed", open(T + "/last").read() == "name=benchnew\nslot=b\n")
check("the incoming file is gone", not os.listdir(T + "/update"), str(os.listdir(T + "/update")))
s, body = call("GET", "/update")
check("GET /update: restarting, names the update, seq 2", s == 200 and json.loads(body)["state"] == "restarting" and
      json.loads(body)["name"] == "benchnew" and json.loads(body)["seq"] == 2, body)
s, body = call("POST", "/update", blob)
check("POST /update while one is being installed: 409", s == 409 and not os.listdir(T + "/update"), f"{s} {body}")
put(signed(boot_image(b"benchlater")))
time.sleep(4)
check("after the restart command the updater takes up nothing more (a file put down stays, the record stays)",
      os.path.exists(T + "/update/incoming") and slots() == ((14, 0, 1), (15, 3, 0)) and status().get("state") == "restarting",
      f"{status()} {slots()}")

# ---------------------------------------------------------------- after the restart
os.remove(T + "/restarted")
open(T + "/slot", "w").write("b")
open(T + "/version", "w").write("benchnew\n")
start_otad()
check("what was left in the place for updates is gone after a start, not installed",
      not os.listdir(T + "/update") and slot_untouched("a"), str(os.listdir(T + "/update")))
check("after the restart, new image running on trial: last_result trial", status().get("last_result") == "trial" and
      status().get("last_name") == "benchnew" and status().get("last_slot") == "b", str(status()))
put(signed(boot_image(b"benchnext")))
s = settle()
check("an update while the running image is on trial: refused, nothing written",
      s.get("state") == "refused" and "trial" in s.get("detail", "") and slot_untouched("a") and
      slots() == ((14, 0, 1), (15, 3, 0)), f"{s} {slots()}")
sh(T + "/slotctl", "confirm")
end = time.time() + 20
while time.time() < end and status().get("last_result") != "installed":
    time.sleep(0.5)
check("once the slot is confirmed: last_result installed (noticed by itself), the refusal still standing",
      status().get("last_result") == "installed" and status().get("state") == "refused", str(status()))

# ---------------------------------------------------------------- no going back without the button
# (b is running and confirmed here; the image that is running is given a number)
def offered(name, label, want_state, word="", press=None):
    if press is not None:
        if os.path.lexists(T + "/pressed"):
            os.remove(T + "/pressed")
        press()
    put(signed(boot_image(name)))
    s = settle()
    if want_state == "restarting":      # the restart command runs a moment after the state says so
        wait_restarted()
    ok = s.get("state") == want_state and word in s.get("detail", "")
    check(label, ok, str(s))
    return s


def unpress():
    pass


os.environ["OTAD_PRESSED"] = T + "/pressed"
open(T + "/version", "w").write("bench26\n")
start_otad()
before = (open(T + "/boot_a", "rb").read(), slots())
s = offered(b"bench25", "an image older than the one running: refused, and it says how to go back",
            "refused", "older than the firmware that is running", unpress)
check("  the refusal names both and the button", "bench25" in s.get("detail", "") and "bench26" in s.get("detail", "") and
      "button" in s.get("detail", ""), str(s))
offered(b"bench9", "bench9 is older than bench26 (numbers, not letters): refused", "refused", "older", unpress)
offered(b"bench25x", "letters after the number do not make it newer: refused", "refused", "older", unpress)
offered(b"bench026", "bench026 is 26: not older (it gets as far as being written)", "restarting", "", unpress)
check("  (that one was installed: put the slots back)", os.path.exists(T + "/restarted"))
os.remove(T + "/restarted")
open(T + "/boot_a", "wb").write(before[0])
set_slots((14, 0, 1), (15, 0, 1), running="b")
start_otad()
check("nothing was written by the refusals", True)
offered(b"bench25", "a link named 'pressed' is not the button: refused", "refused", "older",
        lambda: os.symlink("/etc/hostname", T + "/pressed"))
offered(b"bench25", "a directory named 'pressed' is not the button: refused", "refused", "older",
        lambda: os.mkdir(T + "/pressed"))
os.rmdir(T + "/pressed")
offered(b"bench25", "with the button pressed (keyd's mark is there) the older image is installed", "restarting", "",
        lambda: open(T + "/pressed", "w").close())
check("  the log says why it was accepted", "the button was pressed" in open(T + "/status/log").read())
os.remove(T + "/restarted")
os.remove(T + "/pressed")
open(T + "/boot_a", "wb").write(before[0])
set_slots((14, 0, 1), (15, 0, 1), running="b")
start_otad()
offered(b"bench26x", "the same number is always accepted (bench26x over bench26)", "restarting", "", unpress)
os.remove(T + "/restarted")
open(T + "/boot_a", "wb").write(before[0])
set_slots((14, 0, 1), (15, 0, 1), running="b")
start_otad()
offered(b"bench27", "a newer image is accepted", "restarting", "", unpress)
os.remove(T + "/restarted")
open(T + "/boot_a", "wb").write(before[0])
open(T + "/version", "w").write("benchnew\n")
set_slots((14, 0, 1), (15, 0, 1), running="b")
open(T + "/last", "w").write("name=benchnew\nslot=b\n")
del os.environ["OTAD_PRESSED"]
start_otad()

open(T + "/slot", "w").write("a")
open(T + "/version", "w").write("benchold\n")
start_otad()
check("had the camera gone back to the old image: last_result not-running", status().get("last_result") == "not-running", str(status()))
s, body = call("GET", "/update")
check("GET /update carries that", s == 200 and json.loads(body).get("last_result") == "not-running" and
      json.loads(body).get("last_slot") == "b", body)
os.remove(T + "/last")

# ---------------------------------------------------------------- what must be refused
set_slots((15, 0, 1), (14, 0, 1), "a")
fresh_slots()
start_otad()
good = signed(img)
check("(an update file made here equals one from update_sign.py but for the signature's bytes)", good[80:] == blob[80:])


def flip(data, at):
    d = bytearray(data)
    d[at] ^= 1
    return bytes(d)


refused("not an update file", os.urandom(len(good)), "not an update file")
refused("one bit of the signature changed", flip(good, 20), "signature")
refused("one bit of the manifest changed", flip(good, 90), "signature")
refused("signed with another key", signed(img, T + "/other.pem"), "signature")
refused("one bit of the image changed", flip(good, 336 + 5000), "SHA-512")
refused("last bit of the image changed", flip(good, len(good) - 1), "SHA-512")
refused("image cut short", good[:-512], "as long")
refused("image with bytes added", good + b"\0" * 512, "as long")
refused("manifest claims another size (signed)", signed(img, size=len(img) - 1), "as long")
refused("manifest size with a sign in front (signed)", signed(img, size=f"+{len(img)}"), "as long")
refused("manifest with a wrong SHA-512 (signed)", signed(img, digest="00" * 64), "SHA-512")
refused("manifest that also says the release's number, with a wrong SHA-512: the extra line is no obstacle, it is read as far as the image (signed)",
        signed(img, raw_manifest=f"name=benchnew\nsize={len(img)}\nsha512={'00' * 64}\nversion=1.0\n".encode()), "SHA-512")
refused("manifest without a name (signed)", signed(img, raw_manifest=f"size={len(img)}\nsha512={hashlib.sha512(img).hexdigest()}\n".encode()), "lacks")
refused("manifest with text after a zero byte (signed)", signed(img, raw_manifest=b"name=benchnew\n\0size=1\n"), "not text")
refused("manifest of 256 bytes with no line end (signed)", signed(img, raw_manifest=b"n" * 256), "lacks")
refused("not a boot image (signed)", signed(boot_image(magic=b"NOTABOOT")), "not a boot image")
refused("a boot image under another name (signed)", signed(boot_image(name=b"amazon")), "not one of ours")
refused("manifest name differs from the image's (signed)", signed(img, name="benchother"), "not one of ours")
refused("2 kB pages (signed)", signed(boot_image(page=2048)), "header")
refused("another kernel address (signed)", signed(boot_image(kaddr=0x80008000)), "header")
refused("a second stage (signed)", signed(boot_image(second=4096)), "header")
refused("not as long as its header says (signed)", signed(boot_image(tail=4096)), "header")
refused("a kernel of more than 8 MB (signed)", signed(boot_image(ksize=(8 << 20) + 1, rsize=1 << 20)), "header")
refused("more than 12 MB (signed)", signed(boot_image(ksize=7 << 20, rsize=6 << 20)), "sane size")
refused("less than 1 MB (signed)", signed(boot_image(ksize=300000, rsize=300000)), "sane size")
refused("command line with mtdparts (signed)", signed(boot_image(cmdline=b"console=ttyS1 mtdparts=raspi:192k(u-boot)")), "NOR")
refused("extra command line with pie_nor_spi (signed)", signed(boot_image(extra=b"root=x pie_nor_spi.size=1")), "NOR")
refused("command line with pie-nor-spi, dashes (signed)", signed(boot_image(cmdline=b"pie-nor-spi.size=1")), "NOR")
refused("command line that is not terminated (signed)", signed(boot_image(cmdline=b"x" * 512)), "NOR")
for kw, word, label in ((dict(cmdline=b"mtdparts=x"), "NOR", "whose command line names the NOR partitions"),
                        (dict(cmdline=b"a pie-nor-spi.x=1"), "NOR", "with pie-nor-spi in dashes"),
                        (dict(damage=True), "checksum", "whose kernel does not match the header's checksum"),
                        (dict(page=2048), "header", "with 2 kB pages"),
                        (dict(name=b"amazon"), "not a boot image of ours", "under another name")):
    open(T + "/no.img", "wb").write(boot_image(**kw))
    r = sh(*sign, "sign", T + "/key.pem", T + "/no.img", T + "/no.ccupdate")
    check(f"update_sign.py itself refuses an image {label}",
          r.returncode != 0 and word in r.stderr and not os.path.exists(T + "/no.ccupdate"), r.stdout + r.stderr)
refused("too small to be an update", good[:2000], "sane size")
os.symlink(T + "/new.ccupdate", T + "/update/incoming")
s = settle()
check("a link in place of the file: refused, nothing written, link gone",
      s.get("state") == "refused" and slot_untouched("b") and not os.path.lexists(T + "/update/incoming"), str(s))
open(T + "/update/twin", "wb").write(good)
os.link(T + "/update/twin", T + "/update/incoming")
s = settle()
check("a file with a second name (hard link): refused, nothing written",
      s.get("state") == "refused" and slot_untouched("b") and not os.path.exists(T + "/update/incoming"), str(s))
os.remove(T + "/update/twin")
os.mkfifo(T + "/update/incoming")
s = settle()
check("a pipe in place of the file: refused, gone, the updater not stuck",
      s.get("state") == "refused" and not os.path.lexists(T + "/update/incoming"), str(s))
os.mkdir(T + "/update/incoming")
s = settle()
check("an empty directory in place of the file: taken away", s.get("state") == "refused" and not os.path.lexists(T + "/update/incoming"), str(s))
os.mkdir(T + "/update/incoming")
open(T + "/update/incoming/x", "w").write("x")
time.sleep(3.5)
s = status()
lines = open(T + "/status/log").read().count("blocked")
check("a directory with something in it: failed, says the place is blocked, one line in the log (not one a second)",
      s.get("state") == "failed" and "blocked" in s.get("detail", "") and lines == 1, f"{s} {lines}")
s1, body = call("POST", "/update", good)
check("POST /update meanwhile: an error, not a hang", s1 == 500, f"{s1} {body}")
shutil.rmtree(T + "/update/incoming")
for f in os.listdir(T + "/update"):
    os.remove(T + "/update/" + f)
start_otad(owner=os.getuid() + 1)
refused("a file that does not belong to the control service's user", good, "sane size")
check("still nothing restarted", not os.path.exists(T + "/restarted"))

# a leftover from before a start is not installed
stop("otad")
put(good)
open(T + "/update/incoming.part", "wb").write(b"half")
start_otad()
time.sleep(2.5)
check("an update left over from before a start is deleted, not installed",
      not os.listdir(T + "/update") and slot_untouched("b") and status().get("state") == "idle", f"{os.listdir(T + '/update')} {status()}")

# the slot cannot be written
start_otad(pattern=T + "/nowhere/boot_%c")
put(good)
s = settle()
check("the slot's partition does not open: failed; that slot left marked as holding nothing, the running one as it was",
      s.get("state") == "failed" and slots() == ((15, 0, 1), (1, 0, 0)) and not os.path.exists(T + "/restarted"), f"{s} {slots()}")
set_slots((15, 0, 1), (14, 0, 1), "a")
start_otad(test_files=False)
put(good)
s = settle()
check("without the test switch a plain file is not a partition: failed, nothing written to it",
      s.get("state") == "failed" and "not a partition" in s.get("detail", "") and slot_untouched("b") and
      slots() == ((15, 0, 1), (1, 0, 0)), f"{s} {slots()}")
start_otad()
put(good)
check("and a later update into that set-aside slot goes through", wait_restarted() and
      open(T + "/boot_b", "rb").read()[:len(img)] == img and slots() == ((14, 0, 1), (15, 3, 0)), str(slots()))
os.remove(T + "/restarted")

# the other direction: running b, the update goes to a
set_slots((14, 0, 1), (15, 0, 1), "b")
fresh_slots()
start_otad()
put(good)
check("running slot b: the update is written to slot a, b untouched, a on trial",
      wait_restarted() and open(T + "/boot_a", "rb").read()[:len(img)] == img and slot_untouched("b") and
      slots() == ((15, 3, 0), (14, 0, 1)), str(slots()))
os.remove(T + "/restarted")

# ---------------------------------------------------------------- speakd's side
set_slots((15, 0, 1), (14, 0, 1), "a")
start_otad()
line = raw(b"POST /update HTTP/1.1\r\nHost: x\r\nContent-Length: 13000000\r\n\r\n")
check("POST /update announcing 13 MB: 413 before anything is read", " 413 " in line + " ", line)
line = raw(b"GET /update HTTP/1.1\r\nHost: x\r\nContent-Length: 9000000\r\n\r\n")
check("the larger limit is for POST /update only: GET /update announcing 9 MB is 413", " 413 " in line + " ", line)
line = raw(b"POST /play HTTP/1.1\r\nHost: x\r\nContent-Length: 9000000\r\n\r\n")
check("POST /play still stops at 8 MB", " 413 " in line + " ", line)
line = raw(b"POST /update HTTP/1.1\r\nHost: x\r\n" + digest("POST", "/update") + b"Content-Length: 2000000\r\n\r\n", good[:50000], close_early=True)
check("POST /update whose body stops half way: 400, nothing put down, nothing left beside",
      " 400 " in line + " " and not os.listdir(T + "/update"), f"{line} {os.listdir(T + '/update')}")
line = raw(b"GET /update HTTP/1.1\r\nHost: x\r\n" + digest("GET", "/update") + b"\r\n")
check("(a login made by hand works)", " 200 " in line + " ", line)
line = raw(b"GET /update HTTP/1.1\r\nHost: x\r\n" + digest("GET", "/update", uri="/status") + b"\r\n")
check("a login made for another address is not accepted here: 401", " 401 " in line + " ", line)
line = raw(b"GET /status HTTP/1.1\r\nHost: x\r\n" + digest("GET", "/status", uri=f"http://127.0.0.1:{PORT}/status") + b"\r\n")
check("a login whose address is written out in full is accepted", " 200 " in line + " ", line)
t0 = time.time()
line = raw(b"POST /update HTTP/1.1\r\nHost: x\r\nExpect: 100-continue\r\nContent-Length: 3000000\r\n\r\n")
check("a client that waits for our word before sending gets its 401 at once", " 401 " in line + " " and time.time() - t0 < 1.5, f"{line} {time.time() - t0:.1f}")
t0 = time.time()
line = raw(b"POST /update HTTP/1.1\r\nHost: x\r\nContent-Length: 3000000\r\n\r\n")
check("a body announced and never sent, without login, costs three seconds, not ten", " 401 " in line + " " and 2 < time.time() - t0 < 5, f"{line} {time.time() - t0:.1f}")
t0 = time.time()
slow = socket.create_connection(("127.0.0.1", PORT), timeout=30)
closed = False
try:
    for ch in b"GET /status HTTP/1.1\r\nHost: slow-and-slower-and-slower\r\n":
        slow.sendall(bytes([ch]))
        time.sleep(2)
        slow.settimeout(0.05)
        try:
            if slow.recv(100) == b"":
                closed = True
                break
        except socket.timeout:
            pass
        except OSError:
            closed = True
            break
        if time.time() - t0 > 20:
            break
except OSError:
    closed = True
slow.close()
check("headers sent a byte every two seconds: the connection is closed after about ten seconds", closed and time.time() - t0 < 16, f"{closed} {time.time() - t0:.1f}")
s, body = call("GET", "/status")
check("and the service answers the next client", s == 200, f"{s} {body}")
s, body = call("POST", "/update", b"tiny")
check("POST /update with a few bytes: 400", s == 400 and not os.listdir(T + "/update"), f"{s} {body}")
stop("otad")
open(T + "/status/status", "w").write("state=writing\ndetail=x\nname=benchnew\nseq=1\nlast_name=\nlast_slot=\nlast_result=\n")
s, body = call("POST", "/update", good)
check("POST /update while the updater says writing: 409, nothing put down", s == 409 and not os.listdir(T + "/update"), f"{s} {body}")
open(T + "/status/status", "w").write('state=idle\ndetail=a "quoted" \\ thing\nname=\x01x\nseq=abc\nlast_name=\nlast_slot=\nlast_result=\n')
s, body = call("GET", "/update")
try:
    j = json.loads(body)
except ValueError:
    j = None
check("GET /update stays valid JSON whatever the status file holds", s == 200 and j is not None and j["state"] == "idle", body)
os.remove(T + "/status/status")
s, body = call("POST", "/update", good)
check("POST /update with no updater running: 503", s == 503 and not os.listdir(T + "/update"), f"{s} {body}")
check("GET /update with no updater running: 503", call("GET", "/update")[0] == 503)
start_speakd(with_update=False)
check("speakd started without the update arguments: POST 503, GET 503",
      call("POST", "/update", good)[0] == 503 and call("GET", "/update")[0] == 503)
s, body = call("GET", "/status")
check("the other requests still work", s == 200 and "speaker_volume" in body, body)

stop("speakd")
stop("otad")
log = open(T + "/speakd.log").read() + open(T + "/status/log").read()
check("no checker complaint in the logs", "runtime error" not in log and "stack smashing" not in log and "overflow" not in log, log[-400:])
print(f"\n{fails} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
