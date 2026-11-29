#!/usr/bin/env python3
"""Test of native/mdnsd.c on the Pi with a checked host build and a made-up unit.

    pi_mdns_test.py <path to mdnsd-host>

Starts mdnsd as an ordinary user (user id 0 = stay as we are) with an info
file for a unit that does not exist, asks it questions the way a multicast
DNS program does (from port 5353, answers to the group) and the way an
ordinary resolver does (from another port, answer straight back), throws
broken packets at it, and checks what comes back. Another multicast DNS
program on this machine (avahi) is fine: only answers that carry our names
are looked at.
"""
import os
import random
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

GROUP, PORT = "224.0.0.251", 5353
NAME = "cloudcam-test01"
ID = "a0b1c2d3e4f5"
# the level mdnsd must announce: the one the control service reports (native/api-level.h)
API = open(os.path.expanduser("~/cloud-cam/native/api-level.h")).read().split("#define CONTROL_API ")[1].split()[0]
HOST = NAME + ".local"
TYPE = "_cloudcam._tcp.local"
INST = NAME + "." + TYPE
META = "_services._dns-sd._udp.local"
CONTROL, STREAM = 18555, 18554
T_A, T_PTR, T_TXT, T_SRV, T_AAAA, T_ANY = 1, 12, 16, 33, 28, 255

fails = 0


def check(label, ok, detail=""):
    global fails
    print(("ok    " if ok else "FAIL  ") + label + (f": {detail}" if detail and not ok else ""))
    if not ok:
        fails += 1


def wire(name):
    return b"".join(bytes([len(l)]) + l.encode() for l in name.split(".")) + b"\0"


def question(name, qtype, qid=0, unicast_bit=False):
    return struct.pack(">6H", qid, 0, 1, 0, 0, 0) + wire(name) + struct.pack(">2H", qtype, 1 | (0x8000 if unicast_bit else 0))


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
        out.append(p[o + 1:o + 1 + c].decode("ascii", "replace").lower())
        o += 1 + c
    return ".".join(out), (end if jumped else o)


def parse(p):
    """-> (id, flags, questions, [(section, name, type, class, ttl, rdata, rdata offset)])"""
    qid, flags, qd, an, ns, ar = struct.unpack(">6H", p[:12])
    o = 12
    for _ in range(qd):
        _, o = read_name(p, o)
        o += 4
    recs = []
    for section, count in (("an", an), ("ns", ns), ("ar", ar)):
        for _ in range(count):
            name, o = read_name(p, o)
            rtype, rclass, ttl, rdlen = struct.unpack(">2HIH", p[o:o + 10])
            o += 10
            recs.append((section, name, rtype, rclass, ttl, p[o:o + rdlen], o))
            o += rdlen
    if o != len(p):
        raise ValueError(f"{len(p) - o} bytes left over")
    return qid, flags, qd, recs


def ours(p):
    try:
        _, flags, _, recs = parse(p)
    except Exception:
        return None
    if not flags & 0x8000:
        return None
    mine = [r for r in recs if r[1] in (HOST, TYPE, INST) or (r[1] == META and r[5] == wire(TYPE))]
    return mine or None


def collect(sock, seconds):
    got, end = [], time.time() + seconds
    while True:
        left = end - time.time()
        if left <= 0:
            return got
        sock.settimeout(left)
        try:
            p, src = sock.recvfrom(4096)
        except socket.timeout:
            return got
        r = ours(p)
        if r:
            got.append((p, r, src))


def send(sock, pkt, to=(GROUP, PORT)):
    sock.settimeout(2.0)
    sock.sendto(pkt, to)


def my_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect(("192.0.2.1", 9))
    a = s.getsockname()[0]
    s.close()
    return a


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "/tmp/mdnsd-host"
    addr = my_address()
    tmp = tempfile.mkdtemp()
    info = os.path.join(tmp, "unit.info")

    # a listener that sees what goes to the group, and asks from port 5353
    m = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    m.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    m.bind(("", PORT))
    m.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(addr))
    m.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(addr))
    m.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
    # an ordinary resolver: some other port
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(addr))
    u.bind((addr, 0))

    err = open(os.path.join(tmp, "mdnsd.log"), "wb")
    proc = subprocess.Popen([binary, "0", info, str(CONTROL), str(STREAM), os.path.join(tmp, "unclaimed")],
                            stderr=err, stdout=subprocess.DEVNULL)
    try:
        run(proc, m, u, addr, info, tmp, err)
    finally:
        if proc.poll() is None:
            proc.kill()


def run(proc, m, u, addr, info, tmp, err):
    time.sleep(1.5)
    check("waits while there is no info file", proc.poll() is None and not collect(m, 1.0))
    with open(info + ".new", "w") as f:
        f.write(f"id={ID}\nname={NAME}\nfirmware=benchtest\n")
    os.rename(info + ".new", info)

    # --- the announcement at the start
    got = collect(m, 6.0)
    # an interface of this machine that is not the network (a container bridge) may be announced on as well
    got = [g for g in got if any(r[2] == T_A and socket.inet_ntoa(r[5]) == addr for r in g[1])]
    check("announces by itself, three times", len(got) == 3, f"{len(got)} packets")
    if got:
        p, recs, src = got[0]
        by = {(r[1], r[2]): r for r in recs}
        check("announcement comes from this machine's address, port 5353", src == (addr, PORT), str(src))
        check("announcement: all in the answer section, 5 records", len(recs) == 5 and all(r[0] == "an" for r in recs))
        check("PTR type -> instance", (TYPE, T_PTR) in by and by[(TYPE, T_PTR)][5] == wire(INST))
        check("PTR services -> type", (META, T_PTR) in by)
        srv = by.get((INST, T_SRV))
        check("SRV: the control port and the host name",
              bool(srv) and struct.unpack(">3H", srv[5][:6]) == (0, 0, CONTROL) and srv[5][6:] == wire(HOST))
        txt = by.get((INST, T_TXT))
        items = []
        if txt:
            d, o = txt[5], 0
            while o < len(d):
                items.append(d[o + 1:o + 1 + d[o]].decode())
                o += 1 + d[o]
        check("TXT: id, model, fw, rtsp, api",
              items == [f"id={ID}", "model=PB04JL", "fw=benchtest", f"rtsp={STREAM}", f"api={API}", "claimed=1"], str(items))
        a = by.get((HOST, T_A))
        check("A: this machine's address", bool(a) and socket.inet_ntoa(a[5]) == addr)
        check("lifetimes: 4500 s for PTR and TXT, 120 s for SRV and A",
              by[(TYPE, T_PTR)][4] == 4500 and txt[4] == 4500 and srv[4] == 120 and a[4] == 120)
        check("replace-mark on SRV, TXT and A, not on the PTRs",
              all(by[k][3] == 0x8001 for k in ((INST, T_SRV), (INST, T_TXT), (HOST, T_A)))
              and by[(TYPE, T_PTR)][3] == 1 and by[(META, T_PTR)][3] == 1)

    def txt_of(packets):
        out = []
        for p, recs, src in packets:
            for r in recs:
                if r[2] == T_TXT:
                    d, o, items = r[5], 0, []
                    while o < len(d):
                        items.append(d[o + 1:o + 1 + d[o]].decode())
                        o += 1 + d[o]
                    out.append(items)
        return out

    # --- the camera loses its login: the flag file appears, and it says so by itself
    collect(m, 0.2)
    open(os.path.join(tmp, "unclaimed"), "w").close()
    got = [g for g in collect(m, 7.0) if g[2][0] == addr]
    check("unclaimed flag appears: announced again, with claimed=0",
          len(got) >= 2 and all("claimed=0" in t for t in txt_of(got)), str(txt_of(got))[:200])
    os.remove(os.path.join(tmp, "unclaimed"))
    got = [g for g in collect(m, 7.0) if g[2][0] == addr]
    check("flag gone: announced again, with claimed=1",
          len(got) >= 2 and all("claimed=1" in t for t in txt_of(got)), str(txt_of(got))[:200])

    def ask(pkt, seconds=1.0, sock=m, to=(GROUP, PORT)):
        time.sleep(0.15)
        collect(m, 0.05)
        send(sock, pkt, to)
        return [g for g in collect(m, seconds) if g[2][0] == addr]

    # --- questions from a multicast DNS program
    r = ask(question(TYPE, T_PTR))
    check("PTR question for the type: one answer to the group", len(r) == 1)
    if r:
        recs = r[0][1]
        check("  PTR in the answers; SRV, TXT and A as extras",
              [(x[0], x[2]) for x in recs] == [("an", T_PTR), ("ar", T_SRV), ("ar", T_TXT), ("ar", T_A)],
              str([(x[0], x[2]) for x in recs]))
    r = ask(question(HOST, T_A))
    check("A question for the host name", len(r) == 1 and [(x[0], x[2]) for x in r[0][1]] == [("an", T_A)])
    r = ask(question(HOST.upper(), T_A))
    check("the same in capital letters", len(r) == 1)
    r = ask(question(INST, T_SRV))
    check("SRV question: SRV, and A as an extra",
          len(r) == 1 and [(x[0], x[2]) for x in r[0][1]] == [("an", T_SRV), ("ar", T_A)])
    r = ask(question(INST, T_TXT))
    check("TXT question", len(r) == 1 and [(x[0], x[2]) for x in r[0][1]] == [("an", T_TXT)])
    r = ask(question(INST, T_ANY))
    check("ANY question for the instance: SRV and TXT, A as an extra",
          len(r) == 1 and [(x[0], x[2]) for x in r[0][1]] == [("an", T_SRV), ("an", T_TXT), ("ar", T_A)])
    r = ask(question(META, T_PTR), 1.2)
    check("services question", any((META, T_PTR) in {(x[1], x[2]) for x in rr[1]} for rr in r))
    r = ask(question(TYPE, T_PTR, unicast_bit=True))
    check("question with the answer-me-directly bit still gets an answer", len(r) == 1)
    # a name written with a compression pointer, as a second question in one packet
    two = struct.pack(">6H", 0, 0, 2, 0, 0, 0) + wire(TYPE) + struct.pack(">2H", T_PTR, 1)
    ptr_local = 12 + len(wire("_cloudcam._tcp"))  # offset of "local" in the first name... labels: _cloudcam,_tcp,local
    ptr_local = 12 + 1 + len("_cloudcam") + 1 + len("_tcp")
    two += bytes([len(NAME)]) + NAME.encode() + bytes([0xC0, ptr_local]) + struct.pack(">2H", T_A, 1)
    r = ask(two)
    check("two questions, the second with a compressed name: PTR and A answered",
          len(r) == 1 and {(x[0], x[2]) for x in r[0][1]} >= {("an", T_PTR), ("an", T_A)},
          str([(x[0], x[2]) for x in r[0][1]]) if r else "no answer")

    # many questions in one packet, ours far down the list (Home Assistant asks for about 200 types at once)
    many = [f"_type{i:03d}._tcp.local" for i in range(44)] + [TYPE] + [f"_more{i:03d}._tcp.local" for i in range(15)]
    pkt = struct.pack(">6H", 0, 0, len(many), 0, 0, 0) + b"".join(wire(n) + struct.pack(">2H", T_PTR, 1) for n in many)
    r = ask(pkt)
    check(f"{len(many)} questions in one packet ({len(pkt)} bytes), ours the 45th: answered",
          len(r) == 1 and ("an", T_PTR) in {(x[0], x[2]) for x in r[0][1]})

    # --- what it must not answer
    check("AAAA for the host: nothing", not ask(question(HOST, T_AAAA), 0.7))
    check("another host's name: nothing", not ask(question("cloudcam-other1.local", T_A), 0.7))
    check("another service type: nothing", not ask(question("_http._tcp.local", T_PTR), 0.7))
    check("class other than IN: nothing",
          not ask(struct.pack(">6H", 0, 0, 1, 0, 0, 0) + wire(HOST) + struct.pack(">2H", T_A, 3), 0.7))
    check("a response that names us is not answered",
          not ask(struct.pack(">6H", 0, 0x8400, 1, 0, 0, 0) + wire(HOST) + struct.pack(">2H", T_A, 1), 0.7))
    check("an opcode other than a question: nothing",
          not ask(struct.pack(">6H", 0, 0x2800, 1, 0, 0, 0) + wire(HOST) + struct.pack(">2H", T_A, 1), 0.7))

    # --- an ordinary resolver
    time.sleep(0.2)
    send(u, question(HOST, T_A, qid=0x4242))
    u.settimeout(1.5)
    try:
        p, src = u.recvfrom(4096)
        qid, flags, qd, recs = parse(p)
        check("ordinary resolver: answered straight back with its number and its question",
              qid == 0x4242 and qd == 1 and flags & 0x8000 and src[1] == PORT)
        check("  short lifetime, no replace-mark",
              len(recs) == 1 and recs[0][2] == T_A and recs[0][4] == 10 and recs[0][3] == 1, str(recs))
    except socket.timeout:
        check("ordinary resolver: answered straight back", False, "no answer")
    check("  and nothing went to the group for it", not collect(m, 0.5))

    # --- too many questions at once
    time.sleep(1.2)
    collect(m, 0.05)
    for _ in range(60):
        send(m, question(HOST, T_A))
    n = len(collect(m, 1.5))
    check("60 questions at once: no more than 20 answers (10 a second)", 1 <= n <= 20, f"{n} answers")

    # --- broken packets
    time.sleep(1.2)
    rnd = random.Random(20261129)
    good = [question(TYPE, T_PTR), question(HOST, T_A), question(INST, T_ANY), two]
    specials = [
        b"", b"\0", b"\0" * 11, b"\0" * 12,
        struct.pack(">6H", 0, 0, 1, 0, 0, 0),                                   # a question promised, none there
        struct.pack(">6H", 0, 0, 1, 0, 0, 0) + b"\xc0\x0c" + b"\0\1\0\1",         # a pointer to itself
        struct.pack(">6H", 0, 0, 1, 0, 0, 0) + b"\xc0\x0e\xc0\x0c" + b"\0\1\0\1",  # two pointers in a ring
        struct.pack(">6H", 0, 0, 1, 0, 0, 0) + b"\xc0\xff" + b"\0\1\0\1",         # a pointer past the end
        struct.pack(">6H", 0, 0, 1, 0, 0, 0) + b"\x3f" + b"a" * 10,              # a label longer than the packet
        struct.pack(">6H", 0, 0, 1, 0, 0, 0) + b"\x80abc\0" + b"\0\1\0\1",        # a label type that does not exist
        struct.pack(">6H", 0, 0, 1, 0, 0, 0) + (b"\x3f" + b"a" * 63) * 5 + b"\0" + b"\0\1\0\1",  # a name over 255
        struct.pack(">6H", 0, 0, 65535, 0, 0, 0) + wire(HOST) + struct.pack(">2H", T_A, 1),     # 65535 questions
        struct.pack(">6H", 0, 0, 1, 0, 0, 0) + wire(HOST) + b"\0\1\0",           # cut inside type and class
        struct.pack(">6H", 0, 0, 1, 0, 0, 0) + wire(HOST)[:-1],                  # no end of name
        b"\xff" * 1400,
    ]
    sent = 0
    for pkt in specials:
        send(m, pkt)
        send(u, pkt)
        sent += 2
    for i in range(30000):
        base = bytearray(rnd.choice(good))
        kind = rnd.randrange(4)
        if kind == 0:
            for _ in range(rnd.randrange(1, 6)):
                base[rnd.randrange(len(base))] = rnd.randrange(256)
        elif kind == 1:
            base = base[:rnd.randrange(len(base) + 1)]
        elif kind == 2:
            base = bytearray(rnd.randbytes(rnd.randrange(0, 200)))
        else:
            at = rnd.randrange(12, len(base))
            base[at:at] = bytes([0xC0 | rnd.randrange(64), rnd.randrange(256)])
        send(m if i % 2 else u, bytes(base))
        sent += 1
        if i % 500 == 499:
            time.sleep(0.02)
            collect(m, 0.01)
            try:
                u.settimeout(0.001)
                while True:
                    u.recvfrom(4096)
            except OSError:
                pass
    time.sleep(1.5)
    collect(m, 0.2)
    check(f"{sent} broken or changed packets: still running", proc.poll() is None, f"exit {proc.poll()}")
    r = ask(question(HOST, T_A), 1.5)
    check("and still answering properly afterwards", len(r) == 1)

    # --- goodbye
    collect(m, 0.1)
    proc.send_signal(signal.SIGTERM)
    got = [g for g in collect(m, 2.0) if any(r[2] == T_A and socket.inet_ntoa(r[5]) == addr for r in g[1])]
    check("on SIGTERM: one goodbye, every lifetime 0",
          len(got) == 1 and len(got[0][1]) == 5 and all(x[4] == 0 for x in got[0][1]),
          f"{len(got)} packets")
    try:
        code = proc.wait(3)
    except subprocess.TimeoutExpired:
        proc.kill()
        code = "did not stop"
    check("then it ends with exit code 0", code == 0, str(code))
    err.close()
    log = open(os.path.join(tmp, "mdnsd.log"), errors="replace").read()
    check("no report from the checker in its messages", "runtime error" not in log and "overflow" not in log.lower(), log[-300:])
    print("--- its messages:")
    print(log.strip())
    print("ALL PASSED" if not fails else f"{fails} FAILED")
    sys.exit(1 if fails else 0)


main()
