#!/usr/bin/env python3
"""Make a signed update file for the camera from a boot image of ours.

    python update_sign.py keygen <private key file>
    python update_sign.py public <private key file>
    python update_sign.py header <private key file>      (native/update-key.h, to standard output)
    python update_sign.py sign <private key file> <boot image> <output .ccupdate> [<notes file> | none]
    python update_sign.py show <.ccupdate> [<public key hex>]

The camera installs an update only if it is signed with the key whose public
half is compiled into its updater (native/otad.c). The private key is made
once with "keygen" and lives in the backup folder beside the bootloader's
signing key (a folder outside the repository that is itself backed up); it is never
put in git, never printed, and never leaves this PC. "keygen" refuses to
write over an existing file.

The update file:

    bytes   0..15    "CLOUDCAM-UPDATE1"
    bytes  16..79    Ed25519 signature of the 256 bytes that follow
    bytes  80..335   the manifest, text, padded with zero bytes:
                         name=<the image's name, as in its header>
                         version=<the release's number, from 1.0 on; last>
                         size=<bytes of the image>
                         sha512=<of the image, hexadecimal>
    bytes 336..      the boot image, exactly as tools/make_bootimg.py wrote it
    after the image  optionally "\nCLOUDCAM-NOTES1\n" and the release's notes
                     as text (UTF-8, at most 16 kB)

The notes are for whoever is offered the file (Home Assistant shows them
before an update). They are NOT signed and NOT for the camera: whoever
sends the file to a camera sends the header and the image and stops there
(tools/update_send.py and the integration both do; the camera's updater
takes a file of exactly that length and no other). "sign" takes them from
the part of CHANGELOG.md (beside this repository's tools directory) that is
headed "## <release number>", or from the file given; "none" leaves them
out.

"sign" refuses anything the camera's bootloader (ninth build) would not
start, so that a signature is only ever put under an image that can run:
Android boot header, a name starting with "bench", 4 kB pages, the kernel's
address, no second stage, 1 to 12 MB, exactly as long as the header says,
the SHA-1 of kernel and ramdisk as in the header, and a kernel command line
that does not name the NOR chip's partitions (the hard rule of this
project). The camera's updater checks the same again, but for the SHA-1.

The camera also refuses an image whose number (the digits after "bench" in
its name, which is inside what is signed) is lower than that of the image it
is running, unless its button was pressed in the last five minutes
(native/otad.c, step 3a). So the names have to count upwards; a name
without a number counts as older than every numbered one.

Needs the Python package "cryptography".
"""
import gzip
import hashlib
import os
import struct
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

MAGIC = b"CLOUDCAM-UPDATE1"
MANIFEST = 256
HEADER = len(MAGIC) + 64 + MANIFEST
NOTES_MARK = b"\nCLOUDCAM-NOTES1\n"
NOTES_MAX = 16384


def notes_for(release, given):
    """The release's notes as bytes, or b"": from the file given, or from CHANGELOG.md's part for this release."""
    if given == "none":
        return b""
    if given:
        text = open(given, encoding="utf-8").read().strip()
    else:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "CHANGELOG.md")
        if not release or not os.path.exists(path):
            return b""
        lines = open(path, encoding="utf-8").read().splitlines()
        if "## " + release not in lines:
            return b""
        start = lines.index("## " + release) + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
        text = "\n".join(lines[start:end]).strip()
    blob = text.encode("utf-8")
    if len(blob) > NOTES_MAX:
        sys.exit("STOP: the notes are longer than %d bytes" % NOTES_MAX)
    return blob


def load(path):
    return serialization.load_pem_private_key(open(path, "rb").read(), password=None)


def public_hex(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def refuse_unless_startable(img):
    """The checks of bench_load_slot_once() in tools/uboot-build/apply_bench9.py."""
    if img[:8] != b"ANDROID!" or not img[48:64].startswith(b"bench"):
        sys.exit("STOP: not a boot image of ours (header name does not start with bench)")
    name = img[48:64].split(b"\0")[0]
    if not 6 <= len(name) <= 15 or not all(33 <= c < 127 and c not in b'"\\' for c in name):
        sys.exit("STOP: the image's name must be 6 to 15 plain characters")
    ksz, kaddr, rsz, _raddr, ssz, _saddr, _tags, page = struct.unpack_from("<8I", img, 8)
    pages = lambda n: (n + 4095) // 4096 * 4096
    if (page != 4096 or ssz != 0 or kaddr != 0x80b00000 or not 0 < ksz <= 8 << 20 or not 0 < rsz <= 8 << 20
            or len(img) != 4096 + pages(ksz) + pages(rsz) + 8192 or not 1 << 20 <= len(img) <= 12 << 20):
        sys.exit("STOP: the image's header is not as tools/make_bootimg.py writes it (sizes, page, kernel address)")
    kernel = img[4096:4096 + ksz]
    ramdisk = img[4096 + pages(ksz):4096 + pages(ksz) + rsz]
    want = hashlib.sha1(kernel + struct.pack("<I", ksz) + ramdisk + struct.pack("<I", rsz) + struct.pack("<I", 0)).digest()
    if img[576:596] != want:
        sys.exit("STOP: the image does not match the checksum in its header (damaged?)")
    # the hard rule of this project: no image whose kernel command line sets
    # the NOR chip's partitions. The kernel reads '-' and '_' as the same.
    for field in (img[64:64 + 512], img[608:608 + 1024]):
        if b"\0" not in field:
            sys.exit("STOP: the image's command line is not terminated")
        text = field.replace(b"-", b"_")
        if b"mtdparts" in text or b"pie_nor_spi" in text:
            sys.exit("STOP: the image's command line names the NOR chip's partitions")


def release_of(img):
    """The release's number in the image ("1.0": the file bench/release of its ramdisk), or None before 1.0."""
    ksz, _kaddr, rsz = struct.unpack_from("<3I", img, 8)
    start = 4096 + (ksz + 4095) // 4096 * 4096
    blob = gzip.decompress(img[start:start + rsz])
    p = 0
    while blob[p:p + 6] == b"070701":
        fields = [int(blob[p + 6 + 8 * i:p + 14 + 8 * i], 16) for i in range(13)]
        namesize, filesize = fields[11], fields[6]
        name = blob[p + 110:p + 110 + namesize - 1]
        p = (p + 110 + namesize + 3) & ~3
        if name == b"TRAILER!!!":
            break
        if name == b"bench/release":
            text = blob[p:p + filesize].decode("ascii").strip()
            if not 1 <= len(text) <= 20 or not all(c.isalnum() or c in ".-" for c in text):
                sys.exit("STOP: the image's release number is not plain text")
            return text
        p = (p + filesize + 3) & ~3
    return None


def main():
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "keygen":
        if os.path.exists(a[1]):
            sys.exit("STOP: that file exists; a key is made once")
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        with open(a[1], "xb") as f:
            f.write(pem)
        print("private key written (not shown). public key:", public_hex(key))
    elif len(a) == 2 and a[0] == "public":
        print(public_hex(load(a[1])))
    elif len(a) == 2 and a[0] == "header":
        pub = bytes.fromhex(public_hex(load(a[1])))
        print("/* The PUBLIC half of the owner's update key (Ed25519): what native/otad.c\n"
              " * checks an update's signature against. Made by tools/update_sign.py header.\n"
              " * The private half is not in this repository. */")
        for i in range(0, 32, 8):
            print("\t" + " ".join(f"0x{b:02x}," for b in pub[i:i + 8]))
    elif len(a) in (4, 5) and a[0] == "sign":
        key = load(a[1])
        img = open(a[2], "rb").read()
        refuse_unless_startable(img)
        name = img[48:64].split(b"\0")[0].decode("ascii")
        release = release_of(img)
        text = f"name={name}\nsize={len(img)}\nsha512={hashlib.sha512(img).hexdigest()}\n".encode("ascii")
        if release:
            # for whoever offers the file to its owner; the camera goes by the name
            text += f"version={release}\n".encode("ascii")
        if len(text) > MANIFEST:
            sys.exit("STOP: the manifest does not fit")
        manifest = text.ljust(MANIFEST, b"\0")
        notes = notes_for(release, a[4] if len(a) == 5 else None)
        out = MAGIC + key.sign(manifest) + manifest + img + (NOTES_MARK + notes if notes else b"")
        open(a[3], "wb").write(out)
        # what was written is what was meant, and its signature holds
        back = open(a[3], "rb").read()
        key.public_key().verify(back[16:80], back[80:HEADER])
        if back != out or hashlib.sha512(back[HEADER:HEADER + len(img)]).hexdigest().encode() not in back[80:HEADER]:
            os.remove(a[3])
            sys.exit("STOP: the update file did not read back as written")
        print(f"{a[3]}: update \"{name}\"{f', release {release}' if release else ''}, {len(out)} bytes ({len(img)} of image, "
              f"{len(notes)} of notes), signed with the key whose public half is {public_hex(key)}")
    elif len(a) in (2, 3) and a[0] == "show":
        blob = open(a[1], "rb").read()
        if blob[:16] != MAGIC or len(blob) < HEADER:
            sys.exit("not an update file")
        manifest = blob[80:HEADER]
        print(manifest.rstrip(b"\0").decode("ascii", "replace").strip())
        size = next((int(l[5:]) for l in manifest.split(b"\n") if l.startswith(b"size=") and l[5:].isdigit()), len(blob) - HEADER)
        print("image bytes present:", min(size, len(blob) - HEADER))
        tail = blob[HEADER + size:]
        if tail.startswith(NOTES_MARK):
            print("notes: %d bytes" % (len(tail) - len(NOTES_MARK)))
        elif tail:
            print("after the image: %d bytes that are not notes" % len(tail))
        if len(a) == 3:
            try:
                Ed25519PublicKey.from_public_bytes(bytes.fromhex(a[2])).verify(blob[16:80], manifest)
                print("signature: good for that public key")
            except Exception:  # noqa: BLE001
                print("signature: NOT good for that public key")
    else:
        sys.exit(__doc__)


main()
