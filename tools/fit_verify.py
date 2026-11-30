#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Check a signed U-Boot FIT image the way the camera's first-stage loader does.

    python fit_verify.py <fit image> <key device tree> [config name]

A pure-Python port of the checks in Amazon's U-Boot 2016.09 source
(common/image-sig.c fit_config_verify_required_sigs / fit_config_check_sig,
lib/libfdt/fdt_wip.c fdt_find_regions, lib/rsa/rsa-verify.c), so an image can
be tested against a key tree on the PC before anything is written to a chip.
Prints no key material. Exit status 0 only if every check passes.

The port is trusted because it accepts Amazon's own image with Amazon's own
key tree (both taken from the NOR dump) and rejects either with the wrong
partner.
"""
import hashlib
import struct
import sys

FDT_BEGIN_NODE, FDT_END_NODE, FDT_PROP, FDT_NOP, FDT_END = 1, 2, 3, 4, 9
SHA256_DIGESTINFO = bytes.fromhex("3031300d060960864801650304020105000420")


class Fdt:
    def __init__(self, blob):
        self.b = blob
        (magic, self.totalsize, self.off_struct, self.off_strings, _rsv, self.version, _lc, _cpu,
         self.size_strings, self.size_struct) = struct.unpack(">10I", blob[:40])
        if magic != 0xD00DFEED:
            raise ValueError("not a device tree")

    def string(self, off):
        s = self.off_strings + off
        return self.b[s:self.b.index(b"\0", s)].decode()

    def next_tag(self, offset):
        """offset is relative to the structure block. Returns (tag, next offset)."""
        p = self.off_struct + offset
        (tag,) = struct.unpack(">I", self.b[p:p + 4])
        p += 4
        if tag == FDT_BEGIN_NODE:
            p = self.b.index(b"\0", p) + 1
        elif tag == FDT_PROP:
            (ln,) = struct.unpack(">I", self.b[p:p + 4])
            p += 8 + ln
        p = (p + 3) & ~3
        return tag, p - self.off_struct

    def node_name(self, offset):
        p = self.off_struct + offset + 4
        return self.b[p:self.b.index(b"\0", p)].decode()

    def prop_at(self, offset):
        p = self.off_struct + offset + 4
        ln, nameoff = struct.unpack(">II", self.b[p:p + 8])
        return self.string(nameoff), self.b[p + 8:p + 8 + ln]

    def tree(self):
        """Nested dict: {'props': {name: bytes}, 'nodes': {name: dict}, 'order': [names]}."""
        root = None
        stack = []
        off = 0
        while True:
            tag, nxt = self.next_tag(off)
            if tag == FDT_BEGIN_NODE:
                node = {"props": {}, "nodes": {}, "order": []}
                if stack:
                    name = self.node_name(off)
                    stack[-1]["nodes"][name] = node
                    stack[-1]["order"].append(name)
                else:
                    root = node
                stack.append(node)
            elif tag == FDT_END_NODE:
                stack.pop()
            elif tag == FDT_PROP:
                name, val = self.prop_at(off)
                stack[-1]["props"][name] = val
            elif tag == FDT_END:
                return root
            off = nxt

    def find_regions(self, inc, exc_prop):
        """Port of fdt_find_regions(): list of (absolute offset, size)."""
        regions = []
        stack = [0] * 32
        path = ""
        nextoffset = 0
        start = -1
        depth = -1
        want = 0
        base = self.off_struct
        while True:
            include = 0
            offset = nextoffset
            tag, nextoffset = self.next_tag(offset)
            stop_at = nextoffset
            if tag == FDT_PROP:
                include = want >= 2
                stop_at = offset
                name, _ = self.prop_at(offset)
                if name in exc_prop:
                    include = 0
            elif tag == FDT_NOP:
                include = want >= 2
                stop_at = offset
            elif tag == FDT_BEGIN_NODE:
                depth += 1
                name = self.node_name(offset)
                if path != "/":
                    path += "/"
                path += name
                stack[depth] = want
                if want == 1:
                    stop_at = offset
                if path in inc:
                    want = 2
                elif want:
                    want -= 1
                else:
                    stop_at = offset
                include = want
            elif tag == FDT_END_NODE:
                include = want
                want = stack[depth]
                depth -= 1
                path = path[:path.rindex("/")] if "/" in path else ""
                if path == "" and depth >= 0:
                    path = "/"
            elif tag == FDT_END:
                include = 1
            if include and start == -1:
                if regions and offset == regions[-1][0] + regions[-1][1] - base:
                    start = regions.pop()[0] - base
                else:
                    start = offset
            if not include and start != -1:
                regions.append((base + start, stop_at - start))
                start = -1
            if tag == FDT_END:
                break
        if nextoffset != self.size_struct:
            raise ValueError("structure block layout is not what the header says")
        regions.append((base + start, nextoffset - start))
        return regions


def cstrings(b):
    return [s.decode() for s in b.split(b"\0")[:-1]]


def main():
    fit_path, key_path = sys.argv[1:3]
    conf_name = sys.argv[3] if len(sys.argv) > 3 else "pieconfig@1"
    fit_blob = open(fit_path, "rb").read()
    fit = Fdt(fit_blob)
    keys = Fdt(open(key_path, "rb").read()).tree()
    t = fit.tree()
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        ok &= bool(cond)
        print(("ok    " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail else ""))

    check("image is no larger than its header says", fit.totalsize <= len(fit_blob),
          f"header 0x{fit.totalsize:x}, file 0x{len(fit_blob):x}")
    conf = t["nodes"].get("configurations", {"nodes": {}})["nodes"].get(conf_name)
    check(f"configuration {conf_name} exists (the loader asks for it by name)", conf is not None)
    if conf is None:
        return 1
    kernel = conf["props"].get("kernel", b"\0").rstrip(b"\0").decode()
    img = t["nodes"]["images"]["nodes"].get(kernel)
    check(f"configuration names a kernel image that exists ({kernel})", img is not None)
    if img is None:
        return 1
    p = img["props"]
    s = lambda k: p.get(k, b"").rstrip(b"\0").decode()
    check("image type kernel, arch mips, os u_boot, no compression",
          (s("type"), s("arch"), s("os"), s("compression")) == ("kernel", "mips", "u_boot", "none"),
          f"{s('type')}, {s('arch')}, {s('os')}, {s('compression')}")
    load = struct.unpack(">I", p["load"])[0] if len(p.get("load", b"")) == 4 else None
    check("load address is 0x80020000", load == 0x80020000, hex(load) if load is not None else "missing")
    version = struct.unpack(">I", p["version"])[0] if len(p.get("version", b"")) == 4 else None
    check("version is 0 (a higher one raises the one-way anti-rollback counter)", version == 0,
          str(version))
    hash_nodes = [n for n in img["order"] if n.startswith("hash")]
    for hn in hash_nodes:
        h = img["nodes"][hn]["props"]
        algo = h.get("algo", b"").rstrip(b"\0").decode()
        good = algo == "sha256" and hashlib.sha256(p["data"]).digest() == h.get("value")
        check(f"image data matches its {algo} hash ({hn})", good, f"{len(p['data'])} bytes")
    check("image has at least one hash node", bool(hash_nodes))

    sig_names = [n for n in conf["order"] if n.startswith("signature")]
    check("configuration has a signature node", bool(sig_names))
    required = [(n, k["props"]) for n, k in keys["nodes"].get("signature", {"nodes": {}})["nodes"].items()
                if k["props"].get("required", b"").rstrip(b"\0") == b"conf"]
    check("key tree has a /signature node with a key required for configurations", bool(required),
          ", ".join(n for n, _ in required))
    # fit_config_verify_required_sigs: every required key must verify some signature node.
    for key_name, kp in required:
        nbits = struct.unpack(">I", kp["rsa,num-bits"])[0]
        n = int.from_bytes(kp["rsa,modulus"], "big")
        e = int.from_bytes(kp.get("rsa,exponent", b"\x00\x01\x00\x01"), "big")
        verified = False
        why = "no signature node"
        for sn in sig_names:
            sp = conf["nodes"][sn]["props"]
            algo = sp.get("algo", b"").rstrip(b"\0").decode()
            if algo != f"sha256,rsa{nbits}" or kp.get("algo", b"").rstrip(b"\0").decode() != algo:
                why = f"algorithm mismatch ({algo})"
                continue
            inc = cstrings(sp["hashed-nodes"])
            regions = fit.find_regions(inc, ["data"])
            if "hashed-strings" in sp:
                so, sl = struct.unpack(">II", sp["hashed-strings"])
                regions.append((fit.off_strings + so, sl))
            h = hashlib.sha256()
            for off, size in regions:
                h.update(fit_blob[off:off + size])
            sig = sp["value"]
            if len(sig) != nbits // 8:
                why = "signature length"
                continue
            m = pow(int.from_bytes(sig, "big"), e, n).to_bytes(nbits // 8, "big")
            want = b"\x00\x01" + b"\xff" * (nbits // 8 - 3 - len(SHA256_DIGESTINFO) - 32) + b"\x00" \
                + SHA256_DIGESTINFO + h.digest()
            if m == want:
                verified = True
                why = f"{sn}, {len(regions)} regions, hashed nodes: {', '.join(inc)}"
                # The loader only trusts what the signature covers.
                check("signature covers the configuration and the kernel image with its hash",
                      f"/configurations/{conf_name}" in inc and f"/images/{kernel}" in inc
                      and any(i.startswith(f"/images/{kernel}/hash") for i in inc))
                break
            why = "RSA check failed"
        check(f"signature verifies against required key {key_name} (exponent {e})", verified, why)
    print("RESULT:", "PASS, the first-stage loader's checks are met" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
