"""Tests of the set-up page and its server (native/setupd.c,
native/setup-page/index.html) on the Pi.

The server is the checked host build (/tmp/setupd-host). The page's own
script is run by node (Docker image node:22-alpine) with stand-ins for the
page's elements and real requests to the server (setup_page_test.js), so
what is checked is what a phone would send: the WPA2 key worked out in the
page and the sealed request, opened by the server and written for wifid.
This program plays wifid (it answers a request by changing the status file).
"""
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = os.path.expanduser("~/cloud-cam/native")
PORT = 18080
D = "/tmp/setup-test"
ok_count = 0


def check(what, good, detail=""):
    global ok_count
    if good:
        ok_count += 1
        print("ok   ", what)
    else:
        print("FAIL ", what, detail)


def row(channel, ssid, security, signal):
    return "%-4d%-33s%-20s%-23s%-9d%-7s%-7s%-3s%-4s%-5s\n" % (channel, ssid, "02:00:00:00:00:01   ", security, signal, "11b/g/n", "NONE", "In", "  NO", " ")


def write(path, text):
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.rename(path + ".tmp", path)


def status(seq, result="nothing yet", count=0):
    write(D + "/status", "seq=%d\nresult=%s\ncount=%d\ncountry=\nstate=off\naddress=\n" % (seq, result, count))


def get(path, host="127.0.0.1", method="GET", body=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    c.request(method, path, body=body, headers={"Host": host})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, dict(r.getheaders()), data


def person(how, name, password, answer="stored", new_count=1):
    """Runs the page with a person who picks or types a network. Returns what
    the page showed and the line the server wrote for wifid (or None)."""
    try:
        os.unlink(D + "/request")
    except FileNotFoundError:
        pass
    line = [None]
    stop = [False]

    def wifid():
        while not stop[0]:
            if os.path.exists(D + "/request"):
                line[0] = open(D + "/request").read()
                os.unlink(D + "/request")
                time.sleep(0.3)
                seq = int(open(D + "/status").read().split("seq=")[1].split("\n")[0])
                status(seq + 1, answer, new_count)
                return
            time.sleep(0.05)

    t = threading.Thread(target=wifid)
    t.start()
    r = subprocess.run(["docker", "run", "--rm", "--network", "host", "-v", D + "/js:/t:ro", "node:22-alpine", "node",
                        "/t/setup_page_test.js", "/t/index.html", "/t/nacl.js", "127.0.0.1", str(PORT), how, name, password],
                       capture_output=True, text=True, timeout=120)
    stop[0] = True
    t.join()
    try:
        shown = json.loads(r.stdout.strip().split("\n")[-1])
    except Exception:
        shown = {"error": "no answer from the page", "stdout": r.stdout[-300:], "stderr": r.stderr[-600:]}
    return shown, line[0]


def wpa_key(password, ssid):
    return hashlib.pbkdf2_hmac("sha1", password.encode(), ssid, 4096, 32).hex()


shutil.rmtree(D, ignore_errors=True)
os.makedirs(D + "/js")
os.makedirs(D + "/page")
shutil.copy(NATIVE + "/setup-page/index.html", D + "/page/index.html")
shutil.copy(NATIVE + "/third-party/tweetnacl-js/nacl.min.js", D + "/page/nacl.js")
shutil.copy(NATIVE + "/setup-page/index.html", D + "/js/index.html")
shutil.copy(NATIVE + "/third-party/tweetnacl-js/nacl.min.js", D + "/js/nacl.js")
shutil.copy(HERE + "/setup_page_test.js", D + "/js/setup_page_test.js")
write(D + "/survey", "\n" + "%-4s%-33s%-20s%-23s%-9s%-7s%-7s%-3s%-4s%-5s\n" % ("Ch", "SSID", "BSSID", "Security", "Siganl(%)", "W-Mode", " ExtCH", " NT", " WPS", " DPID")
      + row(1, "Weak One", "WPA2PSK/AES", 20)
      + row(6, "Home Net", "WPA2PSK/AES", 55)
      + row(11, "Home Net", "WPA1PSKWPA2PSK/TKIPAES", 86)
      + row(3, "Coffee Shop", "NONE", 70)
      + row(3, "Office", "WPA2/AES", 99)
      + row(9, "0xE4BDA0E5A5BD", "WPA2PSK/AES", 60)
      + row(9, "", "WPA2PSK/AES", 90)
      + row(13, "a" * 32, "WPA2PSK/AES", 5))
write(D + "/reason", "none\n")
status(7)
server = subprocess.Popen(["/tmp/setupd-host", str(PORT), "0", D + "/page", "cloudcam-abc123", D + "/request", D + "/status", D + "/survey", D + "/reason"],
                          stderr=open(D + "/server.log", "w"))
time.sleep(0.5)
try:
    # ---- plain requests
    s, h, body = get("/")
    check("the page is served", s == 200 and b"Camera set-up" in body and h.get("Content-Type", "").startswith("text/html"))
    s, h, body = get("/nacl.js")
    check("the sealing library is served", s == 200 and len(body) == os.path.getsize(D + "/page/nacl.js"))
    for path, host in (("/generate_204", "connectivitycheck.gstatic.com"), ("/hotspot-detect.html", "captive.apple.com"),
                       ("/", "example.com"), ("/anything", "127.0.0.1"), ("/connecttest.txt", "www.msftconnecttest.com")):
        s, h, body = get(path, host)
        check("a request for %s%s is sent to the page" % (host, path), s == 302 and h.get("Location") == "http://127.0.0.1/", (s, h))
    s, h, body = get("/state")
    j = json.loads(body)
    names = [bytes.fromhex(n["ssid"]).decode() for n in j["networks"]]
    check("state: name, sequence number, key", j["name"] == "cloudcam-abc123" and j["seq"] == 7 and len(j["key"]) == 64 and j["max"] == 4 and j["stored"] == 0, j)
    check("state: networks strongest first, each name once, unprintable and empty names left out",
          names == ["Office", "Home Net", "Coffee Shop", "Weak One", "a" * 32], names)
    by = {bytes.fromhex(n["ssid"]).decode(): n for n in j["networks"]}
    check("state: the stronger of two with one name counts", by["Home Net"]["signal"] == 86)
    check("state: open and enterprise networks are marked as not usable",
          by["Home Net"]["usable"] and not by["Coffee Shop"]["usable"] and not by["Office"]["usable"])
    check("state: no reason by default", j["reason"] == "none")
    write(D + "/reason", "failed\n")
    check("state: the reason is passed on", json.loads(get("/state")[2])["reason"] == "failed")
    write(D + "/reason", "<script>\n")
    check("state: an unknown reason is 'none'", json.loads(get("/state")[2])["reason"] == "none")
    write(D + "/reason", "none\n")
    status(7, 'bad "quote" \\ here')
    check("state: nothing from the status file can break the answer", json.loads(get("/state")[2])["result"].startswith("bad"))
    status(7)
    s, h, body = get("/wifi", method="POST", body="zz\nzz\nzz")
    check("a request that is not three lines of hexadecimal is refused", s == 400 and not os.path.exists(D + "/request"), (s, body))
    s, h, body = get("/wifi", method="POST", body="%s\n%s\n%s" % ("11" * 32, "22" * 24, "33" * 60))
    check("a request that is not sealed to our key is refused", s == 400 and not os.path.exists(D + "/request"), (s, body))
    try:
        get("/wifi", method="POST", body="x" * 5000)
    except Exception:
        pass
    check("an oversized request gets no answer and writes nothing", not os.path.exists(D + "/request"))
    check("the server is still there", get("/state")[0] == 200)

    # ---- the page, as a person uses it
    shown, line = person("pick", "Home Net", "correct horse")
    want = "add %s %s\n" % (b"Home Net".hex(), wpa_key("correct horse", b"Home Net"))
    check("picked from the list: the page lists what the server gave", [n["name"] for n in shown.get("listed", [])] == names, shown)
    check("picked from the list: unusable networks cannot be picked",
          [n["disabled"] for n in shown.get("listed", [])] == [True, False, True, False, False], shown)
    check("picked from the list: wifid gets the name and the WPA2 key of that password", line == want, (line, want, shown))
    check("picked from the list: the page says saved, with the name", shown.get("done") and shown.get("doneName") == "Home Net", shown)
    shown, line = person("type", "IEEE", "password")
    check("typed: the published test vector of WPA2's key comes out",
          line == "add %s %s\n" % (b"IEEE".hex(), "f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e"), (line, shown))
    name = "Café 你好"
    shown, line = person("type", name, "p" * 63)
    check("typed: a name outside ASCII and the longest password", line == "add %s %s\n" % (name.encode().hex(), wpa_key("p" * 63, name.encode())), (line, shown))
    shown, line = person("type", "n", "12345678")
    check("typed: the shortest name and password", line == "add %s %s\n" % (b"n".hex(), wpa_key("12345678", b"n")), (line, shown))
    shown, line = person("type", "Raw Key", "AB" * 32)
    check("typed: 64 hexadecimal digits are taken as the key itself", line == "add %s %s\n" % (b"Raw Key".hex(), "ab" * 32), (line, shown))
    shown, line = person("type", "Home Net", "short")
    check("a password under eight characters cannot be sent", shown.get("couldJoin") is False and line is None and "eight" in shown.get("hint", ""), shown)
    shown, line = person("type", "x" * 33, "long enough")
    check("a name over 32 bytes cannot be sent", shown.get("couldJoin") is False and line is None, shown)
    shown, line = person("type", "Home Net", "correct horse", answer="refused: four networks are stored already", new_count=0)
    check("wifid's refusal is shown, not 'saved'", line is not None and not shown.get("done") and "four networks" in shown.get("msg", ""), shown)
    seq = int(open(D + "/status").read().split("seq=")[1].split("\n")[0])
    status(seq, "stored", 4)
    shown, line = person("type", "Home Net", "correct horse")
    check("a full list: said so, and nothing can be sent", shown.get("fullShown") and shown.get("couldJoin") is False and line is None, shown)
    status(seq, "stored", 1)
    write(D + "/reason", "failed\n")
    shown, line = person("type", "Home Net", "correct horse")
    check("after a failed join a new try goes through", shown.get("done") and line is not None, shown)
    write(D + "/reason", "none\n")
    log = open(D + "/server.log").read()
    check("the server's log holds no name and no key", b"Home Net".hex() not in log and "correct" not in log and wpa_key("correct horse", b"Home Net") not in log, log[-300:])
finally:
    server.terminate()
print("%d checks passed" % ok_count)
