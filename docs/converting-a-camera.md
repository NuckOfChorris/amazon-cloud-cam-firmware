# Converting a Cloud Cam PB04JL to this firmware

This is the procedure for taking an untouched Amazon Cloud Cam (model PB04JL) from stock to this firmware. It is written from the record of **one** converted camera. No second camera has been converted yet.

Where the record does not give enough to write a step with confidence, the step is written as far as known and marked **GAP:**. Do not fill a gap by guessing on a camera you care about. All gaps are listed again at the end.

Background and reasons are in [writeup.md](writeup.md). Pads, pinouts and partition tables are in [hardware.md](hardware.md).

This is work on your own hardware. It needs the camera opened, a chip taken off the board and put back, and it can leave the camera unable to start.

## Contents

- [The idea in short](#the-idea-in-short)
- [What must never be done](#what-must-never-be-done)
- [What is per camera and what is reused](#what-is-per-camera-and-what-is-reused)
- [Tools and parts](#tools-and-parts)
- [Part A: preparation, once for all cameras](#part-a-preparation-once-for-all-cameras)
- [Part B: each camera](#part-b-each-camera)
- [Recovering from mistakes](#recovering-from-mistakes)
- [List of gaps](#list-of-gaps)

## The idea in short

1. The camera's processor runs whatever is in the first 128 KB of the 1 MB NOR chip. That first-stage loader checks the bootloader's signature against a public key stored in the same chip.
2. With the chip off the board, the key is replaced with ours and a bootloader of ours is put in the chip's backup area.
3. From that bootloader the whole eMMC is copied out, our Linux image is tried from RAM, and then our bootloader and our image are written to the eMMC.
4. After that the camera starts by itself, and later firmware goes in over the network.

There is no software-only route. The chip has to come off once per camera.

## What must never be done

Read this list before touching anything. The reasons are in [writeup.md](writeup.md#safety-rules-and-the-reasons-behind-them).

| Never | Why |
|---|---|
| Load pad 5B, or put anything on it except the serial adapter's receive input | It is a boot strap pin |
| Send a bare Enter to a bootloader prompt | It repeats the last command. Use Ctrl-C for a fresh prompt |
| Start Amazon's boot image on a camera whose NOR holds our key: not from `boot_a`, not from `boot_b`, not from RAM | Its ramdisk rewrites the backup bootloader in the NOR. Nothing would start afterwards |
| `go` to anything except a bootloader of ours that was just loaded and checked by checksum | `go` bypasses every check |
| On the stock bootloader: `flash:`, `erase:`, `set_active:`, or a command-name sweep without a prefix | `flash` and `erase` are open on a locked unit and there is no backup yet |
| Write anything before a verified copy of that chip exists off the device | There is no other way back |
| `mmc erase` | No undo, and not needed |
| Read or write the main eMMC area without `mmc dev 0 0` first | Another area may be selected. The same block numbers there are the identity store |
| Set NOR write protection (`sf protect lock`) | WP# is grounded on the board. The lock could not be undone without taking the chip off |
| Write the NOR below 0x90000 from the bootloader | The loader, the key, the per-unit reference at 0x28000 and the factory data have no second copy |
| Change the bootloader FIT's `version` from 0 | The first-stage loader raises a stored minimum that cannot be lowered |
| `reboot` with an argument on the camera | `recovery` and `wipe-userdata` format `/data` |
| Leave a slot on trial while the installed bootloader is older than the ninth build | The eighth build does not count tries. With an image that restarts on a failed trial that is an endless loop |
| Write a slot priority of 0 | The first-stage loader then skips the second bootloader copy |
| Put a dump, a key, a serial number or a hardware address into a repository or a chat | They identify and unlock the unit |
| Power-cycle with the serial adapter still plugged in | The eMMC may not reset. Unplug camera and adapter, wait 20 to 30 s, adapter first, then camera |

## What is per camera and what is reused

| Artefact | Per camera or reused | Note |
|---|---|---|
| NOR dump | **Per camera** | Holds that unit's first-stage loader copy, the reference value at 0x28000 that ties the chip to that unit's eMMC, and the Wi-Fi calibration ("Factory" data). Secret |
| NOR image to write | **Per camera** | Built from that camera's own dump by `tools/make_nor_image.py`. Never write one camera's NOR image to another camera |
| eMMC dump | **Per camera** | Holds the identity store (serial number, hardware addresses, unlock code, calibration) and the former owner's data. Secret |
| Unit name, ID, Ethernet address | Per camera, automatic | Derived at run time from the unit's own identity store. Nothing to set |
| Light sensor calibration | Per camera, automatic | Read at run time from the identity store |
| SSH host key | Per camera, automatic | Made on the camera at its first start |
| Login for stream and control service | Per camera | Given by claiming from Home Assistant or by `tools/stream_password.py` |
| Settings | Per camera | Files on the camera |
| Bootloader source changes (`tools/uboot-build/`) | Reused | |
| Bootloader signing key pair and its key tree (`ourkey.dtb`) | Reused | Every converted camera gets the same public key numbers in its NOR. Keep the private key outside the repository |
| Signed bootloader files (eighth build for the NOR, ninth build for the eMMC) | Reused | They carry nothing of a unit |
| Update signing key | Reused | Its public half is compiled into the updater in the image. Keep the private half outside the repository |
| SSH key pair for administration | Reused | The public half is in the image |
| Our programs (`native/`) and tools (`tools/`) | Reused | |
| Linux image (`boot-benchNN.img`) and update files | **GAP:** see below | |

**GAP:** The record does not say whether one Linux image serves several cameras. The image is made from a camera's own `boot_a` (Amazon's kernel, byte for byte, plus our changed ramdisk). By design it holds nothing unit-specific: name, addresses and calibration are read at run time, the host key is made on the camera, and no login is in it. So an image built from one camera's dump should serve any camera that holds the same Amazon firmware version. That has not been tested. Until it has, build the image from each camera's own dump and compare the results.

## Tools and parts

| Item | Note |
|---|---|
| USB serial adapter, 3.3 V logic | A CH343 was used |
| 1 k resistor | In series with the adapter's transmit line |
| 10/100 Ethernet transformer and an RJ45 socket | A socket with built-in magnetics from a dead router works. Plus 100 nF capacitors for the centre taps |
| Fine wire and a fine soldering iron | For the test pads |
| A way to remove and refit a leadless 8-pad chip | The record does not say how it was done |
| Raspberry Pi with the 40-pin header | Reads and writes the NOR chip over SPI. A Pi 3B+ with Debian 13 was used. It also served as the build machine |
| 100 nF capacitor, wires under 10 cm | For the chip jig |
| Multimeter | For the checks before power. An oscilloscope was used during the investigation; this procedure does not call for one |
| PC with Python 3, `pyserial`, and `cryptography` | Runs the tools. A wired Ethernet port set to automatic addressing, connected only to the camera |
| The camera's own power supply | A PC's USB port was used throughout. Another supply was not tested |

On the PC, a firewall rule has to let UDP port 69 in from the camera's address while images are moved. The bootloader fetches and sends files by TFTP.

## Part A: preparation, once for all cameras

### A1. Get the source

Amazon's open-source release for the camera: `Cloud_Cam_src-5.6.3.0-20190522.tar.bz2`. The link is in [writeup.md](writeup.md#sources). From its `platform.tar` you need the members under `bootable/bootloader/`, `external/libtomcrypt/` and `external/libtommath/`.

Unpack it **on Linux**. A copy unpacked on Windows loses 13 symbolic links and will not build.

### A2. Build tools

Debian 13 packages: `gcc-mipsel-linux-gnu` (14.2), `binutils-mipsel-linux-gnu`, `u-boot-tools`, `device-tree-compiler`, `bc`, `bison`, `flex`, `libssl-dev`, `build-essential`.

### A3. Build the bootloaders

The changes to Amazon's source are in `tools/uboot-build/`:

- `0001-bench-build.patch` is the complete difference from Amazon's source for the **ninth** build.
- The scripts `apply_bench.py`, then `apply_bench3.py` to `apply_bench9.py`, make the same changes one build at a time. Each script says what it changes and why, and stops if an edit does not match exactly once. There is no script for the second build: it was the compiler flag below and nothing else.

Two flags in `arch/mips/config.mk` matter with a modern compiler. They are in the patch. With the scripts they are added by hand:

- `--no-dynamic-linker` at link time, or the link fails.
- `-fno-store-merging`, or the bootloader **cannot transmit on the network** and freezes silently on the first packet.

Then `build.sh bench`. A build takes about three minutes on a Pi 3B+.

You need two builds: the **eighth** (prompt `bench8 # `; the scripts up to `apply_bench8.py`) for the NOR chip, and the **ninth** (prompt `boot9 # `) for the eMMC. Both are linked at 0x80020000.

**Since this procedure was recorded**, the first camera's eMMC got a **tenth** build (`apply_bench10.py`, prompt `boot10 # `): the ninth with the hardware watchdog left armed for a minute across the jump to Linux. It was installed over the ninth by steps 6 to 10 below. Going straight from the eighth to the tenth on a new camera should work the same way and was not done.

**GAP:** The builds were made one after another in a single working tree. Rebuilding the eighth or the ninth from a fresh copy of Amazon's source, by the patch or by the scripts, is not recorded as done. Check that the tree you build shows the expected prompt and the start-up line `BENCH: NOR chip is passed to the kernel as read-only` before you sign anything. If the signed files of the first camera were kept, reuse them instead.

### A4. Make the bootloader signing key and sign

The first-stage loader wants a FIT image signed with RSA-2048 and SHA-256. `tools/uboot-build/bench.its` describes it. It copies the structure of Amazon's own image, with `version = <0>` and the configuration name `pieconfig@1`.

With a key directory holding `dev.key` and `dev.crt`, an empty key tree `ourkey.dtb`, the built `u-boot.bin` and the 332-byte placeholder device tree `dummy-fdt.dtb` taken from Amazon's image:

```
mkimage -f bench.its -k <key dir> -K ourkey.dtb -r <output>.fit
```

`ourkey.dtb` then holds the public key numbers. Keep it: every camera's NOR image is built with it.

**GAP:** The command that made the key pair (`dev.key`, `dev.crt`) is not in the record. It is an RSA-2048 key with exponent 65537 and a certificate for `mkimage`.

For the eMMC bootloader partitions the signed file is padded with zeros to 1 MiB.

Check each signed file with `tools/fit_verify.py <fit> <key tree>`. It runs the first-stage loader's own checks. For a first camera, also check that it accepts Amazon's image with Amazon's key tree from the dump: that proves the port.

### A5. Make the other keys

| Key | How | Where the public half goes |
|---|---|---|
| Update signing key | `python tools/update_sign.py keygen <private key file>`, then `... header <private key file>` | `native/update-key.h`, compiled into the updater |
| SSH key for administration | An Ed25519 key pair made with your SSH client | `authorized_keys` in the directory given to `tools/make_bootimg.py` |

### A6. Build the programs for the camera

`native/build.sh` on the build machine builds our programs with Debian's MIPS cross compiler, each by itself and, from release 1.7, all the static ones once more as one file, `multi` (with `multi-list.h`, the list of what is in it). Put both into the directory given to `tools/make_bootimg.py`: the image then holds `multi` and a link to it for each program, and is a third smaller. Without `multi` the image is built from the single programs. Two of them (`gstrun`, `geoboot`) link against Amazon's libraries, so the script needs the extracted `/system` of a camera. That only exists after step B9 of the first camera.

`native/dropbear/build-dropbear.sh` builds the SSH server from Debian's source package for Dropbear 2025.89 and checks the tarball's checksum first.

## Part B: each camera

Keep a log of every step. Capture the console to a place that is not in a repository: from step B6 on it prints the serial number and hardware addresses.

### B1. Open the camera and wire the console

**GAP:** The record has photos of the opened board but no written steps for opening the housing or removing the shield lids. The microphone is a capsule on a lead with a plug, and the speaker sits in the back cover on two spring contacts. Both come apart from the board when the camera is opened.

Photos of the opened camera: [the board in its housing, back cover and speaker beside it](photos/housing-back-cover.jpg), [front of the board with the shield lid off](photos/board-front.jpg), [back of the board](photos/board-back.jpg).

The ten test pads are on the front face of the board under a foam strip. See [hardware.md](hardware.md#test-pads) and [the photo with the corner pads named](photos/test-pads.jpg).

| Camera pad | Goes to |
|---|---|
| 2A (ground) | Adapter ground |
| 5B (console transmit) | Adapter receive. Nothing else |
| 5A (console receive) | Adapter transmit, through 1 k |

Settings: 115200 baud, 8N1, 3.3 V.

**Check:** with the camera unpowered, no short between neighbouring pads.

### B2. Listen to a stock start

Start the listen-only logger, then power the camera:

```
python tools/serial_log.py <PORT> 60
```

**Check:** about five seconds of text, ending after `Loading Kernel Image ... OK`. Note these lines, because later steps depend on them:

| Line | Expected on the first camera | If different |
|---|---|---|
| `U-Boot SPL 2016.09-rc1-... (Sep 08 2017 ...)` | That build | **GAP:** another first-stage loader build is not covered by the record |
| `read misc: 000360 42424100 008e8f01` and `active_slot is 0` | Slot a preferred, both slots marked successful | **GAP:** a unit whose active slot is b is not covered. The image we build comes from `boot_a` and expects `system_a` |
| `sha256,rsa2048:pie+ OK` | The stock bootloader verified with the stock key | |
| `Image version N: min version M`, if printed | Both 0 | **GAP:** a stored minimum above 0 is not covered. Our FIT says version 0 and must not be raised without thought |

Do not go on to fastboot experiments. They are not needed for a conversion.

### B3. Take the NOR chip off and read it

Before the chip comes off, mark its pin 1 corner so that the mark is visible from both faces, and photograph it on the board. The chip is U703 on the back, marked `V80X` ([where it is](photos/u703-location.jpg), [its marking and pin 1 dot](photos/u703-marking.jpg)). A second build of the board has a Winbond W25Q80 there instead; see [hardware.md](hardware.md#a-second-build-of-the-board).

Wire it to the Pi's SPI0 port with the Pi powered off:

| Chip pin | Name | Pi header pin |
|---|---|---|
| 1 | CS# | 24 (CE0) |
| 2 | SO | 21 (MISO) |
| 3 | WP# | 17 (3.3 V) |
| 4 | GND | 25 (ground) |
| 5 | SI | 19 (MOSI) |
| 6 | SCLK | 23 (SCLK) |
| 7 | HOLD# | 17 (3.3 V) |
| 8 | VCC | 17 (3.3 V) |

- 3.3 V only. Header pins 2 and 4 are 5 V: stay away from them.
- 100 nF between chip pins 8 and 4, close to the chip.
- Wired upside down, the pin layout is mirrored.

**Check before power:** continuity from each header pin to its chip pad, measured at the pad. No continuity between neighbouring pads except 7 to 8. Not a short between header pins 17 and 25. Then power the Pi and measure 3.3 V across chip pins 8 and 4.

On the Pi, with SPI switched on and `python3-spidev` installed:

```
python3 nor_read.py nor-<unit> 3 500000
```

The script sends only read commands.

**Check:**

- Identification `c2 23 14`.
- Three passes with the same SHA-256.
- The four `ok` lines: loader not blank, key tree at 0x20000, factory data at 0x80000, backup U-Boot at 0x90000.
- Write down the status register (`0x8c` on the first camera) and the configuration register (`0x08`).

If the identification is `ff ff ff` or `00 00 00`: no power, no ground, an open wire, or the chip is rotated. If passes differ: reflow, shorten the wires, lower the speed to 100000. If a `CHECK` line appears: stop.

Copy the dump off the Pi to a safe place outside any repository and confirm its checksum there. **This file is the only way back to a stock camera.**

### B4. Build the new chip image

On the PC:

```
python tools/make_nor_image.py <this unit's dump> ourkey.dtb <signed eighth build>.fit <output image>
```

It changes exactly two things in a copy of the dump: the RSA numbers of the one key node at 0x20000, and the backup area from 0x90000. It then lists every differing byte range, checks the regions that must not change, and runs the loader's signature check on the result and on the two wrong pairings.

**Check:** the tool reports every check passed. The differences lie only in the key numbers (515 bytes on the first camera) and the backup area. The loader, the value at 0x28000, the environment and the factory data are identical to the dump.

Use the **eighth** build here. It has a working network and goes to recovery when started from the NOR, which is what the next steps need. On the first camera the chip was first written with the first build and later updated in place to the eighth, so writing the eighth build on the jig as the first content of a fresh unit is the same end state reached by a shorter path. That shorter path was not run.

### B5. Write the chip and refit it

On the Pi jig, dry run first:

```
python3 nor_write.py <this unit's dump> <new image>
python3 nor_write.py <this unit's dump> <new image> --go
```

What it does: checks the identification, checks that the chip still holds the dump, clears the protection with a one-byte status write (possible here because WP# is tied high on the jig), erases and programs only the 4 kB sectors that differ, verifies each, then reads the whole chip three times.

**Check:** status register `0x00` afterwards, configuration register unchanged. Three full reads equal to the new image. Then run `nor_read.py` once more as an independent check.

Leave the protection off. Do not write the configuration register.

Refit the chip. Mind pin 1.

### B6. First start

Start the listen-only logger, then power the camera. Expected, in this order:

```
Trying to boot from MMC1
... sha256,rsa2048:pie- Failed to verify required signature 'key-dev'
Trying to boot from Memory-mapped ROM
... sha256,rsa2048:dev+ OK
U-Boot 2016.09-rc1 (<the date of your build>)
BLOCKED eMMC RPMB write: storage is read-only in this build
BENCH: NOR chip is passed to the kernel as read-only
Hit any key to stop autoboot:  3 ... 2 ... 1 ... 0
BENCH: started from the NOR backup: recovery, nothing on the eMMC is started
Listening for Fastboot on 169.254.111.111
```

The front light flashes red: two quick, one slow, two quick.

The first four lines were captured on the first camera with the first build. The `BENCH:` lines are the eighth build's, seen when it ran from RAM. **The eighth build starting from the NOR was confirmed on the first camera only by the red light, not by a console capture.**

One Ctrl-C at the fastboot stage prints `Abort` and gives the prompt `bench8 # `:

```
python tools/serial_send.py <PORT> 10 --hex 03
```

**Check at the prompt** (type commands with `tools/serial_send.py <PORT> 10 --text "..."`):

| Command | Expected |
|---|---|
| `md.l 0xb0000120 1` | `27100000`: bit 7 clear, the watchdog is off |
| `mmc dev 0 0`, then `mmc part` | The partition table as in [hardware.md](hardware.md#partition-table) |

If the camera does not start at all: see [recovering](#recovering-from-mistakes).

**GAP:** The first camera had its flag word `fos_flags` set to 0x37 (kernel console on) before it was converted, by an experiment that a conversion does not need. A fresh camera has 0. Whether our bootloader then still switches the kernel console on, and whether the root shell on the serial console appears, was not tested. Bootloader builds from the seventh on refuse writes to the eMMC area that holds the flags. SSH does not depend on it.

### B7. Ethernet

Wire the transformer to pads 3A, 3B, 4A and 4B as in [hardware.md](hardware.md#ethernet-on-the-test-pads) and connect it to the PC's wired port. The PC adapter should link at 100 Mbit and take a link-local address by itself.

The bootloader's address is `169.254.111.111` unless a tool is told otherwise. It answers ARP, not ping. The tools that move files take `--pc-ip` and `--camera-ip`.

Add the firewall rule for inbound UDP port 69 from the camera's address.

### B8. Copy the eMMC out, before any write

```
python tools/emmc_pull.py <PORT> <dir>/emmc-user.img --prompt "bench8 # " --pc-ip <PC address>
python tools/emmc_pull.py <PORT> <dir>/emmc-boot0.img --hwpart 1 --blocks 0x2000 --prompt "bench8 # " --pc-ip <PC address>
python tools/emmc_pull.py <PORT> <dir>/emmc-boot1.img --hwpart 2 --blocks 0x2000 --prompt "bench8 # " --pc-ip <PC address>
```

For each 32 MiB chunk the tool types `mmc read`, `crc32` and `tftpput`, and compares the camera's checksum with what arrived. It can type nothing else. It resumes from its log. On the first camera the main area is 0x748000 blocks: 117 chunks, about an hour. That size is the tool's default (`--blocks`). Confirm it for each unit with `mmc info` first.

**Check:** the tool reports every chunk good. The image starts with a valid GPT. `emmc-boot1.img` starts with the text `beefdeed`: that is the identity store.

Store all three files outside any repository. The second boot area holds the unit's serial number, hardware addresses and unlock code.

The replay-protected area (RPMB) is not copied. It needs authenticated reads.

### B9. Look at the copy

```
python tools/emmc_carve.py <dir>/emmc-user.img <dir>/parts
```

This cuts the partitions out and unpacks `boot_a`. Extract `system_a` (an ext4 image) on the build machine; `debugfs rdump` was used.

**Check:**

- `uboot_a` and `uboot_b` hold a signed FIT (385,660 bytes on the first camera, both identical).
- `boot_a` is an Android boot image with an empty name field.
- The system's build properties say Fire OS 5.6.3.0.

**GAP:** If slot a of this unit holds another firmware version, the record gives no guidance. `tools/make_bootimg.py` stops when a stock text it wants to change does not match exactly once, which is the intended safety net. Our dynamically linked programs are built against the libraries of 5.6.3.0.

### B10. Build the Linux image

Put into one directory: the programs built by `native/build.sh`, `dropbearmulti`, the start-up scripts from `native/`, and `authorized_keys` (the public SSH key). Then:

```
python tools/make_bootimg.py <dir>/parts/boot_a.img boot-benchNN.img --wifi <that directory> --report changes.diff
```

**Check:** the tool finishes without a `STOP`. The report lists the ramdisk changes. The image is under 12 MiB (the bootloader's limit; `bench20` is about 10 MB).

### B11. Start the image from RAM

Nothing is written in this step. Serve the files and let the tool do the typing:

```
python tools/tftp_serve.py <dir with the files> --pc-ip <PC address>
python tools/boot_bench.py <PORT> <eighth build u-boot.bin> boot-benchNN.img <log prefix> --new-prompt "bench8 # " --pc-ip <PC address>
```

With the camera already at the named prompt, the tool does not load a bootloader. It loads the image to 0x81000000 with `tftpboot`, checks byte count and checksum against the file, and types `bootm`. The bootloader prints `BENCH: boot image "benchNN" is not signed by Amazon: starting it`.

(The same tool can first load another bootloader build into RAM at 0x80020000 and start it with `go`. Only ever do that with `tftpboot`, which flushes the caches, and only after the byte count and checksum match.)

**Check, in Linux** (over SSH as root with the administration key, at the bootloader's address; or on the serial console):

| Check | Expected |
|---|---|
| Kernel log | A line `NOR_SPI 0x100000,0x0,0x100000` |
| `/sys/class/mtd/mtd0` to `mtd3`, file `flags` | `0x800` on all four. Do not test by writing |
| Kernel modules | None loaded |
| Listening | TCP 22, 8554, 8555 only |
| Processes | No `zygote`, no `adbd`, no `update_uboot`, no `ota_applier`, no `update_verifier` |
| `/tmp/eth.log` | Names the unit `cloudcam-<last six>` |
| Video chip | On USB as `29fe:4d53` within about 40 s of the start |

The camera has no login yet. It is unclaimed, the light pulses blue and green, and the stream serves nobody. To test the stream now, set a login with `tools/stream_password.py` (it asks for the password itself and stores only a hash on the camera), then run `tools/rtsp_check.py`.

A restart from here lands in the NOR copy's recovery again, because the eMMC still holds Amazon's bootloader, which our key rejects.

### B12. Prove the reset-button fallback

This is the precondition for writing a bootloader partition. Unplug the camera and the serial adapter, wait 30 s, plug the adapter in, hold the reset button, plug the camera in, and keep holding for five more seconds.

**Check:** the first-stage loader prints `Skipping eMMC boot` and starts the NOR copy.

On a camera whose eMMC bootloader is still Amazon's, the NOR copy starts either way. The line `Skipping eMMC boot` is what proves the button is read. **If it does not appear, do not write `uboot_a` or `uboot_b`.**

### B13. Write the eMMC

Every write uses `tools/emmc_write.py`, which is a dry run unless given `--go`. It checks the prompt and the watchdog, selects the main area, compares what is there with the backup file you name, fetches the new file, and after the write reads it back and compares. Run the dry run first, every time.

```
python tools/emmc_write.py <PORT> <start block, hex> <backup of what is there> <new file> --prompt "<prompt>" --pc-ip <PC address> [--pad-to 100000] [--go]
```

| Partition | Start block |
|---|---|
| `uboot_a` | 1000 |
| `boot_a` | 1800 |
| `uboot_b` | 151800 |
| `boot_b` | 152000 |

The order below replays what was done on the first camera. It is the only tested order.

| Step | Do | Check |
|---|---|---|
| 1 | At `bench8 # `: write the image to `boot_a` | Read back identical. Harmless by itself: nothing starts `boot_a` until a bootloader of ours is in a bootloader partition |
| 2 | At `bench8 # `: write the signed **eighth** build, padded to 1 MiB, to `uboot_a` and then to `uboot_b`, before any restart | Both read back identical. Before the write, both held the same stock FIT |
| 3 | `reset`, type nothing | `sha256,rsa2048:dev+ OK` from the eMMC copy; the count; `BENCH: starting the boot image "benchNN" from slot 0`; Linux; stream up about 40 s after reset |
| 4 | Cold power cycles: with the adapter, then without it | The camera comes up each time. On the first camera the stream was back 47 s after it went away |
| 5 | Stop at `bench8 # ` (a key during the three-second count): write the image to `boot_b` | Read back identical. Amazon's Linux image is now in neither boot slot |
| 6 | At `bench8 # `: write the signed **ninth** build, padded to 1 MiB, to `uboot_b` only | Read back identical |
| 7 | Restart into Linux. Give the camera a login if it has none (step B14). On the camera: `slotctl try b 3`. Restart, console listening only | First-stage loader: `active_slot is 1`, `dev+ OK`, the ninth build. Bootloader: `slot b is on trial: 2 more start(s)`. Linux from slot b |
| 8 | During that start, make one request with the login to the control service, for example `python tools/announce.py <credentials file> <camera> status` | After about a minute `slotctl show` says slot b is successful. **A trial is only confirmed when the stream delivers picture, the camera has a network address, and a login has been accepted since the start** |
| 9 | Stop at `boot9 # ` (loaded from `uboot_b`): write the same padded file to `uboot_a` | Read back identical |
| 10 | Restart. `slotctl try a 3`. Restart. Make a request with the login again | `active_slot is 0`, the ninth build, slot a on trial, then confirmed |

On the first camera a deliberately failing trial was also run between steps 8 and 9, to see the fallback work with the camera's own first-stage loader: slot b on trial for two starts, Linux kept from confirming (the `benchslot` service stopped as soon as Linux answered), and the third start fell back to slot a with slot b parked. It is worth repeating.

**GAP:** The record does not give the exact commands that brought the camera back to slot a before that test. Mind the rule: slot a is served by the bootloader copy in `uboot_a`, which at that point is still the eighth build and does not count tries.

**GAP:** A shorter order (the ninth build straight into both bootloader partitions) is plausible and was not worked out or tested. On the first camera's first start, the first-stage loader went from the rejected copy in slot a straight to the NOR copy, in the same start, without trying slot b. So the slot preference has to be right for whichever copy is being proven.

**GAP:** The expected slot record after step 2 is slot a = 15/0/successful, slot b = 14/0/successful, as on the first camera. If the record of this unit differs, stop and work out the consequences first. At the `boot9 # ` prompt the command `slots` shows it.

### B14. Give the camera its login

Either:

- **Claim it from Home Assistant.** Install the integration ([amazon-cloud-cam-integration](https://github.com/NuckOfChorris/amazon-cloud-cam-integration)). The camera is discovered with a "Claim" step. Press the camera's button briefly, then confirm in Home Assistant within five minutes. Home Assistant makes the login and keeps it.
- **Set it by hand:** `python tools/stream_password.py --host <camera>`. It asks for a name and a password and stores only a hash on the camera, over SSH.

**Check:** `rtsp://<user>:<password>@<camera>:8554/` plays in ffmpeg or VLC. `tools/mdns_find.py` lists the camera with `claimed=1`.

Claiming with the physical button was not tested on the first camera. Only injected button events were.

### B15. Put it on the network

During the conversion the camera's network is Ethernet through the test pads and the transformer. Plug that cable into the home network instead of the PC. The camera keeps its fixed link-local address and also asks for one by DHCP under its own name, `cloudcam-<last six>`.

Find it with `python tools/mdns_find.py`. It serves clients on its own subnet only.

**Wi-Fi** works from release 1.1 on (first joined on the first camera on 1 December 2026). Store the network from Home Assistant (below) while the cable is still attached, and do the first join with the cable and the console still attached. From release 1.4 on a camera that knows no network becomes a network of its own (set-up mode) and can be given one from a phone, if the image holds the access point driver: MediaTek's own access point driver for this chip (version 4.0.1.3, the package `mt7628-p4rev-120395` of their SDK for Linux 3.10.14), built with `tools/apdriver/build.sh` and put into the directory given to `tools/make_bootimg.py` as `mt7628.ko`. The source is MediaTek's and is not in this repository. Without the module the image is built without set-up mode, and `make_bootimg.py` says so.

### B16. Later firmware

From here a new image needs no cable:

```
python tools/make_bootimg.py <boot_a.img> boot-benchNN.img --wifi <directory>
python tools/update_sign.py sign <private update key> boot-benchNN.img benchNN.ccupdate
python tools/update_send.py <credentials file> <camera> send benchNN.ccupdate --follow
```

The camera checks the signature, writes the slot that is not running, restarts into it on trial and confirms it once it works. A bad image comes back by itself after three failed starts, about 17 minutes. See [control-api.md](control-api.md#firmware-updates-over-the-network).

A new **bootloader** still needs the cable and the prompt.

### B17. Close the camera

**GAP:** The record does not cover reassembly. Points that follow from it:

- Plug the microphone lead in. On the first camera the microphone was silent for a day because it was unplugged.
- The speaker in the back cover has to meet its two spring contacts.
- If Ethernet through the pads is to stay, the four pad wires have to leave the housing.
- The serial wires can come off once you trust the network route. The reset button at a cold power-up plus the Ethernet pads are the recovery route: they give the eighth build's recovery with a working network.
- Echo cancelling and the microphone's level control were only measured on the open board.

## Recovering from mistakes

| Situation | Way back |
|---|---|
| After B5 the camera prints nothing or loops | Chip off again. On the jig: `nor_write.py <the new image> <the dump> --go` puts the stock content back. The status register stays unprotected |
| The chip reads `ff ff ff` on the jig | Wiring or rotation. Nothing has been written. Fix and retry |
| A bootloader command hangs | Power-cycle by the rule: camera and adapter unplugged, 20 to 30 s, adapter first |
| `mmc init failed with error: -17` after a power cycle | The same rule. The adapter was back-powering the board |
| The camera does not reach the prompt because something on the console stops the count | Only the adapter's two signal lines and ground may be on the pads |
| A Linux image does not start from RAM | Nothing was written. Power-cycle; the camera is back in recovery |
| After B13 step 3 the camera does not come up | A key during the three-second count gives the prompt. Or hold reset at a cold power-up: the NOR copy starts and goes to recovery. From either prompt, write the previous content back with `emmc_write.py`, with the current content as the "backup" argument |
| An eMMC bootloader copy verifies but hangs three starts in a row | The first-stage loader tries the other copy, then the NOR copy |
| A slot is stuck on trial and the camera restarts in a loop | Stop at the bootloader prompt. With the ninth build: `storagewrite on`, `slots set a 15 0 1`, `storagewrite off` (name the slot that holds a good image) |
| An update over the network is bad | Wait. After three failed starts the camera returns to the old image by itself |
| A new image starts Linux but nothing of ours runs, and it does not restart | Power-cycle it. Each power cycle costs the trial a start. After the last one the old image is back |
| The login is lost | Hold the button for ten seconds, then claim again (from release 1.5 that also forgets the Wi-Fi networks: the camera then comes up in set-up mode). Or set a new one over SSH |
| Everything on the eMMC is wrong | Reset held at a cold power-up, then write partitions back from the eMMC dump with `emmc_write.py` |
| Going back to stock entirely | Not done on any camera. From the record it would be: write the stock partitions back to the eMMC first, then the stock dump to the NOR chip on the jig. **Never start Amazon's boot image while the NOR still holds our key** |

## List of gaps

1. Whether one Linux image, built from one camera's dump, serves other cameras. Not stated, not tested.
2. Rebuilding the eighth and ninth bootloader builds from a fresh copy of Amazon's source: not recorded as done.
3. The command that made the bootloader signing key pair.
4. Opening the housing and removing the shield lids: no written steps.
5. A camera with a different first-stage loader build, an active slot b, or a stored minimum bootloader version above 0.
6. A fresh camera has its flag word at 0. Whether the kernel console and the serial root shell then appear under our bootloader is not tested.
7. A camera whose slot a holds a firmware version other than Fire OS 5.6.3.0.
8. The exact commands for the failing-trial test, and a shorter write order for the eMMC than the one replayed from the first camera.
9. A slot record that differs from the first camera's.
10. Wi-Fi: proven on one camera and one network. Set-up mode: one camera, one phone, and only with a driver that is not ours to give.
11. Reassembly, and how the camera behaves when closed.

Also not tested on any camera, and so not promised here: the eighth build written on the jig as the first content of a fresh chip (B4), a console capture of the eighth build starting from the NOR (B6), the physical button for claiming (B14), and a power supply other than a PC's USB port.

## Addendum: after the conversion, before the wires come off

Added after the procedure above was written. From image `bench21` and integration 0.5.0 on, the last steps of a conversion are done from Home Assistant, over the Ethernet wires that are still attached:

1. **Add the camera to Home Assistant** (it is discovered) and claim it or give it its login.
2. **Store the Wi-Fi network**: the integration's Configure menu, "Add a Wi-Fi network". Store a second one as a way back in (a phone's hotspot, for example). Only with the antenna connected.
3. **Watch it join**: the same dialog shows the state, the network it is connected to and the stored names.
4. **Check the camera over Wi-Fi alone**: unplug the Ethernet side (not the solder joints yet), and see that Home Assistant follows the camera to its new address, that the stream plays, and that a firmware update from Home Assistant goes through over Wi-Fi.
5. Only then take the wires off.

**GAP:** steps 2 to 4 have never been done. No converted camera has joined a Wi-Fi network yet.

Later firmware goes on from Home Assistant: upload the signed update file in the integration's options, press Install on the camera's Firmware entity. One uploaded file serves all cameras that accept the same update key. Whether one image built from one camera's dump serves another camera is still the first gap in the list above.
