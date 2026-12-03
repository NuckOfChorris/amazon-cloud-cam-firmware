"""Open Configure > Motion zones on the TEST Home Assistant in headless Chrome and follow its link.

    python -I -X utf8 tools/ha_zones_dialog_test.py <ha-cloud-cam dir> <out prefix>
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

project, out = sys.argv[1], sys.argv[2]
STORE = os.path.join(project, "dumps", "ha-test")
BASE = open(os.path.join(STORE, "base.txt")).read().strip()
CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe"
PORT = 9334


def access_token():
    saved = json.load(open(os.path.join(STORE, "token.json")))
    body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": saved["refresh_token"],
                                   "client_id": BASE + "/"}).encode()
    with urllib.request.urlopen(urllib.request.Request(BASE + "/auth/token", body), timeout=20) as r:
        return json.load(r)["access_token"], saved["refresh_token"]


chrome = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
                           f"--user-data-dir={os.path.join(HERE, 'chrome-prof-dialog')}",
                           "--window-size=1300,1100", "--no-first-run", "--disable-gpu", "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(40):
        try:
            pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=2))
            page = next(p for p in pages if p["type"] == "page")
            break
        except Exception:
            time.sleep(0.5)
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=30)
    n = [0]

    def cdp(method, **params):
        n[0] += 1
        ws.send(json.dumps({"id": n[0], "method": method, "params": params}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == n[0]:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg["result"]

    def js(expression):
        r = cdp("Runtime.evaluate", expression=expression, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "js failed"))
        return r["result"].get("value")

    shots = [0]

    def shot(label):
        shots[0] += 1
        name = f"{out}-{shots[0]}.png"
        open(name, "wb").write(base64.b64decode(cdp("Page.captureScreenshot", format="png")["data"]))
        print(f"  screenshot {shots[0]} ({label}): {name}")

    DEEP = """
    (function(){
      window.__all = function(root, out){ out = out || []; for (const n of root.querySelectorAll('*')) { out.push(n);
          if (n.shadowRoot) window.__all(n.shadowRoot, out); } return out; };
      window.__text = (n) => ((n.label || '') + ' ' + (n.title || '') + ' ' + (n.getAttribute && n.getAttribute('aria-label') || '') + ' ' + (n.textContent || '')).replace(/\\s+/g, ' ').trim();
    })(); 1"""

    cdp("Page.enable")
    cdp("Runtime.enable")
    cdp("Page.navigate", url=BASE + "/manifest.json")
    time.sleep(2)
    access, refresh = access_token()
    tokens = {"access_token": access, "token_type": "Bearer", "expires_in": 1800, "refresh_token": refresh,
              "hassUrl": BASE, "clientId": BASE + "/", "expires": int(time.time() * 1000) + 1700 * 1000}
    js(f"localStorage.setItem('hassTokens', JSON.stringify({json.dumps(tokens)})); 1")
    cdp("Page.navigate", url=f"{BASE}/config/integrations/integration/cloud_cam")
    time.sleep(14)
    js(DEEP)
    found = js("""window.__all(document).filter(n => /^(HA-BUTTON|HA-ICON-BUTTON|MWC-BUTTON|BUTTON|HA-MD-MENU-ITEM|HA-LIST-ITEM|HA-DROPDOWN-ITEM)$/.test(n.tagName))
        .map(n => n.tagName + ':' + window.__text(n).slice(0, 40)).filter(t => t.length > 12).slice(0, 40)""")
    print("buttons:", found)
    shot("the integration's page")
    clicked = js("""(function(){ const b = window.__all(document).find(n => /^(HA-BUTTON|HA-ICON-BUTTON|MWC-BUTTON|BUTTON)$/.test(n.tagName) && /^\\s*Configure/.test(window.__text(n)));
        if (!b) return null; b.click(); return b.tagName; })()""")
    print("Configure clicked:", clicked)
    time.sleep(4)
    js(DEEP)
    option = js("""(function(){ const all = window.__all(document).filter(n => window.__text(n) === 'Motion zones' || /^Motion zones\\b/.test(window.__text(n)) && window.__text(n).length < 30);
        const b = all.find(n => /ITEM|BUTTON/.test(n.tagName)) || all[all.length - 1]; if (!b) return null; b.click(); return b.tagName; })()""")
    print("Motion zones clicked:", option)
    time.sleep(5)
    js(DEEP)
    link = js("""(function(){ const a = window.__all(document).find(n => n.tagName === 'A' && (n.getAttribute('href') || '').startsWith('/cloud-cam-zones'));
        if (!a) return null; const r = a.getBoundingClientRect(); return {href: a.getAttribute('href'), target: a.target, text: a.textContent, x: r.left + r.width / 2, y: r.top + r.height / 2}; })()""")
    print("link in the dialog:", link)
    shot("the dialog")
    if link:
        cdp("Input.dispatchMouseEvent", type="mouseMoved", x=link["x"], y=link["y"])
        cdp("Input.dispatchMouseEvent", type="mousePressed", x=link["x"], y=link["y"], button="left", clickCount=1)
        cdp("Input.dispatchMouseEvent", type="mouseReleased", x=link["x"], y=link["y"], button="left", clickCount=1)
        for _ in range(30):
            time.sleep(1)
            try:
                js(DEEP)
                title = js("""(function(){ const p = window.__all(document).find(n => n.tagName === 'CLOUD-CAM-ZONES-PANEL');
                    if (!p) return null; const pic = p.shadowRoot.getElementById('picture'); return pic.hidden ? null : p.shadowRoot.getElementById('title').textContent; })()""")
            except RuntimeError:
                title = None
            if title:
                break
        print("after the click: at", js("location.pathname"), "| page:", title)
        shot("after following the link")
finally:
    chrome.terminate()
