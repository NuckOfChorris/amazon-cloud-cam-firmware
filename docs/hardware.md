# Hardware reference: Amazon Cloud Cam PB04JL

This page collects what is known about the camera's hardware. Everything here was read from the board, measured, seen on the console, or read in the source code Amazon published for this product. Where something was not confirmed, the page says so.

The story of how these facts were found is in [writeup.md](writeup.md). The procedure for converting a camera is in [converting-a-camera.md](converting-a-camera.md).

## Contents

- [Chips](#chips)
- [Signal path](#signal-path)
- [Test pads](#test-pads)
- [Serial console](#serial-console)
- [Ethernet on the test pads](#ethernet-on-the-test-pads)
- [NOR flash chip](#nor-flash-chip)
- [eMMC](#emmc)
- [Identity store](#identity-store)
- [Memory addresses and registers](#memory-addresses-and-registers)
- [GPIOs](#gpios)
- [I2C devices](#i2c-devices)
- [Button](#button)
- [Front light](#front-light)
- [Sound hardware](#sound-hardware)
- [Video chip interfaces](#video-chip-interfaces)
- [Radios](#radios)
- [What Linux sees](#what-linux-sees)

## Chips

Board marking: 30-002557 REV01. The chips were read from photos with the shield lids off ([front](photos/board-front.jpg), [back](photos/board-back.jpg)). Some were then confirmed by the boot log.

| Part | Where | What it is | Confirmed by |
|---|---|---|---|
| MediaTek MT7688AN | Back, U001, underfilled | 580 MHz MIPS 24KEc system-on-chip with Wi-Fi. Runs Linux. The software calls it `MT76x8` and `mt7628` | Marking, boot log |
| 2 x Winbond W971GG8SS-25 | Back | DDR2 memory, 256 MB in total, for the MT7688 | Marking, boot log (`DRAM: 256 MiB`) |
| SK hynix H26M31001HPR | Back | 4 GB eMMC, 153-ball. Reports itself as `H4G2a`, manufacturer ID 0x90, MMC 4.5 | Marking, `mmc info` |
| Macronix MX25V8035F | Back, U703, leadless 8-pad package, marked `V80X` | 1 MB SPI NOR flash. Holds the first-stage loader and its key | Boot log, identification bytes `c2 23 14` |
| U1915 | Back, beside U703 | Empty 8-pad footprint. Not a working parallel of U703 (see below) | Meter |
| GEO Semiconductor GC6500A | Front, U002 | Camera processor: sensor input, image pipeline, H.264 encoder, audio, USB device port | Marking, USB strings |
| Samsung K4B2G1646F | Front | DDR3 memory, 256 MB, for the GC6500 | Marking |
| TI TLV320DAC3100 | Front, U1200 | Audio codec and speaker amplifier. Also supplies the microphone bias | Marking, I2C registers |
| TI LP5562 | Position on the board not recorded | Three-colour LED driver for the front light | Kernel driver, I2C registers |
| Cypress Bluetooth LE microcontroller | Front can, left; a QFN with a crystal | Bluetooth radio with its own firmware. Exact part number not read | Kernel source, firmware file. Chip marking not read |
| J1706 | Unpopulated footprint | Candidate for the processor's EJTAG debug port. Not confirmed | Not tested |

Other public projects guessed an Ambarella video chip. The photos show that is wrong.

More photos: [the board in its housing, with the back cover and speaker beside it](photos/housing-back-cover.jpg), [the stack from the side](photos/side-stack.jpg), [lens and infrared LED ring](photos/lens-ir-ring.jpg), [back of the sensor board](photos/sensor-board-back.jpg). The label stickers are covered in these pictures.

### A second build of the board

A second camera has the same board with three second-source parts ([back of that board](photos/board-back-second-build.jpg)):

| Part | First unit | Second unit |
|---|---|---|
| Memory for the MT7688 | 2 x Winbond W971GG8SS-25 | 2 x Micron, marked `7MM15 D9RZK` |
| eMMC | SK hynix H26M31001HPR | Samsung KLM4G1FEPD |
| NOR flash, U703 | Macronix MX25V8035F, identification `c2 23 14` | Winbond W25Q80, identification `ef 40 14` |

The first-stage loader on the NOR chip is byte for byte the same on both units. The NOR tools here know both chips. Nothing beyond reading and writing the NOR chip is proven on the second build: that unit has a hardware fault of its own and has not started yet.

## Signal path

Sensor board, then GC6500, then USB, then MT7688, then the network. The GC6500 encodes H.264 itself. The MT7688 never encodes or decodes video. Its USB controller is the host for the GC6500, so the camera's micro-USB socket carries power only and has no data function.

The light sensor, the infrared LEDs and the infrared-cut filter all hang on the GC6500, not on the MT7688.

## Test pads

Ten gold pads in five pairs sit on the front face, between the audio section and the main shield can. In the finished product a foam strip covers them. They are factory fixture pads.

Naming used in this project: pairs 1 to 5 from left to right when looking at the front face. Row **A** is nearest the audio section. Row **B** is nearest the main can. Other projects number the pads differently. [Photo with the four corner pads named](photos/test-pads.jpg).

No two pads are connected directly. Measured with a multimeter and an oscilloscope:

| Pad | To ground | Diode test | At power-up | What it is |
|---|---|---|---|---|
| 1A | 23.5 k | 0.5 V | Steady 3.3 V | A 3.3 V rail or a pulled-up line. Not separated |
| 1B | Open | 0.756 V | Nothing | Unknown |
| 2A | 0 | 0 | Ground | **Ground** |
| 2B | 41 k | 0.723 V | 4.8 V | USB 5 V |
| 3A, 3B | 8.8 M each | 0.457 V | 3.3 V, then 1.6 to 1.8 V | **Ethernet**, one pair of the MT7688's port 0 |
| 4A, 4B | 8.8 M each | 0.457 V | 3.3 V, then 1.6 to 1.8 V | **Ethernet**, the other pair |
| 5A | 10 k | 0.532 V | 0 V | **Console receive** (into the camera) |
| 5B | 10 k | 0.533 V | 3.3 V idle, with data | **Console transmit** (out of the camera), MT7688 UART0 |

Rules for the pads:

- **Never load pad 5B.** UART_TXD0 is a boot strap pin on this chip, with a 10 k pull-down. A high-impedance receive input is fine. Anything that pulls the pad at power-up is not.
- **Only the serial adapter's receive input goes on 5B.** A second listener (a microcontroller input through 10 k) made the camera start with a silent console four times out of six. The mechanism was not established.
- **Transmit into 5A through a 1 k series resistor.**
- Which Ethernet pair is transmit is not known. A PC adapter with automatic crossover does not care.

## Serial console

| Setting | Value |
|---|---|
| Rate | 115200 baud. Measured as 113.6 kbaud: four alternating bit cells in 35.15 us, 8.79 us per bit. That is what the MT7688's fixed 40 MHz UART clock gives when asked for 115200 |
| Format | 8 data bits, no parity, 1 stop bit |
| Level | 3.3 V logic |
| Ground | Pad 2A |
| Camera transmit | Pad 5B |
| Camera receive | Pad 5A, through 1 k |
| Linux device | `ttyS1` (UART0). `ttyS0` is UART1, `ttyS2` is UART2 |

MediaTek reference boards default to 57600 baud. This board does not.

On unmodified firmware the console prints the bootloader's messages for about five seconds and then goes silent. The bootloader switches the kernel console off unless a flag in the identity store is set.

A USB serial adapter that stays connected while the camera is unpowered can feed current into the board through pad 5A. See the power-cycle rule in [writeup.md](writeup.md#safety-rules-and-the-reasons-behind-them).

## Ethernet on the test pads

Amazon's product has no Ethernet socket, but the MT7688's port 0 is wired to pads 3A, 3B, 4A and 4B. With a transformer it gives a working 100 Mbit link.

| Item | Value |
|---|---|
| Transformer | Any 10/100 Ethernet transformer. A socket with built-in magnetics from a dead router works |
| Wiring that worked | 3A and 3B to one winding, 4A and 4B to the other. Cable side to RJ45 pins 1 and 2, and 3 and 6 |
| Chip-side centre taps | To ground through 100 nF, or left open. Never to a supply. The pads sit at about 1.7 V, set by the chip. This treatment is reasoned from that measurement, not taken from a reference design |
| Speed | 100 Mbit. A PC adapter linked by itself |
| Bootloader address | `169.254.111.111`, fixed in Amazon's bootloader, the same on every unit. The bootloader does no DHCP |
| Bootloader hardware address | A placeholder compiled into U-Boot, the same on every unit |
| Linux interface | `eth2` |

In fastboot the camera answers ARP but not ping.

## NOR flash chip

U703, Macronix MX25V8035F, 1 MiB, 4 KiB erase sectors, 256-byte pages. Identification bytes `c2 23 14`.

Photos: [where it is on the back of the board](photos/u703-location.jpg), [the corner with U703, the empty footprint U1915 and the memory chips](photos/flash-corner.jpg), [its marking and pin 1 dot](photos/u703-marking.jpg).

### Pinout

Standard 8-pin SPI NOR pinout. Pin 1 is at the moulded dot.

| Pin | Name | Note |
|---|---|---|
| 1 | CS# | |
| 2 | SO, data out | The pin the status-read trick pulls low |
| 3 | WP# | **Tied to ground on this board** |
| 4 | GND | |
| 5 | SI, data in | |
| 6 | SCLK | |
| 7 | HOLD# / RESET# | |
| 8 | VCC, 3.3 V | |

Seen from the top with the dot at the top left, pins 1 to 4 run down the left side and pins 5 to 8 run up the right side. Seen from below, the layout is mirrored.

The MT7688 has no WP or HOLD function on its SPI port, and no GPIO drives WP#. The level is fixed by the board.

### The empty footprint U1915

U1915 looks like a second position for the same chip ([photo with the pads named](photos/u1915-pads.jpg)). Its left column (L1 to L4, nearest U703) would be CS#, SO, WP#, GND. Its right column (R1 to R4) would be VCC, HOLD#, SCLK, SI. L4 measured as ground. But the CS# and SO pads measured open, while VCC, SCLK and SI showed readings. So U1915 cannot be used to reach U703's data-out line. A wire has to go on U703 pin 2 itself. Whether the other pads are connected to U703 was not established.

### Protection as shipped

| Register | Value on the stock chip | Meaning |
|---|---|---|
| Status register | `0x8c` | Status-register write disable (SRWD) set, block protect bits `0011` |
| Configuration register | `0x08` | The bottom-protect bit. One-time programmable by Amazon's own source comment |

Together these protect the first 0x40000 bytes (256 KB). With SRWD set and WP# grounded, the status register cannot be rewritten while the chip is on the board. Off the board, with WP# tied high, a one-byte status write clears it.

### Layout

| Offset | Size | Content | Protected as shipped |
|---|---|---|---|
| 0x00000 | 128 KB | First-stage loader (U-Boot SPL, September 2017 build). Runs in place from the flash | Yes |
| 0x20000 | 3404 bytes used | Key device tree: one RSA-2048 public key in the node `/signature/key-dev`, `required = conf`, algorithm `sha256,rsa2048`. Zero fill to 0x28000 | Yes |
| 0x28000 | Under 256 bytes used | Reference value for the eMMC's replay-protected area (RPMB). Per unit. Must be carried over unchanged | Yes |
| 0x30000 | 64 KB | Zero fill | Yes |
| 0x40000 | 64 KB | U-Boot environment. Blank (all `ff`) on this unit, which is why every start prints `bad CRC, using default environment` | No |
| 0x50000 | 192 KB | Zero fill | No |
| 0x80000 | 64 KB, about 1 kB used | "Factory" data, read by the Wi-Fi driver. Per unit | No |
| 0x90000 | 448 KB (0x70000) | Backup copy of U-Boot, a signed FIT image | No |

The kernel sees this through its command line: partitions `u-boot-spl` (0x0, 0x20000), `Factory` (0x80000, 0x10000), `uboot` (0x90000, 0x70000), plus a device `ALL`.

The processor maps the flash at 0x9c000000. The first-stage loader checks the backup U-Boot in place at 0x9c090000.

## eMMC

| Area | Size | Content |
|---|---|---|
| Main (user) area | 0x748000 blocks of 512 bytes, 3,909,091,328 bytes | GPT with 11 partitions |
| Boot area 0 (U-Boot hardware partition 1) | 4 MiB | All zero |
| Boot area 1 (U-Boot hardware partition 2, Linux `mmcblk0boot1`) | 4 MiB | The identity store, about 2 kB |
| RPMB | 4 MiB | Boot count and anti-rollback counter. Needs authenticated reads. Not copied |

### Partition table

The GPT covers 0x700000 blocks. The last 0x48000 blocks (144 MiB) of the device lie outside it and are all zero. Linux prints a harmless warning about the backup GPT header not being at the end of the disk.

| No. | Name | First block | Last block | Size | Content as shipped |
|---|---|---|---|---|---|
| 1 | `misc` | 0x000800 | 0x000fff | 1 MiB | Boot control. The slot record is at byte offset 864 |
| 2 | `uboot_a` | 0x001000 | 0x0017ff | 1 MiB | Signed U-Boot FIT, 385,660 bytes |
| 3 | `boot_a` | 0x001800 | 0x0117ff | 32 MiB | Android boot image, about 7 MiB |
| 4 | `system_a` | 0x011800 | 0x1517ff | 640 MiB | ext4, 415 MiB used |
| 5 | `uboot_b` | 0x151800 | 0x151fff | 1 MiB | Signed U-Boot FIT, identical to `uboot_a` on this unit |
| 6 | `boot_b` | 0x152000 | 0x161fff | 32 MiB | Android boot image of another firmware version |
| 7 | `system_b` | 0x162000 | 0x2a1fff | 640 MiB | ext4, another firmware version |
| 8 | `cache` | 0x2a2000 | 0x321fff | 256 MiB | ext4 |
| 9 | `userdata` | 0x322000 | 0x421fff | 512 MiB | ext4. The camera's own settings and logs |
| 10 | `idme` | 0x422000 | 0x4227ff | 1 MiB | Empty at the sampled offsets. The live identity store is in boot area 1 |
| 11 | `extra` | 0x422800 | 0x6fffde | About 1.4 GiB | ext4 |

In U-Boot, run `mmc dev 0 0` before reading the main area. A start can leave another area selected, and the same block number then means something else.

### Slot record

Eight bytes at offset 864 of `misc`: a magic number (`0x42424100`), a version, and one byte per slot.

| Bits of the slot byte | Meaning |
|---|---|
| Low four | Priority. The higher one is preferred |
| Next three | Tries left |
| Top one | "Successful" |

As shipped on this unit: slot a = priority 15, 0 tries, successful (`0x8f`). Slot b = priority 14, 0 tries, successful (`0x8e`). The bootloader prints the record at every start as `read misc: 000360 42424100 008e8f01`.

## Identity store

Amazon calls it `idme`. It lives in eMMC boot area 1 and holds the unit's serial number, hardware addresses, unlock code, flag words, hardware revision, light sensor calibration and more. Treat a copy of it as secret. Never publish it.

Format, as far as our own tools need it:

| Field | Size |
|---|---|
| Magic text `beefdeed` | 8 bytes |
| Version | 4 bytes |
| Entry count | 4 bytes |
| Per entry: name | 16 bytes |
| Per entry: size, exportable, permission | 3 x 4 bytes |
| Per entry: data | `size` bytes |

Entries our firmware reads, and nothing else:

| Entry | Used for |
|---|---|
| `mac_addr` | The unit's Wi-Fi hardware address, twelve hexadecimal digits. Source of the unit's name, ID and Ethernet address |
| `alscal` | Light sensor calibration, 13 bytes on this unit. Needed by night vision |

Flag words in the store (from the bootloader source):

| Word | Bits | Read by |
|---|---|---|
| `fos_flags` | adb 0x1, adb root 0x2, kernel console 0x4, ramdump 0x8, verbosity 0x10, adb without authorisation 0x20 | The bootloader (console bit) and Amazon's init scripts |
| `dev_flags` | Not examined | |
| `usr_flags` | Nothing found that reads it | Only cleared on a factory reset |

The kernel is meant to expose each entry as `/proc/idme/<name>`. On this camera that directory never appears, because the kernel reads the store before the eMMC is up.

## Memory addresses and registers

| Address | What |
|---|---|
| 0x80000000 | Start of RAM, 256 MiB |
| 0x80020000 | Load and link address of U-Boot |
| 0x80b00000 | Kernel address in the Android boot image header |
| 0x81000000 | Where boot images and FIT images are loaded |
| 0x9c000000 | Memory-mapped NOR flash |
| 0xb000001c | SoC register TESTSTAT2. Survives a soft reset. Bit 0: the loader's magic. Bits 1 and 2: which bootloader copy was started (the "started from" marker). Bits 31 and 30: the loader's count of bootloader starts that did not finish, limit 3 |
| 0xb0000120 | Watchdog register. Bit 7 is the enable bit. Reads `27100000` at a bootloader prompt with the watchdog off |

During a start the watchdog is armed. A start that takes longer than about 23 s is reset by it.

## GPIOs

Every GPIO that the bootloader and kernel board code name:

| GPIO | Name in the source | Use |
|---|---|---|
| 11 | BT_COEX_ACT | Bluetooth coexistence, output |
| 14 | BT_COEX_REQ | Bluetooth coexistence, input |
| 15 | PERIPH_RST_N | Peripheral reset, output |
| 16 | BT_RST_N | Bluetooth reset, output. Also read as an input by the first-stage loader for boot order |
| 17 | GEO_RST_N | Video chip reset, output. Linux device `/dev/georeset` |
| 18, 19 | ZB_RST, ZB_DET_N | A radio position not fitted on this board |
| 38 | RES_BTN | Reset button, input |
| 39 to 43 | Ethernet LED pins | Can be switched to EJTAG by a build option that Amazon's production build does not set. Not tested |
| 44 | WIFI_DIVERSITY_SEL | Antenna select, output |
| 46 | UART1 RXD alternate | Video chip bootstrap, through `/dev/uart1mux` |

`/dev/uart1mux` switches UART1 between the video chip, the Bluetooth chip, and a "bootstrap" setting.

## I2C devices

Both on bus 0.

| Address | Chip | Linux |
|---|---|---|
| 0x18 | TLV320DAC3100 audio codec | Sound card 0 (`mtk_snd`) |
| 0x30 | LP5562 LED driver | `/sys/bus/i2c/devices/0-0030/`, `/sys/class/leds/R`, `G`, `B` |

The kernel drivers hold both addresses. A program that reads the chips directly has to use `I2C_SLAVE_FORCE`.

## Button

One button, the reset button, on GPIO 38.

| Where | Behaviour |
|---|---|
| First-stage loader | Held at a cold power-up: the loader prints `Skipping eMMC boot` and starts the backup U-Boot from the NOR |
| Linux | Input device `pie-buttons` on `/dev/input/event0`, from `gpio-keys`. One key, code 0xb7 (183). Value 1 is down, 0 is up |

The event structure is 16 bytes on this kernel (32-bit time).

## Front light

One three-colour light behind the front, driven by the LP5562. The chip runs small programs by itself and keeps running its last one when the processor resets. So a light that is still flashing says nothing about whether the processor is alive.

| Who sets it | Pattern |
|---|---|
| Bootloader, normal start | Blue on and off, about 375 ms each |
| Bootloader, fastboot | Red: two quick, one slow, two quick (Morse F) |
| Kernel driver, `led_pattern` = 0 | Stop the program. `brightness` of R, G and B (0 to 255) then counts |
| Kernel driver, `led_pattern` = 1 | Steady dim green |
| Kernel driver, `led_pattern` = 2 | Blue with green, slow pulse, 750 ms ramps, about a 3 s cycle. Amazon's set-up pattern |
| Kernel driver, `led_pattern` = 3 | Red with green (looks amber), 250 ms ramps. Amazon's error pattern |

`led_pattern` is on the chip's device in sysfs and takes writes from root only.

There is also a dim green glow that does not come through the LP5562 (all four outputs at 0, no program running). **It is wired to the picture sensor's power.** Shown on 30 Nov 2026 with a person watching: it goes dark when the video chip is put into reset, comes back when the chip is started again without any stream, and goes dark when the sensor is switched off through the video chip's pin 5 (Amazon's `gc6500_sensor_enable`). So it is a hardware "the sensor has power" light: software cannot switch it off while the camera gives a picture, and with privacy on (the chip is then in its loader state) it is out.

The video chip's pins are driven with a vendor request on USB: `bmRequestType 0x41, bRequest 0x42, wValue <pin>, wIndex <level>`, then `0xc1 / 0x43` polled for the status (read in `libgc6500util.so`; the library uses it for pin 5 only).

## Sound hardware

| Sound card | Device | What |
|---|---|---|
| Card 0, `mtk_snd` | `hw:0,0` | Playback: the MT7688's I2S output into the TLV320DAC3100, then the speaker. Two channels only |
| Card 1, "Condor" (the video chip, USB audio) | `hw:1,0` | Raw microphone samples: 16-bit mono at 8, 16, 24 or 48 kHz |
| Card 1 | `hw:1,1` | The same microphone, already encoded by the chip as Opus in qbox framing |

Card 1 only exists while the video chip is running its firmware.

**Microphone.** A small electret microphone on a lead with a plug. It is not a part soldered to the main board or the LED ring board. It takes a 2.5 V bias from the TLV320DAC3100.

**Speaker.** On the back cover. It meets two spring contacts on the board beside the TLV320DAC3100.

**Clocks.** The TLV320DAC3100 is the bit clock master. It takes a 24.576 MHz master clock from the video chip. The MT7688's sound interface is the clock slave.

### Mixer controls

| Card | Control | Range | Note |
|---|---|---|---|
| 1 | `Mic Capture Volume` | 0 to 12, 3 dB a step (0 to 36 dB) | The chip returns to 6 at every start. Control number 2 |
| 1 | `Mic Capture Switch` | On or off | On by default |
| 0 | `DAC Volume Control` | 0 to 175, half-dB steps | Found at 127 |
| 0 | `Spkr Driver Gain` | 0 to 3 for 6, 12, 18, 24 dB | Kernel default 3 |
| 0 | `Spkr driver mute` | | A plain register bit |
| 0 | `Speaker Analog Volume Switch` | 0 or 1 | Starts at 0. Must be 1, or the driver has no path to the speaker. Control number 8 |
| 0 | `Left Analog Channel Gain` | Attenuator | Not used by us |

### Codec registers observed

Read straight from the chip, past the driver.

| Page / register | Value | Meaning |
|---|---|---|
| 0 / 4 | `0x00` | Clock source is the master clock pin. Correct for 8, 16, 32 and 48 kHz |
| 0 / 4 | `0x01` | Clock source is the bit clock pin. What the kernel driver wrongly leaves at 8, 16, 32 and 48 kHz. No clock runs |
| 0 / 4 | `0x03` | PLL path. What the driver sets at 11.025, 22.05 and 44.1 kHz. Works |
| 0 / 37 | `0x98` | DAC and speaker amplifier powered |
| 0 / 44 | `0x00` | No fault flags |
| 0 / 63 | `0xb2` | Left DAC on (during playback) |
| 0 / 64 | `0x04` | Left DAC not muted |
| 0 / 67 | `0x00` | Headset detection off |
| 1 / 32 | `0x86` | Speaker amplifier on |
| 1 / 35 | `0x40` | DAC routed to the mixer |
| 1 / 38 | `0x8a` | Routed to the speaker amplifier, -5 dB |
| 1 / 42 | `0x1d` | 24 dB, not muted. `0x19` when muted |
| 1 / 46 | `0x02` | Microphone bias 2.5 V |

## Video chip interfaces

### USB

| State | USB ID | Note |
|---|---|---|
| Loader, after reset | `29fe:b00c` | Waits for firmware over USB |
| Running | `29fe:4d53`, product "Condor", maker "GEO Semi" | UVC 1.10 video device plus USB audio |

The firmware is sent from user space by Amazon's library `libgc6500util.so` (through libusb). Nothing starts the chip by itself. The chip takes about 4 s to come up.

### Files on the camera (Amazon's, in `/system/etc/geo/`)

| File | Size | What |
|---|---|---|
| `gc6500_ddrboot_fw.img` | 2.7 MB | The chip's firmware |
| `gc6500_btld_ddrboot_534_ipwr_e1v8.rom` | 34 kB | Its first-stage loader |
| `config.json`, `sensor.bin`, `sensor_day2night*.bin`, `sensor_night2day.bin`, `dewarp.map` | Small | Chip configuration, image sensor settings and lens map |

### Video devices

| Device | Formats | Use |
|---|---|---|
| `/dev/video0` | One format, `MUX ` (0x2058554d), listed as 1280x720 at 30 frames/s | The encoded stream: H.264 in "qbox" framing, 1920x1080 at up to 30 frames/s |
| `/dev/video1` | Raw `GREY` and `NV12`, 160x96 up to 2688x1520 | A second, raw output. Amazon's motion detection used it |

Plain V4L2 streaming from `/dev/video0` gives empty buffers with the error flag set. The encoder has to be started through vendor controls first. Amazon's GStreamer element `gc6500v4l2src` does that.

### qbox framing

"qbox" is GEO's container for encoded samples. One box per video frame or audio packet.

| Field | Size |
|---|---|
| Box size, big-endian | 4 bytes |
| Text `qbox` | 4 bytes |
| Version and flags | 4 bytes |
| Sample type | 2 bytes. 2 is video, 0x18 is audio |
| Stream ID | 2 bytes |
| Flags | 4 bytes |
| Time stamp, 90 kHz ticks | 8 bytes |
| Optional `qmed` metadata box (its own 4-byte size first) | 1140 bytes for video, 44 bytes for audio |
| Payload | The rest |

| Stream | Payload |
|---|---|
| Video | One H.264 access unit with start codes: access unit delimiter, a prefix NAL unit (type 14, a temporal-layer mark), a slice. Key frames also carry SPS and PPS. Main profile, level 4.1, 1920x1080 |
| Audio | 4 bytes packet length, 4 bytes of the encoder's check value, then one Opus packet (CELT, wideband, three 20 ms frames). One box every 60 ms, about 31 kbit/s, 16 kHz mono |

Video and audio time stamps are on the same 90 kHz clock.

In low light the chip lengthens its exposure and drops from 30 to about 9 to 13 frames per second in day mode.

### Library functions observed

From the export table of `libgc6500util.so` and from use. Our programs call these; we do not ship the library.

| Function | What it does, as observed |
|---|---|
| `gc6500_device_acquire()` | Starts the chip: reset pulse, firmware over USB, configuration. Same as `gc6500_device_acquire_mode(3)` |
| `gc6500_device_release()` | Stops the chip. It drops back to the loader state |
| `gc6500_create_context()` / `gc6500_destroy_context()` | A handle for the calls below |
| `gc6500_sensor_enable(context, 0 or 1)` | The picture's privacy switch (the chip's pin 5). With 0 the video stops |
| `gc6500_speaker_enable(context, 0 or 1)` | Amazon's sound plugin calls it around playback. Not needed for the master clock |
| `gc6500_aec_enable(context, 0 or 1)` | A run-time echo canceller switch. Had no measurable effect. Switching it off hung the chip |
| `gc6500_set_ir_led_power(context, 0 to 100)` | Infrared LED brightness in per cent (a PWM output). 0 is off. More than 100 is refused |
| `gc6500_get_ir_led_power(context, &value)` | **Never call it.** It takes its own lock twice and never returns |
| `gc6500_get_als_sample`, `gc6500_set_ir_cutfilter`, `gc6500_get_ir_cutfilter`, `gc6500_set_night_mode`, `gc6500_update_isp_cfg` | Light sensor, infrared-cut filter and day/night sensor settings. Used by Amazon's night vision element, not called by us directly |

### GStreamer elements (Amazon's plugin `libgstgc6500.so`)

`gc6500v4l2src`, `gc6500alsasrc`, `gc6500qboxfilter`, `gc6500nightvision`, `gc6500alsfilter`, `gc6500framemetadatasync`. Properties seen in the plugin's strings include `keyframe-max-dist`, `target-bitrate`, `force-keyframe`, `tsvc-level`, `stream-id`, `acquire-device`, `enable-metadata`, `aec`, `override-state`, `current-state`, `als-cutoff`, `als-threshold-day`, `als-threshold-night` and `ir-led-wait-time`. Only the ones named in [writeup.md](writeup.md) were tried.

## Radios

| Radio | State under our firmware |
|---|---|
| Wi-Fi (in the MT7688; Amazon's driver `mt_wifi.ko`, built for this exact kernel) | Works from release 1.1 on (1 December 2026). The driver takes its hardware address from a copy of the identity store that is empty on our firmware, and then sends from an address of zeros, which no access point answers; the start-up script gives it the unit's own address through its settings file. The driver is a client-only build: it cannot be an access point. For set-up mode (release 1.4 on) another driver is loaded in its place for one start: see the write-up |
| Bluetooth LE (Cypress chip on UART1) | Not driven. Amazon used it only for first-time set-up |

## What Linux sees

Under our firmware (Amazon's kernel 3.10.108, our ramdisk):

| Thing | Value |
|---|---|
| NOR partitions | `mtd0` `ALL`, `mtd1` `u-boot-spl`, `mtd2` `Factory`, `mtd3` `uboot`. All read-only: `flags` reads `0x800`. Writable would be `0xc00` |
| Network interfaces | `eth2` (the port), `lan0` (our bridge over it, carries the unit's own hardware address), `wlan0` only when the Wi-Fi driver is loaded |
| Listening ports | TCP 22 (SSH), TCP 8554 (RTSP), TCP 8555 (control service), UDP 5353 (multicast DNS) |
| Kernel modules | None loaded unless Wi-Fi is started. The kernel only loads modules signed by Amazon |
| USB | Host only. No gadget support |
| Temperature | The bootloader prints it at start (37 C cold, 49 to 50 C warm on the bench) |

## The video chip's second output and its picture controls

Found late, so kept together here.

**`/dev/video1`: analysis data.** Besides the encoded video on `/dev/video0`, the chip offers a second stream on `/dev/video1`. Opened with the same GStreamer source element and the caps `video/x-qbox, 1920x1080, 30/1`, it gives one qbox of 146,056 bytes per frame, stream type 2839.

| Part of the frame | What |
|---|---|
| Bytes 0 to 27 | The qbox header (size, `qbox`, version and flags, stream type, stream ID, sample flags, 64-bit time stamp in 90 kHz units) |
| From byte 28, 8160 bytes | A map of one byte per macroblock of 16 x 16 pixels, 120 x 68. Amazon's motion detector judges by this (the size follows from its zones, which are in pixels: see control-api.md) |
| The stretch in between | Other statistics, not decoded. Large parts are zero |
| Byte 130588 | A header of eleven 32-bit words: vector size 14400, type 2, 80, 45, flags (no motion vectors, cost present, one reference) |
| Bytes 130632 to 145031 | 3600 entries of four bytes, big-endian: the encoder's cost for each macroblock. 4 to about 150 in a still scene |

**Picture controls.** The kernel's UVC driver turns the chip's settings into V4L2 controls on `/dev/video0`. `native/v4l2ctl.c` lists and sets them. Seen on the test unit (not all tried):

| Control | Range | Note |
|---|---|---|
| Brightness, Contrast, Saturation, Hue, Gamma, Gain, Sharpness | standard | |
| Zoom | 0 to 100 | Digital |
| Pan (Absolute), Tilt (Absolute) | -648000 to 648000 | Digital, within the zoomed picture |
| Vertical Flip, Horizontal Flip | 0 or 1 | Tried: a flip takes effect at once, in the running stream. Horizontal flip is on by default |
| Bitrate | 64000 to 50000000 | 3145728 in use |
| GOP Length | 0 to 500 | 30 in use: a key frame every second |
| Sensor Framerate, ISP max framerate | 1 to 30 | |
| Force I Frame | 0 or 1 | |
| NF Strength, Temporal filter strength, Sinter controls | | Noise filters |
| Adaptive WDR Enable, WDR Strength | | |
| Auto Exposure, Exposure Time, Exposure Zone, AE ROI controls | | |
| Auto White Balance, White Balance Temperature | | |
| Crop controls, Dewarp controls | | Not tried |
