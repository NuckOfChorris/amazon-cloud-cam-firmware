"""Try a list of fastboot command names and print only the ones the device knows.

    python fastboot_sweep.py --src <PC address> [--prefix "oem "] [--words file | word ...]

Names that look like writes are skipped (see fastboot_udp.looks_like_write).
A reply of "unknown command" / "unknown oem command" / "Variable not
implemented" counts as not known.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fastboot_udp import Fastboot, looks_like_write  # noqa: E402

argv = sys.argv[1:]


def opt(name, default):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


src = opt("--src", None)
prefix = opt("--prefix", "oem ")
words_file = opt("--words", None)
words = list(argv)
if words_file:
    words += [w.strip() for w in open(words_file, encoding="utf-8") if w.strip() and not w.startswith("#")]

fb = Fastboot(src=src)
fb.connect()
known, skipped, tried = [], [], 0
for w in dict.fromkeys(words):
    cmd = prefix + w
    if looks_like_write(cmd):
        skipped.append(w)
        continue
    tried += 1
    try:
        lines = fb.command(cmd)
    except Exception as e:
        print(f"{cmd!r}: {type(e).__name__}: {e}")
        try:
            fb.connect()
        except Exception:
            print("lost the device")
            break
        continue
    last = lines[-1]
    boring = last[0] == "FAIL" and any(t in last[1] for t in ("unknown", "not implemented"))
    if not boring:
        known.append(cmd)
        for kind, body in lines:
            print(f"{cmd:34s} {kind} {body}")
print(f"tried {tried}, known {len(known)}, skipped as write-like {len(skipped)}: {' '.join(skipped)}")
