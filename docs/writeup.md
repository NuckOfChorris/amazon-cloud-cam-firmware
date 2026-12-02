# An Amazon Cloud Cam without the cloud: the full write-up

Amazon shut down the Cloud Cam service on 2 December 2022. The camera (model PB04JL) does nothing useful without that service. This document is the account of how one such camera was turned into a local-only network camera over twelve days in November 2026.

The camera now starts its own Linux image through its own bootloader build. It serves an RTSP stream with picture and sound, plays sound through its speaker, does two-way talk with echo cancelling, switches to night vision by itself, announces itself on the network, takes signed firmware updates over the network with automatic fallback, and has a Home Assistant integration. No cloud is involved anywhere.

It is written for a competent embedded or Linux hobbyist. It tries to be complete about what worked, plain about what did not, and honest about what was never tested.

Related pages:

- [hardware.md](hardware.md): chips, pads, layouts, registers.
- [converting-a-camera.md](converting-a-camera.md): the procedure for another unit.
- [control-api.md](control-api.md): the HTTP API, the announcement, the stream, the update format.

## Contents

1. [Summary](#summary)
2. [Words used here](#words-used-here)
3. [The camera](#the-camera)
4. [Reaching the console](#reaching-the-console)
5. [The boot chain and how it is locked](#the-boot-chain-and-how-it-is-locked)
6. [Fastboot over Ethernet](#fastboot-over-ethernet)
7. [Reading the published source](#reading-the-published-source)
8. [What did not give control](#what-did-not-give-control)
9. [What worked: our own key in the NOR chip](#what-worked-our-own-key-in-the-nor-chip)
10. [First start, and three bugs](#first-start-and-three-bugs)
11. [Copying the eMMC](#copying-the-emmc)
12. [What is in the stock firmware](#what-is-in-the-stock-firmware)
13. [The hazard in the stock boot image](#the-hazard-in-the-stock-boot-image)
14. [A first Linux of our own](#a-first-linux-of-our-own)
15. [Video](#video)
16. [Starting by itself](#starting-by-itself)
17. [An image fit for a network](#an-image-fit-for-a-network)
18. [RTSP](#rtsp)
19. [Night vision](#night-vision)
20. [Sound](#sound)
21. [The speaker](#the-speaker)
22. [Two-way talk and echo cancelling](#two-way-talk-and-echo-cancelling)
23. [The control service](#the-control-service)
24. [Names, addresses and discovery](#names-addresses-and-discovery)
25. [Home Assistant](#home-assistant)
26. [The front light](#the-front-light)
27. [Button reset and claiming](#button-reset-and-claiming)
28. [The two-slot bootloader](#the-two-slot-bootloader)
29. [Signed updates over the network](#signed-updates-over-the-network)
30. [The infrared setting](#the-infrared-setting)
31. [Updates from Home Assistant](#updates-from-home-assistant)
32. [Wi-Fi networks without a cable](#wi-fi-networks-without-a-cable)
33. [Set-up mode: the camera as its own network](#set-up-mode-the-camera-as-its-own-network)
34. [Motion](#motion)
35. [Later additions](#later-additions)
36. [The second stream](#the-second-stream)
37. [Looking after itself, and other additions](#looking-after-itself-and-other-additions)
38. [Sound against picture](#sound-against-picture)
39. [Safety rules and the reasons behind them](#safety-rules-and-the-reasons-behind-them)
40. [What is not done, not tested, or known to be weak](#what-is-not-done-not-tested-or-known-to-be-weak)
41. [Other findings](#other-findings)
42. [Sources](#sources)

## Summary

| Area | State |
|---|---|
| Control of the boot chain | Done. Our RSA key replaces Amazon's in the camera's 1 MB NOR flash chip. That needed the chip off the board once |
| Bootloader | Our build of Amazon's published U-Boot source, tenth build, in both eMMC bootloader slots. The eighth build is the recovery copy in the NOR |
| Linux | Amazon's kernel 3.10.108, unchanged, with our own ramdisk. Release 1.7 |
| Video | 1920x1080 H.264 at up to 30 frames/s, encoded by the camera's video chip, served as RTSP with a login |
| Sound | Microphone as an Opus track. Speaker for announcements. Two-way talk with the video chip's echo canceller |
| Night vision | Automatic, or forced day or night. Infrared brightness can be fixed |
| Management | A small HTTP control service, multicast DNS discovery, a per-unit name, a status light, reset by the button, "claiming" from Home Assistant |
| Updates | Signed images over the network into the slot that is not running, on trial, with fallback by itself. From Home Assistant: upload the file, press Install |
| Motion | Amazon's own detector, fed by the video chip's per-frame analysis; reported to Home Assistant. Proven with replayed data, and seen working with a person walking past |
| Network | **Wi-Fi** (2.4 GHz, WPA2): networks are stored and changed from Home Assistant, and the test unit has run on Wi-Fi alone since 1 December 2026. A camera that knows no network becomes one itself, with a page for giving it a network from a phone (set-up mode, which needs a driver that is not in this repository). Ethernet through the board's test pads and a transformer is for the conversion |
| Home Assistant | Own integration, tested on a throw-away instance |

The method that gave control, in one paragraph: take the NOR chip off the board, read it, overwrite the public key that the first-stage loader checks with our own, put a bootloader of ours (built from Amazon's published source and signed with our key) into the chip's backup area, write the chip, and refit it. Every software route was tried first and each one ended at a second lock.

## Words used here

| Word | Meaning |
|---|---|
| NOR chip | The 1 MB SPI flash chip (U703). It holds the first-stage loader, the key and a backup bootloader |
| eMMC | The 4 GB main storage chip |
| First-stage loader, SPL | Amazon's small loader in the NOR chip. It runs first, checks a bootloader's signature and starts it. We never changed it |
| Bootloader, U-Boot | The second stage. Starts Linux. Ours is built from Amazon's source |
| FIT image | U-Boot's signed container format. The first-stage loader accepts a bootloader only as a signed FIT |
| Boot image | An Android-format image holding a kernel and a ramdisk. It lives in an eMMC partition called `boot_a` or `boot_b` |
| Ramdisk | The small root filesystem inside the boot image. It holds the start-up scripts |
| Slot | Amazon's firmware has two copies of everything, slot a and slot b |
| Identity store | Amazon's `idme`: a small table in the eMMC with the serial number, hardware addresses, flags and calibration |
| Fastboot | Android's bootloader protocol. Here it runs over Ethernet, on UDP |
| Recovery | In our bootloader: the state where it starts nothing, sits in fastboot and gives a prompt on the console |
| `bench1` ... `bench28` | Build numbers of our Linux image. Nothing more. There is no `bench8`. After `bench28` releases have numbers, starting at 1.0; the image of 1.0 is still named `bench100` inside, because the bootloader and the updater go by that name (see [control-api.md](control-api.md#release-numbers)) |
| "bench U-Boot", builds 1 to 10 | Build numbers of our bootloader. The eighth shows the prompt `bench8 # `, the ninth `boot9 # `, the tenth `boot10 # ` |
| Storage switch | A switch in our bootloader. Storage is read-only until `storagewrite on` is typed |

"We" means the project. The camera's owner made every hardware change and approved the writes to the camera's storage.

## The camera

The board carries two computers.

- A **MediaTek MT7688AN**: a 580 MHz MIPS Wi-Fi system-on-chip of the kind used in small routers. It has 256 MB of RAM, the 4 GB eMMC and the 1 MB NOR chip. It runs Linux.
- A **GEO Semiconductor GC6500A**: a camera processor with its own 256 MB of RAM. The image sensor, the microphone, the light sensor, the infrared LEDs and the infrared-cut filter all hang on it. It encodes H.264 and Opus itself and appears to the MT7688 as a USB camera with USB audio.

Around them: a TI TLV320DAC3100 audio codec that drives the speaker, a TI LP5562 LED driver for the front light, a Cypress Bluetooth LE microcontroller that Amazon used only for first-time set-up, one button, and ten gold test pads.

Other public projects had guessed an Ambarella video chip. The photos of the opened board show that is wrong. Getting the chips right mattered: the MT7688 is well documented, and the GC6500's host interface is known from other products.

The software as shipped is Fire OS 5.6.3.0, which is Android 5.1.1 on Linux 3.10.108, built in May 2019. The product's code name is `pie`.

The full parts list is in [hardware.md](hardware.md).

## Reaching the console

The ten test pads sit in five pairs under a foam strip on the front of the board. A multimeter and an oscilloscope sorted them out: one ground, one 5 V, one 3.3 V, one unknown, four that behave like an Ethernet port, and two with 10 k to ground. One of those two (5B) idles at 3.3 V and carries data at power-up.

The data rate was measured before anything was connected: four alternating bit cells took 35.15 us, so 8.79 us per bit, 113.6 kbaud. That is what the MT7688's fixed 40 MHz UART clock produces when asked for 115200. So the console is **115200 baud, 8N1, 3.3 V**, not the 57600 that MediaTek reference boards use.

Three rules came out of this stage:

- **Never load pad 5B.** The transmit pin is a boot strap with a 10 k pull-down. Only a high-impedance receive input may sit on it.
- **Listen before talking.** The first capture was made with nothing connected to the camera's receive side.
- **Transmit through 1 k.** The adapter's transmit line goes to pad 5A through a series resistor.

Sending Ctrl-C into 5A printed `Abort`, which proved 5A is the receive line.

The first boot log runs for five seconds and then stops for good. The bootloader prints `DISABLING KERNEL CONSOLE` and the kernel says nothing.

## The boot chain and how it is locked

The log and, later, Amazon's source give this chain:

| Stage | Where it lives | Who checks it |
|---|---|---|
| First-stage loader (U-Boot SPL, September 2017) | NOR chip, first 128 KB, runs in place | Nothing. The processor runs it as it is |
| Public key | NOR chip at 0x20000, a small device tree | Nothing. But the region is write-protected |
| Bootloader (U-Boot 2016.09, December 2017), a signed FIT | eMMC `uboot_a` or `uboot_b`; backup copy in the NOR at 0x90000 | The first-stage loader, RSA-2048 with SHA-256 against the key at 0x20000 |
| Android boot image (kernel and ramdisk) | eMMC `boot_a` or `boot_b` | The bootloader, against Amazon's production certificate |
| `/system` | eMMC `system_a` or `system_b` | The ramdisk, with dm-verity |

On top of that:

- **The NOR chip's first 256 KB are write-protected.** The protection bits are in the chip's status register, the register itself is locked (SRWD), and the chip's WP# pin is tied to ground on the board. So the protection cannot be cleared while the chip is on the board, not by Linux and not by a programmer.
- **"Locked" is decided by a live read of that status register.** Any protection bit set means a locked production unit. All zeros would mean an "engineering" unit, with a command prompt, settable flags and development-signed kernels allowed.
- **The kernel console is off** unless a bit in a flag word (`fos_flags`) is set, and a locked unit refuses to set that word.
- **Fastboot is restricted.** `boot` and `continue` are refused. Unlocking needs a code that Amazon signs over a per-unit value, valid for 15 boots.
- **Linux drops every TCP and UDP port** on the wired port. Only ping answers.
- **adb cannot work.** `adbd` exists but is wired only to a USB gadget, and the kernel has no USB gadget support at all: the USB controller is the host for the video chip.
- **Kernel modules must be signed by Amazon**, SELinux is enforcing, and the build is not debuggable.
- The bootloader also compares a value in the NOR at 0x28000 with one computed from the device and refuses to start the kernel on a mismatch. And the first-stage loader keeps an anti-rollback version in the eMMC's replay-protected area.

One thing is not locked: the MT7688 does not check what it runs first. Whoever can write the NOR chip owns the chain. That is what worked in the end.

## Fastboot over Ethernet

A key sent during the one-second autoboot count does not give a prompt. The bootloader prints `Listening for Fastboot on 169.254.111.111` and the light flashes red: two quick, one slow, two quick. Ctrl-C only restarts the listener.

So fastboot runs over Ethernet at a fixed link-local address, and the camera has no Ethernet socket. The four unexplained pads were the answer. With a 10/100 transformer between the pads and a PC, the link came up at 100 Mbit and fastboot answered. The camera answers ARP there but not ping.

We wrote a small fastboot-over-UDP client (`tools/fastboot_udp.py`) instead of installing Android's tools. It refuses anything that looks like a write unless told otherwise.

What read-only probing found:

| Probe | Result |
|---|---|
| `getvar` | Product `pie`, slots `_a` and `_b`, current slot `_a`, maximum download 112 MB, bootloader version, a serial number and an unlock code (neither recorded) |
| `getvar` on other names | Falls through to the U-Boot environment: `bootdelay` 1, `baudrate` 115200 and so on |
| About 250 `oem` command names | Only `oem flags` is open. It reads `usr_flags is 0x0` |
| `boot` | `restricted command`: the bootloader is locked |
| A full TCP scan of the running Linux, IPv4 and IPv6 | Nothing open, nothing refused: a firewall |

A sweep that set each of the 32 bits of `usr_flags` in turn changed nothing the bootloader prints. Later the source showed why: nothing in the bootloader reads that word. With all bits set and a normal start, the light pulsed yellow, which had not been seen before. The kernel source later suggested that this is Amazon's error pattern after a time-out, not an effect of the flags. A control run with the flags at 0 was never made.

One bug in our client is worth knowing. This 2017 bootloader echoes the client's sequence number for `getvar` but answers `oem` commands one ahead, and expects the same request repeated to fetch further lines. A client that insists on an exact match throws the answers away. Worse, a client that then sends its next command with a stale sequence number gets a cached `OKAY` replayed **without the command being executed**. Results from before that fix were unreliable.

## Reading the published source

Amazon published the open-source parts of the Cloud Cam firmware: the kernel, U-Boot and its own shared bootloader code. The notice page is gone, but the Internet Archive copy still links the archives (`Cloud_Cam_src-5.6.3.0-20190522.tar.bz2` and one older). Amazon's own camera software is not in them.

The source changed the project. The main findings:

- The fastboot command table. On a locked unit `flash:` and `erase:` are **allowed**, and `erase:` has no checks at all. With no backup of the camera, one careless command could have destroyed it. From then on no command sweep ran without an `oem ` or `getvar:` prefix.
- Fastboot does not check signatures when a bootloader partition is written. The only check that matters is the first-stage loader's, at start.
- The meaning of the flag words, and that only `fos_flags` matters.
- That "engineering" comes from one live read of the NOR status register.
- The NOR layout, the key's place, and that a missing key is an error (zeros in that region only make the check fail).
- The first-stage loader's boot order: eMMC, then the memory-mapped backup in the NOR. With the reset button held at a cold power-up it skips the eMMC.
- The kernel's NOR driver writes 0 to the status register before every erase or write. On a board with WP# high that would clear the protection. On this board it does nothing.
- The kernel configuration: no USB gadget, signed modules, verity, and an LED driver with three fixed patterns.

The source is a 2019 release and the bootloader on the camera is a 2017 build. Wherever the two could be compared, the camera behaved as the source says.

## What did not give control

Each software route reached its target and then met a second lock.

| Tried | Result |
|---|---|
| **Faking an "engineering" reading.** A wire on the NOR chip's data-out pin, held to ground while the bootloader reads the status register, makes it read zeros | It worked: `oem flags fos: 0x37` was accepted and the kernel log became readable. But the console takes no input, and adb cannot work on a kernel with no USB gadget |
| **The same pull, timed during boot** by an Arduino (150 ms, starting at the console line `idme_init`), so that the kernel is told nothing is protected | It worked: the kernel command line showed a protected length of zero. Amazon's start-up still logged `eng_device=0`, and nothing changed |
| The command prompt that an engineering reading gives | Not pursued. The production build's prompt has no flash, storage, memory, network or boot commands |
| `usr_flags`, the one flag word a locked unit lets anybody set | Nothing in the bootloader reads it |
| Fastboot `flash:`, which is open on a locked unit | Never sent. There was nothing to flash: the kernel must be Amazon-signed and `/system` is verity-protected |
| The processor's EJTAG debug port | Not tried. The source can turn five Ethernet LED pins into EJTAG; whether the board brings them out was not checked |
| Rebuilding Amazon's backend | Not tried. Two public projects did, without the firmware, and stopped at the camera rejecting every TLS certificate |

Three things from these days mattered later:

- A flag command needs the explicit `fos:`. Without it a locked unit silently writes `usr_flags` instead.
- WP# measured grounded at the chip, which ended any idea of clearing the NOR protection on the board.
- The Arduino's listening lead on pad 5B, through 10 k, made the camera start with a silent console four times out of six. Nothing but the serial adapter goes on that pad.

That left the chip the processor trusts blindly.

## What worked: our own key in the NOR chip

### Reading the chip

The owner took U703 off the board. It is a leadless 8-pad package. It was wired to the SPI port of a Raspberry Pi with wires under 10 cm and a 100 nF capacitor across its supply, WP# and HOLD# tied to 3.3 V.

`tools/nor_read.py` sends only four commands (identify, read status, read configuration, read data) and never a write. Three passes at 500 kHz were identical. The status register read `0x8c` and the configuration register `0x08`, which together protect the first 0x40000 bytes, exactly as the kernel command line had said.

The dump confirmed the layout from the source and showed the two things that mattered:

- The key is one node in a 3404-byte device tree at 0x20000.
- The backup bootloader at 0x90000 is a signed FIT of 385,660 bytes, the same December 2017 build as on the eMMC. The backup area is 0x70000 bytes (458,752), so a replacement has about 73 kB of room to grow.

No signing key is published. The source tree was searched; the only private key in it is a library test vector. So the key had to be replaced.

### Building the bootloader

Amazon's U-Boot was built on the same Raspberry Pi with Debian's `gcc-mipsel-linux-gnu` 14.2. Amazon's own build script wants an Android GCC 4.8 for Intel Linux and was not used.

- The source must be unpacked on Linux. A copy unpacked on Windows loses 13 symbolic links and does not build.
- One link flag was needed: `--no-dynamic-linker`. Without it a modern linker stops with `PHDR segment not covered by LOAD segment`.
- Amazon's debug configuration (`pie_userdebug_defconfig`) is the starting point, because it has a command prompt with storage and network commands. As published it is too big for the backup area, so it was trimmed. `tftpput` was added.

Before building, every path in the board code that writes storage by itself was read. Two changes followed, both in the first build:

- **Storage is read-only by default.** eMMC writes and erases, writes to the eMMC's replay-protected area, and NOR erase, program and protect all go through one switch that is off at every start. A blocked attempt prints `BLOCKED ...: storage is read-only in this build`. The command `storagewrite on` opens it until the next reset. This also makes a stray fastboot `flash:` harmless.
- **The identity store is never rewritten.** The debug configuration as published compares the store's field table with its own at every start and rewrites the store when they differ. That is compiled out.

Two details of the FIT matter. It has to copy the structure of Amazon's image exactly, including the configuration name `pieconfig@1` that the loader asks for. And it must say `version = <0>`: the first-stage loader raises a stored minimum version when it sees a higher one, and that counter cannot be lowered.

### The image for the chip

`tools/make_nor_image.py` builds the new chip content from the dump. It changes exactly two things:

1. In Amazon's key device tree, the RSA numbers of the one key node (modulus, R squared, n0 inverse) are overwritten in place with ours. The exponent is 65537 in both. Every other byte of the tree stays, because the loader also uses that tree as its own configuration. 515 bytes differed.
2. The backup area from 0x90000 holds our signed FIT.

The first-stage loader, the value at 0x28000, the blank environment and the factory data are byte-identical to the dump. The value at 0x28000 in particular must be carried over: it ties the chip to this unit's eMMC.

`tools/fit_verify.py` is a Python port of the loader's signature check. It is trusted because it accepts Amazon's image with Amazon's key and rejects both wrong pairings. It accepted our image with our key.

### Writing the chip

`tools/nor_write.py` on the same jig, dry run first:

- It clears the protection with a one-byte status write (status `0x8c` to `0x00`), which is possible off the board because WP# is high there. The configuration register is left alone.
- It touches only the 4 kB sectors that differ, and stops if any of them lies outside the key sector and the backup area. 105 sectors were rewritten in 41 s; 151 were never touched.
- Three full reads matched the image.

The protection was left off on purpose. An unprotected chip reads as an engineering unit, and the environment sector has to stay writable.

The chip's data sheet could not be obtained. Amazon's own driver source for this chip was the reference for the status write.

## First start, and three bugs

With the chip refitted, the first power-up went as predicted:

```
Trying to boot from MMC1
   Verifying Hash Integrity ... sha256,rsa2048:pie- Failed to verify required signature 'key-dev'
Trying to boot from Memory-mapped ROM
   Verifying Hash Integrity ... sha256,rsa2048:dev+ OK
U-Boot 2016.09-rc1 (Nov 26 2026 ...)
BLOCKED eMMC RPMB write: storage is read-only in this build
Hit any key to stop autoboot:  3 ... 2 ... 1 ... 0
Listening for Fastboot on 169.254.111.111
```

The first-stage loader rejected Amazon's bootloader on the eMMC against our key and went on to ours in the NOR within the same start. A binary from a compiler ten years newer than Amazon's ran. One Ctrl-C at the fastboot stage gave a full U-Boot prompt.

Then the bugs.

### Bug 1: any network command froze the bootloader

`ping` and `tftpput` froze it hard. Only a power cycle helped. Fastboot could listen but, as it turned out, could not answer either.

Cause: GCC 7 and later merge adjacent small stores into one wide store. This U-Boot uses network header structs that are not packed, at packet offsets that are 2 mod 4. The merged store is an unaligned 32-bit store, which is an address error on MIPS. This U-Boot has no exception handler that prints, so the error looks like a silent freeze. The disassembly showed the store in `net_set_ip_header()`, which builds every outgoing IP packet.

Fix: the compiler flag `-fno-store-merging`.

### Loading a bootloader over the serial line

The fixed build could not be fetched over the network, because the build on the chip could not use the network. The serial loaders had been trimmed out. What was left was `mw`, the memory write command.

`tools/ram_load.py` types a binary into RAM, about ten words to a line. Three details make that safe:

- The binary is linked at an address nothing has executed since power-up (0x80800000), and written through the uncached alias, so no stale cache line can be executed.
- Each line is sent without its Enter. Only when the camera has echoed it exactly is Enter sent. A damaged line can never run as a command.
- A `crc32` on the camera is compared with the file before `go`.

427 kB took 10,312 lines and 8 minutes at 115200 baud, with no damaged line. Until a fixed build was in the eMMC the next day, every session that needed the network began with those 8 minutes.

### Bug 2: the eMMC did not answer after a power cycle

Twice after a freeze, the camera was power-cycled by its plug with the serial adapter still connected. The eMMC then did not answer at all (`mmc init failed with error: -17`). Both times it came back after the camera **and** the serial adapter's USB had been unplugged together.

The reading, not proven: the adapter's transmit line, idle high through 1 k, feeds enough current into the unpowered board to keep the eMMC from resetting. The rule since then: to power-cycle, unplug the camera and the adapter, wait 20 to 30 s, plug in the adapter, then the camera.

### Bug 3: Enter repeats the last command

A bare Enter at this U-Boot's prompt runs the previous command again. A probe with Enter re-ran a `tftpput`. With write commands in the history that is dangerous. Every tool uses Ctrl-C to get a fresh prompt.

Two smaller facts from the same day. The start leaves the eMMC's replay-protected area selected, so `mmc dev 0 0` is needed before reading the main area. And flashing blue is the normal state at the prompt; flashing red means fastboot.

## Copying the eMMC

With a bootloader that could transmit, `tools/emmc_pull.py` copied the whole eMMC. For each 32 MiB chunk it types three commands: `mmc read` into RAM, `crc32` on the camera, `tftpput` to a small TFTP receiver in the script. It compares the camera's checksum with what arrived. It can type nothing else.

117 chunks took about an hour. The eMMC read is the slow part; the transfer itself ran at 3.8 MiB/s. The two 4 MiB boot areas followed. Storage stayed read-only throughout, and the bootloader that did the work ran from RAM.

This was the first backup of the camera, eight days after the project started. Every hard constraint of the project had been waiting for it.

The replay-protected area (RPMB) was not copied. It needs authenticated reads.

## What is in the stock firmware

A read-only survey of slot A, on a PC:

- **The camera application is `pimpserv`**, a GStreamer program. Its pipeline descriptions are readable in the binary. The video chip appears as a UVC camera and hands over H.264 already encoded, wrapped in GEO's "qbox" framing. Linux encodes nothing.
- The GStreamer plugins for the video chip are on the camera, along with the chip's firmware and configuration files. There is no RTSP plugin and no `gst-launch`.
- **The Wi-Fi driver is a kernel module in the ramdisk** (`mt_wifi.ko`). It is not in the published source and loads only into this exact kernel. So anything we build keeps Amazon's kernel binary.
- A second program handles the button, the light and sounds.
- Amazon's `init` honours `androidboot.selinux` from the boot image header. A header that says `permissive` gives a permissive system with no patching.
- The camera still held one stored Wi-Fi network from its former life. It was counted, never read.

The locks inside the system (verity, SELinux, not debuggable) are all decided by the boot image and its ramdisk, which were now ours to rebuild.

## The hazard in the stock boot image

The survey also found the one thing that could have destroyed the camera.

Amazon's ramdisk runs a program, `update_uboot`, after every good start. It compares the backup bootloader in the NOR with the bootloader in the running eMMC slot and copies the eMMC one over the NOR one when they differ. On a stock camera that is sensible housekeeping: the backup area is not write-protected, and the copy is one the stock key accepts.

On a converted camera it is fatal. The backup area holds our bootloader and the key is ours. If Amazon's system ever ran as shipped, it would replace our bootloader in the NOR with Amazon's, which our key rejects. The eMMC copy is rejected too. Nothing would start, and the only way back would be the chip off the board again.

It cannot happen by itself. It can only happen if somebody starts Amazon's boot image. Hence the hard rule of the project:

> **Never start Amazon's boot image unchanged on a converted camera.** Not from `boot_a`, not from `boot_b`, not from RAM.

The rule is backed by layers, built into bootloader builds 3 to 6 and checked by an independent reviewer in four passes before anything ran:

| Layer | What it does |
|---|---|
| The ramdisk | `update_uboot`, `ota_applier` and later `update_verifier` are deleted, with their services and triggers |
| The kernel command line | Our bootloader always tells the kernel that the whole NOR chip is protected (`pie_nor_spi.size=0x100000,0x0,0x100000`). Amazon's kernel then registers every NOR partition read-only. Never `mtdparts=`: that would replace this mechanism |
| `bootm` | Refuses an image that verifies as Amazon-signed. Refuses an image whose header name does not start with `bench` (Amazon's is empty). Refuses a header command line that names NOR partitions, with `-` treated as `_` as the kernel does |
| The prompt | Each build shows its own prompt, so it is clear which protections are present |
| The NOR chip itself | No status-register write when the chip is probed (Amazon's code sends one at every start). Writes below 0x90000 stay blocked behind a second switch. Setting write protection is refused always: with WP# grounded a lock could never be undone on the board |

The reviewer read the source, disassembled the camera's own kernel and our bootloader binaries, and searched all 917 files of the stock ramdisk and system. Its verdict: no path by which our image, started by our bootloader, writes the NOR. It also found real faults in our work. The most serious: the fourth build, if it had been written to an eMMC bootloader slot, would have refused Amazon's image and returned with the watchdog still armed, an endless reset cycle with no prompt. The fifth build fixed that; the sixth hardened it. None of builds 3 to 5 was ever written anywhere.

Later the hazard shrank: Amazon's boot image was removed from both boot slots. It stays in the backup. The rule stands as a rule about what may ever be written or started.

## A first Linux of our own

`tools/make_bootimg.py` makes our boot image from Amazon's: the same kernel, byte for byte, and a changed ramdisk. Each edit must match the stock text exactly once or the tool stops.

The first image, `bench1`, was started from RAM by the sixth bootloader build, itself loaded from RAM. Nothing on the camera was written. A root prompt was on the serial console 9.5 seconds after `bootm`.

Checked from inside Linux before anything else: the kernel log shows the NOR passed as fully protected, and all four NOR devices read `flags` 0x800 (read-only). Never test that by writing.

## Video

### Starting the video chip

After a start of our Linux the GC6500 sits on USB in its loader state. Nothing starts it. Amazon's application started it only when its own client asked, and that client needed the cloud.

The firmware goes in over USB from user space, through Amazon's library `libgc6500util.so`. The library's export table and the first instructions of each function were enough to call it: `gc6500_device_acquire()` resets the chip, sends its firmware and configuration, and the chip re-appears as a UVC camera.

### Running our own programs on the camera

Two kinds of program, both cross-built with Debian's MIPS compiler:

- **Static, against glibc**, for anything self-contained. They must be built with a 32-bit `time_t`: the 3.10 kernel only knows the older structures.
- **Dynamic, against the camera's own C library (bionic)**, for anything that calls Amazon's libraries. That needs soft-float code, the camera's own dynamic linker, an old-style hash table, and our own start-up code in place of the toolchain's. One fix is needed after linking: bionic's MIPS linker writes into the `DT_DEBUG` entry of the dynamic section, which GNU ld places in read-only memory, so the program faults before `main`. A small script renames the tag.

### Getting frames

Plain V4L2 streaming from `/dev/video0` returns empty buffers with the error flag set. The encoder has to be started through vendor controls. Amazon's GStreamer source element does that, so we use it: `native/gstrun.c` is a minimal pipeline runner (the camera has no `gst-launch`) that runs a pipeline description with Amazon's `gc6500v4l2src` element.

The first capture was 1920x1080 H.264, Main profile, 30 frames per second.

The data is "qbox" framing around plain H.264: a 4-byte size, the text `qbox`, a sample type, flags, a 64-bit time stamp in 90 kHz ticks, a metadata box, then one access unit with start codes. The layout is in [hardware.md](hardware.md#qbox-framing).

`native/h264serve.c` was the first server: it strips the framing and hands plain H.264 to TCP clients, starting each at a key frame.

### Things found on the way

- **GStreamer's plugin cache breaks the second run.** With the cache file from the first run present, the next run reported that the source element did not exist. The stream script points the cache at a file of its own and deletes it at every start. The cause was not looked into.
- **The frame rate drops in the dark.** The chip lengthens its exposure in low light and delivers about 9 frames per second. Its configuration sets a minimum of 8. This is not a fault. Night vision brings it back to 30.
- The purple cast in the first pictures was the room's lighting.
- Raw H.264 has no timing. A player assumes 25 frames per second and drifts. The qbox header has the chip's own time stamp for every frame; the RTSP server uses it.

## Starting by itself

Until here every start needed a PC and a serial cable. The goal was a camera that starts by itself from the eMMC, with the NOR untouched as the fallback.

The first-stage loader tries the eMMC before the NOR, and it accepts whatever is signed with our key. So our bootloader can live in `uboot_a` and our Linux in `boot_a`.

### What the bootloader must do

The seventh build starts Linux by itself, under strict rules:

| Started from | What it does |
|---|---|
| The NOR backup (reset held at power-up, or the eMMC copies failed) | Recovery. Watchdog off, fastboot, Ctrl-C for the prompt. Nothing on the eMMC is started |
| The active eMMC slot | Reads the first block of that slot's boot partition. Goes on only if the image is ours. Then `bootm`, which applies all its refusals again |
| Anything else, any failure | Recovery. It never returns with the watchdog armed |

The review of that build led to the eighth:

- The image is checked against the SHA-1 in its header before it is started. A damaged image is not started.
- The header must be exactly what our tool writes, and at most 12 MiB, because the read runs between two watchdog kicks.
- If the loader's counter says the previous start did not finish, it goes to recovery.

The reviewer also established how Amazon's loader counts failures, first from the source and then by disassembling the 2017 loader from the chip. It keeps a two-bit count in a SoC register that survives a reset. The count is cleared just before the jump to the kernel. So a Linux that hangs does not count against a slot; three bootloader starts in a row that neither reach recovery nor Linux do.

### Testing a slot start without writing anything

The "which copy was I started from" marker is two bits in a SoC register (TESTSTAT2 at 0xb000001c). From a prompt, `mw` can change it before `go`. That let the "started from slot A" path run from RAM:

- With Amazon's image still in `boot_a`: the build read one block, said it was not marked `bench`, and went to recovery.
- With the count set to 2: recovery, as designed.
- After our image was written to `boot_a`: the same test started our Linux from the eMMC.

### The reset button first

The reviewer's precondition for writing a bootloader slot was a proven way back. Reset held at a cold power-up must make the loader print `Skipping eMMC boot` and start the NOR copy. It did, on this unit. If that had failed, the write would not have gone ahead.

### The writes

`tools/emmc_write.py` does every eMMC write the same way, and is a dry run unless told `--go`:

1. The prompt must be the expected one, and the watchdog off.
2. `mmc dev 0 0`.
3. Read what is there and compare its checksum with the backup file.
4. Fetch the new file by TFTP; byte count and checksum must match.
5. `storagewrite on`, `mmc write`, `storagewrite off`.
6. Read back to another place in RAM and compare byte by byte.

No `mmc erase`, ever. Every typed line is echo-checked before Enter.

The signed bootloader went to `uboot_a` and to `uboot_b`, so the loader's second choice is ours too.

### The result

A warm restart with nothing typed:

| Seconds after reset | Console |
|---|---|
| 0.8 | First-stage loader, `Trying to boot from MMC1` |
| 3.9 | Our bootloader verified: `sha256,rsa2048:dev+ OK` |
| 8.2 | `Hit any key to stop autoboot: 3` |
| 15.2 | `BENCH: starting the boot image "bench2" from slot 0` |
| 17.3 | Linux |
| 24.4 | Root prompt on the console |
| 39.9 | The video chip is up |

The stream was up about 40 s after reset. A cold power cycle with the serial adapter attached passed. So did one with it unplugged: the stream was back 47 s after it had gone. So an unconnected console pad does not stop the autoboot count on this unit.

Any character on the console during the three-second count stops the start. A connected but unpowered adapter was not tested.

## An image fit for a network

`bench2` had a root console and adb without a password. That is fine on a cable to one PC and not on a network. `bench3` changed that:

| Change | Why |
|---|---|
| `adbd` removed | adb here has no authorisation |
| SSH: a static Dropbear, root only, Ed25519 key only, no forwarding, IPv4 only | The way in. Password login is not compiled in. The public key is in the ramdisk |
| Host key in `/data/bench`; one made in RAM if `/data` cannot be used | A damaged `/data` does not lock SSH out |
| Amazon's Java services cannot start: the `zygote` service is removed | Nothing of Amazon's talks to a network. Marking it `disabled` was not enough: two other services restart it |
| The factory reset trigger and its services removed | A long press of the button would have formatted `/data` |
| The stream serves only clients in the camera's own subnet | No address in the code |

The Java services matter for another reason. Amazon's security bulletin AWS-2025-013 (CVE-2025-6031) says that in its pairing state the stock camera bypasses certificate pinning. With the Java services gone, that code never runs.

### The restart "into recovery"

An independent review of `bench3` found a hole that is easy to miss on any Android-based device.

Amazon's `init` restarts the system with the argument `recovery` when a service marked `critical` dies more than four times in four minutes. On this board the kernel maps that word to a factory-reset bit in a SoC register. The bootloader passes the order on (the writes Amazon's code attempts at that point should be blocked by our storage switch; that was read in the source, not seen happening). Amazon's `factoryreset` program, which runs at every start, then formats `/data` and `/cache`. A stored Wi-Fi network would be gone. A camera with no cable attached would be out of reach.

The fix, from `bench4` on: no service is `critical`. `init` simply starts a dead service again. Tested by ending a formerly critical service six times within a minute: the camera did not restart.

The related rule: never type `reboot` with an argument on the camera.

### The NOR chip, a second time

The NOR's backup bootloader was still the first build: no network, a status-register write at every power-up, and an endless restart after a failed start. With a proven bootloader in the eMMC, the NOR copy could be rewritten **in place**, from the running bootloader, with a fallback at every step.

`tools/nor_update.py` can type only one write command: `sf update` for 0x90000, length 0x70000. The bootloader itself refuses any NOR write below 0x90000. Before the write, the tool reads the chip, checks that everything below 0x90000 is exactly the known image, and checks that both eMMC bootloader copies are good, because the safety argument rests on them. An update interrupted half way leaves a NOR copy the loader rejects and a camera that still starts from the eMMC.

The update took 15 s (105 of 112 sectors differed). The whole chip was read back twice, by the bootloader and from Linux. A start from the new NOR copy alone, with the reset button, ended in the red recovery pattern. Its console text was not captured, so that rests on the light and on the read-backs.

## RTSP

`native/rtspserve.c` replaced the bare H.264 server. It takes the qbox stream on standard input and serves it as RTSP at `rtsp://<user>:<password>@<camera>:8554/`.

Design decisions:

- **RTP inside the RTSP connection only.** One TCP connection, no extra ports. A client that asks for UDP gets status 461 and asks again for TCP.
- **The chip's own time stamps** go into the RTP headers.
- **Digest login.** The camera stores a hash, never the password. With no login stored, nobody is served.
- **It gives up root** before it reads a byte from a client.
- **The chip is never held up.** A slow client is dropped after two seconds.
- **If the chip goes quiet for 15 s** the server exits and `init` restarts the pipeline.

It was tested on a Raspberry Pi with a build that has undefined-behaviour and stack checks, fed from a recording, including several hundred malformed and randomly damaged requests. The checker found one real fault (a null pointer handed to `memcpy` with length 0).

Protocol details are in [control-api.md](control-api.md#rtsp-stream).

## Night vision

Everything about night vision goes through the video chip: the light sensor, the infrared LEDs, the filter in front of the sensor and the sensor's day and night settings. The logic is Amazon's GStreamer element `gc6500nightvision`. It reads the light sensor on a timer, compares with thresholds, steps the LED power, moves the filter and tells the source to change the frame rate.

Adding the element to our pipeline did nothing. It logged `could not read from the als` for every frame. Forcing night failed the same way.

### Why

The library reads the light sensor's calibration from `/proc/idme/alscal` at every reading. On this camera `/proc/idme` does not exist. The kernel reads the identity store once, at the end of its own start-up, at about 2.7 s. The eMMC appears at about 4.8 s. The read fails silently and the directory is never made.

The kernel is Amazon's binary and has to stay. So this cannot be fixed in the kernel.

Whether `/proc/idme` existed under Amazon's full system is an open question. The timing in our logs of Amazon's own start says it should not have, and that does not fit a product that shipped with working night vision.

### The calibration trick

Our pipeline runner is the main program of its process, and the dynamic linker looks for a function in the main program first. So `gstrun` provides its own `open()` and `fopen()`:

- For the one path `/proc/idme/alscal` they return a file in RAM.
- Every other call is carried out as the C library would.

At start, when the pipeline uses night vision, `gstrun` reads the one entry `alscal` from the identity store into that file. It keeps nothing else of the store.

With that, Amazon's logic ran as designed. Measured with somebody at the light switch:

| Event | Result |
|---|---|
| Room goes dark | Night after 5 s. LEDs at 50 %. Picture black and white at 30 frames/s |
| Lights come on | LED power steps down twice, then day, 6 s after the lights |
| Dim room, not dark enough for night | Day mode, about 13 frames/s |

One library message remains unexplained: `ALS calibration: additional 7 bytes have not been parsed`.

Day or night can also be forced while the stream runs. `gstrun` watches a small settings file once a second and sets the element's `override-state` property (0 automatic, 1 day, 2 night) when it changes. The pipeline is not restarted.

## Sound

The video chip offers the microphone twice: as raw samples, and already encoded as Opus in the same qbox framing as the video. We use the encoded one. A GStreamer `funnel` element merges video boxes and audio boxes into the one pipe, and the RTSP server tells them apart by the sample type.

The audio becomes a second RTSP track. Both tracks carry the chip's clock, and the server sends RTCP sender reports every five seconds so that players keep sound and picture together. They stay within a few hundredths of a second.

### The silent microphone

Every recording measured about -83 dB, flat, even with somebody talking next to the board. A long hunt followed:

- The mixer said not muted.
- The codec's microphone bias register read 2.5 V, as the kernel driver says this board needs.
- The chip's configuration showed one microphone at full gain.
- Raising the capture volume raised the noise floor, so the input amplifier was alive.
- `gc6500_sensor_enable` looked like a candidate. It is not: with 0 the **video** stops. It is the picture's privacy switch.

Then the owner found it. The microphone is a small electret capsule on a lead, and it was not plugged in. Plugged in, speech measured -22 to -36 dB.

The lesson is the usual one: check the connector first. On an opened camera the microphone and the speaker are both easy to leave disconnected.

The chip returns to capture volume 6 of 12 at every start. Amazon's software never set it. Our stream script sets it after each start (default 10).

## The speaker

The speaker did not work at first, and the first symptom was a hang: with the output path switched on, the player never finished, and closing the sound device took about 100 seconds.

The sound device was "running" with its hardware pointer at zero. No sample ever left. The audio clocks were missing.

### The cause

The TLV320DAC3100 is the clock master in this design and takes a master clock from the video chip. That clock was there all along. The fault is in the kernel's codec driver. Its power control for the master clock is declared on the clock selection register with bit position 0. Powering it sets bit 0 of that register.

- At 8, 16, 32 and 48 kHz the driver's table selects the master clock pin (register value `0x00`). Bit 0 turns that into `0x01`, the bit clock pin. The chip is supposed to generate that bit clock itself, so nothing moves.
- At 11.025, 22.05 and 44.1 kHz the table uses the chip's PLL (`0x03`). Bit 0 is already set there, and the fault does nothing.

The first proof was a hand correction: writing the register back to `0x00` during playback made samples flow, and the camera's own microphone recorded the test beeps.

The driver cannot be replaced, because the kernel only loads modules signed by Amazon. Why Amazon's own system was not stopped by the same fault was not found.

### The fix that needs no patch

Play at 44.1 kHz. `native/speak.c` converts whatever it is given to 44.1 kHz, two channels, and writes to the sound device with plain ioctls. It also turns on the one mixer switch without which the driver has no path to the speaker.

`native/speakd.c` put that on the network: a small web service on port 8555 that takes a WAV file and plays it. It became the control service described below.

## Two-way talk and echo cancelling

### Talking through the stream

Talk-back uses the ONVIF "backchannel" over RTSP. A client that asks for it is offered a third track that it sends to: G.711 at 8 kHz. The server decodes it and pipes it to `speak`. One talker at a time.

Without echo cancelling the talker hears himself back through the microphone. The first answer was a **hold-back**: the talker is not sent the microphone's sound while he talks and for half a second after. Everybody else hears everything.

### The video chip's echo canceller

The GC6500 has an echo canceller. Getting it to work took most of a morning, and the path is worth recording because almost every step looked like a dead end.

| Tried | Seen |
|---|---|
| The run-time switch in Amazon's library (`gc6500_aec_enable`) | No measurable effect on the echo, at any volume |
| Switching that run-time switch off again | The video chip hung, every time. The pipeline restarted it after 15 to 20 s without picture |
| The property `aec=true` on the microphone source element, with nothing else changed | The microphone stream failed after some seconds |
| The same, with the speaker's sound device running at 16 kHz | **About 30 dB of echo removed within two seconds** |

The explanation: with `aec=true` the canceller sits in the microphone's path and takes its reference from the amplifier chip's bus. The microphone then runs on that bus's clock, at the microphone's rate, 16 kHz. When the clock stops, the microphone stops.

And 16 kHz is one of the rates the kernel driver gets wrong.

### What it takes

`native/spkbus.c` keeps the speaker's sound device open at 16 kHz for good and plays silence into it.

- It watches whether samples leave the device. When they do not, it writes the two clock bits of the codec's register back to 0 directly on the I2C bus, past the driver. That happens once after the start. The device is never closed, so the driver has no reason to write the register again.
- If five corrections do not get the clock going, it ends and frees the device. Everything then falls back: no canceller, hold-back on, playback at 44.1 kHz.
- Other programs no longer open the speaker device. `speak` hands its sound to `spkbus` over a local socket.
- With the device always running, the amplifier's output stage was always on, and a constant quiet hiss could be heard. `spkbus` mutes that stage when nothing has played for a second.

The stream script waits up to 25 s for the 16 kHz clock before it starts the pipeline with `aec=true`. Without the clock it starts without the canceller, so that picture and microphone never depend on the speaker.

### A second effect: automatic level control

The chip also has an automatic level control on the microphone. A loud speaker next to the microphone turns the whole microphone down by about 25 dB within ten seconds, and it recovers slowly. An early reading that the canceller "suppressed the room's background" was this effect and was wrong.

All echo measurements were made with the speaker hand-held beside the microphone on an open board. Echo in the assembled camera was not measured.

## The control service

`speakd` grew from "play a sound" into the camera's management interface: speaker volume, microphone volume, day and night, the status light, identify, the infrared setting, claiming, and firmware updates. The full description is in [control-api.md](control-api.md).

How it is kept safe:

- The same Digest login as the stream, on every request.
- Only clients on the camera's own subnet.
- It opens its port as root and then runs as an unprivileged account.
- One request per connection, with size and time limits on everything it reads.
- Anything that needs root (installing a login, writing an image) is done by a second, small program that checks the request again by itself.

Settings act at once and are kept in files, so they outlast a restart. The microphone volume is set on the video chip directly. The day and night choice is a number in a file that the pipeline runner watches.

## Names, addresses and discovery

When the camera first went onto a real network by Ethernet, a problem showed that had been invisible on the bench. The Ethernet port ran with the bootloader's placeholder hardware address, the same on every unit, and under one fixed name. Two cameras on one network would have collided on both.

### A per-unit identity

The identity store has the unit's Wi-Fi hardware address. It has no Ethernet address, because Amazon's product has no Ethernet socket. `native/ident.c` reads that one entry and derives:

- the name: `cloudcam-` and the last six digits;
- an Ethernet address: the same address with the "locally administered" bit flipped, so that it differs from the unit's own Wi-Fi address and from any maker's address;
- an ID for Home Assistant: the twelve digits.

### Why a bridge

Setting the address on the port does not hold. Amazon's driver puts the command-line address back every time the port is brought up, and refuses a change while it is up. Changing the command line would have meant a new bootloader in three places.

So the Ethernet script makes a bridge with the port as its only member, gives the bridge the unit's address, and puts the network addresses and the DHCP client on the bridge. If the bridge cannot be made, the script falls back to the port with the placeholder.

The port keeps two addresses: the fixed link-local one from the bootloader, so a cable straight to a PC always works, and one from DHCP. No default route is taken. The camera talks to its own subnet only.

### Discovery

`native/mdnsd.c` answers multicast DNS for `<name>.local` and announces a service, `_cloudcam._tcp`, with the unit's ID, model, firmware name and ports.

Two faults showed only with the real Home Assistant, not in our own tests. Home Assistant asks for about 200 service types in one packet. Our responder ignored packets with more than 32 questions, and its receive buffer was 1400 bytes. Both were fixed and are now in the tests.

## Home Assistant

The integration lives in its own repository, [amazon-cloud-cam-integration](https://github.com/NuckOfChorris/amazon-cloud-cam-integration) (domain `cloud_cam`). In short:

- The camera is discovered by its announcement. Nothing is typed into YAML, and no address or login is kept in a file.
- One device with a camera, a media player for the speaker (so text-to-speech works), numbers for the two volumes, a select for night vision, a "stream in use" sensor, a status light switch, an identify button, and the infrared switch and slider.
- It reads the camera's values at set-up and never pushes stored defaults to the camera.
- When the camera's address changes, discovery puts the stored address right.

It was tested end to end on a throw-away Home Assistant 2026.11.3 against the real camera. Before the integration existed, the camera ran as a Generic Camera entry with picture and sound.

One limit seen there: Home Assistant's HLS route carries no sound, because its own stream component does not pass Opus on.

## The front light

Before `bench15` the light flashed blue for ever. The reason: the light chip runs small programs by itself, the bootloader starts "blue on, blue off" at every start, the kernel driver deliberately does not reset the chip, and nothing in our image touched it. The same property means the light keeps flashing its last pattern through a processor reset, so it must never be read as proof of life.

`native/ledd.c` makes the light mean something:

| Light | Meaning |
|---|---|
| Off | Running, nobody is taking the stream |
| Steady dim blue | At least one client is playing the stream |
| Red and green, flashing | A fault for more than ten seconds: no picture from the video chip, the stream program not reporting, or no network address |
| Blue and green, slow pulse | Unclaimed: no login, waiting to be given one |
| White, quick flashing | "Identify" for ten seconds, or the button held for two seconds or more |
| Blue, flashing | Still starting. The bootloader's own pattern, left alone until the camera is first seen working, or for two minutes |

The levels were checked by reading them back from the driver. The fault pattern was not tested on the real chip, and the colours and brightness were not judged by eye.

### The dim green that will not go away

Whenever the light should be dark, there is a dim green glow. It does not come through the light chip: it stays with all of the chip's outputs at 0 and no program running. It is absent while the bootloader runs and appears some seconds into Linux, about when the video chip comes up.

It was settled later with somebody watching the light while one thing at a time was changed: dark with the video chip in reset, green again with the chip started and no stream, dark with the picture sensor switched off through the video chip's pin 5. **The green is wired to the sensor's power**: a "camera is on" light that no software can turn off while there is a picture. With privacy on the chip is in its loader state and the green is out.

## Button reset and claiming

The end goal is a camera with no wires attached, ever. That needs a way to give the camera a login, and to take it back, without a cable.

- **Hold the button for ten seconds:** the login and the settings are forgotten, and from release 1.5 the stored Wi-Fi networks too; a camera without a cable then restarts in set-up mode (below), where anybody with a phone can give it a network. Before set-up mode existed a reset kept the networks, because without them nothing could have reached the camera again. The firmware and the SSH key are not touched.
- **Press it five times:** set-up mode with everything kept, for a changed router or password.
- **An unclaimed camera** pulses its light, says `claimed=0` in its announcement, and accepts a new login for five minutes after a button press.
- **Home Assistant claims it:** it makes a random login, encrypts it to a key the camera offers, and sends it. Nobody types a password.

The design splits the work so that the program facing the network cannot install a login:

- `speakd`, unprivileged, receives the encrypted claim, decrypts it, computes the hash and writes a request file.
- `native/keyd.c`, root, reads the button, owns the five-minute window, and installs the request only if every condition holds. A request at any other time is deleted unread.

The cryptography is NaCl's `crypto_box`, from TweetNaCl on the camera. It keeps the login from somebody who only listens. It does not protect against somebody who can alter traffic on the network during the five minutes; the button press is what limits that.

Tested with 52 checks on a Raspberry Pi, and on the camera with injected button events. **The physical button had not been pressed in a test when this was written.**

## The two-slot bootloader

A way to write a new image from the running camera would be easy to build and would be a trap: one bad image, and a camera with no wire is dead. Updates over the network need a second slot and a bootloader that falls back **by itself**.

### What Amazon's scheme does and does not do

Read in the source:

- The slot record is eight bytes in the `misc` partition: per slot a priority, a tries count and a "successful" bit.
- The first-stage loader reads it only to choose which **copy of the bootloader** to load. It cannot write the eMMC. It counts bootloader starts that did not finish, and after three it loads the other copy, or the NOR copy.
- Nothing in Amazon's bootloader counts tries or falls back when **Linux** fails.
- Amazon's own functions that write the record write the first block of `misc` from an uninitialised buffer. They stay blocked in our builds.

Our eighth build went to recovery on every doubt. Recovery needs a cable.

### The ninth build

The rules, in short:

1. It chooses the Linux image from the slot record, whichever copy of the bootloader is running.
2. A preferred slot marked successful is started.
3. A preferred slot not marked successful is **on trial**. Its tries count goes down by one before its image is read. If that count cannot be written, the trial does not go ahead.
4. When the tries are used up and Linux has not marked the slot successful, the other slot is started and the failed one is **parked**: priority 1, never 0. With a slot at priority 0 the first-stage loader stops falling over to the second bootloader copy and goes to the NOR copy instead.
5. A slot is given up only when the other slot's image has just been read and checked. Otherwise the camera keeps trying what it has.
6. An image is checked before use: marked `bench`, header as our tool writes it, SHA-1 of kernel and ramdisk, and the command-line checks.
7. If nothing can be started and the bootloader came from the eMMC, it waits a minute and restarts. Waiting in recovery is no use to a camera without a cable. Recovery is left for a start from the NOR copy.
8. It writes exactly one thing by itself: the 512-byte block of `misc` that holds the record. It reads the block first, changes eight bytes, writes, and reads back.
9. The kernel is told `panic=5`. Amazon's setting stops for ever after a panic.

Linux's side is `native/slotctl.c`. At every start it checks whether the running slot is on trial. If so, it waits until the camera **works**: picture arriving from the video chip, a network address, and a login accepted by the control service since this start. When that has held for twenty seconds, it marks the slot successful. If it has not come about within 300 s, it restarts the camera, which costs the trial a try.

`/system` is always `system_a`, so one image serves both slots. The camera's `system_b` holds another firmware version.

### What the review changed

An independent review of the first version found five things. Four were fixed before anything ran. The parking priority above is one. Another: a single failed read would have parked a proven slot; reads are now tried twice and a slot that has been successful is not parked for an unreadable image.

One finding stayed open at first. Between the jump to Linux and the start of Linux's own watchdog program, the hardware watchdog was off, as in Amazon's build. A new image whose kernel panics restarts after five seconds, but one in which `init` runs and none of our programs do would just have sat there. A guard script and a tenth bootloader build closed that later; see [looking after itself, and other additions](#looking-after-itself-and-other-additions).

### A bug of our own

The first version of `slotctl` counted its time limit on the wall clock. The camera's date jumps forward by years during start-up, when the system sets it. So every trial start restarted the camera after about twelve seconds. With the eighth build still installed, which does not count tries, that was an endless restart loop. It was broken at the bootloader prompt by marking the slot successful by hand. The fix is a forward-only clock.

The rule that came out of it: never leave a slot on trial while the installed bootloader cannot count tries.

### Installing it

Order mattered. With a proven bootloader in `uboot_a`, the new one went to `uboot_b` first. Slot b was then made preferred and put on trial, so the first-stage loader loaded the new build from there while the old one stayed untouched in `uboot_a`. Only after the whole test list had passed for real did the new build go to `uboot_a`.

Proven with the camera's own first-stage loader:

- both bootloader copies load and verify;
- a trial on slot b that is confirmed;
- a trial on slot b that fails and **comes back to slot a by itself**;
- a trial on slot a through the new copy in `uboot_a`.

Both boot slots now hold our image. Amazon's Linux image is no longer in a boot slot. The NOR copy stays the eighth build: its only job is recovery by cable with the reset button.

## Signed updates over the network

With fallback in place, the update itself is small. The details are in [control-api.md](control-api.md#firmware-updates-over-the-network); the shape is:

1. A tool on the PC signs a boot image with the owner's update key (Ed25519) and wraps it in an update file. The tool refuses anything the bootloader would not start.
2. The update file is sent to the control service with the camera's login.
3. The control service only stores it in RAM for the updater.
4. The updater, `native/otad.c`, runs as root. It checks the signature and the image, parks the other slot, writes the image there, reads it back, puts it on trial for three starts and restarts the camera.
5. The bootloader starts the new image on trial. `slotctl` confirms it once the camera works, or the camera goes back.

Design points:

- **The login alone installs nothing.** The update must be signed. The public key is compiled into the updater.
- **Nothing sent to the camera reaches its storage unchecked.** The file is checked in the updater's own memory and written from there.
- **The running slot is never written.** While the other is being written, the record says it holds nothing startable, so a power cut in the middle leaves a record that tells the truth.
- The updater opens the two boot slots and nothing else.

### The review, and a bug that would have bitten on day 25

The updater is the one program that writes an image as root on the say of something that came over the network. It was reviewed independently before it went on the camera. The review found no way to get an unsigned image written. It found seven robustness defects. The most important one was older than the updater:

> **The millisecond clock in all our programs was a 32-bit `long`. After 24.86 days of running, every login would have been refused.** The login nonces, the claim window and the name announcements all depended on it. A restart cleared it.

No test had run for 25 days. A camera meant to run for months would have hit it, and could not have been updated out of it over the network, because the update needs a login. It is fixed in all programs.

Others from the same review:

- A client without the login could hold the single-threaded control service for hours by sending its headers a byte at a time, and so keep a new image from ever being confirmed. Headers now have ten seconds in all.
- The hand-over place for an update was on persistent storage, where a misbehaving service could block it for good. It is in RAM now.
- The updater accepted signed images that the bootloader would then refuse. It now applies the bootloader's checks.

One more bug was found simply by trying the updater on the camera: it called a helper through `/bin/sh`, which Android does not have.

### The failing update

The proof that matters is an update that fails. A test image was built without its control service, so that no login can ever be accepted and its trial cannot pass. It was signed, sent over the network, and then **nothing was touched**.

| Time after sending | What |
|---|---|
| 12 s | Written, on trial for three starts, restart |
| 5 min | Linux: the camera did not come to work in 300 s. Restart. Two starts left |
| 11 min | The same. No start left |
| 16 min 36 s | Bootloader: the slot has no start left; falling back; the slot is parked |
| 17 min 23 s | The control service answers again from the old image and reports the update as `not-running` |

A bad update costs seventeen minutes without picture. Then the camera is back as it was and says what happened.

A good update is confirmed about 85 s after it is sent.

## The infrared setting

The infrared LEDs hang on a PWM output of the video chip. Amazon's night vision element sets their power itself: 50 % when it goes to night, other values as it steps through its night states.

The setting adds a choice. With "fixed" off, nothing is touched. With "fixed" on, the pipeline runner holds the LEDs at a chosen level whenever the element is in a night state: at once on a change, again for a few seconds after (the element sets its own value around a change), and once a minute.

Two things to know:

- **`gc6500_get_ir_led_power` must never be called.** Amazon's library takes its own lock twice in it and the process hangs. So what the chip holds cannot be read back, which is why the level is re-applied instead of checked.
- **Not verified by eye.** Every set call returned success, but in a lit room the picture's brightness proves nothing, because the exposure compensates. One indirect confirmation came later, in a dark room: the motion detector's "exposure stable" flag drops for about 0.7 s at exactly the moments the level is stepped. A look by a person is still owed.

## Updates from Home Assistant

The integration got the client side of the update. Two parts:

- **An upload.** The integration's options have "Upload a firmware file". Home Assistant keeps the last uploaded `.ccupdate` file in its configuration folder. Nothing is sent to a camera at that point, and one file serves every camera that is signed for it.
- **A Firmware update entity** per camera. When the kept file names another image than the one the camera runs, the entity offers it. Install sends the file and follows the camera: sending, checking, writing, restarting, trial, installed. It takes about 85 seconds. If the camera refuses the file, the install ends with the camera's reason; if the camera returns to its old image, it ends with a message that says so.

Two details were worth getting right. The integration reads the camera's firmware again whenever the camera has been away, and sets the entry up afresh when it changed, so that entities that came or went with the firmware follow. And the offer is "whatever was uploaded, if it differs", not "newer": the build names say nothing reliable about order, and going back to an earlier image is a legitimate wish.

It was tested by going from `bench20` to `bench19` and back, and then to `bench21`, each time from the entity. A file that is not an update file is refused at the upload.

## Wi-Fi networks without a cable

The requirement was plain: after development every wire comes off the camera for good, so a change of Wi-Fi network must not need one.

The design avoids the usual trap, where a new network replaces the old one and a typing mistake strands the device:

- The camera keeps **up to four entries** and joins whichever network is in range, preferring the one stored last.
- A network is **added** beside the others. Nothing is removed unless asked. Even a stored name entered again with another password is kept as a second entry beside the first, so a mistyped new password for the network in use changes nothing that works.
- A camera with no cable **refuses to forget** the network it is connected through, and its last network.
- So a planned change goes: add the new network while the camera is still reachable over the old one, switch routers, remove the old one later if at all.
- For the unplanned case (the old network is gone before the new one was stored), a second stored network is the way back: a phone's hotspot, stored once. With the hotspot on, the camera joins it. What is still missing there is a way to reach the camera's settings from the phone; see the list of things not done.

How it travels: the integration turns the password into the WPA2 key (PBKDF2, exactly what WPA2 does) and sends name and key sealed with NaCl `crypto_box` to a key the camera makes at every start. The password itself is neither sent nor stored anywhere. The control service, which is not root, only opens the seal and hands a one-line request to a root helper (`native/wifid.c`), which checks it, rewrites the list and `wpa_supplicant`'s file, and has Wi-Fi started or told to read the list again.

**A second review, and what it changed.** The helper was reviewed independently the same night, like the updater before it. The first version had real holes, and they are worth listing because they are the kind that hide in "it works":

- A stored name sent again with a new password **replaced the working key in place**. One typing mistake, and a camera on its only network would have been gone. That is where the "second entry" rule comes from.
- Nothing stopped the removal of the network in use, or of the last one.
- The start-up script changed owners and modes of files inside a directory that the Wi-Fi software's own user can write. A compromised `wpa_supplicant` could have had root hand it any file. The files moved to a directory of root's; the script no longer changes an owner or a mode.
- The pipeline runner, which is root, wrote the motion state into a directory owned by the unprivileged services' user. A planted link there would have aimed root's write at any file, the boot slots included. The state moved to a directory of root's and is never opened through a link.
- The list and `wpa_supplicant`'s file could drift apart after a failed save or a power cut at the wrong moment. Both are now written, then both moved, then the directory made durable, and the second is made again from the first at every start.
- A sealed request could be sent again by somebody who had recorded it. Requests now carry the list's sequence number.
- The helper told a client that came in over Wi-Fi "stored" only after it had taken the link down. It now answers first.

**What is proven and what is not.** The helper, the control service's side and the Home Assistant dialogs were tested with stand-ins for the radio (62 checks on the helper, the first version of which found a real bug of its own: a request with a word too many was accepted). Until 1 December 2026 no network had been joined: the test unit's antenna connector was damaged, and the radio was deliberately not started without an antenna.

### On the air (1 December 2026, releases 1.1 to 1.3)

With the antenna repaired, the owner stored his network from Home Assistant, and the camera did not join. Four faults came out, one after the other:

| Fault | What it looked like | Cure |
|---|---|---|
| **The driver sent from the hardware address 00:00:00:00:00:00.** It takes its address from the kernel's copy of the identity store, and on our firmware that copy is empty (the kernel reads the store before the eMMC is there) | The scan heard the network at a strong level; every join ended after three seconds as `ASSOC-REJECT status_code=1`. An earlier attempt had ended the same way and was put down to the antenna | The driver accepts a line `MacAddress=` in its settings file. The start-up script lays a copy of Amazon's settings directory, in RAM, over the original, with the unit's own address added (`native/wifi-init.sh`). Nothing on the eMMC changes |
| **Amazon's `wpa_supplicant` does not look again** when its first look finds nothing | It sat `DISCONNECTED` for minutes beside its access point. `reconnect` is answered with OK and does nothing | The script sends `scan` every 20 s while the state is `DISCONNECTED` or `INACTIVE` |
| **The cable's port keeps its address and route when the cable is pulled.** It is the processor's side of a built-in switch and never loses its link | The cable was unplugged and the camera, still on Wi-Fi, answered nobody: every answer left by the dead port | A routing table of its own for whatever comes from the Wi-Fi address; the name service answers on every interface (release 1.2) |
| **The watchdog took "has an address" for "on a network"**, and the DHCP client keeps the address when the access point is gone | A lost access point would never have been noticed | An address on a Wi-Fi interface counts only while the interface is joined (release 1.3) |

Then, with no cable:

| Test | Result |
|---|---|
| The stream for nine minutes | 15,163 frames with sound, no packet missing |
| The Wi-Fi link cut on purpose | The watchdog started Wi-Fi again at 300 s; back on the network at 354 s |
| An update made to fail, sent over Wi-Fi and left alone | Three trial starts, then the bootloader went back to the old image; the camera answered again after 18 min 24 s |
| Real updates over Wi-Fi | 10.8 MB taken in 2 to 3 s; confirmed about two minutes later |
| A power cycle | Joined by itself; found by name within 90 s |

One camera, one router, a few hours: that is all this proves.

**What the driver cannot do: be an access point.** It reports the mode as supported, but `wpa_supplicant` fails with "Failed to set beacon parameters", and the module has no such operation in it: it is a client-only build. So a camera that knows no network could not be reached without a cable. The next section is what was done about that.

## Set-up mode: the camera as its own network

The owner's requirement: a camera handed to somebody else has to be connectable to their network with a phone and nothing else. A fixed hotspot name and password stored in the firmware was ruled out as no answer.

### Two things in the way

| What | Finding |
|---|---|
| Amazon's driver `mt_wifi.ko` | A client-only build. Its symbol table has no operation for starting an access point or setting a beacon. Nothing on top of it can change that: not `wpa_supplicant`, not hostapd, not Wi-Fi Direct. Amazon published no source for it (the driver's directory in their kernel tree holds one empty file) |
| Any other driver | The kernel is built to take only modules signed with Amazon's key (`CONFIG_MODULE_SIG_FORCE`). It also cannot unload a module (`CONFIG_MODULE_UNLOAD` is off) |

### Loading a module of our own

Root can reach the kernel's memory through `/dev/mem` on this processor. `native/apload.c` uses that for one thing:

- It finds the kernel function that judges a module's signature (`mod_verify_sig`) in `/proc/kallsyms`.
- It checks that the function's first two instructions are exactly the ones this kernel build has. Any other kernel is left alone.
- It replaces them with "return 0", loads the module, and puts the two instructions back, whatever the kernel answered.

Nothing on the storage changes and a restart undoes everything. A module has to end with the kernel's marker for an appended signature, or the kernel refuses it before that function is asked.

This was shown twice before it was relied on: a copy of Amazon's own module with one bit of its signature changed went from "refused" to "already loaded", and a ten-line module of ours wrote its line into the kernel log.

### The driver that can, and whose it is

MediaTek's own access point driver for this chip (version 4.0.1.3, the package `mt7628-p4rev-120395` of their SDK for Linux 3.10.14) does everything needed inside the driver, WPA2 included, with no hostapd. It builds as a module against Amazon's published kernel source with the camera's own configuration (`/proc/config.gz`), with a current GCC (`tools/apdriver/build.sh`). Every kernel function it needs is one Amazon's module uses as well, plus two that are in the kernel.

Our changes to it (`tools/apdriver/apply_cloudcam.py`):

- **It can never write the flash chip.** Its one write function becomes a line in the kernel log, and the build refuses a module that still refers to a flash write. The driver would write its calibration table back on some paths, and on this camera any write to the NOR chip clears the chip's protection.
- Warnings are not errors, and the compiler may not merge byte stores into unaligned word stores (the fault that froze the first bootloader build's network code).

**The source is not ours and is not here.** MediaTek gives it to manufacturers under an agreement. Its files call it a confidential, unpublished work. Copies are on the web because other people put them there, not MediaTek. This repository holds our changes and the build, never the source and never the built module, and an image built without the module simply has no set-up mode. On the test camera the module is used; that was the owner's decision for his own cameras, made knowing all of this. Whether you may do the same is for you to judge.

A way with nothing of MediaTek's in it would be the camera reading a Wi-Fi QR code through its own lens. That is not built.

### One driver for each start

Because a module cannot be unloaded, a start has Amazon's driver or MediaTek's, never both. So set-up mode is a kind of start, decided at the top of the Wi-Fi script before either driver is loaded (`native/wifi-init.sh`, `native/setup-init.sh`):

| The start is in set-up mode when | Why |
|---|---|
| No network is stored | A camera that was never given one, or one that was reset |
| The button was pressed five times | A changed router or password; the login and the settings stay |
| A network given in set-up mode could not be joined | See "A mistyped password" below |

It is never entered just because Wi-Fi is down: somebody nearby could otherwise wait for a router to fail and point the camera elsewhere. A camera on a cable with nothing stored is left as it was.

In set-up mode the camera is a network named like itself (`cloudcam-<last six>`) on channel 1, with the address 192.168.4.1. Android's `dnsmasq`, which is on the camera already, gives addresses to whoever joins and answers every name with the camera's own address. (Its standard input has to be a pipe that stays quiet: it takes orders there, and when the input ends it spins.) The front light shows Amazon's "set me up" pattern.

### The page

`native/setupd.c` serves one page on port 80 (`native/setup-page/index.html`). A phone that joins a network asks for a known address to find out whether it has the internet; every such request is answered with a redirect to the page, and the phone opens it by itself.

The network has no password, because the camera has nowhere to show one, and a fixed one would be a secret that everybody knows. Everything said on it can therefore be heard nearby, so:

- The page works the WPA2 key out from the password itself (the 4096 rounds of PBKDF2 that WPA2 specifies, written out in the page's script, because a browser offers its own only to pages loaded over HTTPS). The password never leaves the phone.
- The name and the key are sealed to a key the camera offers (TweetNaCl in JavaScript, public domain, served beside the page). It is the same box and the same request as the control service's, and the same program stores it.

That keeps a listener out. It does not keep out somebody who puts up a network of the same name with a page of their own; no set-up over an open network can. That is why set-up mode needs an empty camera or the button, and why it ends by itself: after ten minutes with networks stored, twenty once a phone has joined.

The page's own script is tested by running it outside a browser against the real server (`tools/pi-tests/pi_setup_test.py`): the key it sends for the published WPA2 test vector is the published key.

### A mistyped password

A network given in set-up mode is on trial in the start after it. Joined: the trial is over. Not joined three minutes after `wpa_supplicant` was started: the network is forgotten again and the camera restarts into set-up mode, where the page says what happened. Without that, one typing mistake would leave a camera nobody can reach.

### What was seen

| Test | Result |
|---|---|
| The driver alone, for one start | Another computer saw the network (WPA2 in that test) in every scan for 150 s |
| Set-up mode entered by a flag, and by five button presses | The open network on the air 80 s after the restart; the page server and `dnsmasq` running; fifteen nearby networks listed |
| A network given (a request written by hand) | Stored, restart, joined, trial over |
| A network that cannot be joined (every network disabled for that start) | After three minutes: forgotten, back in set-up mode, marked as failed |
| Nobody comes | A normal start after ten minutes |
| **The owner, with his phone and the real button** (2 December 2026) | White flash, the blue and green pulse, the network, the page, his network typed in, the camera back on his network and in Home Assistant |
| The reset's chain (release 1.5), with the network put back afterwards | Networks forgotten; in set-up mode 65 s later |

On the owner's one try the page was slow to open. Two things that fit were changed afterwards: the radio no longer leaves its channel to list networks once a phone has joined, and the page server no longer makes one connection wait for another. It has not been tried again.

## Motion

Motion detection was expected to be work. It turned out that Amazon had left a complete detector on the camera, and the work was finding out how to listen to it.

### What is there

A search of the system partition for "motion" found a GStreamer element `motiondetect`, a library `libmotiondetect.so`, and a configuration file with comments. The pipeline description inside Amazon's video service showed how they fed it: not from the video, but from the video chip's **second output**, `/dev/video1`.

On that output the chip sends 146,056 bytes for every frame: its encoder's analysis of the picture, in the same qbox framing as the video. The detector's own debug output names one part of it, a block of motion-estimation results with one cost per macroblock, 80 across and 45 down.

The video chip also turned out to offer a long list of picture controls through the kernel's camera interface (a tool, `native/v4l2ctl.c`, lists them): digital zoom, pan and tilt, flips, bitrate, key frame distance, noise filters and more. They are not used yet.

### Listening to it

Adding the element to the pipeline was easy: a second source on `/dev/video1`, the detector, a sink. It ran, used a few per cent of the processor, and put out a record per frame.

The hard part was the empty room. It was night, nobody was there, and the camera lay on top of a PC looking at nothing that moved.

1. **The event Amazon listened for never came.** Amazon's video service has the name of an event, `GstMotionDetectEvent`, in it. A probe for that event caught nothing, and at first there was no way to tell a wrong hook from a detector with nothing to report.
2. **Stimuli that did not count.** The camera's own front light, console traffic on the serial adapter's LED (in view), stepping the infrared LEDs, digital zoom, flipping the whole picture: the detector's block count stayed at zero or just under its threshold. Stepping the infrared level did show up, as a dip in the "exposure stable" flag, which is the detector correctly refusing to call a change of light "motion".
3. **Replay.** A few seconds of `/dev/video1` were recorded to a file. Still frames from that recording, with random values written into one area for two seconds' worth of frames, were played back through the detector on the camera, by way of a pipe into `filesrc` with the block size set to one frame. `tools/motion_replay.py` does this.
4. **The cost table was the wrong place.** Writing "movement" into the per-macroblock cost table that the debug output names did nothing. A scan, perturbing one stretch of the frame after another, found the part the detector really judges by: a map of one byte per macroblock at the start of the frame.
5. **With that, the detector fired**, logged "Motion state changed to true", and the probe still caught no event. The event is simply not sent in this output mode. But now there was ground truth, and the per-frame record could be decoded against it: one word follows the motion state exactly, and another, forty words further on, is the detector's level.

So `gstrun` reads the records, not the event. It holds motion for ten seconds after the last "motion" frame, so that a client asking every two seconds misses nothing, and it holds motion off for five seconds after night vision switches (and then until the detector has said "still" once), because the filter moving and the infrared LEDs coming on are not something moving in the room.

### State

Proven end to end with replayed data on the installed image: the control service's `/motion` turned on with a level of 208 to 247, and the Motion sensor in Home Assistant followed within two seconds and cleared again. A person walking past was seen later, by day, at the default sensitivity. The detector is Amazon's, with Amazon's thresholds, running on the data it was built for, so there is reason to expect it to behave; the sensitivity (0 to 100, default 66, "medium" in Amazon's configuration) is a setting in Home Assistant for when it does not.

Motion is not object recognition. It cannot tell a person from a cat or a shadow.

## Later additions

A morning's work on top of all the above (`bench23` to `bench25`), each piece small because the groundwork was there. The details are in [control-api.md](control-api.md).

**Picture settings.** The video chip shows itself to Linux as a USB camera, and its settings are V4L2 controls on `/dev/video0`. `gstrun` sets five of them from files that the control service writes: flip, mirror, bitrate, key-frame distance, frame rate. Each was measured on the running stream. The zoom, pan, tilt and crop controls take values and do nothing.

**The light sensor and the night state** are reported, the first by calling the same function of Amazon's library that their night vision uses.

**A log that would have filled the RAM disk.** With the motion detector running, about one reading in ten of the light sensor fails, and Amazon's night vision element prints a line each time: 2 MB a day into a 117 MB RAM disk. One environment variable (`GST_DEBUG=gc6500nightvision:0`) ends it. It was found by looking at a log after seven hours, not by a test.

**Privacy** is done by ending the pipeline, not by masking the picture: with nothing reading the sensor or the microphone there is nothing to leak.

**The clock.** The camera has no clock that keeps time while it is off. The control service keeps one privilege when it gives up root, the one to set the clock, and whoever manages the camera tells it the time.

**Motion zones.** The detector's `zones` property was known to exist. What it means was found the way the motion record was: by replaying recorded analysis frames with movement written into chosen places, with a zone here or there. They are rectangles to ignore, in pixels of the picture. The same replays showed that an earlier reading of the detector's block map was wrong (it is 120 x 68 blocks of 16 pixels, not 80 x 45).

**A still picture** is the stream's latest key frame handed out over HTTP: the cheapest thing that works. The client decodes it.

**Clips of motion** are the stream's own frames appended to a file while the motion state says so. No container, no index, nothing that a power cut can leave half-written in a way that spoils the rest; the client puts a clip into an MP4 file when somebody wants to see it.

**The video chip's configuration.** Amazon's library boots the chip at every start of the pipeline and sends it a configuration file: which processing objects the chip builds. `gstrun` can answer the library's open of that file with one of ours (`GEO_CONFIG`), by the same trick as the light sensor's calibration. What was learned with it:

- With a second H.264 encoder in the file (a 640 x 360 scaler off the dewarp object, an encoder on a third channel), the chip builds it: the video device then reports two multiplexed channels and has a second set of encoder controls, and the chip's own log speaks of the new stream.
- Its frames did not come out. Amazon's source element delivers the first stream only, and how a second multiplexed channel is started was not found.
- The chip's analysis output, which motion needs, went silent with that file, and Amazon's element then declares a hang every few seconds.
- The chip's raw output device also offers plain pictures (NV12 and grey, from 160 x 96 up) when the configuration asks for them: another way to a small picture, not tried.

So no image uses a configuration of ours. Two tools came out of it that are useful anyway: `gstrun list <element>` prints an element's properties on a camera that has no `gst-inspect`, and Amazon's source element prints the chip's own debug log when it detects a hang.

## The second stream

The paragraphs above end with "its frames did not come out". They did on the next attempt, and the reason is worth keeping.

- **The numbering.** The first attempt gave the new encoder the third channel and stream id 2, and left Amazon's analysis output (`raw0`, which motion reads) on the second channel with stream id 1. The chip built it, but the second multiplexed unit then described itself as a fixed 1920 x 1080 and starting it gave nothing, and the analysis output hung. **The encoders have to have the low numbers:** second encoder `CH2` / stream id 1, `raw0` moved to `CH3` / stream id 2. Then the second unit reports 160 x 120 up to the configured size, and the analysis output delivers.
- **Starting it.** The kernel's driver is the stock UVC one with a "MUX" pixel format; it knows nothing of channels. "Channel start" and the rest are UVC extension-unit controls that Amazon's source element maps as V4L2 controls when it opens the device, one unit per possible channel. Control `0c00006b` set to 1 starts the second channel; `0c000011` is its size (width << 16 | height), `0c000012` its frame interval in 100 ns, `0c000016` its bit rate, `0c00001b` its key-frame distance.
- **Where its frames are.** In the same data as the main stream's, through Amazon's source element and night vision element alike. They differ in the stream id in the box header (bytes 14 and 15): 0 and 1.
- **In the firmware.** Nothing of Amazon's is in the image: `gstrun` reads their configuration file on the camera at every start, adds the two objects and renumbers `raw0` in a copy, and hands the copy to their library by the same means as the light sensor's calibration. `rtspserve` serves boxes with stream id 1 at `/sub`.
- **What it costs.** The main stream measured 29.2 frames a second without it, 28.4 with 640 x 360 at 5 frames a second, 27.8 with 1280 x 720 at 10. With both at 30 the chip gives about 24.5 each.

Not known: night vision with both running over a day and a night, runs of hours, more than two encoders.

## Looking after itself, and other additions

Added after the above (`bench26`), details in [control-api.md](control-api.md):

- **A watchdog of our own** (`watchd`): no network address, no answer from the control service or no picture for a long time means Wi-Fi, the service or the camera is started again, with a patience that doubles at each restart so that a router that is off does not make the camera restart all day. It also cuts back the logs in RAM.
- **The trial's last line of defence.** Reading the kernel's watchdog driver showed that the hardware timer is only started when a program opens the device, which Android's `watchdogd` does about eight seconds into the start, and that it is then fed whatever our programs do. So an update whose programs do not run would have sat there for ever. A shell script that needs none of them now restarts a camera whose slot is still on trial after seven minutes.
- **What is left of that gap** is the kernel's first ten seconds. A change to the bootloader for it is written (`tools/uboot-build/apply_bench10.py`: the timer armed for a minute across the jump) and its one doubtful step was shown to work from the running Linux: the timer counts down from its limit, so Linux's driver writing its smaller limit under a running count fires nothing. It was then built and run from RAM: with the normal image Linux took the watchdog over and stayed up; with a test image that never starts the watchdog program the camera was reset 60 s after the jump and came back through the installed build. After that it was written to both bootloader slots, one at a time, with the same tests through the camera's own first-stage loader in between.
- **Maintenance access with a switch**, and **no going back without the button**: an image older than the running one is refused unless somebody pressed the camera's button in the last five minutes.
- **Storage that stops answering** (release 1.6). Once, after a power-up, every read from the eMMC failed. The stream and the control service went on from memory, anything not in memory hung, and nothing would have restarted the camera until a write hung the control service. A plain restart cured it and it has not come back; the cause is not known. `watchd` now reads a block from the chip itself once a minute, in a child process, because such a read can hang for good and cannot be interrupted. Five minutes without an answer: the camera is restarted by the kernel's own call, with no program to load and nothing to write. The first version of this read failed on the real chip and only there: the test's stand-in was a small file, the eMMC is larger than a 32-bit file offset reaches, and the programs are built with 32-bit offsets. It was tried on the camera before it went into an image, which is the only reason that was found in time.
- **Sound detection** with Amazon's own detector. Two things were learned the hard way: the detector crashes when told a new choice of sounds while it runs, and GStreamer's filtered pop of the message bus throws away every message of a kind it was not asked for, so two filtered pops in turn lose each other's messages.

## Sound against picture

A check of the stream said that sound and picture were 0.3 s apart. Measuring it needed an event that is both heard and seen: forcing night vision moves the infrared filter, which clicks at the moment the picture's brightness jumps. That showed two separate things. The video chip marks sound about a tenth of a second late (the click came 129 to 144 ms after the picture's change), and a frame simply arrives 0.3 s after the sound of its moment because encoding takes that long. The stream server now moves the sound's time stamps earlier by a setting (90 ms) and holds sound until the picture of its moment has gone out. After it the click is 28 to 44 ms behind the change. See [control-api.md](control-api.md#sound-against-picture).

## Safety rules and the reasons behind them

These are the rules the project ran on. Each one has a reason that was learned the hard way or read in the source.

| Rule | Reason |
|---|---|
| Never load pad 5B. Only the serial adapter's receive input goes on it | It is a boot strap pin. A second listener made the camera start with a silent console |
| Transmit into the board through 1 k | Protects both sides if a pad is not what it seems |
| Listen before talking, dump before writing | No write to a chip until a verified copy of that chip exists off the device |
| Never send fastboot `flash:`, `erase:`, `set_active:`, or the `oem` commands that save or reset settings | On the stock bootloader `flash` and `erase` are open on a locked unit, and `erase` has no checks |
| Never sweep fastboot command names without a prefix | A word list contains `reboot`, `continue` and `boot` |
| Always write the explicit `fos:` in a flag command | Without it a locked unit writes a different word |
| **Never start Amazon's boot image unchanged on a converted camera** | Its ramdisk copies the eMMC bootloader over the NOR backup when they differ. With our key in the chip, nothing would start afterwards |
| No boot image header may name NOR partitions; never add `mtdparts=` | Either would undo the read-only NOR for the kernel |
| Start Linux only from a bootloader of ours that names itself in its prompt, after it has printed that the NOR is passed as read-only | Older builds had neither the refusals nor the read-only NOR |
| `go` bypasses every check | Only ever `go` to a bootloader just loaded and verified by checksum |
| Never send a bare Enter to the bootloader | It repeats the last command |
| `mmc dev 0 0` before any read or write of the main eMMC area | Another area may be selected. The same block number there is the identity store |
| No `mmc erase`, ever. Every write is a dry run first, then a write, then a read-back | Erase has no undo. The dry run has stopped real mistakes |
| Never set NOR write protection | WP# is grounded. A lock could not be undone without taking the chip off |
| Never write the NOR below 0x90000 from the bootloader | The loader, the key, the RPMB reference and the factory data have no second copy |
| Carry the NOR's 0x28000 region over unchanged | Without it the bootloader's tamper check blocks the kernel |
| The bootloader FIT must say version 0 | The loader raises a stored minimum version that cannot be lowered |
| Check the watchdog is off before a long operation at the prompt | A start that overruns about 23 s is reset |
| To power-cycle: unplug the camera and the serial adapter, wait 20 to 30 s, adapter first, then camera | The adapter back-powers the board and the eMMC may not reset |
| Do not read the front light as proof of state | The light chip keeps running its last pattern through a reset |
| Never `reboot` with an argument on the camera | `recovery` and `wipe-userdata` format `/data` |
| No service may be `critical` in the ramdisk | A dying critical service ends in a factory reset |
| With a shell on stock firmware, never write the NOR devices | The stock driver clears the chip's protection as a side effect of any write, where the board allows it |
| Never leave a slot on trial under a bootloader that cannot count tries | Endless restart loop |
| Never write a slot priority of 0 | The first-stage loader then skips the second bootloader copy |
| Never build a way to write the running slot, or any slot without a fallback | One bad image kills a camera that has no wire |
| Never call `gc6500_get_ir_led_power` | It deadlocks |
| Do not start the Wi-Fi radio without an antenna | The test unit's antenna is not connected; transmitting into nothing is not something to try on the only unit |
| Adding a Wi-Fi network never removes or replaces one | A device with no wire must not lose the network that works because of a typing mistake in the one that is new |
| A program that is root never writes a file by name in a directory another user can write | A planted link turns that write into a write anywhere. Found twice by review in one night |
| Keep dumps, keys and identity out of the repository | They hold the unit's serial number, addresses and keys, and Amazon's firmware is not ours to publish |
| The private update key and the bootloader signing key live outside the repository | Without the update key there are no more updates over the network. The bootloader key signs what the first-stage loader of a converted camera will start |

## What is not done, not tested, or known to be weak

### Not done

- **Set-up mode without MediaTek's driver.** The camera becomes its own network only with a driver whose source is not ours to give (see "Set-up mode"). A way with nothing of theirs in it, such as reading a Wi-Fi QR code through the lens, is not built.
- **Set-up mode beyond one try.** One camera, one Android phone, once. No iPhone has tried it, and the page was slow to open that once.
- **A real reset on a camera without a cable.** From release 1.5 a reset forgets the networks too and the camera comes back in set-up mode. That chain was run on the camera with the network put back by hand, not with a finger on the button and a new claim after it.
- **Wi-Fi beyond one network.** One camera, one router, a few hours on Wi-Fi alone.
- **A way in over a phone's hotspot.** A hotspot can be stored as a second network, and the camera will join it when the main network is gone. But there is no page on the camera for a phone to give it a new network with; today that still needs Home Assistant to reach the camera. A small set-up page, opened for a few minutes by the button, is the planned answer. An access point of the camera's own is unlikely (the driver seems to lack it; a 15-second test exists and was not run).
- **Digital zoom, pan and tilt.** The video chip's controls for them exist and do nothing: the dewarp object in Amazon's configuration of the chip has its pan-tilt-zoom mode off. See [later additions](#later-additions).
- **Bluetooth.** Not driven. It is a separate Cypress BLE microcontroller with Amazon's set-up program, on a serial line shared with the video chip, not a radio that Linux drives.
- **Clips have no sound**, and a clip being written when the stream restarts is lost.
- **Seen by nobody yet:** a clip started by real movement.
- **The echo canceller's two switches** are files only, not in the control service.
- **Sound detection with real sounds**: built, tested with a recording only.

### Not tested

- A second camera. Everything here was done on one unit.
- The physical button, for reset and for claiming. Only injected events.
- The front light's patterns as a person sees them, including the fault pattern on the real chip.
- The infrared brightness setting by eye.
- Motion at night, and a clip started by real movement. Every Wi-Fi function with a radio.
- Echo cancelling and the level control with the camera assembled. A long run of the 16 kHz speaker clock over hours.
- Night vision over many hours.
- Two cameras on one network. Several viewers at once over a long time.
- The reset-button start of the eighth build from the NOR with a console capture. It rests on the light.
- In the ninth bootloader: "wait a minute and restart", a failing record write, a power cut during a write, a broken record.
- A power supply other than a PC's USB port. A serial adapter that is connected but unpowered.
- The clock fix at the 24.86-day mark itself.
- A partition that reads back differently from what was written.

### Known to be weak

- **No TLS.** The login is Digest over plain HTTP and RTSP. Picture and sound travel in the clear on the local network. A claim can be intercepted by somebody who can alter traffic during the five-minute window.
- **The first-stage loader is still Amazon's 2017 binary.** Our reading of it is from the 2019 source plus disassembly of the parts that mattered.
- **The kernel is Amazon's 3.10.108 binary** and cannot be replaced while the Wi-Fi driver is wanted. It takes no module of ours. Two driver faults (the codec clock, the Ethernet address) are worked around, not fixed.
- **The codec register correction** writes a register behind the kernel driver's back. It has held in every test. It is still a workaround.
- **Static programs are large**, and that was cured in release 1.7. Each is 650 to 860 kB, most of it the same C library, and by release 1.6 the image was 12.22 MB of the 12 MiB the bootloader and the updater take. The kernel unpacks its ramdisk with gzip only, and gzip looks back 32 kB: it cannot see that fifteen programs carry fifteen copies of one library. Now the programs are linked into one file under fifteen names (`native/multi.c`, `native/build-multi.sh`): each is compiled as before, joined into one object, its `main` renamed and every other name it defines given the program's name in front, and one small `main` picks the program by the name it was called by. No program's source changed. The image is 7.7 MB. (Making the names local, the obvious way, does not link on MIPS: position-independent code reaches a local name in another way than a global one, and the compiler has chosen by then.)
- **Motion costs night vision some light-sensor readings.** With the motion branch running, the night vision element fails to read the light sensor about once in ten tries (none without it): the analysis stream is 4.4 MB a second on the same USB link as the chip's control requests. The element reads again a second later and was seen switching to night correctly. Night-to-day over many mornings has not been watched.
- **`/proc/idme` missing** is unexplained for the stock system.
- **Converting a camera needs the NOR chip off the board.** There is no software-only route.

## Other findings

### How Amazon's set-up worked

Read from start-up scripts and from text strings in the programs; nothing was decompiled. First-time set-up ran over Bluetooth Low Energy, through the separate Cypress chip, driven by Amazon's main Java application over a serial port with Amazon's own set-up protocol. The phone sent the Wi-Fi network and then a registration token. The last step was a registration with Amazon's servers. Those servers are gone, so that set-up can never finish. That fits what others have reported: set-up works up to the point where the camera rejects every server.

Reusing the Bluetooth chip for our own set-up would mean recovering that serial protocol. It has not been attempted.

### Detection features in the stock firmware

| Feature | On the camera? |
|---|---|
| Motion detection with sensitivity and zones | Yes: a library and a GStreamer element. It works on motion data from the encoder, on the chip's second output |
| Sound classes (smoke alarm, glass break, baby cry, dog bark, "anomaly") | Yes: a library and five model files. Whether they were ever switched on for customers is not known |
| Person detection | No trace. It ran on Amazon's servers |

The camera has no spare processing power for more: a 580 MHz MIPS core with no graphics or neural processor. Anything of that kind belongs on another machine that watches the stream.

### The last day online

The data partition still held logs from the camera's last day with the service. One log file's name decodes to 2 December 2022.

## Sources

- Amazon's open-source release for the Cloud Cam (kernel, U-Boot, shared bootloader code): `Cloud_Cam_src-5.6.3.0-20190522.tar.bz2`. Amazon's source notice page (`https://www.amazon.com/gp/help/customer/display.html?nodeId=202202540`) is gone; the Internet Archive's copy of 8 April 2022 still links the archive.
- Amazon security bulletin AWS-2025-013 (CVE-2025-6031).
- The AOSP fastboot documentation, "UDP protocol v1".
- RFC 2617 (HTTP Digest), RFC 6762 and RFC 6763 (multicast DNS and service discovery), the RTP payload rules for Opus, the ONVIF backchannel.
- TweetNaCl, version 20140427, public domain.
- Dropbear 2025.89, built from Debian's source package.
- Public write-ups by others on Amazon Fire devices (the flag bits), on the Cloud Cam's Bluetooth set-up and TLS behaviour, and on the GEO GC6500 as a USB video device.
