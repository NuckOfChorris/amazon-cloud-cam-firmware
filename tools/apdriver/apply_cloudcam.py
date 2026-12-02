"""Changes to MediaTek's MT7628 access point driver (4.0.1.3, the SDK's
out-of-tree package "mt7628-p4rev-120395") so that it can be built for the
Cloud Cam's kernel and can do no harm there.

The driver's source is MediaTek's and is not ours to publish: it is never in
this repository. This script holds only our changes. Run it in a fresh copy
of the source:

    python3 apply_cloudcam.py <directory with build/ and src/>

What it changes:

1. The driver can never write the flash chip. Its one write function becomes
   a line in the kernel log. (It would write its calibration table back to
   the "Factory" partition on some paths; on this camera any write to the
   NOR chip clears the chip's protection as a side effect.)
2. Warnings are not errors (the code is from 2015, the compiler is not), and
   the compiler may not merge byte stores into unaligned word stores (the
   fault that froze the first bootloader build's network code).
3. The helper modules directory that the build file names does not exist.
"""
import sys

root = sys.argv[1].rstrip("/") + "/"


def edit(rel, changes):
    path = root + rel
    s = open(path, encoding="latin-1").read()
    for a, b in changes:
        assert s.count(a) == 1, (rel, a[:60], s.count(a))
        s = s.replace(a, b)
    open(path, "w", encoding="latin-1").write(s)


FLAGS = ("-fno-store-merging -Wno-error -Wno-date-time -Wno-unused -Wno-misleading-indentation "
         "-Wno-address -Wno-array-bounds -Wno-stringop-overflow -Wno-stringop-truncation -Wno-format "
         "-Wno-parentheses -Wno-implicit-fallthrough -Wno-maybe-uninitialized -Wno-pointer-sign")

edit("build/Makefile", [
    (" -Werror", ""),
    ("obj-m+=$(SRC_DIR)/tools/plug_in/", ""),
    ("MODULE_FLAGS=$(EXTRA_CFLAGS)", "EXTRA_CFLAGS += " + FLAGS + "\nMODULE_FLAGS=$(EXTRA_CFLAGS)"),
])

path = root + "src/embedded/os/linux/rt_linux.c"
s = open(path, encoding="latin-1").read()
a = s.index("void RtmpFlashWrite(")
b = s.index("}", a) + 1
s = (s[:a]
     + "/* cloudcam: this build never writes the flash chip */\n"
     + "void RtmpFlashWrite(\n\tUCHAR * p,\n\tULONG a,\n\tULONG b)\n{\n"
     + "\tprintk(KERN_WARNING \"cloudcam: a flash write of %lu bytes was asked for and NOT done\\n\", b);\n"
     + "}"
     + s[b:])
for line in ("extern int ra_mtd_write_nm(char *name, loff_t to, size_t len, const u_char *buf);\n",
             "extern int ra_mtd_write(int num, loff_t to, size_t len, const u_char *buf);\n"):
    assert s.count(line) == 1, line
    s = s.replace(line, "")
open(path, "w", encoding="latin-1").write(s)
edit("src/embedded/include/os/rt_linux.h", [
    ("extern int ra_mtd_write(int num, loff_t to, size_t len, const u_char *buf);\n", ""),
])
print("patched")
