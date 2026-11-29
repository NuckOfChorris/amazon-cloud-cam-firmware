# Building Amazon's U-Boot for the Cloud Cam

How the bootloader in `vendor/amazon-src-5.6.3.0/` was built on 26 Nov 2026. The build machine was a Raspberry Pi 3B+ running Debian 13 (aarch64) with Debian's MIPS cross compiler; everything needed to repeat the build is here.

## Source

Amazon's `platform.tar`, members under `bootable/bootloader/`, `external/libtomcrypt/` and `external/libtommath/`, unpacked on a Linux machine so the 13 symbolic links and the file permissions survive. The copy unpacked on Windows under `vendor/` has lost them and will not build.

Amazon's own script (`build_uboot_oss.sh`) downloads an Android GCC 4.8 that only runs on Intel Linux and builds the production configuration. It was not used.

## Tools

Debian 13 (trixie) packages: `gcc-mipsel-linux-gnu` (14.2.0), `binutils-mipsel-linux-gnu` (2.44), `u-boot-tools` (mkimage 2025.01), `device-tree-compiler`, `bc`, `bison`, `flex`, `libssl-dev`, `build-essential`.

## Changes to Amazon's source

`0001-bench-build.patch` is the complete difference from the published source, for the record. It is produced by these steps:

- One link flag: `--no-dynamic-linker` in `arch/mips/config.mk`. Without it the modern linker stops with `PHDR segment not covered by LOAD segment`. Every source file compiles unchanged, so Amazon's two configurations build with this alone.
- **One compiler flag, added 27 Nov 2026: `-fno-store-merging`** in `arch/mips/config.mk` (`PLATFORM_CPPFLAGS`). Without it the result compiles and starts but **cannot transmit on the network**: GCC 7 and later merge adjacent small stores into one 32-bit store, and this code uses structs that are not packed (`struct ip_udp_hdr`, `struct icmp_hdr`) at packet offsets that are 2 mod 4. In `net_set_ip_header()` and `ping_start()` that produced a `sw` to an unaligned address, which is an address error on MIPS; this U-Boot has no exception handler that prints, so it is a silent freeze. Found on the camera, confirmed in the disassembly, fixed and confirmed on the camera (`docs/reports/2026-11-27-first-start.md`). With the flag, 22 functions change; the rest of them write to aligned objects.
- `apply_bench.py <dir holding bootable/>`: the bench configuration. Adds the read-only storage switch (`include/bench_guard.h`, guards in `drivers/mmc/mmc_write.c`, `drivers/mmc/rpmb.c`, `drivers/mtd/spi/spi_flash.c`, the `storagewrite` command in `pie.c`), stops the debug variant rewriting the identity table (`ufbl-features/project/*.mk`), and writes `configs/pie_bench_defconfig` (debug configuration, trimmed, with `tftpput`).

## Build

`build.sh user`, `build.sh userdebug` or `build.sh bench` (paths inside assume `~/cloud-cam/src` and write to `~/cloud-cam/out-<config>`). About three minutes each on the Pi 3B+. Objects for `ufbl-features` land in a directory shared between configurations (`~/cloud-cam/ufbl-features`): delete it when switching configuration.

## Signing

`bench.its` describes the signed image; it copies the structure of Amazon's own. With the key directory holding `dev.key` and `dev.crt`, an empty key tree `ourkey.dtb`, `u-boot.bin` and `dummy-fdt.dtb` (the 332-byte placeholder taken from Amazon's image) beside it:

    mkimage -f bench.its -k keys -K ourkey.dtb -r bench.fit

Then on the PC: `python tools/make_nor_image.py <dump> ourkey.dtb bench.fit <output>` builds the chip image and runs all the checks. Debian's `u-boot-tools` has no `fit_check_sign`; `tools/fit_verify.py` does that job.

## Results, 26 Nov 2026

| Variant | `u-boot.bin` | Note |
|---|---|---|
| `user` | 365,872 bytes | Amazon's own December 2017 production binary on the camera is 383,476 bytes, so the same order of size from a different compiler and a source ten months newer |
| `userdebug` | 459,596 bytes | Too big for the NOR backup area as built: the whole signed image must fit in 458,752 bytes and the wrapper adds about 2.2 kB |
| `bench` | 427,000 bytes | Ours, first build (26 Nov, in `nor-bench-v1` on the chip). Signed image 429,184 bytes, fits with 29,568 to spare. **Cannot transmit on the network** (no `-fno-store-merging`) |
| `bench`, second build | 427,352 bytes | 27 Nov, with `-fno-store-merging`. SHA-256 `81f6f3fc...4b18bc`. Not on the chip. Proven from RAM in its 0x80800000 variant |

## Trying a build from RAM, without touching the chip

Used on 27 Nov 2026 because the build on the chip cannot fetch anything over the network and has no serial loader.

1. Build a copy linked at an address nothing has executed or cached since power-up: `make ... pie_bench_defconfig` into a new output folder, set `CONFIG_SYS_TEXT_BASE=0x80800000` in its `.config`, build. (The first-stage loader runs at 0x80000000, the normal build at 0x80020000, the early stack sits below 0x80400000, U-Boot relocates itself to the top of RAM.) The second stage does not reset the caches, so a build loaded over the address of the running one would execute stale instructions.
2. At the chip U-Boot's prompt: `python tools/ram_load.py COM8 <u-boot.bin> 80800000 --go` types it in through the uncached alias with `mw.l`, checks it with `crc32`, and starts it with `go 80800000`. 427 kB took 8 minutes at 115200 baud with no damaged line.
3. The new build sees the same "booted from the NOR backup" marker (a hardware register the first-stage loader set), so it also ends in fastboot and never starts Linux.

`u-boot.img` from the build is a plain image, not the signed FIT the first-stage loader wants. Amazon signs outside this tree. The signed FIT has to be made with `mkimage` from a description that copies the structure found on the chip (`docs/reports/2026-11-26-nor-read.md`).

## What the bootloader writes by itself, and what is still open

- **What this bootloader writes by itself, read 26 Nov 2026** (`board/mediatek/mt76x8/pie.c`, `shannon_spl.c`). Rules that follow for our image are in bold.
  - *One-time RPMB key programming* (`rpmb_key_program()`, `mmc_rpmb_set_key`, plus a write of the key into the NOR at 0x28000): only runs from `rpmb_initialise()` when the NOR holds no reference yet. This chip's reference is programmed, so it prints `RPMB already initialised` and writes nothing. The value at NOR 0x28000 is the eMMC's RPMB authentication key itself. **The region 0x28000 must be carried over unchanged**; without it the tamper check blocks the kernel and the RPMB can never be written again.
  - *Anti-rollback raise*: done by the first-stage loader (`shannon_spl.c` lines 205 and 471), which stays Amazon's. It raises the stored minimum when an image's version is higher. The camera logs `Image version 0: min version 0`. **Our FIT must say `version = <0>`**, or the loader raises a counter that cannot be lowered.
  - *Boot count*: `increment_boot_count()` writes the RPMB on every boot. Amazon's own bootloader does the same; nothing new.
  - *NOR write protection*: `handle_reboot_reason()` calls `spi_flash_protect()` when Linux reboots with the reason `protect-norspi`. On a chip we leave unprotected, Amazon's system may ask for exactly that, and with WP# grounded the lock could then only be undone by taking the chip off again. **Compile that call out of our build.**
  - *Factory reset*: when Linux reboots with that reason, the environment sector at NOR 0x40000 is erased and the three flag words are cleared. Only on request from Linux; harmless to the boot chain.
  - *Forced adb flags* on an engineering reading with the reset button held at power-up: writes `fos_flags` only.
  - Not read yet: `fastboot_bcb()`, and the debug build's extra start-up behaviour beyond the three-second boot delay.
- Done the same day: the bench configuration, the signing key, the signed image and the chip image with its checks (`docs/reports/2026-11-26-bench-image.md`).
- The binary is untested on hardware. A different compiler from the one Amazon used is a real source of risk; the recovery is taking the chip off again and writing the dump back.

## Builds 3 to 6, 27 Nov 2026

After `apply_bench.py` and the `-fno-store-merging` flag, apply in order `apply_bench3.py`, `apply_bench4.py`, `apply_bench5.py`, `apply_bench6.py` (each says what it changes and why; `docs/reports/2026-11-27-bench4-review.md` has the reviews behind them). `0001-bench-build.patch` is the complete result against Amazon's source. `build.sh` takes `OUTNAME=<name>` to choose the output folder (`OUTNAME=bench6 ./build.sh bench` writes `~/cloud-cam/out-bench6`). The sixth build is `dumps/bench6-u-boot.bin`: 427,884 bytes, prompt `bench6 # `, linked at 0x80020000, run from RAM on the camera on 27 Nov with `tools/boot_bench.py`. It has not been signed or written anywhere.
