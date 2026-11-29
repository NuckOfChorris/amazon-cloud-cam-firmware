#!/usr/bin/env python3
"""Make a MIPS executable linked by GNU ld loadable by Android 5.1's linker.

    python3 fix_dynamic.py <elf file>

Bionic's MIPS linker writes the address of its debug structure into the
DT_DEBUG entry of the dynamic section without checking that the section is
writable. Android's own toolchain puts .dynamic in the writable segment; GNU
ld for MIPS puts it in the read-only one, so the write faults before main().
This renames the DT_DEBUG tag to an unused OS-specific tag, which the linker
skips. (The newer DT_MIPS_RLD_MAP_REL entry is unknown to it and skipped too.)
"""
import struct
import sys

path = sys.argv[1]
d = bytearray(open(path, "rb").read())
assert d[:4] == b"\x7fELF" and d[4] == 1 and d[5] == 1, "32-bit little-endian ELF expected"
phoff, = struct.unpack_from("<I", d, 28)
phentsize, phnum = struct.unpack_from("<HH", d, 42)
done = 0
for i in range(phnum):
    p_type, p_offset, _, _, p_filesz = struct.unpack_from("<IIIII", d, phoff + i * phentsize)
    if p_type != 2:  # PT_DYNAMIC
        continue
    for off in range(p_offset, p_offset + p_filesz, 8):
        tag, = struct.unpack_from("<i", d, off)
        if tag == 21:  # DT_DEBUG
            struct.pack_into("<I", d, off, 0x6000DEB0)
            done += 1
        if tag == 0:
            break
open(path, "wb").write(d)
print(f"{path}: {done} DT_DEBUG entr{'y' if done == 1 else 'ies'} renamed")
