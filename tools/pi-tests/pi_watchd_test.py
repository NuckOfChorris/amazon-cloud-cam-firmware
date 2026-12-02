#!/usr/bin/env python3
"""Test of native/watchd.c on the Pi: a checked host build, with every time
divided by 60, a file standing in for "the camera has a network address", a
small server standing in for the control service, and commands that only
write down that they were run.

    pi_watchd_test.py <path to watchd-host>

Takes about five minutes. With the divisor: Wi-Fi is started again after 5 s
without an address, the camera restarted after 15 s (then 30, 60 ...); the
control service is asked every second, started again after 10 s, the camera
restarted after 20 s; no picture for 15 s restarts the camera; 10 s in which
nothing is wrong bring the patience back; logs are looked at every second.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

fails = 0


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""))
    if not ok:
        fails += 1


binary = sys.argv[1] if len(sys.argv) > 1 else "/tmp/watchd-host"
T = tempfile.mkdtemp()
for d in ("logs", "settings", "state", "wifi"):
    os.makedirs(os.path.join(T, d))
OWN, LOGS, SETTINGS = (os.path.join(T, d) for d in ("own", "logs", "settings"))
WIFI_LIST, WIFI_WAIT, STATE = os.path.join(T, "wifi", "wpa.conf"), os.path.join(T, "wifi", "wait"), os.path.join(T, "state", "stream")
COUNT, NET, ACTIONS = os.path.join(T, "count"), os.path.join(T, "net-up"), os.path.join(T, "actions")

# ---- the stand-in for the control service: answers anything with a 401, while "answering" is set
answering = threading.Event()
answering.set()
listener = socket.socket()
listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
listener.bind(("127.0.0.1", 0))
listener.listen(8)
PORT = listener.getsockname()[1]
asked = []


def serve():
    while True:
        try:
            c, _ = listener.accept()
        except OSError:
            return
        try:
            if answering.is_set():
                c.settimeout(2)
                asked.append(c.recv(200))
                c.sendall(b"HTTP/1.0 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")
            # not answering: the connection is taken and dropped without a word
        except OSError:
            pass
        finally:
            c.close()


threading.Thread(target=serve, daemon=True).start()

# ---- the stand-in for rtspserve: keeps the stream's state file fresh
video = {"text": "clients=0\nvideo=1\n"}


def writer():
    while video["text"] != "stop":
        if video["text"]:
            open(STATE + ".new", "w").write(video["text"])
            os.replace(STATE + ".new", STATE)
        time.sleep(1)


threading.Thread(target=writer, daemon=True).start()
time.sleep(1.2)


def actions():
    try:
        return open(ACTIONS).read().split()
    except OSError:
        return []


def status():
    try:
        return dict(line.split("=", 1) for line in open(os.path.join(OWN, "status")).read().splitlines() if "=" in line)
    except OSError:
        return {}


def wait(cond, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.2)
    return False


def count():
    try:
        return open(COUNT).read().strip()
    except OSError:
        return None


def calm():
    """Everything in order, the patience back to normal, no actions noted."""
    answering.set()
    video["text"] = "clients=0\nvideo=1\n"
    open(NET, "w").close()
    for name in ("privacy", "watchdog"):
        if os.path.exists(os.path.join(SETTINGS, name)):
            os.remove(os.path.join(SETTINGS, name))
    if os.path.exists(WIFI_WAIT):
        os.remove(WIFI_WAIT)
    time.sleep(2.5)
    open(COUNT, "w").write("0\n")
    if os.path.exists(ACTIONS):
        os.remove(ACTIONS)
    time.sleep(1.5)


STORAGE = os.path.join(os.path.dirname(OWN), "storage-stand-in")


def storage(there):
    if there:
        with open(STORAGE + ".making", "wb") as f:
            f.write(b"\x5a" * (1 << 20))
        os.rename(STORAGE + ".making", STORAGE)
    elif os.path.exists(STORAGE):
        os.remove(STORAGE)


storage(True)
proc = subprocess.Popen([binary, OWN, LOGS, SETTINGS, WIFI_LIST, WIFI_WAIT, STATE, str(PORT), COUNT,
                         f"echo wifi >> {ACTIONS}", f"echo service >> {ACTIONS}", f"echo restart >> {ACTIONS}",
                         "test", "60", NET], env=dict(os.environ, WATCHD_STORAGE=STORAGE))
try:
    # ---- nothing wrong, no Wi-Fi network stored
    time.sleep(0.7)
    first_asked = list(asked)
    time.sleep(11.3)
    s = status()
    check("no Wi-Fi network stored, everything in order: nothing is done for 12 s", actions() == [], str(actions()))
    check("  the status says so", (s.get("watchdog"), s.get("network"), s.get("service"), s.get("picture")) ==
          ("on", "unused", "up", "up") and s.get("restarts_in_a_row") == "0" and s.get("last") == "nothing" and
          s.get("slot") in ("a", "b", "?"), str(s))
    check("  the control service was asked GET /info", any(a.startswith(b"GET /info HTTP/1.0\r\n") for a in asked), str(asked[:2]))
    check("  but not in its first moment (the service starts when watchd does)", not first_asked, str(first_asked))
    check("  the status file is others' to read, the directory not theirs to write",
          os.stat(os.path.join(OWN, "status")).st_mode & 0o777 == 0o644 and os.stat(OWN).st_mode & 0o777 == 0o755)
    check("no address and no Wi-Fi network stored: left alone (20 s)", not wait(lambda: actions() != [], 20), str(actions()))

    # ---- the logs
    line = b"a line of a log that is not short, so that there are many of them in a file\n"
    big = os.path.join(LOGS, "big.log")
    # (made beside the directory and moved in: watchd looks every second, and would cut a file that is still being made)
    with open(big + ".making", "wb") as f:
        for i in range(6000):
            f.write(b"%06d " % i + line)
    size_before = os.path.getsize(big + ".making")
    small = os.path.join(LOGS, "small.log")
    open(small, "wb").write(line * 100)
    other = os.path.join(LOGS, "big.txt")
    shutil.copy(big + ".making", other)
    outside = os.path.join(T, "outside-file")
    shutil.copy(big + ".making", outside)
    os.symlink(outside, os.path.join(LOGS, "link.log"))
    os.makedirs(os.path.join(LOGS, "dir.log"))
    appender = open(big + ".making", "ab", buffering=0)        # a writer that has the file open, as our programs do
    os.rename(big + ".making", big)
    check("a log of %d kB is cut back within a few seconds" % (size_before // 1024),
          wait(lambda: os.path.getsize(big) <= 128 * 1024, 5), str(os.path.getsize(big)))
    data = open(big, "rb").read()
    check("  what is left is its newest part, from a line's start: %d kB, first line %s" % (len(data) // 1024, data[:6]),
          100 * 1024 < len(data) <= 128 * 1024 and data.endswith(b"005999 " + line) and data[6:7] == b" " and
          data[:6].isdigit() and data.count(b"\0") == 0, repr(data[:40]))
    appender.write(b"written after the cut\n")
    data = open(big, "rb").read()
    check("  the writer goes on at the new end (no hole in the file)",
          data.endswith(b"005999 " + line + b"written after the cut\n") and data.count(b"\0") == 0 and
          os.path.getsize(big) < 130 * 1024, str(os.path.getsize(big)))
    appender.close()
    time.sleep(2.5)
    check("  a small log, a file that is not *.log, and a file behind a link named *.log are not touched",
          os.path.getsize(small) == len(line) * 100 and os.path.getsize(other) == size_before and
          os.path.getsize(outside) == size_before)
    check("  the status counts one cut", status().get("logs_trimmed") == "1", str(status()))
    with open(os.path.join(OWN, "log"), "ab") as f:
        f.write(b"x" * 99 + b"\n" * 1 + (b"y" * 99 + b"\n") * 3000)
    check("  its own log is cut back too", wait(lambda: os.path.getsize(os.path.join(OWN, "log")) <= 130 * 1024, 5))
    os.remove(other)
    os.remove(big)

    # ---- the network
    calm()
    open(WIFI_LIST, "w").write("network={\n}\n")
    check("a Wi-Fi network is stored and there is an address: network up",
          wait(lambda: status().get("network") == "up", 3), str(status()))
    os.remove(NET)
    t0 = time.time()
    check("no address: nothing for the first seconds", not wait(lambda: actions() != [], 3.5), str(actions()))
    check("  after about 5 s Wi-Fi is started again", wait(lambda: actions() == ["wifi"], 4), f"{actions()} {time.time() - t0:.1f}")
    check("  not twice", not wait(lambda: actions() != ["wifi"], 5), str(actions()))
    check("  after about 15 s the camera is restarted", wait(lambda: actions() == ["wifi", "restart"], 7),
          f"{actions()} {time.time() - t0:.1f}")
    t1 = time.time()
    check("  the count went to 1 before the restart", count() == "1", str(count()))
    check("  the status names the reason", "RESTARTING THE CAMERA: no network address" in status().get("last", ""), str(status()))
    check("  the next restart takes twice as long: none in the following 24 s",
          not wait(lambda: actions().count("restart") > 1, 24), f"{actions()} {time.time() - t1:.1f}")
    check("  and comes after about 30 s, count 2", wait(lambda: actions().count("restart") == 2, 12) and count() == "2",
          f"{actions()} {time.time() - t1:.1f} {count()}")
    check("  Wi-Fi was started again once per outage", actions().count("wifi") == 2, str(actions()))
    open(NET, "w").close()
    n = len(actions())
    check("the address is back: nothing more is done", not wait(lambda: len(actions()) != n, 8), str(actions()))
    check("  ten quiet seconds bring the patience back: count 0", wait(lambda: count() == "0", 8), str(count()))
    check("  the status says so", status().get("restarts_in_a_row") == "0" and "patience" in status().get("last", ""), str(status()))

    # ---- the Wi-Fi script's pause
    calm()
    open(WIFI_WAIT, "w").close()
    os.remove(NET)
    check("no address while the Wi-Fi script pauses on purpose: nothing for 12 s", not wait(lambda: actions() != [], 12), str(actions()))
    os.remove(WIFI_WAIT)
    check("  the pause over: the 5 s count from then", not wait(lambda: actions() != [], 3.5) and wait(lambda: actions() == ["wifi"], 4),
          str(actions()))

    # ---- patience at its longest
    calm()
    open(COUNT, "w").write("4\n")
    os.remove(NET)
    check("with four restarts in a row behind it: Wi-Fi again after 5 s, but no restart for 45 s",
          wait(lambda: actions() == ["wifi"], 8) and not wait(lambda: "restart" in actions(), 45), str(actions()))
    check("  the count stays 4", count() == "4", str(count()))
    open(COUNT, "w").write("rubbish\n")
    check("a count file that is not a number counts as 0: restarted soon", wait(lambda: "restart" in actions(), 6) and count() == "1",
          f"{actions()} {count()}")

    # ---- the control service
    calm()
    answering.clear()
    t0 = time.time()
    check("the control service does not answer: status says down", wait(lambda: status().get("service") == "down", 4), str(status()))
    check("  nothing for the first seconds", not wait(lambda: actions() != [], 6), str(actions()))
    check("  after about 10 s it is started again", wait(lambda: actions() == ["service"], 6), f"{actions()} {time.time() - t0:.1f}")
    check("  after about 20 s the camera is restarted", wait(lambda: actions() == ["service", "restart"], 13),
          f"{actions()} {time.time() - t0:.1f}")
    check("  reason and count", "control service" in status().get("last", "") and count() == "1", f"{status()} {count()}")
    answering.set()
    check("it answers again: up", wait(lambda: status().get("service") == "up", 4), str(status()))

    # ---- the picture
    calm()
    video["text"] = "clients=1\nvideo=0\n"
    t0 = time.time()
    check("no picture: status says down", wait(lambda: status().get("picture") == "down", 4), str(status()))
    check("  nothing for 11 s", not wait(lambda: actions() != [], 11), str(actions()))
    check("  after about 15 s the camera is restarted", wait(lambda: actions() == ["restart"], 7), f"{actions()} {time.time() - t0:.1f}")
    calm()
    video["text"] = ""
    check("the stream program stops writing its state: down after a few seconds", wait(lambda: status().get("picture") == "down", 12),
          str(status()))
    open(os.path.join(SETTINGS, "privacy"), "w").write("1\n")
    check("  with privacy on that is as it should be: 'private', and no restart for 22 s",
          wait(lambda: status().get("picture") == "private", 3) and not wait(lambda: actions() != [], 22), f"{status()} {actions()}")

    # ---- the storage (a file stands in for the eMMC; times are a sixtieth)
    calm()
    check("the storage answers: 'up' in the status", status().get("storage") == "up", str(status()))
    t0 = time.time()
    storage(False)
    check("the storage gone: 'down' within a few seconds, nothing done yet",
          wait(lambda: status().get("storage") == "down", 4) and actions() == [], f"{status()} {actions()}")
    check("  after about 5 s (five minutes) the camera is restarted, and nothing else is tried",
          wait(lambda: actions() == ["restart"], 8) and time.time() - t0 >= 4, f"{actions()} {time.time() - t0:.1f}")
    check("  the patience count is not touched (it could not be written)", count() == "0", str(count()))
    storage(True)
    check("the storage back: 'up' again", wait(lambda: status().get("storage") == "up", 10), str(status()))
    calm()
    open(os.path.join(SETTINGS, "watchdog"), "w").write("0\n")
    storage(False)
    check("the setting 'watchdog' at 0: storage gone for 12 s and no restart", not wait(lambda: actions() != [], 12), str(actions()))
    check("  the status says 'down' all the same", status().get("storage") == "down", str(status()))
    storage(True)
    wait(lambda: status().get("storage") == "up", 10)

    # ---- switched off
    calm()
    open(os.path.join(SETTINGS, "watchdog"), "w").write("0\n")
    os.remove(NET)
    answering.clear()
    video["text"] = "clients=0\nvideo=0\n"
    check("the setting 'watchdog' at 0: nothing is started again or restarted for 30 s, whatever is wrong",
          not wait(lambda: actions() != [], 30), str(actions()))
    s = status()
    check("  the status still tells what it sees", (s.get("watchdog"), s.get("network"), s.get("service"), s.get("picture")) ==
          ("off", "down", "down", "down"), str(s))
    with open(big + ".making", "wb") as f:
        f.write(line * 6000)
    os.rename(big + ".making", big)
    check("  logs are cut back all the same", wait(lambda: os.path.getsize(big) <= 128 * 1024, 5))
    check("still running", proc.poll() is None)
finally:
    video["text"] = "stop"
    proc.kill()
    proc.wait()
    listener.close()
text = open(os.path.join(OWN, "log")).read()
check("no report from the checker", "runtime error" not in text, text[-300:])
print("--- the end of its messages:")
print(text.strip()[-1500:])
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
