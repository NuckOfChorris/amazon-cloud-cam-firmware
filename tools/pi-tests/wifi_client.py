"""The Home Assistant side of storing a Wi-Fi network, for tests. Runs where
PyNaCl is (inside the test container: docker exec -i ha-test python3 - <args>
< wifi_client.py).

    get <base url> <user> <password>                          GET /wifi, printed
    add <base url> <user> <password> <name> <wifi password> [<country>]
    remove <base url> <user> <password> <name>
    wrongkey <base url> <user> <password> <name> <wifi password>   sealed to somebody else's key
    stale <base url> <user> <password> <name> <wifi password>      with a number that is not the list's present one
    plain <base url> <user> <password> <text with \\n escapes>     seal this text as it is (SEQ becomes the list's number)
    raw <base url> <user> <password> <body with \\n escapes>       POST this body as it is

Prints "<status> <body>" on one line. Every login, network name and password
here is one made up for the test.
"""
import hashlib
import json
import sys
import urllib.error
import urllib.request

import nacl.public
import nacl.utils


def opener_for(base, user, password):
    mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    mgr.add_password(None, base, user, password)
    return urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(mgr))


def http(opener, method, url, body=None):
    req = urllib.request.Request(url, data=body, method=method)
    try:
        with opener.open(req, timeout=15) as r:
            return r.status, r.read().decode(errors="replace").strip()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace").strip()
    except Exception as e:  # noqa: BLE001
        return 0, f"{type(e).__name__}: {e}"


def sealed(camera_key_hex, text):
    mine = nacl.public.PrivateKey.generate()
    box = nacl.public.Box(mine, nacl.public.PublicKey(bytes.fromhex(camera_key_hex)))
    nonce = nacl.utils.random(nacl.public.Box.NONCE_SIZE)
    cipher = box.encrypt(text.encode(), nonce).ciphertext
    return f"{bytes(mine.public_key).hex()}\n{nonce.hex()}\n{cipher.hex()}\n".encode()


def psk(name, password):
    return hashlib.pbkdf2_hmac("sha1", password.encode(), name.encode(), 4096, 32).hex()


cmd, base, user, password, rest = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
o = opener_for(base, user, password)
if cmd == "get":
    status, body = http(o, "GET", base + "/wifi")
elif cmd == "raw":
    status, body = http(o, "POST", base + "/wifi", rest[0].replace("\\n", "\n").encode())
else:
    status, body = http(o, "GET", base + "/wifi")
    if status == 200:
        key = json.loads(body)["key"]
        seq = json.loads(body)["seq"] + (7 if cmd == "stale" else 0)
        if cmd == "wrongkey":
            key = bytes(nacl.public.PrivateKey.generate().public_key).hex()
        if cmd in ("add", "wrongkey", "stale"):
            text = f"add\n{seq}\n{rest[0].encode().hex()}\n{psk(rest[0], rest[1])}" + (f"\n{rest[2]}" if len(rest) > 2 else "")
        elif cmd == "remove":
            text = f"remove\n{seq}\n{rest[0].encode().hex()}"
        else:
            text = rest[0].replace("\\n", "\n").replace("SEQ", str(seq))
        status, body = http(o, "POST", base + "/wifi", sealed(key, text))
print(status, body.replace("\n", " "))
