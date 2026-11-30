# An Amazon Cloud Cam without the cloud: the full write-up

Amazon shut down the Cloud Cam service on 2 December 2022, and the camera (model PB04JL) does nothing useful without it. This is the account of how one such camera was turned into a local-only network camera over twelve days in November 2026.

The camera now starts its own Linux image through its own bootloader build. It serves RTSP with picture and sound, plays sound through its speaker, does two-way talk with echo cancelling, switches to night vision by itself, reports motion and sounds, announces itself on the network, takes signed firmware updates over the network with automatic fallback, and has a Home Assistant integration. No cloud is involved.

The reader is assumed to be at home with embedded Linux. What was never tested is listed [near the end](#what-is-not-done-not-tested-or-known-to-be-weak).

Related pages:

- [hardware.md](hardware.md): chips, pads, layouts, registers.
- [converting-a-camera.md](converting-a-camera.md): the procedure for another unit.
- [control-api.md](control-api.md): the HTTP API, the announcement, the stream, the update format.

## Contents

**Getting in:** [Summary](#summary) · [Words used here](#words-used-here) · [The camera](#the-camera) · [Reaching the console](#reaching-the-console) · [The boot chain and how it is locked](#the-boot-chain-and-how-it-is-locked) · [Fastboot over Ethernet](#fastboot-over-ethernet) · [Reading the published source](#reading-the-published-source) · [What did not give control](#what-did-not-give-control) · [What worked: our own key in the NOR chip](#what-worked-our-own-key-in-the-nor-chip) · [First start, and three bugs](#first-start-and-three-bugs) · [Copying the eMMC](#copying-the-emmc) · [The hazard in the stock boot image](#the-hazard-in-the-stock-boot-image)

**A camera again:** [Linux and video](#linux-and-video) · [Starting by itself](#starting-by-itself) · [An image fit for a network](#an-image-fit-for-a-network) · [RTSP](#rtsp) · [Night vision](#night-vision) · [Sound](#sound) · [The speaker](#the-speaker) · [Two-way talk and echo cancelling](#two-way-talk-and-echo-cancelling) · [The control service](#the-control-service) · [Names, addresses and discovery](#names-addresses-and-discovery) · [Home Assistant](#home-assistant) · [The front light](#the-front-light)

**No wires:** [Button reset and claiming](#button-reset-and-claiming) · [The two-slot bootloader](#the-two-slot-bootloader) · [Signed updates over the network](#signed-updates-over-the-network) · [Wi-Fi networks without a cable](#wi-fi-networks-without-a-cable) · [Looking after itself](#looking-after-itself)

**Detection and picture:** [Motion](#motion) · [Sound detection](#sound-detection) · [The second stream](#the-second-stream) · [Smaller additions](#smaller-additions)

**Reference:** [Safety rules and the reasons behind them](#safety-rules-and-the-reasons-behind-them) · [What is not done, not tested, or known to be weak](#what-is-not-done-not-tested-or-known-to-be-weak) · [Other findings](#other-findings) · [Sources](#sources)

## Summary

| Area | State |
|---|---|
| Control of the boot chain | Our RSA key replaces Amazon's in the camera's 1 MB NOR flash chip. That needed the chip off the board once |
| Bootloader | Our build of Amazon's published U-Boot source: the tenth build in both eMMC bootloader slots, the eighth as the recovery copy in the NOR |
| Linux | Amazon's kernel 3.10.108, unchanged, with our own ramdisk. Image `bench28` |
| Video | 1920x1080 H.264 at up to 30 frames/s, encoded by the camera's video chip, served as RTSP with a login. A second, small stream on request |
| Sound | Microphone as an Opus track. Speaker for announcements. Two-way talk with the video chip's echo canceller |
| Night vision | Automatic, or forced day or night. Infrared brightness can be fixed |
| Detection | Amazon's own motion and sound detectors, which were still on the camera. Proven with replayed and recorded data, not yet with a person or a real sound |
| Management | A small HTTP control service, multicast DNS discovery, a per-unit name, a status light, reset by the button, "claiming" from Home Assistant |
| Updates | Signed images over the network into the slot that is not running, on trial, with fallback by itself |
| Network | **Ethernet only so far**, through the board's test pads and a transformer. Wi-Fi networks can be stored and changed from Home Assistant; the radio itself is not proven (the test unit's antenna is not connected) |
| Home Assistant | Own integration, tested on a throw-away instance |

The method that gave control: take the NOR chip off the board, read it, overwrite the public key that the first-stage loader checks with our own, put a bootloader of ours (built from Amazon's published source and signed with our key) into the chip's backup area, write the chip, and refit it. Every software route was tried first, and each ended at a second lock.

## Words used here

| Word | Meaning |
|---|---|
| NOR chip | The 1 MB SPI flash chip (U703). It holds the first-stage loader, the key and a backup bootloader |
| eMMC | The 4 GB main storage chip |
| First-stage loader, SPL | Amazon's small loader in the NOR chip. It runs first, checks a bootloader's signature and starts it. We never changed it |
| Bootloader, U-Boot | The second stage. Starts Linux. Ours is built from Amazon's source |
| FIT image | U-Boot's signed container format. The first-stage loader accepts a bootloader only as a signed FIT |
| Boot image | An Android-format image holding a kernel and a ramdisk, in an eMMC partition called `boot_a` or `boot_b` |
| Slot | Amazon's firmware has two copies of everything, slot a and slot b |
| Identity store | Amazon's `idme`: a small table in the eMMC with the serial number, hardware addresses, flags and calibration |
| Fastboot | Android's bootloader protocol. Here it runs over Ethernet, on UDP |
| Recovery | In our bootloader: the state where it starts nothing, sits in fastboot and gives a prompt on the console |
| `bench1` ... `bench28` | Build numbers of our Linux image. There is no `bench8` |
| Builds 1 to 10 | Build numbers of our bootloader. Each shows its own prompt: `bench8 # `, `boot9 # `, `boot10 # ` |
| Storage switch | A switch in our bootloader. Storage is read-only until `storagewrite on` is typed |

"We" means the project. The camera's owner made every hardware change and approved the writes to the camera's storage.

## The camera

The board carries two computers.

- A **MediaTek MT7688AN**: a 580 MHz MIPS Wi-Fi system-on-chip of the kind used in small routers, with 256 MB of RAM, the 4 GB eMMC and the 1 MB NOR chip. It runs Linux.
- A **GEO Semiconductor GC6500A**: a camera processor with its own 256 MB of RAM. The image sensor, the microphone, the light sensor, the infrared LEDs and the infrared-cut filter all hang on it. It encodes H.264 and Opus itself and appears to the MT7688 as a USB camera with USB audio.

Around them: a TI TLV320DAC3100 audio codec for the speaker, a TI LP5562 LED driver for the front light, a Cypress Bluetooth LE microcontroller that Amazon used only for first-time set-up, one button, and ten gold test pads. Other public projects had guessed an Ambarella video chip; photos of the opened board show otherwise.

The software as shipped is Fire OS 5.6.3.0 (Android 5.1.1 on Linux 3.10.108), built in May 2019. The product's code name is `pie`. The full parts list is in [hardware.md](hardware.md).

## Reaching the console

The ten test pads sit in five pairs under a foam strip on the front of the board. A multimeter and an oscilloscope sorted them: ground, 5 V, 3.3 V, one unknown, four that behave like an Ethernet port, and two with 10 k to ground. One of those two (5B) idles at 3.3 V and carries data at power-up.

The bit time measured 8.79 us, which is what the MT7688's fixed 40 MHz UART clock produces when asked for 115200. So the console is **115200 baud, 8N1, 3.3 V**, not the 57600 of MediaTek reference boards. Sending Ctrl-C into 5A printed `Abort`, so 5A is the receive line.

Three rules came out of this stage:

- **Never load pad 5B.** The transmit pin is a boot strap with a 10 k pull-down. Only a high-impedance receive input may sit on it.
- **Listen before talking.**
- **Transmit through 1 k.**

The stock boot log runs for five seconds and stops: the bootloader prints `DISABLING KERNEL CONSOLE` and the kernel says nothing.

## The boot chain and how it is locked

| Stage | Where it lives | Who checks it |
|---|---|---|
| First-stage loader (U-Boot SPL, September 2017) | NOR chip, first 128 KB, runs in place | Nothing. The processor runs it as it is |
| Public key | NOR chip at 0x20000, a small device tree | Nothing. But the region is write-protected |
| Bootloader (U-Boot 2016.09, December 2017), a signed FIT | eMMC `uboot_a` or `uboot_b`; backup copy in the NOR at 0x90000 | The first-stage loader, RSA-2048 with SHA-256 against the key at 0x20000 |
| Android boot image (kernel and ramdisk) | eMMC `boot_a` or `boot_b` | The bootloader, against Amazon's production certificate |
| `/system` | eMMC `system_a` or `system_b` | The ramdisk, with dm-verity |

On top of that:

- **The NOR chip's first 256 KB are write-protected.** The protection bits are in the chip's status register, the register is locked, and the chip's WP# pin is tied to ground on the board. The protection cannot be cleared while the chip is on the board.
- **"Locked" is decided by a live read of that status register.** Any protection bit set means a locked production unit. All zeros would mean an "engineering" unit with a command prompt and settable flags.
- **The kernel console is off** unless a bit in a flag word (`fos_flags`) is set, and a locked unit refuses to set that word.
- **Fastboot is restricted.** `boot` and `continue` are refused. Unlocking needs a code that Amazon signs.
- **Linux drops every TCP and UDP port** on the wired port. Only ping answers.
- **adb cannot work.** `adbd` is wired only to a USB gadget, and the kernel has no USB gadget support: the USB controller is the host for the video chip.
- **Kernel modules must be signed by Amazon**, SELinux is enforcing, and the build is not debuggable.
- The bootloader compares a value in the NOR at 0x28000 with one computed from the device and refuses to start the kernel on a mismatch. The first-stage loader keeps an anti-rollback version in the eMMC's replay-protected area.

One thing is not locked: the MT7688 does not check what it runs first. Whoever can write the NOR chip owns the chain.

## Fastboot over Ethernet

A key sent during the one-second autoboot count gives no prompt. The bootloader prints `Listening for Fastboot on 169.254.111.111` and the light flashes red. So fastboot runs over Ethernet at a fixed link-local address, on a camera with no Ethernet socket. The four unexplained pads were the port: with a 10/100 transformer between them and a PC, the link came up at 100 Mbit and fastboot answered.

We wrote a small fastboot-over-UDP client (`tools/fastboot_udp.py`) that refuses anything that looks like a write unless told otherwise. Read-only probing found:

- `getvar`: product `pie`, slots `_a` and `_b`, a serial number and an unlock code (neither recorded). Unknown names fall through to the U-Boot environment.
- Of about 250 `oem` command names, only `oem flags` is open. `boot` answers `restricted command`.
- A full TCP scan of the running Linux, IPv4 and IPv6: nothing open, nothing refused.

One bug in our client is worth knowing about. This 2017 bootloader echoes the client's sequence number for `getvar` but answers `oem` commands one ahead. A client that then sends its next command with a stale sequence number gets a cached `OKAY` replayed **without the command being executed**. Results from before that fix were unreliable.

## Reading the published source

Amazon published the open-source parts of the firmware: the kernel, U-Boot and its own shared bootloader code. The notice page is gone, but the Internet Archive copy still links the archives. Amazon's own camera software is not in them.

What the source settled:

- On a locked unit, fastboot `flash:` and `erase:` are **allowed**, and `erase:` has no checks at all. With no backup of the camera, one careless command could have destroyed it. From then on no command sweep ran without an `oem ` or `getvar:` prefix.
- Fastboot does not check signatures when a bootloader partition is written. The only check that matters is the first-stage loader's, at start.
- Only `fos_flags` matters; `usr_flags` is read by nothing.
- The NOR layout and the key's place. A missing key is an error: zeros there only make the check fail.
- The first-stage loader tries the eMMC, then the backup in the NOR. With the reset button held at a cold power-up it skips the eMMC.
- The kernel's NOR driver writes 0 to the status register before every erase or write. With WP# high that would clear the protection. On this board it does nothing.

The source is a 2019 release and the bootloader on the camera a 2017 build. Wherever the two could be compared, the camera behaved as the source says.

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

**Reading the chip.** The owner took U703 off the board and wired it to the SPI port of a Raspberry Pi. `tools/nor_read.py` sends only read commands. Three passes were identical. The dump confirmed the layout from the source: the key is one node in a 3404-byte device tree at 0x20000, and the backup bootloader at 0x90000 is a signed FIT of 385,660 bytes in an area of 458,752. No signing key is published, so the key had to be replaced.

**Building the bootloader.** Amazon's U-Boot was built on the same Pi with Debian's `gcc-mipsel-linux-gnu` 14.2.

- The source must be unpacked on Linux. A copy unpacked on Windows loses 13 symbolic links and does not build.
- One link flag was needed: `--no-dynamic-linker`.
- Amazon's debug configuration (`pie_userdebug_defconfig`) is the starting point, because its prompt has storage and network commands. It was trimmed to fit the backup area, and `tftpput` was added.

Every path in the board code that writes storage by itself was read first. Two changes followed:

- **Storage is read-only by default.** eMMC writes and erases, and NOR erase, program and protect, all go through one switch that is off at every start. `storagewrite on` opens it until the next reset. This also makes a stray fastboot `flash:` harmless.
- **The identity store is never rewritten.** The debug configuration as published rewrites the store when its field table differs from its own. That is compiled out.

The FIT has to copy the structure of Amazon's image exactly, including the configuration name `pieconfig@1`. It must also say `version = <0>`: the first-stage loader raises a stored minimum version when it sees a higher one, and that counter cannot be lowered.

**The image for the chip.** `tools/make_nor_image.py` changes exactly two things in the dump. The RSA numbers of the one key node are overwritten in place with ours (515 bytes differ; every other byte of that tree stays, because the loader uses it as its own configuration). And the backup area holds our signed FIT. Everything else is byte-identical, in particular the value at 0x28000, which ties the chip to this unit's eMMC.

`tools/fit_verify.py` is a Python port of the loader's signature check. It accepts Amazon's image with Amazon's key and rejects both wrong pairings, and it accepted our image with our key.

**Writing the chip.** `tools/nor_write.py`, dry run first. Off the board WP# is high, so a one-byte status write clears the protection. The tool touches only the 4 kB sectors that differ and stops if any lies outside the key sector and the backup area. Three full reads matched. The protection was left off on purpose: an unprotected chip reads as an engineering unit.

## First start, and three bugs

With the chip refitted, the first power-up went as predicted:

```
Trying to boot from MMC1
   Verifying Hash Integrity ... sha256,rsa2048:pie- Failed to verify required signature 'key-dev'
Trying to boot from Memory-mapped ROM
   Verifying Hash Integrity ... sha256,rsa2048:dev+ OK
U-Boot 2016.09-rc1 (Nov 26 2026 ...)
BLOCKED eMMC RPMB write: storage is read-only in this build
Listening for Fastboot on 169.254.111.111
```

The first-stage loader rejected Amazon's bootloader on the eMMC against our key and went on to ours in the NOR. One Ctrl-C at the fastboot stage gave a full U-Boot prompt.

**Bug 1: any network command froze the bootloader.** GCC 7 and later merge adjacent small stores into one wide store. This U-Boot uses unpacked network header structs at packet offsets that are 2 mod 4, so the merged store is an unaligned 32-bit store: an address error on MIPS, and this U-Boot has no handler that prints. The fix is the compiler flag `-fno-store-merging`.

The fixed build could not be fetched over the network, and the serial loaders had been trimmed out. What was left was `mw`. `tools/ram_load.py` types a binary into RAM ten words to a line, sends Enter only when the camera has echoed the line exactly, and compares a `crc32` before `go`. 427 kB took eight minutes.

**Bug 2: the eMMC did not answer after a power cycle** by the plug with the serial adapter still connected (`mmc init failed with error: -17`). The adapter's transmit line seems to feed enough current into the unpowered board to keep the eMMC from resetting. The rule since: unplug the camera and the adapter, wait 20 to 30 s, plug in the adapter, then the camera.

**Bug 3: a bare Enter repeats the last command.** A probe with Enter re-ran a `tftpput`. Every tool uses Ctrl-C to get a fresh prompt.

## Copying the eMMC

With a bootloader that could transmit, `tools/emmc_pull.py` copied the whole eMMC in 32 MiB chunks: `mmc read` into RAM, `crc32` on the camera, `tftpput` to a receiver in the script, compare. It can type nothing else. 117 chunks took about an hour. This was the first backup of the camera, eight days in.

A read-only survey of the copy, on a PC:

- **The camera application is `pimpserv`**, a GStreamer program. The video chip hands over H.264 already encoded, in GEO's "qbox" framing. Linux encodes nothing.
- The GStreamer plugins for the video chip are on the camera, with the chip's firmware. There is no RTSP plugin and no `gst-launch`.
- **The Wi-Fi driver is a kernel module in the ramdisk.** It is not in the published source and loads only into this exact kernel. So anything we build keeps Amazon's kernel binary.
- The locks inside the system (verity, SELinux, not debuggable) are all decided by the boot image and its ramdisk, which were now ours to rebuild.

## The hazard in the stock boot image

The survey also found the one thing that could have destroyed the camera.

Amazon's ramdisk runs a program, `update_uboot`, after every good start. It copies the eMMC bootloader over the backup in the NOR when they differ. On a stock camera that is housekeeping. On a converted camera the NOR would get Amazon's bootloader back, which our key rejects, as it rejects the eMMC copy. Nothing would start, and the way back would be the chip off the board again.

> **Never start Amazon's boot image unchanged on a converted camera.** Not from `boot_a`, not from `boot_b`, not from RAM.

The rule is backed by layers, checked by an independent reviewer in four passes before anything ran:

| Layer | What it does |
|---|---|
| The ramdisk | `update_uboot`, `ota_applier` and `update_verifier` are deleted, with their services and triggers |
| The kernel command line | Our bootloader always tells the kernel that the whole NOR chip is protected, so the kernel registers every NOR partition read-only. Never `mtdparts=`: that would replace this mechanism |
| `bootm` | Refuses an image that verifies as Amazon-signed, one whose header name does not start with `bench`, and a header command line that names NOR partitions |
| The NOR chip itself | No status-register write when the chip is probed. Writes below 0x90000 stay blocked behind a second switch. Setting write protection is always refused: with WP# grounded a lock could never be undone on the board |

The reviewer read the source, disassembled the camera's kernel and our bootloader binaries, and searched the stock ramdisk and system. Its verdict: no path by which our image, started by our bootloader, writes the NOR. It also found a real fault in an early build, which would have ended in a reset loop with no prompt had it been written to the eMMC. It never was.

Amazon's boot image has since been removed from both boot slots. It stays in the backup.

## Linux and video

`tools/make_bootimg.py` makes our boot image from Amazon's: the same kernel, byte for byte, and a changed ramdisk. Each edit must match the stock text exactly once or the tool stops. The first image was started from RAM; a root prompt was on the serial console 9.5 seconds after `bootm`.

**Starting the video chip.** After a start of our Linux the GC6500 sits on USB in its loader state. Amazon's application started it only when its cloud client asked. The firmware goes in over USB through Amazon's library `libgc6500util.so`; its export table and the first instructions of each function were enough to call it.

**Our own programs** are cross-built with Debian's MIPS compiler, in two kinds:

- **Static, against glibc**, for anything self-contained. They need a 32-bit `time_t`: the 3.10 kernel only knows the older structures.
- **Dynamic, against the camera's own C library (bionic)**, for anything that calls Amazon's libraries. That needs soft-float code, the camera's dynamic linker, an old-style hash table and our own start-up code. One fix is needed after linking: bionic's linker writes into the `DT_DEBUG` entry, which GNU ld places in read-only memory, so a script renames the tag.

**Getting frames.** Plain V4L2 streaming from `/dev/video0` returns empty buffers; the encoder is started through vendor controls. Amazon's GStreamer source element does that, so `native/gstrun.c` is a minimal pipeline runner around it. The data is qbox framing around plain H.264: a size, the text `qbox`, a sample type, a 64-bit time stamp in 90 kHz ticks, then one access unit. The layout is in [hardware.md](hardware.md#qbox-framing).

Found on the way:

- GStreamer's plugin cache breaks the second run. The stream script deletes it at every start.
- In the dark the chip lengthens its exposure and delivers about 9 frames per second. Night vision brings it back to 30.

## Starting by itself

The first-stage loader tries the eMMC before the NOR and accepts whatever is signed with our key. So our bootloader can live in `uboot_a` and `uboot_b`, and our Linux in `boot_a`, with the NOR copy untouched as the fallback.

The bootloader build for this starts Linux by itself under strict rules:

| Started from | What it does |
|---|---|
| The NOR backup (reset held at power-up, or the eMMC copies failed) | Recovery. Watchdog off, fastboot, Ctrl-C for the prompt |
| The active eMMC slot | Starts that slot's boot image only if it is ours, has exactly the header our tool writes, and matches the SHA-1 in its header |
| Anything else, any failure | Recovery. It never returns with the watchdog armed |

The "which copy was I started from" marker is two bits in a SoC register that `mw` can set from a prompt, so the slot-start path was tested from RAM before anything was written.

The precondition for writing a bootloader slot was a proven way back: reset held at a cold power-up must make the loader print `Skipping eMMC boot` and start the NOR copy. It did.

`tools/emmc_write.py` does every eMMC write the same way and is a dry run unless told `--go`: check the prompt, `mmc dev 0 0`, compare what is there with the backup file, fetch the new file by TFTP and compare its checksum, `storagewrite on`, `mmc write`, `storagewrite off`, read back and compare byte by byte. No `mmc erase`, ever.

The result: the stream is up about 40 s after reset, and 47 s after a cold power cycle with no serial adapter attached.

## An image fit for a network

The first images had a root console and adb without a password. Before the camera went onto a network that changed:

| Change | Why |
|---|---|
| `adbd` removed | adb here has no authorisation |
| SSH: a static Dropbear, root only, Ed25519 key only | The way in. Password login is not compiled in |
| Amazon's Java services cannot start: the `zygote` service is removed | Nothing of Amazon's talks to a network. Marking it `disabled` was not enough: two other services restart it |
| The factory reset trigger and its services removed | A long press of the button would have formatted `/data` |
| The stream serves only clients in the camera's own subnet | No address in the code |

The Java services matter for another reason: Amazon's bulletin AWS-2025-013 (CVE-2025-6031) says the stock camera bypasses certificate pinning in its pairing state. That code never runs now.

**The restart "into recovery".** A review found a hole that is easy to miss on any Android-based device. `init` restarts the system with the argument `recovery` when a service marked `critical` dies more than four times in four minutes. On this board that ends in Amazon's `factoryreset` formatting `/data`: a stored Wi-Fi network would be gone and a camera without a cable out of reach. Since then no service is `critical`, and nobody types `reboot` with an argument.

**The NOR chip, a second time.** The NOR's backup bootloader was still the first build, with no working network. With a proven bootloader in the eMMC it could be rewritten in place. `tools/nor_update.py` can type one write command only, `sf update` for the backup area, and first checks that everything below 0x90000 is the known image and that both eMMC copies are good. An interrupted update leaves a NOR copy the loader rejects and a camera that still starts from the eMMC.

## RTSP

`native/rtspserve.c` takes the qbox stream on standard input and serves it at `rtsp://<user>:<password>@<camera>:8554/`.

- **RTP inside the RTSP connection only.** One TCP connection, no extra ports.
- **The chip's own time stamps** go into the RTP headers.
- **Digest login.** The camera stores a hash, never the password. With no login stored, nobody is served.
- **It gives up root** before it reads a byte from a client.
- **A slow client is dropped** after two seconds; the chip is never held up.
- **If the chip goes quiet for 15 s** the server exits and `init` restarts the pipeline.

It was tested on a Raspberry Pi with undefined-behaviour and stack checks, fed from a recording, including several hundred malformed requests. Protocol details are in [control-api.md](control-api.md#rtsp-stream).

## Night vision

Everything about night vision goes through the video chip: the light sensor, the infrared LEDs, the filter in front of the sensor. The logic is Amazon's GStreamer element `gc6500nightvision`.

Added to our pipeline it logged `could not read from the als` for every frame. The library reads the light sensor's calibration from `/proc/idme/alscal`, and `/proc/idme` does not exist on this camera: the kernel reads the identity store at about 2.7 s, the eMMC appears at about 4.8 s, and the read fails silently. The kernel is Amazon's binary and has to stay.

The way round: `gstrun` is the main program of its process, and the dynamic linker looks for a function in the main program first. So `gstrun` provides its own `open()` and `fopen()`, which return a file in RAM for that one path and pass every other call on. At start it reads the one entry `alscal` from the identity store into that file.

With that, Amazon's logic ran as designed:

| Event | Result |
|---|---|
| Room goes dark | Night after 5 s. LEDs at 50 %. Picture black and white at 30 frames/s |
| Lights come on | LED power steps down twice, then day, 6 s after the lights |

Day or night can be forced while the stream runs, through the element's `override-state` property.

**The infrared level.** A setting holds the LEDs at a chosen level in the night states instead of the element's own. The level is re-applied, not checked, because `gc6500_get_ir_led_power` must never be called: Amazon's library takes its own lock twice in it and the process hangs. The effect has not been judged by eye.

## Sound

The video chip offers the microphone already encoded as Opus, in the same qbox framing as the video. A GStreamer `funnel` merges both into the one pipe, and the RTSP server sends the sound as a second track with RTCP sender reports.

**The silent microphone.** Every recording measured about -83 dB, even with somebody talking next to the board. The mixer, the codec's bias register and the chip's configuration were all in order. The microphone is an electret capsule on a lead, and it was not plugged in. On an opened camera, check that connector and the speaker's first.

The chip returns to capture volume 6 of 12 at every start. Our stream script sets it after each start.

**Sound against picture.** A check of the stream said sound and picture were 0.3 s apart. Measuring it needed an event that is both heard and seen: forcing night vision moves the infrared filter, which clicks as the picture's brightness jumps. That showed two separate things. The chip marks sound about a tenth of a second late (the click came 129 to 144 ms after the picture's change), and a frame arrives 0.3 s after the sound of its moment because encoding takes that long. The server now moves the sound's time stamps earlier by a setting (90 ms) and holds sound until the picture of its moment has gone out. After that the click is 28 to 44 ms behind. See [control-api.md](control-api.md#sound-against-picture).

## The speaker

With the output path switched on, the player never finished: the sound device was "running" with its hardware pointer at zero. The audio clocks were missing.

The TLV320DAC3100 is the clock master and takes a master clock from the video chip. That clock was there. The fault is in the kernel's codec driver: its power control for the master clock is declared on the clock selection register with bit position 0, so powering it sets bit 0 of that register.

- At 8, 16, 32 and 48 kHz the driver selects the master clock pin (`0x00`). Bit 0 turns that into the bit clock pin, which the chip is supposed to drive itself, so nothing moves.
- At 11.025, 22.05 and 44.1 kHz the driver uses the chip's PLL (`0x03`). Bit 0 is already set there.

The driver cannot be replaced, because the kernel loads only modules signed by Amazon. So `native/speak.c` converts whatever it is given to 44.1 kHz. Why Amazon's own system was not stopped by the same fault was not found.

## Two-way talk and echo cancelling

Talk-back uses the ONVIF "backchannel" over RTSP: a client that asks for it is offered a third track that it sends to, G.711 at 8 kHz. One talker at a time.

Without echo cancelling the talker hears themselves back through the microphone. The GC6500 has an echo canceller, and it works only one way:

| Tried | Seen |
|---|---|
| The run-time switch in Amazon's library (`gc6500_aec_enable`) | No effect on the echo. Switching it off again hung the video chip |
| The property `aec=true` on the microphone source element | The microphone stream failed after some seconds |
| The same, with the speaker's sound device running at 16 kHz | **About 30 dB of echo removed within two seconds** |

With `aec=true` the microphone runs on the amplifier bus's clock at 16 kHz, and when that clock stops, the microphone stops. And 16 kHz is one of the rates the kernel driver gets wrong.

So `native/spkbus.c` keeps the speaker's sound device open at 16 kHz for good and plays silence into it. When no samples leave, it writes the two clock bits of the codec's register back to 0 directly on the I2C bus, past the driver. That happens once after the start. Other programs hand their sound to `spkbus` over a local socket. It mutes the amplifier's output stage when idle, because a constant hiss could be heard otherwise. If the clock cannot be got going, everything falls back: no canceller, playback at 44.1 kHz, and the talker is not sent the microphone while they talk.

The chip also has an automatic level control: a loud speaker next to the microphone turns the microphone down by about 25 dB, and it recovers slowly. All echo measurements were made with the speaker hand-held beside the microphone on an open board, not in the assembled camera.

## The control service

`native/speakd.c` is the camera's management interface on port 8555: volumes, day and night, the light, picture settings, privacy, motion and sound settings, claiming, firmware updates and more. The full description is in [control-api.md](control-api.md).

- The same Digest login as the stream, on every request.
- Only clients on the camera's own subnet.
- It opens its port as root and then runs as an unprivileged account.
- One request per connection, with size and time limits on everything it reads.
- Anything that needs root (installing a login, writing an image, changing Wi-Fi) is done by a second, small program that checks the request again by itself.

Settings act at once and are kept in files, so they outlast a restart.

## Names, addresses and discovery

The Ethernet port ran with the bootloader's placeholder hardware address, the same on every unit, and under one fixed name. Two cameras on one network would have collided on both.

The identity store has the unit's Wi-Fi hardware address and no Ethernet address, because Amazon's product has no Ethernet socket. `native/ident.c` reads that one entry and derives the name (`cloudcam-` and the last six digits), an Ethernet address (the same with the "locally administered" bit flipped) and an ID for Home Assistant.

Setting the address on the port does not hold: Amazon's driver puts the command-line address back every time the port is brought up. So the Ethernet script makes a bridge with the port as its only member and gives the bridge the unit's address. The port keeps the fixed link-local address from the bootloader as well, so a cable straight to a PC always works. No default route is taken.

`native/mdnsd.c` answers multicast DNS for `<name>.local` and announces a service, `_cloudcam._tcp`. Two faults showed only with a real Home Assistant, which asks for about 200 service types in one packet: our responder ignored packets with more than 32 questions, and its receive buffer was 1400 bytes.

## Home Assistant

The integration is in its own repository, [amazon-cloud-cam-integration](https://github.com/NuckOfChorris/amazon-cloud-cam-integration) (domain `cloud_cam`).

- The camera is discovered by its announcement. Nothing is typed into YAML, and no address or login is kept in a file.
- One device with the camera, the speaker as a media player (so text-to-speech works), and an entity for every setting of the control service.
- It reads the camera's values at set-up and never pushes stored defaults to the camera.
- **Firmware:** an update file is uploaded once in the integration's options, and a Firmware update entity per camera offers it when it differs from what the camera runs. Install takes about 85 seconds and ends with the camera's own reason if the camera refuses the file or goes back to its old image.

It was tested end to end on a throw-away Home Assistant 2026.11.3 against the real camera. One limit seen there: Home Assistant's HLS route carries no sound, because its stream component does not pass Opus on.

## The front light

The light chip runs small programs by itself, the bootloader starts "blue on, blue off" at every start, and the kernel driver deliberately does not reset the chip. So the light keeps its last pattern through a processor reset and must never be read as proof of life.

`native/ledd.c` makes the light mean something:

| Light | Meaning |
|---|---|
| Off | Running, nobody is taking the stream |
| Steady dim blue | At least one client is playing the stream |
| Red and green, flashing | A fault for more than ten seconds: no picture, the stream program not reporting, or no network address |
| Blue and green, slow pulse | Unclaimed: no login, waiting to be given one |
| White, quick flashing | "Identify", or the button held |
| Blue, flashing | Still starting |
| Red | Privacy is on |

**The dim green.** Whenever the light should be dark there is a dim green glow that does not come through the light chip. With somebody watching while one thing at a time was changed: dark with the video chip in reset, green with the chip started, dark with the picture sensor switched off through the video chip. The green is wired to the sensor's power, a "camera is on" light that no software can turn off while there is a picture.

## Button reset and claiming

The end goal is a camera with no wires attached. That needs a way to give the camera a login, and to take it back, without a cable.

- **Hold the button for ten seconds:** the login and the settings are forgotten. The firmware, the stored Wi-Fi networks and the SSH key are not touched, so a reset cannot strand a camera.
- **An unclaimed camera** pulses its light and accepts a new login for five minutes after a button press.
- **Home Assistant claims it:** it makes a random login, encrypts it to a key the camera offers (NaCl `crypto_box`, TweetNaCl on the camera), and sends it. Nobody types a password.

The program facing the network cannot install a login. `speakd`, unprivileged, decrypts the claim and writes a request file. `native/keyd.c`, root, reads the button, owns the five-minute window and installs the request only inside it.

The encryption keeps the login from somebody who only listens. It does not protect against somebody who can alter traffic during the five minutes; the button press is what limits that.

## The two-slot bootloader

A way to write a new image from the running camera would be easy to build and would be a trap: one bad image, and a camera with no wire is dead. Updates over the network need a second slot and a bootloader that falls back **by itself**.

Amazon's scheme does not do that. Its slot record (eight bytes in the `misc` partition: per slot a priority, a tries count and a "successful" bit) is read by the first-stage loader only to choose which copy of the **bootloader** to load. Nothing in Amazon's bootloader counts tries or falls back when Linux fails.

### The ninth build

1. It chooses the Linux image from the slot record, whichever copy of the bootloader is running.
2. A preferred slot marked successful is started.
3. A preferred slot not marked successful is **on trial**. Its tries count goes down by one before its image is read. If that cannot be written, the trial does not go ahead.
4. When the tries are used up, the other slot is started and the failed one is **parked** at priority 1, never 0: with a slot at priority 0 the first-stage loader stops falling over to the second bootloader copy.
5. A slot is given up only when the other slot's image has just been read and checked.
6. If nothing can be started and the bootloader came from the eMMC, it waits a minute and restarts. Recovery is no use to a camera without a cable.
7. It writes exactly one thing by itself: the 512-byte block of `misc` that holds the record.
8. The kernel is told `panic=5`. Amazon's setting stops for ever after a panic.

Linux's side is `native/slotctl.c`. If the running slot is on trial, it waits until the camera **works**: picture arriving from the video chip, a network address, and a login accepted by the control service since this start. When that has held for twenty seconds it marks the slot successful. If it has not come about within 300 s, it restarts the camera, which costs the trial a try.

The first version of `slotctl` counted that time on the wall clock, which jumps forward by years during start-up. Every trial start restarted after twelve seconds, and with a bootloader installed that did not yet count tries that was an endless loop, broken at the bootloader prompt. Hence the rule: never leave a slot on trial under a bootloader that cannot count tries.

### The tenth build, and the watchdog

A review of the ninth build left one finding open. Between the jump to Linux and the start of Android's watchdog program about eight seconds in, the hardware watchdog was off, and once started it is fed whatever our programs do. So a new image whose `init` runs but none of our programs do would have sat there for ever.

Two things close it:

- **A guard that needs none of our programs:** a shell script restarts a camera whose slot is still on trial after seven minutes.
- **The tenth bootloader build** leaves the hardware watchdog armed for one minute across the jump. The timer counts down from its limit, so Linux's driver writing its own smaller limit under a running count fires nothing. Run from RAM first: with the normal image Linux took the watchdog over and stayed up; with a test image that never starts the watchdog program the camera was reset 60 s after the jump.

### Installing a bootloader

With a proven bootloader in `uboot_a`, a new one goes to `uboot_b` first. Slot b is made preferred and put on trial, so the first-stage loader loads the new build from there while the old one stays in `uboot_a`. Only when the tests have passed for real does the new build go to `uboot_a`.

Proven with the camera's own first-stage loader: both copies load and verify, a trial that is confirmed, and a trial that fails and **comes back to the other slot by itself**. The NOR copy stays the eighth build: its only job is recovery by cable with the reset button.

## Signed updates over the network

Details are in [control-api.md](control-api.md#firmware-updates-over-the-network). The shape:

1. A tool on the PC signs a boot image with the owner's update key (Ed25519). It refuses anything the bootloader would not start.
2. The update file is sent to the control service with the camera's login. The control service only stores it in RAM.
3. The updater, `native/otad.c`, runs as root. It checks the signature and the image, writes the slot that is not running, reads it back, puts it on trial for three starts and restarts the camera.
4. `slotctl` confirms the new image once the camera works, or the camera goes back.

- **The login alone installs nothing.** The public key is compiled into the updater.
- **The running slot is never written.** While the other is being written, the record says it holds nothing startable, so a power cut in the middle leaves a record that tells the truth.
- **No going back without the button.** An image older than the running one is refused unless somebody pressed the camera's button in the last five minutes.

**The review, and a bug that would have bitten on day 25.** The updater was reviewed independently before it went on the camera. The review found no way to get an unsigned image written, and seven robustness defects. The most important was older than the updater:

> **The millisecond clock in all our programs was a 32-bit `long`. After 24.86 days of running, every login would have been refused.**

No test had run for 25 days. A camera meant to run for months would have hit it, and could not have been updated out of it, because the update needs a login. Also from that review: a client without the login could hold the single-threaded control service for hours by sending its headers a byte at a time, and so keep a new image from ever being confirmed.

**The failing update.** A test image was built without its control service, so that its trial cannot pass. It was signed, sent, and then nothing was touched.

| Time after sending | What |
|---|---|
| 12 s | Written, on trial for three starts, restart |
| 5 min | Linux: the camera did not come to work in 300 s. Restart. Two starts left |
| 11 min | The same. No start left |
| 16 min 36 s | Bootloader: the slot has no start left; falling back; the slot is parked |
| 17 min 23 s | The control service answers from the old image and reports the update as `not-running` |

A good update is confirmed about 85 s after it is sent.

## Wi-Fi networks without a cable

After development every wire comes off the camera, so a change of Wi-Fi network must not need one. The design avoids the usual trap, where a new network replaces the old one and a typing mistake strands the device:

- The camera keeps **up to four entries** and joins whichever is in range.
- A network is **added** beside the others. Even a stored name entered again with another password becomes a second entry, so a mistyped password for the network in use changes nothing that works.
- A camera with no cable **refuses to forget** the network it is connected through, and its last network.
- For the unplanned case (the old network is gone before the new one was stored), a phone's hotspot stored once as a second network is the way back.

The integration turns the password into the WPA2 key and sends name and key sealed with NaCl `crypto_box`. The password itself is neither sent nor stored. The control service only opens the seal and hands a one-line request to a root helper (`native/wifid.c`).

An independent review of the helper changed it. The first version replaced a stored network's key in place; nothing stopped the removal of the network in use; and a recorded request could be sent again. It also found two places where a root program wrote a file by name in a directory another user can write, where a planted link would have aimed root's write at any file, the boot slots included. Those files moved to directories of root's.

**No network has ever been joined.** The helper, the control service's side and the Home Assistant dialogs were tested with stand-ins for the radio. The test unit's antenna connector is damaged, and the radio is deliberately not started without an antenna.

## Looking after itself

A camera without a cable has to get itself out of trouble (`native/watchd.c`):

- No network address for 5 minutes: Wi-Fi is started again. For 15 minutes: the camera restarts.
- No answer from the control service for 10 minutes: it is started again. For 20: the camera restarts.
- No picture for 15 minutes with privacy off: the camera restarts.
- The patience doubles at each restart, so a router that is off does not make the camera restart all day.
- Logs in RAM are cut back when they grow. Before that, one line that Amazon's night vision element prints at every failed light-sensor reading added 2 MB a day to a 117 MB RAM disk; it was found by looking at a log after seven hours, not by a test.

**Maintenance access.** SSH is behind a setting, or three presses of the button for an hour.

The network half of this has only run against stand-ins, since Wi-Fi has never been on the air.

## Motion

Amazon had left a complete motion detector on the camera: a GStreamer element `motiondetect` with a commented configuration file. The pipeline description inside Amazon's video service showed how it was fed: not from the video but from the video chip's **second output**, `/dev/video1`, where the chip sends its encoder's analysis of every frame (146,056 bytes each).

Adding the element was easy. Finding out what it reports was not, in an empty room at night:

- The event Amazon's service listened for, `GstMotionDetectEvent`, never came. It is not sent in this output mode.
- Nothing available moved enough to count: the front light, the infrared LEDs, digital zoom, flipping the picture.
- So a few seconds of `/dev/video1` were recorded, and still frames from that recording, with random values written into one area, were played back through the detector on the camera (`tools/motion_replay.py`).
- Writing "movement" into the per-macroblock cost table that the detector's debug output names did nothing. A scan found what it really judges by: a map of one byte per block at the start of the frame.
- With that the detector fired, and its per-frame record could be decoded against a known truth: one word follows the motion state, another is the level.

So `gstrun` reads the records. It holds motion for ten seconds after the last "motion" frame, and holds it off for five seconds after night vision switches, because the filter moving is not something moving in the room.

**Zones** were found the same way: the detector's `zones` property is a list of rectangles to ignore, in pixels of the picture.

Proven end to end with replayed data: the Motion sensor in Home Assistant followed within two seconds. **Not yet seen: a person walking past.** Motion is not object recognition; it cannot tell a person from a cat or a shadow.

## Sound detection

Amazon's sound detector (`audiodetect`: baby cry, dog bark, glass break, smoke alarm, "anomaly") is on the camera too, with its model files. It runs in a branch of the pipeline of its own, on raw sound from the chip, and only when one of its five settings is on. With two kinds on, the processor's load goes from 11 % to 17 %; with all five, to 27 %.

Two things to know:

- The detector crashes when told a new choice of sounds while it runs. The choice is set once before the pipeline plays, and a change rebuilds the pipeline.
- GStreamer's filtered pop of the message bus throws away every message of a kind it was not asked for. Two filtered pops in turn lose each other's messages.

Tested with a made-up smoke alarm fed in from a file. No real sound has been tried.

## The second stream

Software that recognises objects wants a small stream beside the full one. Amazon's configuration of the video chip asks for one encoder, but Amazon's library sends the chip a configuration file at every start, and `gstrun` can answer the library's open of that file with one of ours, by the same means as the light sensor's calibration.

- **The numbering.** A first attempt gave the new encoder the third channel and left Amazon's analysis output (`raw0`, which motion reads) on the second. The chip built it, but no frames came and the analysis output hung. The encoders have to have the low numbers: second encoder `CH2` / stream id 1, `raw0` moved to `CH3` / stream id 2.
- **Starting it.** "Channel start" and the channel's size, frame interval, bit rate and key-frame distance are UVC extension-unit controls that Amazon's source element maps as V4L2 controls, one unit per channel.
- **Where its frames are.** In the same data as the main stream's. They differ in the stream id in the box header.
- **In the firmware.** Nothing of Amazon's is in the image: `gstrun` reads their configuration file on the camera at every start and adds the scaler and encoder to a copy. `rtspserve` serves the second picture at `/sub`.
- **What it costs.** The main stream measured 29.2 frames a second without it, 28.4 with 640 x 360 at 5 frames a second, 27.8 with 1280 x 720 at 10.

Not known: night vision with both running over a day and a night, runs of hours, more than two encoders. Protocol details are in [control-api.md](control-api.md).

## Smaller additions

Details of each are in [control-api.md](control-api.md).

- **Picture settings.** The video chip's settings are V4L2 controls on `/dev/video0` (`native/v4l2ctl.c` lists them). Flip, mirror, bitrate, key-frame distance and frame rate work and were measured on the stream. The zoom, pan, tilt and crop controls take values and do nothing.
- **Privacy** ends the pipeline instead of masking the picture: with nothing reading the sensor or the microphone there is nothing to leak.
- **The clock.** The camera has no clock that keeps time while it is off. Whoever manages the camera tells it the time.
- **A still picture** is the stream's latest key frame handed out over HTTP. The client decodes it.
- **Clips of motion** are the stream's own frames appended to a file while the motion state says so. No container and no index, so nothing a power cut can leave half-written; the client puts a clip into an MP4 file when somebody wants to see it.
- `gstrun list <element>` prints an element's properties on a camera that has no `gst-inspect`.

## Safety rules and the reasons behind them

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
| Start Linux only from a bootloader of ours that names itself in its prompt | Older builds had neither the refusals nor the read-only NOR |
| `go` bypasses every check | Only ever `go` to a bootloader just loaded and verified by checksum |
| Never send a bare Enter to the bootloader | It repeats the last command |
| `mmc dev 0 0` before any read or write of the main eMMC area | Another area may be selected. The same block number there is the identity store |
| No `mmc erase`, ever. Every write is a dry run first, then a write, then a read-back | Erase has no undo. The dry run has stopped real mistakes |
| Never set NOR write protection | WP# is grounded. A lock could not be undone without taking the chip off |
| Never write the NOR below 0x90000 from the bootloader | The loader, the key and the factory data have no second copy |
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
| Do not start the Wi-Fi radio without an antenna | The test unit's antenna is not connected |
| Adding a Wi-Fi network never removes or replaces one | A typing mistake in the new network must not lose the one that works |
| A program that is root never writes a file by name in a directory another user can write | A planted link turns that write into a write anywhere |
| Keep dumps, keys and identity out of the repository | They hold the unit's serial number, addresses and keys, and Amazon's firmware is not ours to publish |
| The private update key and the bootloader signing key live outside the repository | Without the update key there are no more updates over the network. The bootloader key signs what a converted camera will start |

## What is not done, not tested, or known to be weak

### Not done

- **Wi-Fi on the air.** Everything up to the radio exists and is tested with stand-ins. No network has ever been joined. Until one is, the camera needs Ethernet through its test pads.
- **A way in over a phone's hotspot.** The camera will join a stored hotspot when the main network is gone, but there is no page on the camera for a phone to give it a new network with; that still needs Home Assistant to reach the camera.
- **Digital zoom, pan and tilt.** The chip's controls for them exist and do nothing.
- **Bluetooth.** It is a separate Cypress microcontroller with Amazon's set-up program, not a radio that Linux drives.
- **Clips have no sound**, and a clip being written when the stream restarts is lost.
- **TLS.** See below.

### Not tested

- A second camera. Everything here was done on one unit.
- The physical button, for reset, claiming and maintenance access. Only injected events.
- Motion with anything real moving. Sound detection with a real sound. A clip started by real movement.
- Every Wi-Fi function with a radio, and the watchdog's network half on a real network.
- The infrared brightness setting by eye. Sound against picture as a person sees and hears it.
- Echo cancelling with the camera assembled.
- Night vision, the second stream and the speaker's 16 kHz clock over many hours. Several viewers at once over a long time.
- An update that falls back *because of* watchdog resets, as one sequence. Each half was seen.
- In the bootloader's slot logic: "wait a minute and restart", a failing record write, a power cut during a write, a broken record.
- A power supply other than a PC's USB port.
- The clock fix at the 24.86-day mark itself.

### Known to be weak

- **No TLS.** The login is Digest over plain HTTP and RTSP. Picture and sound travel in the clear on the local network. A claim can be intercepted by somebody who can alter traffic during the five-minute window.
- **The first-stage loader is still Amazon's 2017 binary.** Our reading of it is from the 2019 source plus disassembly of the parts that mattered.
- **The kernel is Amazon's 3.10.108 binary** and cannot be replaced while the Wi-Fi driver is wanted. It takes no module of ours. Two driver faults (the codec clock, the Ethernet address) are worked around, not fixed.
- **The codec register correction** writes a register behind the kernel driver's back. It has held in every test.
- **Static programs are large.** The image is about 10.3 MiB of a 12 MiB limit.
- **Motion costs night vision some light-sensor readings.** With the motion branch running, about one reading in ten fails: the analysis stream is 4.4 MB a second on the same USB link as the chip's control requests. The element reads again a second later.
- **Converting a camera needs the NOR chip off the board.** There is no software-only route.

## Other findings

**How Amazon's set-up worked.** Read from start-up scripts and text strings in the programs; nothing was decompiled. First-time set-up ran over Bluetooth Low Energy through the Cypress chip, driven by Amazon's Java application. The phone sent the Wi-Fi network and a registration token, and the last step was a registration with Amazon's servers. Those servers are gone, so that set-up can never finish.

**No person detection on the camera.** It ran on Amazon's servers. The camera has no spare processing power for it either: a 580 MHz MIPS core with no graphics or neural processor. Anything of that kind belongs on another machine that watches the stream.

**The last day online.** The data partition still held logs from the camera's last day with the service. One log file's name decodes to 2 December 2022.

## Sources

- Amazon's open-source release for the Cloud Cam (kernel, U-Boot, shared bootloader code): `Cloud_Cam_src-5.6.3.0-20190522.tar.bz2`. Amazon's source notice page (`https://www.amazon.com/gp/help/customer/display.html?nodeId=202202540`) is gone; the Internet Archive's copy of 8 April 2022 still links the archive.
- Amazon security bulletin AWS-2025-013 (CVE-2025-6031).
- The AOSP fastboot documentation, "UDP protocol v1".
- RFC 2617 (HTTP Digest), RFC 6762 and RFC 6763 (multicast DNS and service discovery), the RTP payload rules for Opus, the ONVIF backchannel.
- TweetNaCl, version 20140427, public domain.
- Dropbear 2025.89, built from Debian's source package.
- Public write-ups by others on Amazon Fire devices (the flag bits), on the Cloud Cam's Bluetooth set-up and TLS behaviour, and on the GEO GC6500 as a USB video device.
