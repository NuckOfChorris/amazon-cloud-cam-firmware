"""Open the zones page of the TEST Home Assistant in headless Chrome and draw on it.

    python -I -X utf8 tools/ha_zones_browser_test.py <ha-cloud-cam dir> <entry id> <out prefix> [--phone]

Logs the browser in with the test instance's own stored login (never printed),
opens /cloud-cam-zones/<entry id>, and works the page with real mouse (or
touch) input through Chrome's debugging interface. Prints what it finds;
saves screenshots as <out prefix>-N.png.
"""
import base64
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

# websocket-client, kept outside git: python -m pip install --target dumps/pylib websocket-client
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dumps")
sys.path.insert(0, os.path.join(HERE, "pylib"))
import websocket  # noqa: E402

project, entry, out = sys.argv[1], sys.argv[2], sys.argv[3]
PHONE = "--phone" in sys.argv
STORE = os.path.join(project, "dumps", "ha-test")
BASE = open(os.path.join(STORE, "base.txt")).read().strip()
CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe"
PORT = 9333


def access_token():
    saved = json.load(open(os.path.join(STORE, "token.json")))
    body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": saved["refresh_token"],
                                   "client_id": BASE + "/"}).encode()
    with urllib.request.urlopen(urllib.request.Request(BASE + "/auth/token", body), timeout=20) as r:
        return json.load(r)["access_token"], saved["refresh_token"]


size = "430,900" if PHONE else "1300,1250"
chrome = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
                           f"--user-data-dir={os.path.join(HERE, 'chrome-prof-phone' if PHONE else 'chrome-prof')}",
                           f"--window-size={size}", "--no-first-run", "--disable-gpu", "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(40):
        try:
            pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=2))
            page = next(p for p in pages if p["type"] == "page")
            break
        except Exception:
            time.sleep(0.5)
    else:
        sys.exit("STOP: Chrome did not come up")
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=30)
    counter = [0]
    console = []

    def cdp(method, **params):
        counter[0] += 1
        ws.send(json.dumps({"id": counter[0], "method": method, "params": params}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == counter[0]:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg["result"]
            if msg.get("method") == "Runtime.exceptionThrown":
                d = msg["params"]["exceptionDetails"]
                console.append("EXCEPTION " + (d.get("exception", {}).get("description") or d.get("text", ""))[:300])
            elif msg.get("method") == "Runtime.consoleAPICalled" and msg["params"]["type"] in ("error", "warning"):
                console.append(msg["params"]["type"] + " " + " ".join(
                    str(a.get("value", a.get("description", "")))[:200] for a in msg["params"]["args"]))

    def js(expression, wait=False):
        r = cdp("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=wait)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "js failed"))
        return r["result"].get("value")

    shots = [0]

    def shot(label):
        shots[0] += 1
        data = cdp("Page.captureScreenshot", format="png")["data"]
        name = f"{out}-{shots[0]}.png"
        open(name, "wb").write(base64.b64decode(data))
        print(f"  screenshot {shots[0]} ({label}): {name}")

    cdp("Page.enable")
    cdp("Runtime.enable")
    if PHONE:
        cdp("Emulation.setDeviceMetricsOverride", width=390, height=800, deviceScaleFactor=2, mobile=True)
        cdp("Emulation.setTouchEmulationEnabled", enabled=True)
    cdp("Page.navigate", url=BASE + "/manifest.json")
    time.sleep(2)
    access, refresh = access_token()
    tokens = {"access_token": access, "token_type": "Bearer", "expires_in": 1800, "refresh_token": refresh,
              "hassUrl": BASE, "clientId": BASE + "/", "expires": int(time.time() * 1000) + 1700 * 1000}
    js(f"localStorage.setItem('hassTokens', JSON.stringify({json.dumps(tokens)})); 1")
    cdp("Page.navigate", url=f"{BASE}/cloud-cam-zones/{entry}")

    DEEP = """
    (function(){
      function deep(sel, root){ const el = root.querySelector(sel); if (el) return el;
        for (const n of root.querySelectorAll('*')) if (n.shadowRoot) { const r = deep(sel, n.shadowRoot); if (r) return r; }
        return null; }
      window.__panel = () => deep('cloud-cam-zones-panel', document);
      window.__q = (id) => { const p = window.__panel(); return p ? p.shadowRoot.getElementById(id) : null; };
    })(); 1"""

    def state():
        return js("""(function(){ const p = window.__panel && window.__panel(); if (!p) return null;
          const q = window.__q; const r = q('layer').getBoundingClientRect(); const pic = q('picture');
          return {title: q('title').textContent, editorHidden: q('editor').hidden, chooser: q('chooser').hidden ? '' : q('chooser').textContent,
            layer: [r.left, r.top, r.width, r.height], picture: pic.hidden ? null : [pic.naturalWidth, pic.naturalHeight],
            nopicture: q('nopicture').hidden ? '' : q('nopicture').textContent,
            zones: p._zones, stored: p._stored, selected: p._selected, message: q('message').textContent,
            save: !q('save').disabled, undo: !q('undo').disabled, most: q('most').textContent,
            motion: q('motioncard').hidden ? null : q('motion').textContent,
            list: [...q('list').children].map(li => li.textContent.replace(/\\s+/g, ' ')),
            scroll: [document.documentElement.scrollWidth, window.innerWidth]}; })()""")

    for _ in range(60):
        time.sleep(1)
        try:
            js(DEEP)
            s = state()
        except RuntimeError:
            s = None
        if s and (s["picture"] or s["nopicture"] or s["chooser"]):
            break
    print("opened:", json.dumps({k: s[k] for k in ("title", "picture", "nopicture", "chooser", "zones", "most", "motion",
                                                    "scroll")} if s else None))
    if not s or s["editorHidden"]:
        shot("not opened")
        sys.exit("STOP: the editor did not open")
    time.sleep(1)
    s = state()
    shot("as opened")
    L = s["layer"]

    def at(px, py):
        return L[0] + L[2] * px / 100, L[1] + L[3] * py / 100

    def drag(a, b, steps=8):
        (x0, y0), (x1, y1) = at(*a), at(*b)
        if PHONE:
            cdp("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x0, "y": y0}])
            for i in range(1, steps + 1):
                cdp("Input.dispatchTouchEvent", type="touchMove",
                    touchPoints=[{"x": x0 + (x1 - x0) * i / steps, "y": y0 + (y1 - y0) * i / steps}])
            cdp("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        else:
            cdp("Input.dispatchMouseEvent", type="mouseMoved", x=x0, y=y0)
            cdp("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button="left", clickCount=1)
            for i in range(1, steps + 1):
                cdp("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * i / steps,
                    y=y0 + (y1 - y0) * i / steps, button="left", buttons=1)
            cdp("Input.dispatchMouseEvent", type="mouseReleased", x=x1, y=y1, button="left", clickCount=1)
        time.sleep(0.3)

    def click(id_):
        js(f"window.__q('{id_}').click(); 1")
        time.sleep(0.3)

    def check(label, got, want):
        ok = got == want
        print(("  ok   " if ok else "  FAIL ") + label + ("" if ok else f": got {got}, wanted {want}"))
        return ok

    good = True
    good &= check("starts with the camera's zones, nothing to save", (s["zones"] == s["stored"], s["save"]), (True, False))
    before = s["stored"]
    # work on an empty picture
    if s["zones"]:
        click("clear")
    # 1. draw the top quarter, a little short of the edges
    drag((0.4, 0.4), (99.9, 25.2))
    print("  after the first drag: at", js("location.pathname"), "panel", js("typeof window.__panel"))
    js(DEEP)
    shot("after the first drag")
    s = state()
    good &= check("a zone drawn from corner to corner", s["zones"], [[0, 0, 100, 25]])
    good &= check("it is selected and Save is offered", (s["selected"], s["save"], s["undo"]), (0, True, True))
    # 2. draw a second one bottom right, dragging up and to the left
    drag((99.6, 99.6), (60, 50))
    s = state()
    good &= check("a second, drawn backwards", s["zones"], [[0, 0, 100, 25], [60, 50, 40, 50]])
    # 3. move the second by dragging its middle 20 left and 10 up
    drag((80, 75), (60, 65))
    s = state()
    good &= check("moved", s["zones"][1], [40, 40, 40, 50])
    # 4. it does not leave the picture
    drag((60, 65), (140, 140))
    s = state()
    good &= check("stops at the picture's edge", s["zones"][1], [60, 50, 40, 50])
    # 5. change its size by the top left corner
    drag((60, 50), (70, 60))
    s = state()
    good &= check("made smaller by its corner", s["zones"][1], [70, 60, 30, 40])
    # 6. and by the left edge only
    drag((70, 80), (50, 95))
    s = state()
    good &= check("made wider by its left edge, height kept", s["zones"][1], [50, 60, 50, 40])
    shot("two zones drawn")
    # 7. a click is no zone
    drag((30, 45), (30.5, 45.5), steps=2)
    s = state()
    good &= check("a click draws nothing and takes the selection away", (len(s["zones"]), s["selected"]), (2, -1))
    # 8. no more than the camera takes
    drag((2, 30), (12, 40))
    drag((22, 30), (32, 40))
    s = state()
    good &= check("four zones", len(s["zones"]), 4)
    drag((40, 30), (48, 40))
    s = state()
    good &= check("a fifth is refused and said so", (len(s["zones"]), "at most" in s["message"]), (4, True))
    # 9. remove the two small ones again by the list
    js("window.__q('list').children[3].querySelector('button').click(); 1")
    js("window.__q('list').children[2].querySelector('button').click(); 1")
    s = state()
    good &= check("two removed by their buttons", s["zones"], [[0, 0, 100, 25], [50, 60, 50, 40]])
    # 10. save
    click("save")
    for _ in range(20):
        time.sleep(0.5)
        s = state()
        if s["message"].startswith(("Stored", "Not stored")):
            break
    good &= check("saved", (s["message"], s["stored"], s["save"]),
                  ("Stored on the camera: 2 zones.", [[0, 0, 100, 25], [50, 60, 50, 40]], False))
    shot("saved")
    print("  list:", s["list"])
    # 11. keys: select the first by its list line, nudge it down, undo
    js("window.__q('list').children[0].click(); window.__q('stage').focus(); 1")
    cdp("Input.dispatchKeyEvent", type="keyDown", key="ArrowDown", code="ArrowDown", windowsVirtualKeyCode=40)
    cdp("Input.dispatchKeyEvent", type="keyUp", key="ArrowDown", code="ArrowDown", windowsVirtualKeyCode=40)
    s = state()
    good &= check("an arrow key moves the selected zone", s["zones"][0], [0, 1, 100, 25])
    click("undo")
    s = state()
    good &= check("Undo changes gives the stored zones back", (s["zones"], s["save"]), ([[0, 0, 100, 25], [50, 60, 50, 40]], False))
    # 12. a new picture
    click("refresh")
    time.sleep(6)
    s = state()
    good &= check("a new picture arrives", bool(s["picture"]), True)
    # 13. back to how the camera was
    click("clear")
    js(f"(function(){{ const p = window.__panel(); p._zones = {json.dumps(before)}; p._draw(); }})(); 1")
    s = state()
    if s["save"]:
        click("save")
        for _ in range(20):
            time.sleep(0.5)
            s = state()
            if s["message"].startswith(("Stored", "Not stored")):
                break
    good &= check("the camera's zones are as before", s["stored"], before)
    print("  message:", s["message"], "| motion:", s["motion"])
    shot("as left")
    print("console:", console[:8])
    print("RESULT:", "all passed" if good else "FAILED")
finally:
    chrome.terminate()
