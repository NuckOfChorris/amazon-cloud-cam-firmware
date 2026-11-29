"""The Home Assistant side of a claim, for tests. Runs where PyNaCl is (inside
the test container: docker exec -i ha-test python3 - <args> < claim_client.py).

    get <base url>                           GET /claim, printed
    claim <base url> <user> <password>       a proper claim
    wrongkey <base url> <user> <password>    encrypted to somebody else's key
    raw <base url> <body with \\n escapes>     POST this body as it is
    login <base url> <user> <password>       GET /info with that login (Digest); prints the status

Prints "<status> <body>" on one line. The password is only ever one made up
for the test.
"""
import json
import sys
import urllib.error
import urllib.request

import nacl.public
import nacl.utils


def http(method, url, body=None, opener=None):
    req = urllib.request.Request(url, data=body, method=method)
    try:
        with (opener.open(req, timeout=15) if opener else urllib.request.urlopen(req, timeout=15)) as r:
            return r.status, r.read().decode(errors="replace").strip()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace").strip()
    except Exception as e:  # noqa: BLE001
        return 0, f"{type(e).__name__}: {e}"


def sealed(camera_key_hex, user, password):
    mine = nacl.public.PrivateKey.generate()
    box = nacl.public.Box(mine, nacl.public.PublicKey(bytes.fromhex(camera_key_hex)))
    nonce = nacl.utils.random(nacl.public.Box.NONCE_SIZE)
    cipher = box.encrypt(f"{user}\n{password}".encode(), nonce).ciphertext
    return f"{bytes(mine.public_key).hex()}\n{nonce.hex()}\n{cipher.hex()}\n".encode()


cmd, base = sys.argv[1], sys.argv[2].rstrip("/")
if cmd == "get":
    print(*http("GET", base + "/claim"))
elif cmd in ("claim", "wrongkey"):
    status, text = http("GET", base + "/claim")
    key = json.loads(text).get("key") if status == 200 else ""
    if cmd == "wrongkey" or not key:
        key = bytes(nacl.public.PrivateKey.generate().public_key).hex()
    print(*http("POST", base + "/claim", sealed(key, sys.argv[3], sys.argv[4])))
elif cmd == "raw":
    print(*http("POST", base + "/claim", sys.argv[3].encode().decode("unicode_escape").encode("latin-1")))
elif cmd == "login":
    mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    mgr.add_password(None, base, sys.argv[3], sys.argv[4])
    print(*http("GET", base + "/info", opener=urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(mgr))))
