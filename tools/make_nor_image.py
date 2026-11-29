#!/usr/bin/env python3
"""Build the changed NOR image for the Cloud Cam from the dump.

    python make_nor_image.py <dump> <our key tree from mkimage -K> <signed FIT> <output>

Changes exactly two things in a copy of the dump and nothing else:

  1. In Amazon's key device tree at 0x20000, the four RSA number properties
     of the one key node are overwritten in place with ours. Every other
     byte of that tree (model, memory node, layout, padding) stays Amazon's,
     because the first-stage loader also uses this tree as its own
     configuration tree.
  2. The backup U-Boot area, 0x90000 to the end, is replaced by our signed
     image, padded with ff.

Then it proves the result: lists every differing byte range, checks the
regions that must not change, and runs the first-stage loader's signature
check (fit_verify) on the new pair and on the two wrong pairings.
Writes nothing to any chip. Prints no key material.
"""
import hashlib
import struct
import subprocess
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fit_verify import Fdt, FDT_BEGIN_NODE, FDT_END_NODE, FDT_PROP, FDT_END  # noqa: E402

KEY_OFF, KEY_AREA_END = 0x20000, 0x28000
UBOOT_OFF, SIZE = 0x90000, 0x100000
NUMBER_PROPS = ("rsa,r-squared", "rsa,modulus", "rsa,exponent", "rsa,n0-inverse")
SAME_PROPS = ("required", "algo", "rsa,num-bits", "key-name-hint")

dump_path, ourkey_path, fit_path, out_path = sys.argv[1:5]
dump = open(dump_path, "rb").read()
ourkey = open(ourkey_path, "rb").read()
fit = open(fit_path, "rb").read()
if len(dump) != SIZE:
    sys.exit("STOP: the dump is not 1 MiB")


def props_with_offsets(blob, base=0):
    """{node path: {prop name: (absolute value offset, length)}}"""
    f = Fdt(blob[base:])
    out, path, off = {}, [], 0
    while True:
        tag, nxt = f.next_tag(off)
        if tag == FDT_BEGIN_NODE:
            path.append(f.node_name(off))
            out["/".join(path) or "/"] = {}
        elif tag == FDT_END_NODE:
            path.pop()
        elif tag == FDT_PROP:
            name, val = f.prop_at(off)
            out["/".join(path) or "/"][name] = (base + f.off_struct + off + 12, len(val))
        elif tag == FDT_END:
            return out, f.totalsize
        off = nxt


theirs, their_size = props_with_offsets(dump, KEY_OFF)
ours, _ = props_with_offsets(ourkey)
their_keys = [p for p in theirs if p.startswith("/signature/key-")]
our_keys = [p for p in ours if p.startswith("/signature/key-")]
if len(their_keys) != 1 or len(our_keys) != 1:
    sys.exit(f"STOP: expected one key node each, found {their_keys} and {our_keys}")
tk, ok_ = theirs[their_keys[0]], ours[our_keys[0]]
print(f"Amazon key node {their_keys[0]}, ours {our_keys[0]}; Amazon key tree is 0x{their_size:x} bytes")
if set(tk) != set(ok_):
    sys.exit(f"STOP: the two key nodes have different properties: {sorted(set(tk) ^ set(ok_))}")

img = bytearray(dump)
for name in SAME_PROPS:
    a = dump[tk[name][0]:tk[name][0] + tk[name][1]]
    b = ourkey[ok_[name][0]:ok_[name][0] + ok_[name][1]]
    if a != b:
        sys.exit(f"STOP: property {name} differs between Amazon's key node and ours")
for name in NUMBER_PROPS:
    (to, tl), (oo, ol) = tk[name], ok_[name]
    if tl != ol:
        sys.exit(f"STOP: property {name} is {tl} bytes in Amazon's tree and {ol} in ours")
    img[to:to + tl] = ourkey[oo:oo + ol]
    print(f"  replaced {name}: {tl} bytes at 0x{to:06x}")

if len(fit) > SIZE - UBOOT_OFF:
    sys.exit(f"STOP: signed image is {len(fit)} bytes, the area holds {SIZE - UBOOT_OFF}")
img[UBOOT_OFF:SIZE] = fit + b"\xff" * (SIZE - UBOOT_OFF - len(fit))
print(f"  backup U-Boot area: our image {len(fit)} bytes, {SIZE - UBOOT_OFF - len(fit)} bytes spare")
img = bytes(img)
open(out_path, "wb").write(img)

# --- prove it ---
ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("ok    " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail else ""))


ranges, start = [], None
for i in range(SIZE + 1):
    d = i < SIZE and img[i] != dump[i]
    if d and start is None:
        start = i
    if not d and start is not None:
        ranges.append((start, i))
        start = None
print("\nDiffering byte ranges, new image against the dump:")
allowed = sorted(tk[n] for n in NUMBER_PROPS)
for a, b in ranges[:12]:
    print(f"  0x{a:06x} to 0x{b:06x} ({b - a} bytes)")
if len(ranges) > 12:
    print(f"  ... {len(ranges)} ranges in all")
outside = [(a, b) for a, b in ranges
           if not (a >= UBOOT_OFF or any(a >= o and b <= o + ln for o, ln in allowed))]
check("every difference is inside the four key numbers or the backup U-Boot area", not outside,
      f"{len(ranges)} ranges")
for name, lo, hi in (("first-stage loader 0x00000 to 0x20000", 0x0, 0x20000),
                     ("RPMB reference 0x28000 to 0x30000", 0x28000, 0x30000),
                     ("0x30000 to 0x80000 (fill and blank environment)", 0x30000, 0x80000),
                     ("factory data 0x80000 to 0x90000", 0x80000, 0x90000)):
    check(f"unchanged: {name}", img[lo:hi] == dump[lo:hi],
          "sha256 " + hashlib.sha256(img[lo:hi]).hexdigest()[:12])
check("key tree header and size unchanged", img[KEY_OFF:KEY_OFF + 40] == dump[KEY_OFF:KEY_OFF + 40])
check("rest of the key area after the tree unchanged",
      img[KEY_OFF + their_size:KEY_AREA_END] == dump[KEY_OFF + their_size:KEY_AREA_END])

tmp = out_path + ".parts"
os.makedirs(tmp, exist_ok=True)
parts = {
    "new-key.dtb": img[KEY_OFF:KEY_OFF + their_size],
    "new-uboot.fit": img[UBOOT_OFF:UBOOT_OFF + Fdt(img[UBOOT_OFF:]).totalsize],
    "amazon-key.dtb": dump[KEY_OFF:KEY_OFF + their_size],
    "amazon-uboot.fit": dump[UBOOT_OFF:UBOOT_OFF + Fdt(dump[UBOOT_OFF:]).totalsize],
}
for n, b in parts.items():
    open(os.path.join(tmp, n), "wb").write(b)
verify = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fit_verify.py")


def run(fitname, keyname):
    r = subprocess.run([sys.executable, "-I", verify, os.path.join(tmp, fitname), os.path.join(tmp, keyname)],
                       capture_output=True, text=True)
    return r.returncode == 0, r.stdout


print("\nFirst-stage loader's checks on our image with our key, both as they sit in the new image:")
good, text = run("new-uboot.fit", "new-key.dtb")
print("  " + text.strip().replace("\n", "\n  "))
check("our image is accepted with our key", good)
check("Amazon's image is accepted with Amazon's key (the verifier itself is sound)",
      run("amazon-uboot.fit", "amazon-key.dtb")[0])
check("our image is REJECTED with Amazon's key", not run("new-uboot.fit", "amazon-key.dtb")[0])
check("Amazon's image is REJECTED with our key", not run("amazon-uboot.fit", "new-key.dtb")[0])

print(f"\nnew image: {out_path}  sha256 {hashlib.sha256(img).hexdigest()}")
print("RESULT:", "PASS" if ok else "FAIL, do not write this image")
sys.exit(0 if ok else 1)
