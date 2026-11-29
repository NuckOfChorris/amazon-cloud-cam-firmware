#!/usr/bin/env python3
"""Find cameras on the network by what they announce (native/mdnsd.c).

    python mdns_find.py [--seconds 3] [--show-id] [--address-only]

Asks the multicast DNS group for the service _cloudcam._tcp the way an
ordinary resolver does (from an ordinary port, so the answers come straight
back and no other multicast DNS program on this PC is in the way) and prints
each camera: name, address, control port, and the TXT entries. The id is the
unit's hardware address; its first six digits are left out unless --show-id.
--address-only prints just the addresses, one a line (for scripts).

This is what the image work should use to find the camera after a start,
in place of scanning for open ports.
"""
import socket
import struct
import sys
import time

GROUP, PORT = "224.0.0.251", 5353
TYPE = "_cloudcam._tcp.local"

argv = sys.argv[1:]
seconds = 3.0
if "--seconds" in argv:
    seconds = float(argv[argv.index("--seconds") + 1])
show_id = "--show-id" in argv
address_only = "--address-only" in argv


def wire(name):
    return b"".join(bytes([len(l)]) + l.encode() for l in name.split(".")) + b"\0"


def read_name(p, o):
    out, jumped, end, hops = [], False, o, 0
    while True:
        c = p[o]
        if c == 0:
            o += 1
            break
        if c & 0xC0 == 0xC0:
            if not jumped:
                end = o + 2
            jumped = True
            o = (c & 0x3F) << 8 | p[o + 1]
            hops += 1
            if hops > 20:
                raise ValueError("loop")
            continue
        out.append(p[o + 1:o + 1 + c].decode("ascii", "replace"))
        o += 1 + c
    return ".".join(out), (end if jumped else o)


def local_addresses():
    """This PC's IPv4 addresses (one question is sent out of each)."""
    found = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    try:
        # the address this machine would use to reach the wider network (nothing is sent)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        found.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return [a for a in found if not a.startswith("127.")]


cams = {}
question = struct.pack(">6H", 0x1234, 0, 1, 0, 0, 0) + wire(TYPE) + struct.pack(">2H", 12, 1)
socks = []
for addr in local_addresses():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind((addr, 0))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(addr))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        s.settimeout(0.2)
        s.sendto(question, (GROUP, PORT))
        socks.append(s)
    except OSError:
        pass
end = time.time() + seconds
asked_again = False
while time.time() < end:
    if not asked_again and time.time() > end - seconds / 2:
        asked_again = True
        for s in socks:
            try:
                s.sendto(question, (GROUP, PORT))
            except OSError:
                pass
    for s in socks:
        try:
            p, src = s.recvfrom(4096)
        except OSError:
            continue
        try:
            qid, flags, qd, an, ns, ar = struct.unpack(">6H", p[:12])
            o = 12
            for _ in range(qd):
                _, o = read_name(p, o)
                o += 4
            cam = {"from": src[0]}
            for _ in range(an + ns + ar):
                name, o = read_name(p, o)
                rtype, rclass, ttl, rdlen = struct.unpack(">2HIH", p[o:o + 10])
                o += 10
                rd = p[o:o + rdlen]
                if rtype == 12 and name.lower() == TYPE:
                    cam["instance"] = read_name(p, o)[0]
                elif rtype == 33:
                    cam["port"] = struct.unpack(">H", rd[4:6])[0]
                    cam["host"] = read_name(p, o + 6)[0]
                elif rtype == 16:
                    txt, k = {}, 0
                    while k < len(rd):
                        key, _, val = rd[k + 1:k + 1 + rd[k]].decode("utf-8", "replace").partition("=")
                        txt[key] = val
                        k += 1 + rd[k]
                    cam["txt"] = txt
                elif rtype == 1 and rdlen == 4:
                    cam["address"] = socket.inet_ntoa(rd)
                o += rdlen
            if "instance" in cam:
                cams[cam["instance"]] = cam
        except Exception:
            continue

for inst, cam in sorted(cams.items()):
    if address_only:
        print(cam.get("address", cam["from"]))
        continue
    txt = dict(cam.get("txt", {}))
    if "id" in txt and not show_id:
        txt["id"] = "<six digits>" + txt["id"][6:]
    print(f"{inst.split('.')[0]}: address {cam.get('address', '?')}, control port {cam.get('port', '?')}, "
          f"host name {cam.get('host', '?')}, " + ", ".join(f"{k}={v}" for k, v in txt.items()))
if not address_only:
    print(f"{len(cams)} camera{'' if len(cams) == 1 else 's'} found")
sys.exit(0 if cams else 1)
