"""TCP connect scan of the camera on the direct Ethernet link (IPv4 or IPv6).

    python portscan.py [--host 169.254.111.111] [--src <PC IPv4 address>] [--ports 1-65535] [--timeout 0.4]
    python portscan.py --host fe80::211:22ff:fe33:4455 --scope 20     (scope = interface index)

Prints open ports and, for each, whatever the service says first (banner).
"closed" means the device refused the connection; "filtered" means no answer.
"""
import socket
import sys
from concurrent.futures import ThreadPoolExecutor

argv = sys.argv[1:]


def opt(name, default):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


host = opt("--host", "169.254.111.111")
src = opt("--src", None)
scope = int(opt("--scope", "0"))
lo, hi = (int(x) for x in opt("--ports", "1-65535").split("-"))
timeout = float(opt("--timeout", "0.4"))
workers = int(opt("--workers", "200"))
v6 = ":" in host


def probe(port):
    s = socket.socket(socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        if src and not v6:
            s.bind((src, 0))
        s.connect((host, port, 0, scope) if v6 else (host, port))
    except ConnectionRefusedError:
        s.close()
        return port, "closed", b""
    except Exception:
        s.close()
        return port, "filtered", b""
    banner = b""
    try:
        s.settimeout(1.0)
        banner = s.recv(200)
    except Exception:
        pass
    finally:
        s.close()
    return port, "open", banner


counts = {"open": 0, "closed": 0, "filtered": 0}
with ThreadPoolExecutor(max_workers=workers) as ex:
    for port, state, banner in ex.map(probe, range(lo, hi + 1)):
        counts[state] += 1
        if state == "open":
            print(f"open {port:5d}  {banner!r}", flush=True)
print(f"done {host} {lo}-{hi}: {counts}")
