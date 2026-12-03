# Changelog

What changed in each release of the camera's firmware. The release number is what the camera says as `version` in `GET /info` and what Home Assistant shows on the camera's **Firmware** entity.

Before 1.0 the images had build names, `bench1` to `bench28`; what each of those brought is told in [docs/writeup.md](docs/writeup.md). The Home Assistant integration has its own list in its own repository.

## 1.8

3 December 2026

- `GET /health` has `storage_free` and `storage_size`: how much room is left on the part of the camera's storage that holds its settings and its clips, and how large that part is, in kB. Home Assistant shows the first as **Storage free** (integration 0.17.0).

## 1.7

2 December 2026

- **The image is a third smaller**: 7.7 MB in place of 12.2 MB, of the 12 MB the camera takes. Our fifteen programs each carried their own copy of the C library; they are now one file under fifteen names. Nothing about how they work has changed.
- **An update file can carry its release's notes.** Home Assistant shows them before an update (integration 0.14.0). They ride behind the image and are not sent to the camera.
- `GET /health` has `storage_written`: how much has been written to the camera's storage since it started. Home Assistant adds it up over time, which shows how hard the firmware is on the chip.
- `GET /health` has `storage_life_used`, the chip's own estimate of its wear, for chips that give one. The test camera's chip is of an older kind that does not.

## 1.6

2 December 2026

- **The camera notices storage that has stopped answering.** Once a minute its watchdog reads a block from the eMMC itself (not from memory), at a place that changes. A read that fails, or has not come back in 20 seconds, counts as "down"; after five minutes of that the camera restarts, by the kernel's own call, without loading a program or writing anything, since both would wait for the storage. This happened once on the test camera: after a power-up every read failed, the stream went on from memory and nothing else did, and a restart cured it.
- `GET /health` has `storage` (`up` or `down`).
- `watchd probe` reads five blocks and says how it went, for trying this on a camera.

## 1.5

2 December 2026

- **A reset by the button forgets the Wi-Fi networks too.** Held for ten seconds, the button now takes away the login, the settings and the stored networks, and a camera without a cable restarts in set-up mode. This is the step before a camera is given to somebody else. Until now a reset kept the networks, because nothing could have reached the camera again without them.
- The set-up page's server answers each connection in a process of its own. A phone opens connections ahead of need and says nothing on them for seconds; nobody else waits for that now.
- In set-up mode the radio lists nearby networks only until a phone has joined. Listing takes the radio off its channel for seconds, and a phone that has just joined and gets no answers is slow to show the page.

## 1.4

1 December 2026

- **Set-up mode: the camera as a Wi-Fi network of its own.** A camera that knows no network, or whose button is pressed five times, restarts as an open network named like itself (`cloudcam-<last six>`). A phone that joins is shown a page that lists the networks nearby and takes a password. The WPA2 key is worked out in the page and sealed to the camera; the password never leaves the phone. The camera then restarts and joins.
- **A mistyped password does not strand the camera.** A network given in set-up mode has three minutes in the next start. If it cannot be joined it is forgotten again and the camera is back in set-up mode, where the page says so.
- Set-up mode ends by itself after ten minutes when networks are stored (twenty once a phone has joined).
- The front light shows the "set me up" pattern in set-up mode.
- **This needs a driver that is not in this repository:** MediaTek's access point driver for the chip, loaded in place of Amazon's client driver for that one start. See "Set-up mode" in the write-up for what it is, how it is built and loaded, and whose it is. An image built without it works as before, without set-up mode.
- Fixed: the pause before the Wi-Fi driver is loaded, and the growing pause after failed starts of the driver, did not happen in 1.1 to 1.3 (one shell variable was used for two things). Wi-Fi now comes up about 20 seconds later after a start, as it was meant to.

## 1.3

1 December 2026

- The watchdog counts a Wi-Fi interface as "on a network" only while it is joined. The address alone proves nothing: it stays when the access point is gone, and a lost access point went unnoticed.

## 1.2

1 December 2026

- A camera with a cable and Wi-Fi in one subnet answers from the right interface: what comes from the Wi-Fi address leaves by Wi-Fi. Before, pulling the cable from a running camera left it unreachable, because the cable's port keeps its address and its route.
- The name service (multicast DNS) answers on every interface in the asker's network.

## 1.1

1 December 2026

- **Wi-Fi works.** Amazon's driver sent from the hardware address 00:00:00:00:00:00, which no access point answers; it takes its address from a place that is empty on this firmware. The start-up script now gives it the unit's own address through the driver's settings file.
- `wpa_supplicant` is told to look again every 20 seconds while it is doing nothing; Amazon's build does not by itself.
- Each interface answers ARP only for its own address.

## 1.0

30 November 2026

- Releases have numbers. `GET /info` has `version`, and an update file's manifest has a `version` line. The image keeps a name derived from the number inside (`bench100` for 1.0), because the bootloader and the updater go by it.
- The name service sends its announcements from the camera's routed address.
- The SSH server is off unless its setting says on.
