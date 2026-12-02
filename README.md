# Amazon Cloud Cam firmware

Amazon shut down the Cloud Cam service on 2 December 2022. Since then the camera (model PB04JL) has done nothing useful: it has no local stream, no local set-up, and its boot chain accepts only software signed by Amazon.

This repository is everything that was written to bring one back as a **local-only network camera**: no cloud, no account, no app. It is the source, the tools, and a full write-up of how it was done.

> **This is not a download-and-flash project.** Converting a camera means taking a flash chip off its board once, and soldering wires to test pads. Nothing here can be installed on an untouched camera over the network or by USB. No firmware image is published, because the images are built from each camera's own stock firmware. Read [docs/writeup.md](docs/writeup.md) before deciding whether this is for you.

## What a converted camera does

| | |
|---|---|
| Video | 1920x1080 H.264 at up to 30 frames a second from the camera's own video chip, as RTSP with a login |
| Second stream | The same view at 640x360 or 1280x720 and a few frames a second, at its own RTSP path, for object detection or a dashboard |
| Sounds | Amazon's own detector, already on the camera: baby cry, dog bark, glass break, smoke alarm, anything unusual (tested with a recording only) |
| Self-recovery | The camera restarts Wi-Fi, its services or itself when the network, the control service, the picture or its own storage stays away |
| Sound | Microphone as an Opus track in the stream; speaker for sound files and text-to-speech; two-way talk with echo cancelling |
| Night vision | Automatic, or forced day or night; infrared brightness can be held at a level (0 keeps the LEDs off, for use behind glass) |
| Motion | Amazon's own detector, already on the camera, fed by the video chip's per-frame analysis: no video is decoded. Zones to ignore, a sensitivity setting |
| Recording | Clips of motion kept on the camera's own storage, oldest deleted to make room |
| Still picture | The stream's latest key frame over HTTP, without opening the stream |
| Privacy | A setting that ends the stream's pipeline: nothing reads the picture or the microphone |
| Picture | Flip, mirror, bitrate, frame rate, key-frame distance; light level and night state reported |
| Management | A small HTTP control service; found on the network by name (multicast DNS); a status light; reset by the camera's button |
| Home Assistant | A separate integration, [amazon-cloud-cam-integration](https://github.com/NuckOfChorris/amazon-cloud-cam-integration): discovery, one device with camera, speaker, motion, settings, firmware update |
| Firmware updates | Signed images over the network into a spare slot, started on trial, confirmed when the camera works, and undone by the camera itself when it does not |
| Wi-Fi | Up to four stored networks, added and removed from Home Assistant without a cable. **Set-up mode:** a camera that knows no network (or whose button is pressed five times) becomes a Wi-Fi network of its own with a page for giving it one, from any phone. That needs a driver this repository cannot give you; see below |

## How far it is tested

Everything was done on **one camera**, over twelve days in November 2026.

| | |
|---|---|
| Tested on the camera | The boot chain, the stream with sound, the speaker and two-way talk, night vision, the second stream, the control service, discovery, the Home Assistant integration (on a test instance), the two-slot bootloader with fallback, updates over the network including one made to fail on purpose. Since 1 December 2026 also Wi-Fi: joining a network stored from Home Assistant, the stream, updates, recovery after the link was cut, a power cycle, all with no cable (one network, a few hours) |
| Tested by one person with one phone | Set-up mode: the camera as its own network, the page, the new network joined (2 December 2026) |
| Tested with recorded data only | Sound detection. (Motion was proven that way first and has since been seen working with a person) |
| Not tried | A second camera |

The write-up lists everything that is not done, not tested, or known to be weak.

**One part is not in this repository and cannot be.** Set-up mode needs MediaTek's own access point driver for this chip (version 4.0.1.3, the package `mt7628-p4rev-120395` of their SDK for Linux 3.10.14). Its source is MediaTek's; they give it to manufacturers under an agreement and have not published it. This repository holds our changes to it and the build (`tools/apdriver/`), not the source and not the built module. Without the module the image builds and works, without set-up mode. Whether you may use that source is for you to judge; the write-up says more.

## Documents

| | |
|---|---|
| [docs/writeup.md](docs/writeup.md) | The full account: the hardware, the locked boot chain, what did not give control and what did, and how each feature was built |
| [docs/converting-a-camera.md](docs/converting-a-camera.md) | The procedure for another unit, step by step, with the gaps marked |
| [docs/hardware.md](docs/hardware.md) | Chips, test pads, flash layouts, registers, the video chip's interfaces |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each firmware release |
| [docs/control-api.md](docs/control-api.md) | The control service's HTTP API, the announcement, the stream, the update file format |

## What is in the repository

```
native/        programs and start-up scripts that run on the camera (C; built for MIPS on a Linux machine)
  speakd.c       the control service          rtspserve.c   the RTSP server
  gstrun.c       runs the video pipeline      otad.c        installs signed updates (root)
  slotctl.c      the two image slots          keyd.c        the button: reset and claiming
  wifid.c        the list of Wi-Fi networks   mdnsd.c       found on the network by name
  ledd.c         the front light              spkbus.c, speak.c   the speaker
  third-party/tweetnacl/   TweetNaCl, public domain
tools/         tools for the PC (Python, no installation): building images, signing and sending
               updates, serial console helpers, flash chip reading and writing, tests
  uboot-build/   our changes to the bootloader (GPL-2.0-or-later, see NOTICE.md)
  pi-tests/      test rigs for the camera's programs, run on any Linux machine
docs/          the documents above
```

What is **not** here, and never will be: firmware images, flash dumps, Amazon's libraries or source, any key, anything that identifies a particular camera. The tools build an image from the stock firmware of the camera in front of you.

## Safety

The project ran on a list of rules, each with its reason; it is in the write-up under [Safety rules and the reasons behind them](docs/writeup.md#safety-rules-and-the-reasons-behind-them). Three that matter before anything else:

- **Dump before you write.** No write to a chip until a verified copy of that chip exists off the device.
- **Never start Amazon's stock boot image on a converted camera.** Its start-up scripts rewrite the bootloader backup, and with your key in the chip nothing would start afterwards.
- **Keep the keys.** A converted camera starts only bootloaders signed with your bootloader key and installs only updates signed with your update key. Lose them and you are back to the soldering iron.

You do this at your own risk. A mistake at the wrong step makes a camera that does not start.

## Licence

The code in this repository is under the [MIT licence](LICENSE), except where [NOTICE.md](NOTICE.md) says otherwise: the bootloader changes under `tools/uboot-build/` derive from U-Boot and are GPL-2.0-or-later, and TweetNaCl is public domain.

## Support

This is free and stays free. If it was useful to you, you can [buy me a coffee](https://buymeacoffee.com/webbthings).

## Not affiliated with Amazon

This project is not affiliated with, endorsed by or supported by Amazon. "Amazon" and "Cloud Cam" are trademarks of their owner. The camera was simply left without a service when the service ended; this is one owner making their own hardware useful again.
