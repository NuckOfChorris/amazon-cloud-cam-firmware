#!/usr/bin/env python3
"""Cut partitions out of the eMMC image and unpack an Android boot image.

    python emmc_carve.py <emmc-user.img> <out dir> [partition names...]

Writes <out dir>/<name>.img for each named partition (default: misc uboot_a
boot_a system_a cache userdata extra; never idme unless named). For boot_a
and boot_b also writes the kernel, the ramdisk and a text file with the
header fields. Reads the image only.
"""
import os
import struct
import sys

img_path, out_dir = sys.argv[1:3]
want = sys.argv[3:] or ["misc", "uboot_a", "boot_a", "system_a", "cache", "userdata", "extra"]
os.makedirs(out_dir, exist_ok=True)
f = open(img_path, "rb")
f.seek(512)
hdr = f.read(92)
ent_lba, n_ent, ent_size = struct.unpack("<QII", hdr[72:88])
f.seek(ent_lba * 512)
ents = f.read(n_ent * ent_size)
parts = {}
for i in range(n_ent):
    e = ents[i * ent_size:(i + 1) * ent_size]
    if any(e[:16]):
        s, t = struct.unpack("<QQ", e[32:48])
        parts[e[56:128].decode("utf-16le").rstrip("\0")] = (s, t)


def unpack_boot(name, path):
    d = open(path, "rb").read()
    if d[:8] != b"ANDROID!":
        return
    (ksz, kaddr, rsz, raddr, ssz, saddr, tags, page, dtsz, osver) = struct.unpack("<10I", d[8:48])
    board = d[48:64].rstrip(b"\0").decode("ascii", "replace")
    cmdline = d[64:576].rstrip(b"\0").decode("ascii", "replace")
    extra = d[608:1632].rstrip(b"\0").decode("ascii", "replace")
    pages = lambda n: (n + page - 1) // page * page
    koff = page
    roff = koff + pages(ksz)
    soff = roff + pages(rsz)
    end = soff + pages(ssz) + pages(dtsz)
    open(os.path.join(out_dir, name + "-kernel.bin"), "wb").write(d[koff:koff + ksz])
    open(os.path.join(out_dir, name + "-ramdisk.bin"), "wb").write(d[roff:roff + rsz])
    if ssz:
        open(os.path.join(out_dir, name + "-second.bin"), "wb").write(d[soff:soff + ssz])
    tail = d[end:end + 0x4000]
    info = [
        f"kernel   {ksz} bytes, load 0x{kaddr:08x}, starts {d[koff:koff + 8].hex()}",
        f"ramdisk  {rsz} bytes, load 0x{raddr:08x}, starts {d[roff:roff + 8].hex()}",
        f"second   {ssz} bytes, load 0x{saddr:08x}",
        f"tags 0x{tags:08x}, page {page}, word at 0x28: {dtsz}, os_version 0x{osver:08x}",
        f"board    {board!r}",
        f"cmdline  {cmdline!r}",
        f"extra    {extra!r}",
        f"image ends at {end}; next bytes {'all zero' if not any(tail) else tail[:32].hex()}",
    ]
    open(os.path.join(out_dir, name + "-header.txt"), "w").write("\n".join(info) + "\n")
    print("\n".join("    " + l for l in info))


for name in want:
    if name not in parts:
        print("no partition called", name)
        continue
    s, t = parts[name]
    path = os.path.join(out_dir, name + ".img")
    f.seek(s * 512)
    left = (t - s + 1) * 512
    with open(path, "wb") as o:
        while left:
            b = f.read(min(left, 1 << 22))
            o.write(b)
            left -= len(b)
    print(f"{name}: {(t - s + 1) * 512} bytes -> {path}")
    if name.startswith("boot_"):
        unpack_boot(name, path)
