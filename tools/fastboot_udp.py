"""Minimal fastboot-over-UDP client (protocol v1, port 5554).

    python fastboot_udp.py [--host 169.254.111.111] [--src <PC address on that adapter>] [-v] cmd [cmd ...]

Each cmd is sent as it is, for example  getvar:version  "oem help"  reboot.
Commands whose name suggests a write (flash, erase, format, unlock, lock,
set_active, wipe ...) are refused unless --allow-write is given. See CLAUDE.md.

Protocol (AOSP fastboot README, "UDP protocol v1"): 4-byte header
[id, flags, seq hi, seq lo]; id 1 query, 2 init, 3 fastboot, 0 error. The
device ACKs a command with an empty packet; empty packets from the host then
fetch the INFO/OKAY/FAIL response.
"""
import socket
import struct
import sys

ERROR, QUERY, INIT, FASTBOOT = 0, 1, 2, 3
WRITE_WORDS = ("flash", "erase", "format", "unlock", "lock", "set_active", "wipe", "write",
               "partition", "gpt", "saveenv", "setenv", "burn", "fuse", "efuse", "program")


def looks_like_write(cmd):
    c = cmd.lower()
    if c.startswith("getvar:"):
        return False
    return any(w in c for w in WRITE_WORDS)


class Fastboot:
    def __init__(self, host="169.254.111.111", src=None, port=5554, timeout=0.7, verbose=False):
        self.addr = (host, port)
        self.verbose = verbose
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if src:
            self.s.bind((src, 0))
        self.s.settimeout(timeout)
        self.seq = 0
        self.maxpkt = 512
        self.ahead = False  # device answered one sequence ahead (oem commands)

    def xfer(self, pid, data=b"", tries=6):
        pkt = struct.pack(">BBH", pid, 0, self.seq) + data
        for attempt in range(tries):
            self.s.sendto(pkt, self.addr)
            if self.verbose:
                print(f"  > id={pid} seq={self.seq} {data[:80]!r}")
            try:
                while True:
                    r, _ = self.s.recvfrom(4096)
                    if len(r) < 4:
                        continue
                    rid, rflags, rseq = struct.unpack(">BBH", r[:4])
                    if self.verbose:
                        print(f"  < id={rid} flags={rflags} seq={rseq} {r[4:]!r}")
                    if rid == ERROR:
                        raise RuntimeError(f"device error packet: {r[4:]!r}")
                    # The 2017 build echoes our sequence for getvar, but answers oem
                    # commands one ahead and then expects the SAME request number
                    # repeated to fetch each further line, rather than an empty poll
                    # at the next number. Handle both.
                    if rid == pid and rseq == self.seq:
                        self.ahead = False
                        self.seq = (self.seq + 1) & 0xFFFF
                        return rflags, r[4:]
                    if rid == pid and rseq == (self.seq + 1) & 0xFFFF:
                        self.ahead = True  # leave self.seq alone: repeat it to poll
                        return rflags, r[4:]
            except socket.timeout:
                continue
        raise TimeoutError(f"no reply to id={pid} seq={self.seq} after {tries} tries")

    def connect(self, tries=6):
        pkt = struct.pack(">BBH", QUERY, 0, 0)
        for attempt in range(tries):
            self.s.sendto(pkt, self.addr)
            try:
                r, _ = self.s.recvfrom(4096)
            except socket.timeout:
                continue
            if len(r) >= 6 and r[0] == QUERY:
                self.seq = struct.unpack(">H", r[4:6])[0]
                break
        else:
            raise TimeoutError("no reply to the query packet")
        _, r = self.xfer(INIT, struct.pack(">HH", 1, 2048))
        if len(r) >= 4:
            ver, size = struct.unpack(">HH", r[:4])
            self.maxpkt = min(size, 2048)
            return self.seq, ver, size
        return self.seq, None, None

    def command(self, cmd, allow_write=False):
        if looks_like_write(cmd) and not allow_write:
            raise PermissionError(f"refusing {cmd!r}: looks like a write; needs --allow-write")
        flags, r = self.xfer(FASTBOOT, cmd.encode("ascii"))
        lines = []
        for _ in range(400):
            if not r:
                # In "ahead" mode the device wants the request repeated verbatim as
                # the poll. The command is idempotent (a set, not an increment), and
                # the device sees an unchanged sequence number, so this is a
                # retransmit to it, not a second execution.
                poll = cmd.encode("ascii") if self.ahead else b""
                flags, r = self.xfer(FASTBOOT, poll)
                continue
            while flags & 1:
                flags, more = self.xfer(FASTBOOT)
                r += more
            kind, body = r[:4], r[4:].decode("utf-8", "replace")
            lines.append((kind.decode("ascii", "replace"), body))
            if kind in (b"INFO", b"TEXT"):
                r = b""
                continue
            break
        if self.ahead:
            # Terminal response reached. The device keys its retransmit cache on the
            # request sequence, so step past it here: otherwise the NEXT command goes
            # out with this same number, the device treats it as a retransmit, and
            # replays this cached reply without ever executing it.
            self.seq = (self.seq + 1) & 0xFFFF
        return lines


if __name__ == "__main__":
    argv = sys.argv[1:]

    def opt(name, default):
        if name in argv:
            i = argv.index(name)
            v = argv[i + 1]
            del argv[i:i + 2]
            return v
        return default

    def flag(name):
        if name in argv:
            argv.remove(name)
            return True
        return False

    host = opt("--host", "169.254.111.111")
    src = opt("--src", None)
    allow_write = flag("--allow-write")
    fb = Fastboot(host, src, verbose=flag("-v"))
    seq, ver, size = fb.connect()
    print(f"connected: device sequence {seq}, protocol version {ver}, max packet {size}")
    for c in argv:
        try:
            for kind, body in fb.command(c, allow_write):
                print(f"{c:34s} {kind} {body}")
        except PermissionError as e:
            print(f"{c:34s} -- {e}")
        except Exception as e:
            print(f"{c:34s} !! {type(e).__name__}: {e}")
            try:
                fb.connect()
            except Exception:
                break
