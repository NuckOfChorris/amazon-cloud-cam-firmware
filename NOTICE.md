# Licences and origins

Unless a file or the table below says otherwise, the contents of this repository are Copyright (c) 2026 NuckOfChorris and licensed under the MIT licence in [LICENSE](LICENSE).

A few files are derived from U-Boot and carry U-Boot's licence, the GNU General Public License version 2 or any later version. Each of them says so in its first lines (`SPDX-License-Identifier: GPL-2.0-or-later`), and the licence's text is in [LICENSES/GPL-2.0-or-later.txt](LICENSES/GPL-2.0-or-later.txt).

| Files | Origin | Licence |
|---|---|---|
| `tools/uboot-build/0001-bench-build.patch`, `tools/uboot-build/apply_bench*.py`, `tools/uboot-build/bench.its` | Our changes to the U-Boot source that Amazon published for this camera. The patch contains lines of that source as context, and the scripts contain the lines they match on and the C code they insert | **GPL-2.0-or-later**, as U-Boot itself (see `tools/uboot-build/LICENCE.md`). Not MIT |
| `tools/fit_verify.py` | A Python port of the signature check in U-Boot's `common/image-sig.c`, `lib/rsa/rsa-verify.c` and `lib/libfdt` | **GPL-2.0-or-later**, as the code it follows. Not MIT |
| `native/third-party/tweetnacl/` | TweetNaCl 20140427, unchanged (checksums and source in its `README.txt`) | Public domain |
| `native/dropbear/` | Our build options and a small compatibility file for building Dropbear SSH for the camera. Dropbear itself is fetched by the build script and is not in this repository | Ours: MIT. Dropbear: its own MIT-style licence |
| `native/bionic_crt.h` | Start-up code for programs linked against the camera's own C library, written after the shape of Android's `crtbegin` | Ours: MIT |
| `native/common.h` | Includes an MD5 implementation written from RFC 1321 | Ours: MIT |
| `tools/make_bootimg.py` | Ours. To rewrite the stock ramdisk it matches on short lines of the stock start-up scripts (service definitions), which therefore appear in it as match strings | Ours: MIT. The matched lines are quoted only as far as needed to find them |

## What is not in this repository

- No firmware image, flash dump, update file or other binary. Boot images contain Amazon's kernel and parts of Amazon's ramdisk; they are built by each owner from their own camera's stock firmware and are not redistributed here.
- None of Amazon's or GEO Semiconductor's libraries, source or configuration files. Some programs declare the prototypes of functions in libraries that are already on the camera (GStreamer, GLib, and the video chip's utility library), worked out from their export tables, and call them there.
- No key. The bootloader signing key and the update key are made by each owner and kept outside any repository.

## Building distributes other people's code

Nothing in this repository is a binary. If you distribute what you build, other licences apply to it: the statically linked programs contain the GNU C Library (LGPL), a built bootloader is U-Boot (GPL), and a boot image contains Amazon's kernel (GPL) and files from Amazon's ramdisk (not redistributable). The simple rule: publish source and tools, not images.

## Trademarks

"Amazon" and "Cloud Cam" are trademarks of their owner. This project is not affiliated with, endorsed by or supported by Amazon.
