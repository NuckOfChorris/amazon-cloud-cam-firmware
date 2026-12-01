#!/usr/bin/env python3
"""Drive the THROW-AWAY Home Assistant that the integration is tested on
(a container on the spare Pi). Never point this at the owner's own Home
Assistant: it creates users and config entries.

    python ha_test.py onboard                         first start: make the test user, finish onboarding
    python ha_test.py flows                           set-up dialogs in progress (discovered devices wait here)
    python ha_test.py start <domain> [key=value ...]  start a set-up dialog by hand; with values, answer its first form
    python ha_test.py submit <flow id> [key=value ...] [--login <credentials file>]
    python ha_test.py reconfigure <entry id>          start the reconfigure dialog of an entry
    python ha_test.py options <entry id> [key=value ...]   the options dialog; a menu is answered with "settings"
    python ha_test.py menu <entry id> <menu choice> [key=value ...]   the options dialog, another choice of its menu
    python ha_test.py firmware <entry id> <file.ccupdate>  upload a firmware file through the options dialog
    python ha_test.py entries [<domain>]
    python ha_test.py remove <entry id>
    python ha_test.py states [<text an entity id must contain>]
    python ha_test.py call <domain>.<action> '<json>' call an action (service)
    python ha_test.py get <path>                      GET /api/<path>, printed as JSON
    python ha_test.py image <camera entity id> <file> save a still picture; prints its size and kind
    python ha_test.py fetch <path> <file>             GET any path of the instance (with its login) and save the bytes
    python ha_test.py hls <camera entity id>          ask for the live stream the way the dashboard does and
                                                      fetch its playlists and first pieces
    python ha_test.py flows --all                     also other integrations' dialogs (addresses blanked)
    python ha_test.py diagnostics <entry id>          the entry's diagnostics download
    python ha_test.py token                           prints nothing secret: says whether the stored login still works

--base http://<host>:8123 names the instance (default: the address in
dumps/ha-test/base.txt, written by "onboard --base ...").

--login <credentials file> adds the camera's user name and password to the
answers of a form from the owner's credentials file ("username: ..." and
"password: ..." lines). Neither is ever printed: every value of a field
called username, password or host is shown as <given>.

The test instance's own login (a made-up user with a random password) and its
tokens are kept in dumps/ha-test/, which is not in git.
"""
import base64
import json
import os
import re
import secrets
import socket
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, "..", "dumps", "ha-test")
HIDE = ("username", "password", "host", "access_token", "refresh_token")

argv = sys.argv[1:]


def take(flag):
    if flag in argv:
        i = argv.index(flag)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return None


base = take("--base")
login_file = take("--login")
os.makedirs(STORE, exist_ok=True)
if base:
    open(os.path.join(STORE, "base.txt"), "w").write(base.rstrip("/"))
else:
    try:
        base = open(os.path.join(STORE, "base.txt")).read().strip()
    except OSError:
        sys.exit("STOP: give --base http://<host>:8123 once")
base = base.rstrip("/")
CLIENT = base + "/"


def blank(x):
    """A copy for printing, with logins and addresses blanked."""
    if isinstance(x, dict):
        return {k: ("<given>" if k in HIDE and v not in (None, "") else blank(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [blank(v) for v in x]
    if isinstance(x, str):
        x = re.sub(r"(rtsp://)[^@/\s]+@", r"\1<login>@", x)
    return x


def http(method, path, body=None, token=None, form=False, raw=False):
    url = base + path
    data = None
    headers = {}
    if body is not None:
        if form:
            data = urllib.parse.urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            payload = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        payload = e.read()
        status = e.code
    if payload[:2] == bytes([0x1F, 0x8B]):          # Home Assistant compresses playlists
        import gzip
        payload = gzip.decompress(payload)
    if raw:
        return status, payload
    try:
        return status, json.loads(payload) if payload else None
    except ValueError:
        return status, payload.decode("utf-8", "replace")[:500]


def token():
    try:
        saved = json.load(open(os.path.join(STORE, "token.json")))
    except OSError:
        sys.exit("STOP: no stored login for the test instance; run: ha_test.py onboard --base ...")
    status, out = http("POST", "/auth/token", {"grant_type": "refresh_token", "refresh_token": saved["refresh_token"],
                                               "client_id": CLIENT}, form=True)
    if status != 200:
        sys.exit(f"STOP: the stored login was refused ({status})")
    return out["access_token"]


def ws(*commands):
    """Send commands over Home Assistant's WebSocket API; returns the result of each.

    A small client of our own (text frames only), so that nothing has to be installed.
    """
    u = urllib.parse.urlparse(base)
    s = socket.create_connection((u.hostname, u.port or 80), timeout=60)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f"GET /api/websocket HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = s.recv(4096)
        if not chunk:
            sys.exit("STOP: no WebSocket answer")
        buf += chunk
    head, _, buf = buf.partition(b"\r\n\r\n")
    if b" 101 " not in head.split(b"\r\n")[0]:
        sys.exit("STOP: WebSocket refused: " + head.split(b"\r\n")[0].decode())

    def need(n):
        nonlocal buf
        while len(buf) < n:
            chunk = s.recv(65536)
            if not chunk:
                sys.exit("STOP: WebSocket closed")
            buf += chunk
        out, buf = buf[:n], buf[n:]
        return out

    def send(obj, opcode=1):
        data = json.dumps(obj).encode() if opcode == 1 else obj
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            head = bytes([0x80 | opcode, 0x80 | n])
        elif n < 65536:
            head = bytes([0x80 | opcode, 0x80 | 126]) + struct.pack(">H", n)
        else:
            head = bytes([0x80 | opcode, 0x80 | 127]) + struct.pack(">Q", n)
        s.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(data)))

    def recv():
        whole = b""
        while True:
            b0, b1 = need(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", need(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", need(8))[0]
            data = need(n)
            if b0 & 0x0F == 9:
                send(data, 10)
                continue
            if b0 & 0x0F == 8:
                sys.exit("STOP: WebSocket closed by Home Assistant")
            whole += data
            if b0 & 0x80:
                return json.loads(whole)

    recv()                                   # auth_required
    send({"type": "auth", "access_token": token()})
    if recv().get("type") != "auth_ok":
        sys.exit("STOP: WebSocket login refused")
    results = []
    for i, command in enumerate(commands, 1):
        send({"id": i, **command})
        while True:
            m = recv()
            if m.get("id") == i and m.get("type") == "result":
                results.append(m.get("result") if m.get("success") else {"error": m.get("error")})
                break
    s.close()
    return results


def values(words):
    out = {}
    for w in words:
        k, _, v = w.partition("=")
        if re.fullmatch(r"-?\d+", v):
            v = int(v)
        elif v in ("true", "false"):
            v = v == "true"
        out[k] = v
    if login_file:
        for line in open(login_file, encoding="utf-8-sig"):
            m = re.match(r"\s*(username|password)\s*[:=]\s*(.*?)\s*$", line, re.I)
            if m:
                out[m.group(1).lower()] = m.group(2)
        if "username" not in out or "password" not in out:
            sys.exit("STOP: the credentials file does not hold both lines")
    return out


def show(status, out):
    print(status, json.dumps(blank(out), indent=1, ensure_ascii=False) if not isinstance(out, str) else blank(out))


def show_flow(status, out):
    """A flow step, shortened: what kind, which step, which fields, which errors."""
    if not isinstance(out, dict):
        show(status, out)
        return
    keep = {k: out.get(k) for k in ("type", "flow_id", "handler", "step_id", "errors", "reason", "title",
                                    "description_placeholders") if out.get(k) not in (None, {}, [])}
    if out.get("data_schema"):
        keep["fields"] = [f"{f.get('name')}{'' if f.get('required') else '?'}" for f in out["data_schema"]]
    if isinstance(out.get("result"), dict):
        keep["entry"] = {k: out["result"].get(k) for k in ("entry_id", "domain", "title", "state")}
    print(status, json.dumps(blank(keep), ensure_ascii=False))


cmd = argv[0] if argv else ""
if cmd == "onboard":
    status, steps = http("GET", "/api/onboarding")
    if status != 200:
        sys.exit(f"STOP: no onboarding answer ({status}): {steps}")
    todo = [s["step"] for s in steps if not s["done"]]
    print("onboarding steps to do:", todo)
    if "user" in todo:
        pw = secrets.token_urlsafe(18)
        status, out = http("POST", "/api/onboarding/users", {"client_id": CLIENT, "name": "Test", "username": "test",
                                                             "password": pw, "language": "en"})
        if status != 200:
            sys.exit(f"STOP: could not make the test user ({status}): {out}")
        status, tok = http("POST", "/auth/token", {"grant_type": "authorization_code", "code": out["auth_code"],
                                                   "client_id": CLIENT}, form=True)
        if status != 200:
            sys.exit(f"STOP: no token ({status})")
        json.dump({"refresh_token": tok["refresh_token"], "test_user": "test", "test_password": pw},
                  open(os.path.join(STORE, "token.json"), "w"))
        print("test user made; its login is stored in dumps/ha-test/token.json")
    t = token()
    for step, body in (("core_config", {}), ("analytics", {}),
                       ("integration", {"client_id": CLIENT, "redirect_uri": CLIENT + "?auth_callback=1"})):
        if step in todo:
            status, out = http("POST", "/api/onboarding/" + step, body, t)
            print(f"  {step}: {status}")
    status, cfg = http("GET", "/api/config", token=t)
    print("Home Assistant", cfg.get("version"), "| state", cfg.get("state"), "| components loaded:", len(cfg.get("components", [])))
elif cmd == "token":
    token()
    print("the stored login for the test instance works")
elif cmd == "flows":
    out = ws({"type": "config_entries/flow/progress"})[0]
    for f in out if isinstance(out, list) else []:
        ctx = f.get("context", {})
        if f.get("handler") != "cloud_cam" and "--all" not in argv:
            continue
        if f.get("handler") != "cloud_cam":
            ctx = {"source": ctx.get("source")}      # other devices of the house: nothing of theirs is printed
        uid = ctx.get("unique_id")
        if isinstance(uid, str) and re.fullmatch(r"[0-9a-f]{12}", uid):
            uid = "<six digits>" + uid[6:]       # a hardware address
        print(json.dumps(blank({"flow_id": f.get("flow_id"), "handler": f.get("handler"), "source": ctx.get("source"),
                                "step_id": f.get("step_id"), "unique_id": uid,
                                "title_placeholders": ctx.get("title_placeholders")}), ensure_ascii=False))
    print(f"{len(out) if isinstance(out, list) else out} in progress")
elif cmd == "ws":
    # ha_test.py ws '<json command>' : one WebSocket command, result printed
    show(200, ws(json.loads(argv[1]))[0])
elif cmd == "start":
    t = token()
    status, out = http("POST", "/api/config/config_entries/flow", {"handler": argv[1], "show_advanced_options": False}, t)
    show_flow(status, out)
    given = values(argv[2:])
    if given and isinstance(out, dict) and out.get("type") == "form":
        show_flow(*http("POST", "/api/config/config_entries/flow/" + out["flow_id"], given, t))
elif cmd == "post":
    # ha_test.py post <path> '<json>' : POST any path of the instance with its login (for example a repair's fix flow)
    show(*http("POST", argv[1], json.loads(argv[2]), token()))
elif cmd == "submit":
    show_flow(*http("POST", "/api/config/config_entries/flow/" + argv[1], values(argv[2:]), token()))
elif cmd == "reconfigure":
    t = token()
    status, entries = http("GET", "/api/config/config_entries/entry", token=t)
    domain = next((e["domain"] for e in entries if e["entry_id"] == argv[1]), None)
    if not domain:
        sys.exit("STOP: no such entry")
    show_flow(*http("POST", "/api/config/config_entries/flow",
                    {"handler": domain, "show_advanced_options": False, "entry_id": argv[1]}, t))
elif cmd in ("options", "menu", "firmware"):
    t = token()
    status, out = http("POST", "/api/config/config_entries/options/flow", {"handler": argv[1]}, t)
    show_flow(status, out)
    choice = "settings" if cmd == "options" else "firmware" if cmd == "firmware" else argv[2]
    if isinstance(out, dict) and out.get("type") == "menu":
        status, out = http("POST", "/api/config/config_entries/options/flow/" + out["flow_id"], {"next_step_id": choice}, t)
        show_flow(status, out)
    if cmd == "firmware":
        # the way the dashboard's file field does it: the file first, then its id into the form
        blob = open(argv[2], "rb").read()
        boundary = "----hatest" + secrets.token_hex(8)
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{os.path.basename(argv[2])}\"\r\n"
                f"Content-Type: application/octet-stream\r\n\r\n").encode() + blob + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(base + "/api/file_upload", data=body, method="POST",
                                     headers={"Authorization": "Bearer " + t,
                                              "Content-Type": "multipart/form-data; boundary=" + boundary})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                up = json.loads(r.read())
        except urllib.error.HTTPError as e:
            sys.exit(f"STOP: the upload was not taken ({e.code}): {e.read()[:200]!r}")
        print("uploaded", len(blob), "bytes; file id received")
        given = {"firmware_file": up["file_id"]}
    else:
        given = values(argv[3:] if cmd == "menu" else argv[2:])
    if given and isinstance(out, dict) and out.get("type") == "form":
        show_flow(*http("POST", "/api/config/config_entries/options/flow/" + out["flow_id"], given, t))
elif cmd == "entries":
    status, out = http("GET", "/api/config/config_entries/entry", token=token())
    for e in out:
        if len(argv) < 2 or e["domain"] == argv[1]:
            print(json.dumps({k: e.get(k) for k in ("entry_id", "domain", "title", "state", "source", "reason",
                                                    "supports_options", "supports_reconfigure")}, ensure_ascii=False))
elif cmd == "remove":
    show(*http("DELETE", "/api/config/config_entries/entry/" + argv[1], token=token()))
elif cmd == "states":
    status, out = http("GET", "/api/states", token=token())
    for s in sorted(out, key=lambda s: s["entity_id"]):
        if len(argv) < 2 or argv[1] in s["entity_id"]:
            attrs = {k: v for k, v in s["attributes"].items() if k not in ("access_token", "entity_picture")}
            print(s["entity_id"], "=", s["state"], json.dumps(blank(attrs), ensure_ascii=False))
elif cmd == "call":
    domain, _, action = argv[1].partition(".")
    body = json.loads(argv[2]) if len(argv) > 2 else {}
    show(*http("POST", f"/api/services/{domain}/{action}", body, token()))
elif cmd == "get":
    show(*http("GET", "/api/" + argv[1].lstrip("/"), token=token()))
elif cmd == "image":
    status, data = http("GET", "/api/camera_proxy/" + argv[1], token=token(), raw=True)
    kind = "JPEG" if data[:2] == b"\xff\xd8" else "PNG" if data[:4] == b"\x89PNG" else "not a picture"
    if status == 200 and kind != "not a picture":
        open(argv[2], "wb").write(data)
    print(status, f"{len(data)} bytes, {kind}" + (f": {data[:200]!r}" if kind == "not a picture" else f", saved to {argv[2]}"))
elif cmd == "fetch":
    status, data = http("GET", argv[1], token=token(), raw=True)
    if status == 200:
        open(argv[2], "wb").write(data)
    print(status, f"{len(data)} bytes" + (f", saved to {argv[2]}" if status == 200 else f": {data[:200]!r}"))
elif cmd == "hls":
    import time
    out = ws({"type": "camera/stream", "entity_id": argv[1]})[0]
    if not isinstance(out, dict) or "url" not in out:
        sys.exit(f"STOP: no stream: {blank(out)}")
    t = token()
    url = out["url"]
    print("stream offered:", re.sub(r"/api/hls/[^/]+/", "/api/hls/<token>/", url))
    base_path = url.rsplit("/", 1)[0]
    status, master = http("GET", url, raw=True)
    master = master.decode("utf-8", "replace")
    print("master playlist:", status, "|", " ".join(l for l in master.splitlines() if "CODECS" in l)[:200])
    child = next((l for l in master.splitlines() if l and not l.startswith("#")), None)
    pieces = 0
    for attempt in range(20):
        status, pl = http("GET", base_path + "/" + child, raw=True)
        pl = pl.decode("utf-8", "replace")
        segs = [l for l in pl.splitlines() if l and not l.startswith("#")]
        if segs:
            init = re.search(r'#EXT-X-MAP:URI="([^"]+)"', pl)
            if init:
                st, data = http("GET", base_path + "/" + init.group(1), raw=True)
                print(f"init piece: {st}, {len(data)} bytes, holds: " +
                      ", ".join(k for k in ("avc1", "hvc1", "Opus", "mp4a") if k.encode() in data))
            for seg in segs[:2]:
                st, data = http("GET", base_path + "/" + seg.lstrip("./"), raw=True)
                print(f"media piece: {st}, {len(data)} bytes")
                pieces += st == 200 and len(data) > 1000
            break
        time.sleep(2)
    print("RESULT:", "PASS" if pieces else "FAIL (no media piece)")
elif cmd == "diagnostics":
    status, out = http("GET", "/api/diagnostics/config_entry/" + argv[1], token=token())
    data = out.get("data") if isinstance(out, dict) else out
    text = json.dumps(data, indent=1, ensure_ascii=False)
    # hardware addresses and twelve-digit ids, should any have got through, are blanked here as well
    text = re.sub(r"\b([0-9a-f]{2}:){5}[0-9a-f]{2}\b", "<mac>", text)
    text = re.sub(r"\b[0-9a-f]{12}\b", "<twelve digits>", text)
    print(status, text)
else:
    sys.exit(__doc__)
