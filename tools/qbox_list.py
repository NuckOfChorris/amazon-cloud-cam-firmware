#!/usr/bin/env python3
"""List what is in a recording of the video chip's output: every channel
(sample type and stream id), how many boxes, how fast, and for H.264 the
picture size from its first sequence parameter set.

    python qbox_list.py <recording.qbox> [--save <prefix>]

--save writes each channel's payload to <prefix>-<type>-<id>.bin (H.264 with
start codes, or JPEG pictures one after the other).

A qbox is: 4 bytes size (big-endian), "qbox", 4 bytes version and flags,
2 bytes sample type, 2 bytes stream id, 4 bytes flags, 8 bytes time stamp
(90 kHz), an optional "qmed" box, then the payload.
"""
import struct
import sys

TYPES = {1: "AAC", 2: "H.264", 5: "PCM", 6: "JPEG", 0x18: "Opus"}


class Bits:
    def __init__(self, data):
        self.data, self.at = data, 0

    def bit(self):
        v = self.data[self.at >> 3] >> (7 - (self.at & 7)) & 1
        self.at += 1
        return v

    def bits(self, n):
        v = 0
        for _ in range(n):
            v = v << 1 | self.bit()
        return v

    def ue(self):
        zeros = 0
        while not self.bit():
            zeros += 1
        return (1 << zeros) - 1 + self.bits(zeros)

    def se(self):
        v = self.ue()
        return (v + 1) // 2 if v & 1 else -(v // 2)


def sps_size(nal):
    """Width and height from an H.264 sequence parameter set (after its start code)."""
    raw = bytearray()
    i = 1
    while i < len(nal):   # take the emulation prevention bytes out
        if i + 2 < len(nal) and nal[i] == 0 and nal[i + 1] == 0 and nal[i + 2] == 3:
            raw += b"\0\0"
            i += 3
        else:
            raw.append(nal[i])
            i += 1
    b = Bits(bytes(raw))
    profile = b.bits(8)
    b.bits(16)
    b.ue()
    if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128):
        chroma = b.ue()
        if chroma == 3:
            b.bit()
        b.ue(), b.ue(), b.bit()
        if b.bit():
            raise ValueError("scaling lists: not read here")
    b.ue()
    kind = b.ue()
    if kind == 0:
        b.ue()
    elif kind == 1:
        b.bit(), b.se(), b.se()
        for _ in range(b.ue()):
            b.se()
    b.ue(), b.bit()
    width = (b.ue() + 1) * 16
    height_units = b.ue() + 1
    frame_only = b.bit()
    if not frame_only:
        b.bit()
    b.bit()
    height = (2 - frame_only) * height_units * 16
    if b.bit():
        left, right, top, bottom = b.ue(), b.ue(), b.ue(), b.ue()
        width -= 2 * (left + right)
        height -= 2 * (top + bottom) * (2 - frame_only)
    return width, height


def main():
    args = sys.argv[1:]
    save = None
    if "--save" in args:
        i = args.index("--save")
        save = args[i + 1]
        del args[i:i + 2]
    if len(args) != 1:
        sys.exit(__doc__)
    data = open(args[0], "rb").read()
    at = 0
    seen = {}
    while at + 28 <= len(data):
        size = struct.unpack(">I", data[at:at + 4])[0]
        if data[at + 4:at + 8] != b"qbox" or size < 28:
            print(f"framing lost at byte {at}")
            break
        kind, stream, flags = struct.unpack(">HHI", data[at + 12:at + 20])
        stamp = struct.unpack(">Q", data[at + 20:at + 28])[0]
        body = data[at + 28:at + size]
        if body[4:8] == b"qmed":
            body = body[struct.unpack(">I", body[:4])[0]:]
        s = seen.setdefault((kind, stream), {"n": 0, "bytes": 0, "first": stamp, "last": stamp, "size": None, "keys": 0,
                                             "start": body[:16], "out": []})
        s["n"] += 1
        s["bytes"] += len(body)
        s["last"] = stamp
        if kind == 2:
            for code in (b"\0\0\0\1\x67", b"\0\0\1\x67", b"\0\0\0\1\x27", b"\0\0\1\x27"):
                i = body.find(code)
                if i >= 0:
                    s["keys"] += 1
                    if s["size"] is None:
                        end = body.find(b"\0\0\1", i + len(code))
                        try:
                            s["size"] = sps_size(body[i + len(code) - 1:end if end > 0 else len(body)].rstrip(b"\0"))
                        except (ValueError, IndexError) as err:
                            s["size"] = f"not read ({err})"
                    break
        if save:
            s["out"].append(body)
        at += size
    for (kind, stream), s in sorted(seen.items()):
        seconds = (s["last"] - s["first"]) / 90000 or 1
        print(f"sample type {kind:#x} ({TYPES.get(kind, '?')}), stream id {stream}: {s['n']} boxes, "
              f"{s['n'] / seconds:.1f} a second, {s['bytes'] * 8 / seconds / 1000:.0f} kbit/s"
              + (f", picture {s['size']}, {s['keys']} with parameter sets" if kind == 2 else "")
              + f"; first payload starts {s['start'].hex()}")
        if save:
            name = f"{save}-{kind:x}-{stream}.bin"
            open(name, "wb").write(b"".join(s["out"]))
            print("    saved", name)


main()
